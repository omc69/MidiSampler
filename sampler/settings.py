"""Einstellungen eines Sample-Durchgangs, gespeichert als config.ini."""
from configparser import ConfigParser
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Patch:
    name: str
    bank: int = 0
    program: int | None = None  # 0-127, None = nicht umschalten
    enabled: bool = True


@dataclass
class Settings:
    midi_port: str = ""
    midi_channel: int = 1
    audio_device: str = ""
    note_start: int = 36
    note_stop: int = 96
    note_step: int = 3
    note_length: float = 4.0
    release: float = 2.0
    velo_start: int = 31
    velo_stop: int = 127
    velo_step: int = 32
    samplerate: int = 44100
    channels: int = 2
    bit_depth: int = 24
    normalize: bool = False
    vendor: str = "Vendor"
    device: str = "Device"
    folder: str = "."
    patches: list[Patch] = field(default_factory=list)


# Feld -> (Abschnitt, Schlüssel); die Namen stammen aus der ursprünglichen config.ini
_KEYS = {
    "midi_port": ("MIDI", "midiport"),
    "midi_channel": ("MIDI", "channel"),
    "note_start": ("MIDI", "note_start"),
    "note_stop": ("MIDI", "note_stop"),
    "note_step": ("MIDI", "note_step"),
    "note_length": ("MIDI", "note_length"),
    "release": ("MIDI", "release"),
    "velo_start": ("MIDI", "velo_start"),
    "velo_stop": ("MIDI", "velo_stop"),
    "velo_step": ("MIDI", "velo_step"),
    "audio_device": ("AUDIO", "Device"),
    "samplerate": ("AUDIO", "Samplerate"),
    "channels": ("AUDIO", "Channels"),
    "bit_depth": ("AUDIO", "Bitrate"),
    "normalize": ("AUDIO", "Normalize"),
    "vendor": ("PATCH", "Vendor"),
    "device": ("PATCH", "Device"),
    "folder": ("MISC", "Folder"),
}


def load_settings(path: Path) -> Settings:
    """Liest die Datei; Fehlendes und Unlesbares bleibt auf dem Standardwert."""
    config = ConfigParser(interpolation=None)
    config.read(path, encoding="utf-8")
    result = Settings()
    for name, (section, key) in _KEYS.items():
        default = getattr(result, name)
        read = {bool: config.getboolean, int: config.getint,
                float: config.getfloat, str: config.get}[type(default)]
        try:
            setattr(result, name, read(section, key, fallback=default))
        except ValueError:
            pass
    result.patches = _load_patches(config)
    return result


def _load_patches(config: ConfigParser) -> list[Patch]:
    patches = []
    while config.has_section(section := f"PATCH.{len(patches) + 1}"):
        patch = Patch(config.get(section, "name", fallback=""))
        try:
            patch.bank = config.getint(section, "bank", fallback=0)
            program = config.get(section, "program", fallback="")
            patch.program = int(program) if program else None
            patch.enabled = config.getboolean(section, "enabled", fallback=True)
        except ValueError:
            pass
        patches.append(patch)
    old_name = config.get("PATCH", "Patchname", fallback="")
    if not patches and old_name:
        patches.append(Patch(old_name))
    return patches


def save_settings(path: Path, s: Settings) -> None:
    config = ConfigParser(interpolation=None)
    config.optionxform = str
    for name, (section, key) in _KEYS.items():
        if not config.has_section(section):
            config.add_section(section)
        config.set(section, key, str(getattr(s, name)))
    for number, patch in enumerate(s.patches, 1):
        config[f"PATCH.{number}"] = {
            "name": patch.name,
            "bank": str(patch.bank),
            "program": "" if patch.program is None else str(patch.program),
            "enabled": str(patch.enabled),
        }
    with open(path, "w", encoding="utf-8") as file:
        config.write(file)


def validate(s: Settings) -> list[str]:
    errors = []
    if not 0 <= s.note_start <= s.note_stop <= 127:
        errors.append("Tasten: „von“ darf nicht über „bis“ liegen (0 bis 127).")
    if not 1 <= s.velo_start <= s.velo_stop <= 127:
        errors.append("Velocity: „von“ darf nicht über „bis“ liegen (1 bis 127).")
    if s.note_step < 1 or s.velo_step < 1:
        errors.append("Die Schrittweite muss mindestens 1 sein.")
    if s.note_length <= 0 or s.release < 0:
        errors.append("Die Notenlänge muss größer als 0 sein, der Ausklang mindestens 0.")
    if not 1 <= s.midi_channel <= 16:
        errors.append("Der MIDI-Kanal muss zwischen 1 und 16 liegen.")
    if s.channels not in (1, 2) or s.bit_depth not in (16, 24) or s.samplerate <= 0:
        errors.append("Audio: Mono oder Stereo, 16 oder 24 Bit, gültige Samplerate.")
    active = [p for p in s.patches if p.enabled]
    if not active:
        errors.append("Es ist kein Patch aktiv.")
    for patch in active:
        if not 0 <= patch.bank <= 16383 or not 0 <= (patch.program or 0) <= 127:
            errors.append(f"Patch „{patch.name}“: Bank oder Program ist ungültig.")
    return errors


def notes(s: Settings) -> list[int]:
    return list(range(s.note_start, s.note_stop + 1, s.note_step))


def velocities(s: Settings) -> list[int]:
    """Alle Stufen; die höchste Velocity ist immer genau einmal dabei."""
    return [*range(s.velo_start, s.velo_stop, s.velo_step), s.velo_stop]
