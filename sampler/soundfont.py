"""Fasst Sample-Durchgänge zu einer SoundFont-Datei (SF2 2.01, 16 Bit) zusammen."""
import os
import struct
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
import soundfile as sf

from .audio import peak
from .library import Run, Sample

MAX_BYTES = 2 ** 32 - 1     # RIFF speichert Größen mit 32 Bit
MAX_RECORDS = 2 ** 16 - 1   # Verweise auf Generatoren haben 16 Bit

_PAN, _RELEASE, _INSTRUMENT, _KEYS, _VELOCITIES, _SAMPLE = 17, 38, 41, 43, 44, 53
_RELEASE_TIMECENTS = -2084  # 0,3 s Ausklingen nach dem Loslassen
# Hebt die eingebaute Zuordnung Velocity -> Lautstärke auf. Bei mehreren
# Velocity-Stufen steckt die Dynamik schon in den Samples.
_NO_VELOCITY_VOLUME = struct.pack("<HHhHH", 0x0502, 48, 0, 0, 0)
_MONO, _RIGHT, _LEFT = 1, 2, 4
_GAP = 46                   # vorgeschriebene Nullwerte nach jedem Sample
_MIN_FRAMES = 48
_SILENCE = 10 ** (-80 / 20)  # leiser als -80 dBFS gilt eine Datei als stumm
_BLOCK = 65536
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue",
                          "ß": "ss"})


@dataclass
class Sf2Result:
    path: Path
    presets: int
    samples: int
    skipped: list[str]


def ranges(values: list[int], split: Literal["middle", "upper"]) -> dict[int, tuple[int, int]]:
    """Verteilt 0-127 lückenlos auf die Werte.

    „middle“ trennt in der Mitte zwischen zwei Werten, „upper“ direkt über jedem Wert.
    """
    values = sorted(set(values))
    result, low = {}, 0
    for value, following in zip(values, [*values[1:], None]):
        if following is None:
            high = 127
        else:
            high = (value + following) // 2 if split == "middle" else value
        result[value] = (low, high)
        low = high + 1
    return result


def write_sf2(path: Path, name: str, runs: list[Run],
              on_progress: Callable[[int, int], None] = lambda done, total: None) -> Sf2Result:
    """Schreibt je Durchgang ein Preset. Eine vorhandene Datei wird erst am Ende ersetzt."""
    skipped = []
    presets = [(run, usable) for run in runs if (usable := _usable(run, skipped))]
    if not presets:
        raise ValueError("Die Auswahl enthält keine verwendbaren Samples.")
    total = sum(len(usable) for _, usable in presets)
    _check_limits(presets)

    temporary = path.with_name(f".{path.name}.tmp")
    try:
        with open(temporary, "wb") as file:
            _write(file, name, presets, lambda done: on_progress(done, total))
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return Sf2Result(path, len(presets), total, skipped)


def _usable(run: Run, skipped: list[str]) -> list[tuple[Sample, sf._SoundFileInfo]]:
    result, seen = [], set()
    for sample in run.samples:
        try:
            info = sf.info(sample.path)
        except (sf.SoundFileError, OSError):
            info = None
        key = (sample.note, sample.velocity)
        if info is None or key in seen or not _has_sound(sample.path):
            skipped.append(f"{run.name}/{sample.path.name}")
            continue
        seen.add(key)
        result.append((sample, info))
    return result


def _has_sound(path: Path) -> bool:
    """Liest die ganze Datei, damit Schäden vor dem Schreiben auffallen."""
    loudest = 0.0
    try:
        for block in sf.blocks(path, blocksize=_BLOCK, dtype="float32", always_2d=True):
            loudest = max(loudest, peak(block))
    except (sf.SoundFileError, OSError):
        return False
    return loudest > _SILENCE


def _check_limits(presets) -> None:
    advice = "Teile die Auswahl auf mehrere SF2-Dateien auf."
    infos = [info for _, usable in presets for _, info in usable]
    channels = [min(info.channels, 2) for info in infos]
    size = sum((max(info.frames, _MIN_FRAMES) + _GAP) * 2 * count
               for info, count in zip(infos, channels))
    # Mono braucht 3 Generatoren je Zone, Stereo 2 x 4, dazu 1 je Instrument
    generators = len(presets) + sum(3 if count == 1 else 8 for count in channels)
    tables = 1000 + 200 * (sum(channels) + len(presets))  # großzügig aufgerundet
    if size + tables > MAX_BYTES:
        raise ValueError(f"Das Ergebnis wäre größer als 4 GB. {advice}")
    if generators > MAX_RECORDS or len(presets) > 128 * 128:
        raise ValueError(f"Das sind zu viele Samples für eine SF2-Datei. {advice}")


