"""Ablage der Samples: Ordner- und Dateinamen, vorhandene Durchgänge finden."""
import re
from dataclasses import dataclass
from pathlib import Path

_SAMPLE_NAME = re.compile(r"[^.].*_(\d{1,3})_(\d{1,3})\.wav", re.IGNORECASE)


@dataclass(frozen=True)
class Sample:
    path: Path
    note: int
    velocity: int


@dataclass(frozen=True)
class Run:
    folder: Path
    name: str
    samples: tuple[Sample, ...]


def safe_name(name: str) -> str:
    """Macht aus einem beliebigen Namen einen gültigen Datei- und Ordnernamen."""
    cleaned = re.sub(r'[/\\:*?"<>|\x00-\x1f]', "-", name).strip().lstrip(".")
    return cleaned or "Unbenannt"


def new_run_folder(root: Path, vendor: str, device: str, patch: str) -> Path:
    """Legt einen Ordner an, der noch keine Samples enthält."""
    parent = root / "Samples" / safe_name(vendor) / safe_name(device)
    base = safe_name(patch)
    folder, number = parent / base, 1
    while load_run(folder):
        number += 1
        folder = parent / f"{base} ({number})"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def sample_path(folder: Path, patch: str, note: int, velocity: int) -> Path:
    return folder / f"{safe_name(patch)}_{note}_{velocity}.wav"


def load_run(folder: Path) -> Run | None:
    if not folder.is_dir():
        return None
    samples = []
    for path in folder.iterdir():
        match = _SAMPLE_NAME.fullmatch(path.name)
        if match:
            note, velocity = int(match[1]), int(match[2])
            if note <= 127 and 1 <= velocity <= 127:
                samples.append(Sample(path, note, velocity))
    if not samples:
        return None
    samples.sort(key=lambda x: (x.note, x.velocity, x.path.name))
    return Run(folder, folder.name, tuple(samples))


def find_runs(root: Path) -> list[Run]:
    folders = sorted({path.parent for path in root.rglob("*") if path.suffix.lower() == ".wav"})
    return [run for folder in folders if (run := load_run(folder))]
