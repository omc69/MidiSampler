"""Audiodaten bearbeiten. Daten sind immer float32 in der Form (frames, channels)."""
import os
from pathlib import Path

import numpy as np
import soundfile as sf

_NORMALIZE_PEAK = 10 ** (-1 / 20)  # -1 dBFS
_QUIETEST = 10 ** (-60 / 20)       # darunter gilt alles als Stille
_LOUDEST = 10 ** (-45 / 20)        # höher steigt die Schwelle auch bei Rauschen nicht


def peak(data: np.ndarray) -> float:
    return float(np.max(np.abs(data))) if data.size else 0.0


def trim(data: np.ndarray, samplerate: int, noise: float = 0.0,
         pad_ms: float = 5.0) -> np.ndarray:
    """Schneidet Stille am Anfang und Ende ab, reine Stille ergibt leere Daten.

    noise ist der Spitzenpegel des Grundrauschens. Die Schwelle liegt 6 dB darüber.
    """
    threshold = min(max(2 * noise, _QUIETEST), _LOUDEST)
    loud = np.flatnonzero(np.max(np.abs(data), axis=1) > threshold)
    if not loud.size:
        return data[:0]
    pad = int(samplerate * pad_ms / 1000)
    return data[max(0, loud[0] - pad):loud[-1] + 1 + pad]


def write_wav(path: Path, data: np.ndarray, samplerate: int, subtype: str) -> None:
    sf.write(path, data, samplerate, subtype=subtype, format="WAV")


def finish_files(paths: list[Path], bit_depth: int, normalize: bool) -> None:
    """Bringt die Dateien eines Patches ins Zielformat.

    Alle Dateien erhalten denselben Faktor, damit Velocity-Unterschiede bleiben.
    """
    gain = 1.0
    if normalize:
        loudest = max((peak(_read(path)[0]) for path in paths), default=0.0)
        if loudest:
            gain = _NORMALIZE_PEAK / loudest
    for path in paths:
        data, samplerate = _read(path)
        temporary = path.with_name(f".{path.name}.tmp")
        write_wav(temporary, data * gain, samplerate, f"PCM_{bit_depth}")
        os.replace(temporary, path)


def _read(path: Path) -> tuple[np.ndarray, int]:
    return sf.read(path, dtype="float32", always_2d=True)
