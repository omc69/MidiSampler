import threading

import numpy as np
import pytest
from PySide6.QtWidgets import QLineEdit

from sampler import devices, session
from sampler.audio import write_wav
from sampler.library import sample_path
from sampler.session import Progress, Result
from sampler.settings import Patch, Settings, load_settings, save_settings
from sampler.ui.main_window import MainWindow, note_name


class FakeDevice:
    level = 0.5
    opened = []

    def __init__(self, name, *_):
        self.name = name

    def __enter__(self):
        devices.resolve(self.name, ["FANTOM", "Interface"])
        FakeDevice.opened.append(self.name)
        return self

    def __exit__(self, *_):
        FakeDevice.opened.remove(self.name)


@pytest.fixture
def make(app, tmp_path, monkeypatch):
    FakeDevice.opened = []
    monkeypatch.setattr(devices, "midi_outputs", lambda: ["IAC", "FANTOM"])
    monkeypatch.setattr(devices, "audio_inputs", lambda: ["Mikro", "Interface"])
    monkeypatch.setattr(devices, "rescan_audio", lambda: None)
    monkeypatch.setattr(devices, "MidiOut", FakeDevice)
    monkeypatch.setattr(devices, "AudioIn", FakeDevice)
    windows = []

    def build(**changes):
        values = dict(midi_port="FANTOM", audio_device="Interface", patches=[Patch("Piano", 0, 0)])
        save_settings(tmp_path / "config.ini", Settings(**{**values, **changes}))
        windows.append(MainWindow(tmp_path / "config.ini"))
        return windows[-1]
    yield build
    for window in windows:
        window.close()


def finish(app, window):
    worker = window.worker
    assert worker.wait(5000)
    app.processEvents()


def test_note_names():
    assert [note_name(n) for n in (0, 60, 66, 127)] == ["C-1", "C4", "F#4", "G9"]


def test_settings_roundtrip_through_window(make, tmp_path):
    before = dict(note_start=40, note_stop=50, note_step=2, note_length=1.5, release=0.5,
                  velo_start=10, velo_stop=100, velo_step=30, samplerate=48000, channels=1,
                  bit_depth=16, normalize=True, vendor="Roland", device="Fantom", midi_channel=3,
                  patches=[Patch("A", 87 * 128 + 64, 4), Patch("B", 0, None, False)])
    window = make(**before)
    assert window.settings() == load_settings(tmp_path / "config.ini")


def test_saves_on_close(make, tmp_path):
    window = make()
    window.note_length.setValue(3)
    window.close()
    assert load_settings(tmp_path / "config.ini").note_length == 3
    assert FakeDevice.opened == []


def test_old_port_number_selects_device(make):
    assert make(midi_port="1").settings().midi_port == "FANTOM"


def test_missing_device_keeps_window_usable(make):
    window = make(audio_device="SAMSUNG")
    assert "SAMSUNG" in window.message.text() and window.start_button.isEnabled()
    assert window.settings().audio_device == "SAMSUNG"


def test_note_can_be_typed_as_name_or_number(make):
    window = make()
    assert window.note_start.valueFromText("F#4") == 66
    assert window.note_start.valueFromText("c4") == 60
    assert window.note_start.valueFromText("61") == 61


def test_program_and_bank_display(make):
    window = make(patches=[Patch("A", 87 * 128 + 64, 0), Patch("B", 5, None)])
    assert window.patch_table.item(0, 2).text() == "87/64"
    assert window.patch_table.item(0, 3).text() == "1"
    assert window.patch_table.item(1, 2).text() == "5"
    assert window.patch_table.item(1, 3).text() == ""


def test_invalid_settings_do_not_start(make):
    window = make(patches=[])
    window.start_button.click()
    assert window.worker is None and "Patch" in window.message.text()


def test_unreadable_program_does_not_start(make):
    window = make()
    window.patch_table.item(0, 3).setText("abc")
    window.start_button.click()
    assert window.worker is None and "Program" in window.message.text()


