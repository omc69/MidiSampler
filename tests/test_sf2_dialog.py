import numpy as np
import pytest
from PySide6.QtCore import Qt

from sampler.audio import write_wav
from sampler.library import sample_path
from sampler.ui import sf2_dialog
from sampler.ui.sf2_dialog import Sf2Dialog


def add_run(root, name):
    folder = root / name
    folder.mkdir(parents=True)
    write_wav(sample_path(folder, name, 60, 127), np.full((100, 1), 0.5, "float32"), 44100, "PCM_24")
    return folder


@pytest.fixture
def dialog(app, tmp_path):
    for name in "ABC":
        add_run(tmp_path / "Samples" / "Roland" / "Fantom", name)
    dialog = Sf2Dialog(tmp_path / "Samples")
    yield dialog
    dialog.close()


def names(dialog):
    return [run.name for run in dialog.selected_runs()]


def save_to(monkeypatch, target):
    monkeypatch.setattr(sf2_dialog.QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))


def export(app, dialog):
    dialog.export_button.click()
    assert dialog.worker.wait(5000)
    app.processEvents()


def test_lists_all_runs_checked(dialog):
    assert names(dialog) == ["A", "B", "C"]
    assert "Roland / Fantom" in dialog.runs.item(0).text()


def test_uncheck_and_reorder(dialog):
    dialog.runs.item(1).setCheckState(Qt.CheckState.Unchecked)
    dialog.runs.setCurrentRow(2)
    dialog.up_button.click()
    dialog.up_button.click()
    assert names(dialog) == ["C", "A"]
    dialog.down_button.click()
    dialog.down_button.click()
    assert names(dialog) == ["A", "C"]


def test_empty_selection_disables_export(dialog):
    assert dialog.export_button.isEnabled()
    dialog.none_button.click()
    assert not dialog.export_button.isEnabled()
    dialog.all_button.click()
    assert dialog.export_button.isEnabled()


def test_missing_samples_folder(app, tmp_path):
    dialog = Sf2Dialog(tmp_path / "fehlt")
    assert names(dialog) == [] and not dialog.export_button.isEnabled()
    assert "Keine Samples" in dialog.message.text()


def test_add_folder_once(dialog, tmp_path, monkeypatch):
    extra = add_run(tmp_path / "woanders", "D")
    monkeypatch.setattr(sf2_dialog.QFileDialog, "getExistingDirectory", lambda *a, **k: str(extra))
    dialog.add_button.click()
    dialog.add_button.click()
    assert names(dialog) == ["A", "B", "C", "D"]


def test_add_folder_without_samples_is_explained(dialog, tmp_path, monkeypatch):
    (tmp_path / "leer").mkdir()
    monkeypatch.setattr(sf2_dialog.QFileDialog, "getExistingDirectory",
                        lambda *a, **k: str(tmp_path / "leer"))
    dialog.add_button.click()
    assert "Patch_Note_Velocity.wav" in dialog.message.text()


def test_export_writes_one_file(app, dialog, tmp_path, monkeypatch):
    save_to(monkeypatch, tmp_path / "set")  # ohne Endung eingegeben
    export(app, dialog)
    assert (tmp_path / "set.sf2").exists() and "3 Presets" in dialog.message.text()
    assert dialog.export_button.isEnabled()


def test_export_names_skipped_files(app, dialog, tmp_path, monkeypatch):
    broken = tmp_path / "Samples" / "Roland" / "Fantom" / "A" / "A_61_127.wav"
    broken.write_text("kein Audio")
    dialog.reload()
    save_to(monkeypatch, tmp_path / "set.sf2")
    export(app, dialog)
    assert "A/A_61_127.wav" in dialog.message.text()


def test_failed_export_is_explained(app, dialog, tmp_path, monkeypatch):
    save_to(monkeypatch, tmp_path / "fehlt" / "set.sf2")
    export(app, dialog)
    assert "nicht" in dialog.message.text() and dialog.export_button.isEnabled()


def test_cancelled_save_dialog_does_nothing(dialog, monkeypatch):
    monkeypatch.setattr(sf2_dialog.QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    dialog.export_button.click()
    assert dialog.worker is None


def test_added_suffix_never_overwrites_silently(dialog, tmp_path, monkeypatch):
    existing = tmp_path / "Set.v2.sf2"
    existing.write_bytes(b"alt")
    save_to(monkeypatch, tmp_path / "Set.v2")
    dialog.export_button.click()
    assert dialog.worker is None
    assert existing.read_bytes() == b"alt" and "Set.v2.sf2" in dialog.message.text()
