import threading

import numpy as np
import pytest
import soundfile as sf

from sampler import session
from sampler.devices import DeviceError
from sampler.session import NoSignalError, play_test_note, run
from sampler.settings import Patch, Settings


class FakeMidi:
    def __init__(self, log):
        self.log = log

    def select(self, bank, program):
        self.log.append(f"select {bank} {program}")

    def note_on(self, note, velocity):
        self.log.append("on")

    def note_off(self, note):
        self.log.append("off")

    def panic(self):
        self.log.append("panic")


class FakeAudio:
    """Liefert je Aufnahme den nächsten Pegel, danach immer den letzten."""

    def __init__(self, log, levels=(0.5,), frames=136_710):
        self.log, self.levels, self.frames, self.count = log, list(levels), frames, 0

    def start(self):
        self.log.append("start")

    def stop(self):
        self.log.append("stop")
        level = self.levels[min(self.count, len(self.levels) - 1)]
        self.count += 1
        if isinstance(level, Exception):
            raise level
        return np.full((self.frames, 2), level, "float32")


def settings(tmp_path, **changes):
    values = dict(folder=str(tmp_path), vendor="R", device="F", note_start=60, note_stop=60,
                  note_step=1, velo_start=1, velo_stop=127, velo_step=126,
                  note_length=1, release=2, patches=[Patch("Piano", 0, 3)])
    return Settings(**{**values, **changes})


def start(s, log, audio, stop=None, wait=None):
    progress = []
    stop = stop or threading.Event()
    wait = wait or (lambda seconds: log.append(f"wait {seconds:g}"))
    return run(s, FakeMidi(log), audio, progress.append, stop, wait), progress


def test_records_every_step(tmp_path):
    log = []
    s = settings(tmp_path, note_stop=62,
                 patches=[Patch("A", 0, 1), Patch("X", 0, 9, enabled=False), Patch("B", 2, 5)])
    result, progress = start(s, log, FakeAudio(log))
    assert result.files == 12 and len(result.folders) == 2 and not result.stopped
    assert [x for x in log if x.startswith("select")] == ["select 0 1", "select 2 5"]
    assert sorted(p.name for p in result.folders[0].iterdir()) == [
        f"A_{n}_{v}.wav" for n in (60, 61, 62) for v in (1, 127)]
    assert (progress[0].patch, progress[0].note, progress[0].velocity) == ("A", 60, 1)
    assert (progress[0].done, progress[0].total) == (0, 12)
    assert progress[0].seconds_left == pytest.approx(12 * 3.1)
    assert (progress[-1].done, progress[-1].seconds_left) == (12, 0)


def test_capture_covers_release(tmp_path):
    log = []
    start(settings(tmp_path, velo_start=127), log, FakeAudio(log))
    assert log == ["select 0 3", "wait 0.5",
                   "start", "wait 0.1", "on", "wait 1", "off", "wait 2", "stop", "panic"]


def test_stop_keeps_finished_and_silences(tmp_path):
    log, stop = [], threading.Event()

    def wait(seconds):
        if log.count("on") == 3:
            stop.set()

    result, _ = start(settings(tmp_path, note_stop=62), log, FakeAudio(log), stop, wait)
    assert result.stopped and result.files == 2
    assert log.count("on") == log.count("off") == 3
    assert log[-1] == "panic"
    written = list(result.folders[0].iterdir())
    assert len(written) == 2
    assert all(sf.info(p).subtype == "PCM_24" for p in written)


def test_stop_before_first_note_leaves_no_folder(tmp_path):
    log, stop = [], threading.Event()
    stop.set()
    result, _ = start(settings(tmp_path), log, FakeAudio(log), stop)
    assert result.stopped and result.files == 0 and result.folders == []
    assert "on" not in log
    assert not list(tmp_path.rglob("Piano*"))


def test_device_error_sends_panic(tmp_path):
    log = []
    with pytest.raises(DeviceError):
        start(settings(tmp_path), log, FakeAudio(log, [0.5, DeviceError("weg")]))
    assert log[-1] == "panic"
    (written,) = tmp_path.rglob("*.wav")
    assert sf.info(written).subtype == "PCM_24"


def test_disconnected_input_is_device_error(tmp_path):
    log = []
    with pytest.raises(DeviceError, match="keine Daten"):
        start(settings(tmp_path), log, FakeAudio(log, frames=0))


def test_digital_silence_aborts_early(tmp_path):
    log = []
    with pytest.raises(NoSignalError, match="Mikrofon"):
        start(settings(tmp_path, note_stop=80), log, FakeAudio(log, [0.0]))
    assert log.count("on") == 8


def test_short_run_with_digital_silence_reports_no_signal(tmp_path):
    log = []
    with pytest.raises(NoSignalError):
        start(settings(tmp_path), log, FakeAudio(log, [0.0]))


def test_silent_keys_at_start_do_not_abort(tmp_path):
    log = []
    result, _ = start(settings(tmp_path, note_stop=65), log, FakeAudio(log, [0.0] * 7 + [0.5]))
    assert result.files == 5 and len(result.silent) == 7


def test_reports_silent_and_clipped(tmp_path):
    log = []
    result, _ = start(settings(tmp_path), log, FakeAudio(log, [0.00001, 1.0]))
    assert result.silent == ["Piano_60_1"] and result.clipped == ["Piano_60_127"]
    assert result.files == 1


def test_test_note_uses_first_active_patch(tmp_path, monkeypatch):
    log = []
    monkeypatch.setattr(session.time, "sleep", lambda seconds: None)
    s = settings(tmp_path, patches=[Patch("X", 0, 9, enabled=False), Patch("B", 2, 5)])
    play_test_note(s, FakeMidi(log))
    assert log == ["select 2 5", "on", "off"]


def test_dropout_during_note_is_not_saved(tmp_path):
    class Dropout(FakeAudio):
        def stop(self):
            data = super().stop()
            return data[:22_050] if self.count == 2 else data
    log = []
    with pytest.raises(DeviceError) as caught:
        start(settings(tmp_path), log, Dropout(log))
    assert [p.name for p in tmp_path.rglob("*.wav")] == ["Piano_60_1.wav"]
    assert "1 fertige" in str(caught.value) and "Piano" in str(caught.value)


def test_noisy_input_is_still_trimmed(tmp_path):
    class Noisy(FakeAudio):
        def stop(self):
            data = super().stop()
            data[:] = 0.002 * np.random.default_rng(1).uniform(-1, 1, data.shape)  # -54 dBFS
            data[8820:52_920] += 0.5
            return data
    log = []
    result, _ = start(settings(tmp_path, velo_start=127), log, Noisy(log))
    (written,) = result.folders[0].iterdir()
    assert sf.info(written).frames == pytest.approx(44_100 + 2 * 220, abs=5)
