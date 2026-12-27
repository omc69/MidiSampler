"""Ablauf eines Sample-Durchgangs."""
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .audio import finish_files, peak, trim, write_wav
from .devices import DeviceError
from .library import new_run_folder, sample_path
from .settings import Patch, Settings, notes, velocities

_LEAD_IN = 0.1        # Vorlauf der Aufnahme vor Note-On
_PATCH_PAUSE = 0.5    # Zeit, die der Synth zum Umschalten bekommt
_CLIPPED = 0.999
_MAX_MISSING = 0.25   # s, fehlt mehr Ton, gab es einen Aussetzer
_SILENT_LIMIT = 8     # so viele völlig stille Aufnahmen ab Beginn, dann Abbruch

_NO_SIGNAL = ("Es kommt kein Audiosignal an. Prüfe Audio-Eingang und Kabel sowie unter "
              "Systemeinstellungen > Datenschutz & Sicherheit > Mikrofon die Freigabe.")


class NoSignalError(Exception):
    pass


@dataclass(frozen=True)
class Progress:
    patch: str
    note: int
    velocity: int
    done: int
    total: int
    seconds_left: float


@dataclass
class Result:
    folders: list[Path] = field(default_factory=list)
    files: int = 0
    silent: list[str] = field(default_factory=list)
    clipped: list[str] = field(default_factory=list)
    stopped: bool = False


def seconds_per_sample(s: Settings) -> float:
    return _LEAD_IN + s.note_length + s.release


def run(s: Settings, midi, audio, on_progress: Callable[[Progress], None],
        stop: threading.Event, wait: Callable[[float], object] | None = None) -> Result:
    """Nimmt alle aktiven Patches auf. Fertige Samples bleiben auch bei Abbruch erhalten."""
    wait = wait or stop.wait
    result = Result()
    patches = [patch for patch in s.patches if patch.enabled]
    steps = [(note, velocity) for note in notes(s) for velocity in velocities(s)]
    total = len(patches) * len(steps)
    done = 0
    signal_seen = False

    def report(patch: Patch, note: int, velocity: int) -> None:
        on_progress(Progress(patch.name, note, velocity, done, total,
                             (total - done) * seconds_per_sample(s)))

    try:
        for patch in patches:
            if stop.is_set():
                break
            folder = new_run_folder(Path(s.folder), s.vendor, s.device, patch.name)
            written = []
            try:
                midi.select(patch.bank, patch.program)
                wait(_PATCH_PAUSE)
                for note, velocity in steps:
                    if stop.is_set():
                        break
                    report(patch, note, velocity)
                    data = _record(s, midi, audio, note, velocity, wait)
                    if stop.is_set():
                        break
                    missing = seconds_per_sample(s) - len(data) / s.samplerate
                    if not len(data) or missing > _MAX_MISSING:
                        raise DeviceError("Der Audio-Eingang liefert keine Daten mehr.")
                    done += 1
                    level = peak(data)
                    signal_seen = signal_seen or level > 0
                    if not signal_seen and done >= min(_SILENT_LIMIT, total):
                        raise NoSignalError(_NO_SIGNAL)
                    path = sample_path(folder, patch.name, note, velocity)
                    if level >= _CLIPPED:
                        result.clipped.append(path.stem)
                    noise = peak(data[:int(_LEAD_IN * s.samplerate)])
                    data = trim(data, s.samplerate, noise)
                    if not len(data):
                        result.silent.append(path.stem)
                        continue
                    write_wav(path, data, s.samplerate, "FLOAT")
                    written.append(path)
                    result.files += 1
            finally:
                if written:
                    finish_files(written, s.bit_depth, s.normalize)
                    result.folders.append(folder)
                elif not any(folder.iterdir()):
                    folder.rmdir()
        result.stopped = stop.is_set()
        if not result.stopped:
            report(patch, note, velocity)
    except (DeviceError, OSError) as error:
        if not result.folders:
            raise
        folders = ", ".join(map(str, result.folders))
        raise DeviceError(f"{error}\n{result.files} fertige Samples bleiben erhalten: "
                          f"{folders}") from error
    finally:
        midi.panic()
    return result


def _record(s: Settings, midi, audio, note: int, velocity: int, wait):
    audio.start()
    wait(_LEAD_IN)
    midi.note_on(note, velocity)
    try:
        wait(s.note_length)
    finally:
        midi.note_off(note)
    wait(s.release)
    return audio.stop()


def play_test_note(s: Settings, midi, note: int = 60, velocity: int = 100) -> None:
    patch = next((patch for patch in s.patches if patch.enabled), None)
    if patch:
        midi.select(patch.bank, patch.program)
        time.sleep(0.1)
    midi.note_on(note, velocity)
    try:
        time.sleep(1)
    finally:
        midi.note_off(note)