def test_summary(make):
    window = make(note_start=60, note_stop=62, note_step=1, velo_start=31, velo_stop=127,
                  velo_step=32, note_length=2.9, release=2)
    assert "12 Samples" in window.summary.text() and "1 min" in window.summary.text()
    assert "31, 63, 95, 127" in window.levels.text()


def test_recording_flow(make, app, tmp_path, monkeypatch):
    release = threading.Event()
    folder = tmp_path / "Samples" / "Piano"
    folder.mkdir(parents=True)
    seen = {}

    def fake_run(s, midi, audio, on_progress, stop):
        seen["settings"], seen["opened"] = s, list(FakeDevice.opened)
        on_progress(Progress("Piano", 60, 95, 1, 2, 6.0))
        release.wait(5)
        write_wav(sample_path(folder, "Piano", 60, 95), np.ones((10, 1), "float32") / 2, 44100, "PCM_24")
        return Result([folder], 1, silent=["Piano_60_1"], clipped=["Piano_60_127"])
    monkeypatch.setattr(session, "run", fake_run)

    window = make()
    window.start_button.click()
    assert not window.start_button.isEnabled() and window.stop_button.isEnabled()
    release.set()
    finish(app, window)
    assert window.worker is None
    assert window.start_button.isEnabled() and not window.stop_button.isEnabled()
    assert seen["settings"].folder == str(tmp_path)
    assert sorted(seen["opened"]) == ["FANTOM", "Interface"]  # Pegelanzeige hat freigegeben
    assert window.progress.maximum() == 2 and window.progress.value() == 1
    assert "C4" in window.status.text()
    assert window.sample_list.count() == 1
    for part in ("1 Sample", "Piano_60_1", "Piano_60_127"):
        assert part in window.message.text()
    assert FakeDevice.opened == ["Interface"]  # Pegelanzeige läuft wieder


def test_failure_is_shown(make, app, monkeypatch):
    def broken(*_):
        raise devices.DeviceError("Kabel ab")
    monkeypatch.setattr(session, "run", broken)
    window = make()
    window.start_button.click()
    finish(app, window)
    assert "Kabel ab" in window.message.text() and window.start_button.isEnabled()


def test_close_while_running_stops(make, monkeypatch):
    stopped = []

    def fake_run(s, midi, audio, on_progress, stop):
        stopped.append(stop.wait(5))
        return Result(stopped=True)
    monkeypatch.setattr(session, "run", fake_run)
    window = make()
    window.start_button.click()
    window.close()
    assert stopped == [True]


def test_sf2_button_opens_dialog_for_samples_folder(make, tmp_path, monkeypatch):
    from sampler.ui import main_window
    opened = []

    class FakeDialog:
        def __init__(self, root, parent):
            opened.append(root)

        def exec(self):
            pass
    monkeypatch.setattr(main_window, "Sf2Dialog", FakeDialog)
    make().sf2_button.click()
    assert opened == [tmp_path / "Samples"]


def type_into(window, column, text):
    """Tippt in eine Zelle, ohne die Eingabe mit Enter abzuschließen."""
    window.patch_table.editItem(window.patch_table.item(0, column))
    window.patch_table.viewport().findChild(QLineEdit).setText(text)


def test_open_table_edit_is_used_for_recording(make, app, monkeypatch):
    seen = []
    monkeypatch.setattr(session, "run", lambda s, *_: seen.append(s.patches) or Result())
    window = make()
    type_into(window, 1, "Neu")
    window.start_button.click()
    finish(app, window)
    assert seen == [[Patch("Neu", 0, 0)]]


def test_open_table_edit_is_saved_on_close(make, tmp_path):
    window = make()
    type_into(window, 3, "12")
    window.close()
    assert load_settings(tmp_path / "config.ini").patches == [Patch("Piano", 0, 11)]
