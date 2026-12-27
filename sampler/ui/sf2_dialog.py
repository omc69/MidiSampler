"""Dialog, der Sample-Durchgänge zu einer SF2-Datei zusammenfasst."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QProgressBar, QPushButton, QVBoxLayout)

from ..library import Run, find_runs, safe_name
from ..soundfont import Sf2Result, write_sf2
from .worker import Worker

_RUN = Qt.ItemDataRole.UserRole


class Sf2Dialog(QDialog):
    def __init__(self, samples_root: Path, parent=None):
        super().__init__(parent)
        self._root = samples_root
        self.worker = None
        self.setWindowTitle("SF2 erstellen")
        self._build()
        self.reload()

    def _build(self) -> None:
        self.runs = QListWidget()
        self.all_button, self.none_button = QPushButton("Alle"), QPushButton("Keine")
        self.add_button = QPushButton("Ordner hinzufügen…")
        self.up_button, self.down_button = QPushButton("Nach oben"), QPushButton("Nach unten")
        self.name = QLineEdit("Mein Set")
        self.export_button = QPushButton("SF2 erstellen…")
        self.progress = QProgressBar()
        self.message = QLabel(wordWrap=True)
        self._buttons = (self.all_button, self.none_button, self.add_button, self.up_button,
                         self.down_button)
        for button in (*self._buttons, self.export_button):
            button.setAutoDefault(False)

        actions, bottom = QHBoxLayout(), QHBoxLayout()
        for button in self._buttons:
            actions.addWidget(button)
        for widget in (QLabel("Name der Bank"), self.name, self.export_button):
            bottom.addWidget(widget)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Jeder angehakte Durchgang wird ein Preset, "
                                "nummeriert in dieser Reihenfolge."))
        layout.addWidget(self.runs)
        for part in (actions, bottom):
            layout.addLayout(part)
        layout.addWidget(self.progress)
        layout.addWidget(self.message)
        self.resize(680, 480)

        self.all_button.clicked.connect(lambda: self._check_all(Qt.CheckState.Checked))
        self.none_button.clicked.connect(lambda: self._check_all(Qt.CheckState.Unchecked))
        self.add_button.clicked.connect(self._add_folder)
        self.up_button.clicked.connect(lambda: self._move(-1))
        self.down_button.clicked.connect(lambda: self._move(1))
        self.export_button.clicked.connect(self._export)
        self.runs.itemChanged.connect(self._update_button)

    def reload(self) -> None:
        self.runs.clear()
        self._add_runs(find_runs(self._root))
        self.message.setText("" if self.runs.count() else
                             "Keine Samples gefunden. Nimm zuerst etwas auf oder füge einen "
                             "Ordner hinzu.")

    def _add_runs(self, runs: list[Run]) -> None:
        known = {self.runs.item(row).data(_RUN).folder for row in range(self.runs.count())}
        for run in runs:
            if run.folder in known:
                continue
            origin = " / ".join(run.folder.parts[-3:-1])
            item = QListWidgetItem(f"{run.name}   ·   {len(run.samples)} Samples   ·   {origin}")
            item.setData(_RUN, run)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.runs.addItem(item)
        self._update_button()

    def selected_runs(self) -> list[Run]:
        items = (self.runs.item(row) for row in range(self.runs.count()))
        return [item.data(_RUN) for item in items if item.checkState() == Qt.CheckState.Checked]

    def _update_button(self) -> None:
        self.export_button.setEnabled(self.worker is None and bool(self.selected_runs()))

    def _check_all(self, state: Qt.CheckState) -> None:
        for row in range(self.runs.count()):
            self.runs.item(row).setCheckState(state)

    def _move(self, offset: int) -> None:
        row = self.runs.currentRow()
        if row >= 0 and 0 <= row + offset < self.runs.count():
            self.runs.insertItem(row + offset, self.runs.takeItem(row))
            self.runs.setCurrentRow(row + offset)

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Ordner mit Samples wählen")
        if not folder:
            return
        runs = find_runs(Path(folder))
        self._add_runs(runs)
        self.message.setText("" if runs else "In diesem Ordner liegen keine Dateien der Form "
                                             "Patch_Note_Velocity.wav.")

    def _export(self) -> None:
        suggestion = self._root.parent / f"{safe_name(self.name.text())}.sf2"
        chosen, _ = QFileDialog.getSaveFileName(self, "SF2 speichern", str(suggestion),
                                                "SoundFont (*.sf2)")
        if not chosen:
            return
        path = Path(chosen)
        if path.suffix.lower() != ".sf2":
            path = path.with_name(path.name + ".sf2")
            if path.exists():  # der Speicherdialog hat nur nach dem Namen ohne Endung gefragt
                self.message.setText(f"{path} existiert schon. Wähle einen anderen Namen oder "
                                     "gib ihn mit der Endung .sf2 ein, um die Datei zu ersetzen.")
                return
        name, runs = self.name.text(), self.selected_runs()
        self.message.clear()
        self.worker = Worker(lambda report: write_sf2(
            path, name, runs, lambda done, total: report((done, total))), self)
        self.worker.progressed.connect(self._show_progress)
        self.worker.succeeded.connect(self._show_result)
        self.worker.failed.connect(
            lambda text: self._finished(f"Die SF2 konnte nicht erstellt werden: {text}"))
        self._set_running(True)
        self.worker.start()

    def _show_progress(self, step: tuple[int, int]) -> None:
        self.progress.setMaximum(step[1])
        self.progress.setValue(step[0])

    def _show_result(self, result: Sf2Result) -> None:
        presets = "1 Preset" if result.presets == 1 else f"{result.presets} Presets"
        text = f"Fertig: {presets} mit {result.samples} Samples in {result.path}"
        if result.skipped:
            names = ", ".join(result.skipped[:10])
            more = len(result.skipped) - 10
            text += f"\nÜbersprungen: {names}" + (f" und {more} weitere" if more > 0 else "")
        self._finished(text)

    def _finished(self, text: str) -> None:
        self.worker.wait()
        self.worker.deleteLater()
        self.worker = None
        self._set_running(False)
        self.message.setText(text)

    def _set_running(self, running: bool) -> None:
        for widget in (*self._buttons, self.runs, self.name):
            widget.setEnabled(not running)
        self._update_button()

    def done(self, result: int) -> None:
        if self.worker:
            self.worker.wait()
        super().done(result)
