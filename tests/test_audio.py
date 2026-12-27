import numpy as np
import pytest
import soundfile as sf

from sampler.audio import finish_files, peak, trim, write_wav

SR = 44100


def sine(level, seconds=1.0, channels=2):
    t = np.arange(int(SR * seconds)) / SR
    wave = (level * np.sin(2 * np.pi * 441 * t)).astype("float32")
    return np.column_stack([wave] * channels)


def silence(seconds, channels=2):
    return np.zeros((int(SR * seconds), channels), "float32")


def test_trim_cuts_both_ends():
    signal = np.concatenate([silence(0.5), sine(0.5), silence(0.5)])
    assert abs(len(trim(signal, SR)) - SR) <= 2 * 0.005 * SR + 2


def test_trim_keeps_quiet_decay():
    signal = np.concatenate([sine(0.5), sine(0.005), silence(0.5)])
    assert len(trim(signal, SR)) >= 2 * SR - 10


def test_trim_silence_is_empty():
    assert len(trim(np.zeros((1000, 2), "float32"), SR)) == 0


def test_peak():
    assert peak(np.array([[0.1, -0.7]], "float32")) == pytest.approx(0.7)
    assert peak(np.zeros((0, 2), "float32")) == 0


def test_normalize_keeps_dynamics(tmp_path):
    quiet, loud = tmp_path / "q.wav", tmp_path / "l.wav"
    write_wav(quiet, sine(0.1), SR, "FLOAT")
    write_wav(loud, sine(0.4), SR, "FLOAT")
    finish_files([quiet, loud], 24, True)
    peaks = {p: peak(sf.read(p, dtype="float32", always_2d=True)[0]) for p in (quiet, loud)}
    assert peaks[loud] == pytest.approx(10 ** (-1 / 20), abs=1e-3)
    assert peaks[loud] / peaks[quiet] == pytest.approx(4, rel=1e-2)
    assert sf.info(loud).subtype == "PCM_24"


def test_finish_without_normalize_only_converts(tmp_path):
    path = tmp_path / "a.wav"
    write_wav(path, sine(0.25), SR, "FLOAT")
    finish_files([path], 16, False)
    assert sf.info(path).subtype == "PCM_16"
    assert peak(sf.read(path, dtype="float32", always_2d=True)[0]) == pytest.approx(0.25, abs=1e-3)
    assert [p.name for p in tmp_path.iterdir()] == ["a.wav"]


def test_trim_threshold_follows_noise_but_stays_capped():
    signal = np.full((1000, 1), 0.004, "float32")   # -48 dBFS
    assert len(trim(signal, SR)) == 1000
    assert len(trim(signal, SR, noise=0.003)) == 0
    louder = np.full((1000, 1), 0.01, "float32")    # -40 dBFS, Nachklang im Vorlauf
    assert len(trim(louder, SR, noise=0.5)) == 1000