def _write(file, name: str, presets, on_progress: Callable[[int], None]) -> None:
    file.write(b"RIFF\0\0\0\0sfbk")
    info = (_chunk(b"ifil", struct.pack("<HH", 2, 1)) + _chunk(b"isng", b"EMU8000\0")
            + _chunk(b"INAM", _ascii(name)[:254].encode() + b"\0")
            + _chunk(b"ISFT", b"MidiSampler\0"))
    file.write(_chunk(b"LIST", b"INFO" + info))

    sdta = file.tell()
    file.write(b"LIST\0\0\0\0sdtasmpl\0\0\0\0")
    first = file.tell()
    tables = _Tables()
    done = 0
    for number, (run, usable) in enumerate(presets):
        tables.add_preset(number, run.name, layered=len({s.velocity for s, _ in usable}) > 1)
        keys = ranges([sample.note for sample, _ in usable], "middle")
        for sample, info in usable:
            levels = ranges([s.velocity for s, _ in usable if s.note == sample.note], "upper")
            for channel, kind in enumerate([_LEFT, _RIGHT] if info.channels > 1 else [_MONO]):
                start = (file.tell() - first) // 2
                frames = _copy_channel(sample.path, channel, file)
                tables.add_zone(run.name, sample, keys[sample.note], levels[sample.velocity],
                                kind, start, start + frames, info.samplerate)
            done += 1
            on_progress(done)
    end = file.tell()
    file.write(_chunk(b"LIST", b"pdta" + tables.chunks()))
    size = file.tell()
    for position, value in ((4, size - 8), (sdta + 4, end - sdta - 8), (first - 4, end - first)):
        file.seek(position)
        file.write(struct.pack("<I", value))


def _copy_channel(path: Path, channel: int, file) -> int:
    """Hängt einen Kanal als 16 Bit an und liefert die Anzahl der Frames."""
    frames = 0
    for block in sf.blocks(path, blocksize=_BLOCK, dtype="float32", always_2d=True):
        pcm = np.clip(np.rint(block[:, channel] * 32768), -32768, 32767)
        file.write(pcm.astype("<i2").tobytes())
        frames += len(block)
    padding = max(0, _MIN_FRAMES - frames)
    file.write(bytes(2 * (padding + _GAP)))
    return frames + padding


class _Tables:
    """Sammelt die Verwaltungstabellen (pdta) während des Schreibens."""

    def __init__(self):
        self.phdr, self.pbag, self.pgen = [], [], []
        self.inst, self.ibag, self.igen, self.imod = [], [], [], []
        self.shdr = []
        self._preset_names, self._sample_names = set(), set()

    def add_preset(self, number: int, name: str, layered: bool) -> None:
        label = _unique(name, "", self._preset_names)
        self.phdr.append(_phdr(label, number % 128, number // 128, len(self.pbag)))
        self.pbag.append(struct.pack("<HH", len(self.pgen), 0))
        self.pgen.append(struct.pack("<HH", _INSTRUMENT, number))
        self.inst.append(struct.pack("<20sH", label, len(self.ibag)))
        # Erste Zone ohne Sample gilt für das ganze Instrument
        self._start_zone()
        self.igen.append(struct.pack("<Hh", _RELEASE, _RELEASE_TIMECENTS))
        if layered:
            self.imod.append(_NO_VELOCITY_VOLUME)

    def add_zone(self, name: str, sample: Sample, keys: tuple[int, int],
                 velocities: tuple[int, int], kind: int, start: int, end: int,
                 samplerate: int) -> None:
        index = len(self.shdr)
        link = {_MONO: 0, _LEFT: index + 1, _RIGHT: index - 1}[kind]
        side = {_MONO: "", _LEFT: "L", _RIGHT: "R"}[kind]
        label = _unique(name, f" {sample.note} {sample.velocity}{side}", self._sample_names)
        self.shdr.append(struct.pack("<20sIIIIIBbHH", label, start, end, start + 8, end - 8,
                                     samplerate, sample.note, 0, link, kind))
        self._start_zone()
        self.igen.append(struct.pack("<HBB", _KEYS, *keys))
        self.igen.append(struct.pack("<HBB", _VELOCITIES, *velocities))
        if kind != _MONO:
            self.igen.append(struct.pack("<Hh", _PAN, -500 if kind == _LEFT else 500))
        self.igen.append(struct.pack("<HH", _SAMPLE, index))

    def _start_zone(self) -> None:
        self.ibag.append(struct.pack("<HH", len(self.igen), len(self.imod)))

    def chunks(self) -> bytes:
        """Alle Tabellen samt vorgeschriebenem Abschlusseintrag."""
        tables = (
            (b"phdr", self.phdr, _phdr(b"EOP", 0, 0, len(self.pbag))),
            (b"pbag", self.pbag, struct.pack("<HH", len(self.pgen), 0)),
            (b"pmod", [], bytes(10)),
            (b"pgen", self.pgen, bytes(4)),
            (b"inst", self.inst, struct.pack("<20sH", b"EOI", len(self.ibag))),
            (b"ibag", self.ibag, struct.pack("<HH", len(self.igen), len(self.imod))),
            (b"imod", self.imod, bytes(10)),
            (b"igen", self.igen, bytes(4)),
            (b"shdr", self.shdr, struct.pack("<20s26x", b"EOS")),
        )
        return b"".join(_chunk(name, b"".join(rows) + last) for name, rows, last in tables)


def _phdr(label: bytes, program: int, bank: int, bag: int) -> bytes:
    return struct.pack("<20sHHHIII", label, program, bank, bag, 0, 0, 0)


def _chunk(name: bytes, data: bytes) -> bytes:
    return name + struct.pack("<I", len(data) + len(data) % 2) + data + bytes(len(data) % 2)


def _ascii(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", unicodedata.normalize("NFC", text).translate(_UMLAUTS))
    return decomposed.encode("ascii", "ignore").decode()


def _unique(name: str, suffix: str, used: set[str]) -> bytes:
    """Kürzt auf 19 Zeichen (das 20. Byte bleibt Null) und vermeidet Doppelte."""
    base, label, number = _ascii(name), "", 1
    while not label or label in used:
        ending = suffix if number == 1 else f"~{number}{suffix}"
        label = base[:19 - len(ending)] + ending or "Preset"
        number += 1
    used.add(label)
    return label.encode()
