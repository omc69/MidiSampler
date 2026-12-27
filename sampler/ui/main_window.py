"""Hauptfenster: Geräte, Patches und Bereich wählen, aufnehmen, anhören."""
import re
import threading
from dataclasses import replace
from pathlib import Path

import sounddevice as sd
import soundfile as sf
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import (
    QAbstractItemDelegate, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QProgressBar,
    QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import devices, session
from ..library import load_run
from ..settings import (Patch, Settings, load_settings, notes, save_settings, validate,
                        velocities)
from .sf2_dialog import Sf2Dialog
from .worker import Worker

_NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_INVALID = -1  # unlesbare Eingabe, wird von validate() gemeldet


def note_name(note: int) -> str:
    return f"{_NOTE_NAMES[note % 12]}{note // 12 - 1}"


def _parse_note(text: str) -> int | None:
    text = text.split("(")[0].strip()
    if text.isdecimal():
        note = int(text)
    else:
        match = re.fullmatch(r"([A-G]#?)(-?\d)", text.upper())
        if not match or match[1] not in _NOTE_NAMES:
            return None
        note = _NOTE_NAMES.index(match[1]) + 12 * (int(match[2]) + 1)
    return note if 0 <= note <= 127 else None


class NoteBox(QSpinBox):
    """Zahlenfeld, das Noten als „C4 (60)“ zeigt und Name oder Nummer annimmt."""

    def __init__(self):
        super().__init__()
        self.setRange(0, 127)

    def textFromValue(self, value: int) -> str:
        return f"{note_name(value)} ({value})"

    def valueFromText(self, text: str) -> int:
        note = _parse_note(text)
        return self.value() if note is None else note

    def validate(self, text: str, position: int):
        state = (QValidator.State.Intermediate if _parse_note(text) is None
                 else QValidator.State.Acceptable)
        return state, text, position


def _number_box(low: int, high: int) -> QSpinBox:
    box = QSpinBox()
    box.setRange(low, high)
    return box


def _seconds_box(low: float) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(low, 120)
    box.setSingleStep(0.5)
    box.setSuffix(" s")
    return box


def _choice(options: dict) -> QComboBox:
    box = QComboBox()
    for value, label in options.items():
        box.addItem(label, value)
    return box


def _select(box: QComboBox, value) -> None:
    index = box.findData(value)
    if index < 0:
        box.addItem(str(value), value)
        index = box.count() - 1
    box.setCurrentIndex(index)


def _row(*widgets) -> QHBoxLayout:
    row = QHBoxLayout()
    for widget in widgets:
        row.addWidget(QLabel(widget) if isinstance(widget, str) else widget)
    row.addStretch()
    return row


def _bank_text(bank: int) -> str:
    return f"{bank >> 7}/{bank & 0x7F}" if bank >= 128 else str(bank)


def _parse_bank(text: str) -> int:
    match = re.fullmatch(r"(?:(\d+)\s*/\s*)?(\d+)", text.strip() or "0")
    if not match:
        return _INVALID
    if match[1] is None:
        return int(match[2])
    msb, lsb = int(match[1]), int(match[2])
    return msb * 128 + lsb if msb <= 127 and lsb <= 127 else _INVALID


def _parse_program(text: str) -> int | None:
    text = text.strip()
    if not text:
        return None
    return int(text) - 1 if text.isdecimal() else _INVALID


def _duration(seconds: float) -> str:
    return f"{round(seconds)} s" if seconds < 60 else f"{round(seconds / 60)} min"


class MainWindow(QMainWindow):
    def __init__(self, config_path: Path):
        super().__init__()
        self._config_path = config_path
        self._stop = threading.Event()
        self._monitor = None   # Eingang für die Pegelanzeige außerhalb der Aufnahme
        self._audio = None     # Eingang, dessen Pegel gerade angezeigt wird
        self.worker = None
        self.setWindowTitle("MidiSampler")
        self._build()
        self._show_settings(load_settings(config_path))
        self._connect()
        self._update_summary()
        self._open_monitor()
        self._level_timer = QTimer(self, interval=50)
        self._level_timer.timeout.connect(self._update_level)
        self._level_timer.start()

    # Aufbau

    def _build(self) -> None:
        self.midi_port, self.audio_device = QComboBox(), QComboBox()
        self.midi_channel = _number_box(1, 16)
        self.reload_button = QPushButton("Geräte neu laden")
        self.level = QProgressBar(maximum=100, textVisible=False)
        device_form = QFormLayout()
        device_form.addRow("MIDI-Ausgang", _row(self.midi_port, "Kanal", self.midi_channel))
        device_form.addRow("Audio-Eingang", _row(self.audio_device, self.reload_button))
        device_form.addRow("Pegel", self.level)

        self.vendor, self.device, self.folder = QLineEdit(), QLineEdit(), QLineEdit()
        self.folder_button = QPushButton("Wählen…")
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder)
        folder_row.addWidget(self.folder_button)
        self.patch_table = QTableWidget(0, 4)
        self.patch_table.setHorizontalHeaderLabels(["Aktiv", "Name", "Bank", "Program"])
        self.patch_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.patch_table.verticalHeader().hide()
        self.patch_table.setToolTip("Bank als Zahl oder MSB/LSB, z. B. 87/64. Program 1 bis 128, "
                                    "leer = am Synth nicht umschalten.")
        self.add_button, self.remove_button = QPushButton("Patch hinzufügen"), QPushButton("Entfernen")
        patch_form = QFormLayout()
        patch_form.addRow("Hersteller", self.vendor)
        patch_form.addRow("Gerät", self.device)
        patch_form.addRow("Speicherort", folder_row)
        patch_form.addRow(self.patch_table)
        patch_form.addRow(_row(self.add_button, self.remove_button))

        self.note_start, self.note_stop, self.note_step = NoteBox(), NoteBox(), _number_box(1, 127)
        self.velo_start, self.velo_stop = _number_box(1, 127), _number_box(1, 127)
        self.velo_step = _number_box(1, 127)
        self.note_length, self.release = _seconds_box(0.1), _seconds_box(0)
        self.samplerate = _choice({rate: f"{rate} Hz" for rate in (44100, 48000, 88200, 96000)})
        self.channels = _choice({1: "Mono", 2: "Stereo"})
        self.bit_depth = _choice({16: "16 Bit", 24: "24 Bit"})
        self.normalize = QCheckBox("Normalisieren (pro Patch)")
        self.levels, self.summary = QLabel(), QLabel()
        range_form = QFormLayout()
        range_form.addRow("Tasten", _row(self.note_start, "bis", self.note_stop,
                                         "Schritt", self.note_step))
        range_form.addRow("Velocity", _row(self.velo_start, "bis", self.velo_stop,
                                           "Schritt", self.velo_step, self.levels))
        range_form.addRow("Notenlänge", _row(self.note_length, "Ausklang", self.release))
        range_form.addRow("Format", _row(self.samplerate, self.channels, self.bit_depth,
                                         self.normalize))
        range_form.addRow("Umfang", self.summary)

        self.test_button = QPushButton("Testnote")
        self.start_button = QPushButton("Aufnahme starten")
        self.stop_button = QPushButton("Stopp", enabled=False)
        self.sf2_button = QPushButton("SF2 erstellen…")
        self.progress, self.status = QProgressBar(), QLabel()
        self.message = QLabel(wordWrap=True)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.sample_list = QListWidget()
        self.sample_list.setToolTip("Doppelklick spielt das Sample ab")

        self._inputs = []
        layout = QVBoxLayout()
        for title, form in (("Geräte", device_form), ("Patches", patch_form),
                            ("Bereich und Format", range_form)):
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            box = QGroupBox(title)
            box.setLayout(form)
            self._inputs.append(box)
            layout.addWidget(box)
        layout.addLayout(_row(self.test_button, self.start_button, self.stop_button,
                              self.sf2_button))
        layout.addWidget(self.progress)
        layout.addWidget(self.status)
        layout.addWidget(self.message)
        layout.addWidget(QLabel("Samples dieses Durchgangs"))
        layout.addWidget(self.sample_list)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)
        self.resize(760, 900)

    def _connect(self) -> None:
        self.reload_button.clicked.connect(self._reload_devices)
        self.folder_button.clicked.connect(self._choose_folder)
        self.add_button.clicked.connect(lambda: self._add_patch(Patch("Neuer Patch")))
        self.remove_button.clicked.connect(self._remove_patch)
        self.test_button.clicked.connect(self._play_test_note)
        self.start_button.clicked.connect(self._start_recording)
        self.stop_button.clicked.connect(self._stop.set)
        self.sf2_button.clicked.connect(self._open_sf2_dialog)
        self.sample_list.itemDoubleClicked.connect(self._play_sample)
        for box in (self.audio_device, self.samplerate, self.channels):
            box.currentIndexChanged.connect(self._open_monitor)
        for box in (self.note_start, self.note_stop, self.note_step, self.velo_start,
                    self.velo_stop, self.velo_step, self.note_length, self.release):
            box.valueChanged.connect(self._update_summary)
        self.patch_table.itemChanged.connect(self._update_summary)
        self.patch_table.model().rowsRemoved.connect(self._update_summary)

    # Einstellungen

    def _show_settings(self, s: Settings) -> None:
        self._fill_devices(s.midi_port, s.audio_device)
        for name in ("midi_channel", "note_start", "note_stop", "note_step", "velo_start",
                     "velo_stop", "velo_step", "note_length", "release"):
            getattr(self, name).setValue(getattr(s, name))
        for name in ("samplerate", "channels", "bit_depth"):
            _select(getattr(self, name), getattr(s, name))
        for name in ("vendor", "device", "folder"):
            getattr(self, name).setText(getattr(s, name))
        self.normalize.setChecked(s.normalize)
        for patch in s.patches:
            self._add_patch(patch)

    def settings(self) -> Settings:
        return Settings(
            midi_port=self.midi_port.currentData() or "",
            midi_channel=self.midi_channel.value(),
            audio_device=self.audio_device.currentData() or "",
            note_start=self.note_start.value(), note_stop=self.note_stop.value(),
            note_step=self.note_step.value(),
            note_length=self.note_length.value(), release=self.release.value(),
            velo_start=self.velo_start.value(), velo_stop=self.velo_stop.value(),
            velo_step=self.velo_step.value(),
            samplerate=self.samplerate.currentData(), channels=self.channels.currentData(),
            bit_depth=self.bit_depth.currentData(), normalize=self.normalize.isChecked(),
            vendor=self.vendor.text(), device=self.device.text(), folder=self.folder.text(),
            patches=[self._patch(row) for row in range(self.patch_table.rowCount())])

    def _fill_devices(self, midi_port: str, audio_device: str) -> None:
        for box, wanted, list_devices in ((self.midi_port, midi_port, devices.midi_outputs),
                                          (self.audio_device, audio_device, devices.audio_inputs)):
            box.blockSignals(True)
            box.clear()
            available = list_devices()
            for name in available:
                box.addItem(name, name)
            try:
                box.setCurrentIndex(devices.resolve(wanted, available))
            except devices.DeviceError:
                if wanted:
                    box.addItem(f"{wanted} (nicht angeschlossen)", wanted)
                    box.setCurrentIndex(box.count() - 1)
            box.blockSignals(False)

    def _reload_devices(self) -> None:
        self._close_monitor()
        devices.rescan_audio()
        self._fill_devices(self.midi_port.currentData() or "", self.audio_device.currentData() or "")
        self._open_monitor()

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Speicherort wählen", str(self._root()))
        if folder:
            self.folder.setText(folder)

    def _root(self) -> Path:
        """Relative Speicherorte gelten ab dem Ordner der config.ini."""
        return self._config_path.parent / Path(self.folder.text()).expanduser()

    def _add_patch(self, patch: Patch) -> None:
        row = self.patch_table.rowCount()
        self.patch_table.insertRow(row)
        active = QTableWidgetItem()
        active.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled
                        | Qt.ItemFlag.ItemIsSelectable)
        active.setCheckState(Qt.CheckState.Checked if patch.enabled else Qt.CheckState.Unchecked)
        program = "" if patch.program is None else str(patch.program + 1)
        self.patch_table.setItem(row, 0, active)
        for column, text in enumerate((patch.name, _bank_text(patch.bank), program), 1):
            self.patch_table.setItem(row, column, QTableWidgetItem(text))

    def _remove_patch(self) -> None:
        if self.patch_table.currentRow() >= 0:
            self.patch_table.removeRow(self.patch_table.currentRow())

    def _patch(self, row: int) -> Patch:
        active, *cells = (self.patch_table.item(row, column) for column in range(4))
        name, bank, program = (cell.text() if cell else "" for cell in cells)
        return Patch(name, _parse_bank(bank), _parse_program(program),
                     bool(active) and active.checkState() == Qt.CheckState.Checked)

    def _commit_open_edit(self) -> None:
        """Übernimmt eine offene Zelle; unter macOS nimmt ein Klick auf einen Knopf ihr nicht den Fokus."""
        for editor in self.patch_table.viewport().findChildren(QLineEdit):
            self.patch_table.commitData(editor)
            self.patch_table.closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint)

    def _update_summary(self) -> None:
        s = self.settings()
        self.levels.setText("→ " + ", ".join(map(str, velocities(s))))
        count = sum(p.enabled for p in s.patches) * len(notes(s)) * len(velocities(s))
        self.summary.setText(
            f"{count} Samples, ca. {_duration(count * session.seconds_per_sample(s))}")

    # Pegelanzeige und Meldungen

    def _open_monitor(self) -> None:
        self._close_monitor()
        s = self.settings()
        if not s.audio_device:
            self.show_error("Wähle einen Audio-Eingang aus.")
            return
        try:
            self._monitor = devices.AudioIn(s.audio_device, s.samplerate, s.channels).__enter__()
        except devices.DeviceError as error:
            self.show_error(str(error))
        else:
            self._audio = self._monitor
            self.message.clear()

    def _close_monitor(self) -> None:
        self._audio = None
        if self._monitor:
            self._monitor.__exit__(None, None, None)
            self._monitor = None

    def _update_level(self) -> None:
        self.level.setValue(round(100 * min(1.0, self._audio.level)) if self._audio else 0)

    def show_error(self, text: str) -> None:
        self.message.setText(text)

    # Aufgaben

    def _run(self, job, on_success) -> None:
        self._stop.clear()
        self.message.clear()
        self.worker = Worker(job, self)
        self.worker.progressed.connect(self._show_progress)
        self.worker.succeeded.connect(lambda result: self._finished(on_success, result))
        self.worker.failed.connect(lambda text: self._finished(self.show_error, text))
        self._set_running(True)
        self.worker.start()

    def _finished(self, show, value) -> None:
        self.worker.wait()
        self.worker.deleteLater()
        self.worker = None
        self._set_running(False)
        if not self._monitor:
            self._open_monitor()
        show(value)

    def _set_running(self, running: bool) -> None:
        for widget in (*self._inputs, self.test_button, self.start_button, self.sf2_button,
                       self.sample_list):
            widget.setEnabled(not running)
        self.stop_button.setEnabled(running)

    def _valid_settings(self) -> Settings | None:
        self._commit_open_edit()
        s = replace(self.settings(), folder=str(self._root()))
        errors = validate(s)
        if errors:
            self.show_error("\n".join(errors))
            return None
        return s

    def _play_test_note(self) -> None:
        s = self._valid_settings()
        if not s:
            return

        def job(_):
            with devices.MidiOut(s.midi_port, s.midi_channel) as midi:
                session.play_test_note(s, midi)
        self._run(job, lambda _: None)

    def _start_recording(self) -> None:
        s = self._valid_settings()
        if not s:
            return
        save_settings(self._config_path, self.settings())
        self._close_monitor()
        self.sample_list.clear()

        def job(on_progress):
            with (devices.MidiOut(s.midi_port, s.midi_channel) as midi,
                  devices.AudioIn(s.audio_device, s.samplerate, s.channels) as audio):
                self._audio = audio
                try:
                    return session.run(s, midi, audio, on_progress, self._stop)
                finally:
                    self._audio = None
        self._run(job, self._show_result)

    def _show_progress(self, p: session.Progress) -> None:
        self.progress.setMaximum(p.total)
        self.progress.setValue(p.done)
        self.status.setText(f"{p.patch} · {note_name(p.note)} · Velocity {p.velocity} · "
                            f"noch {_duration(p.seconds_left)}")

    def _show_result(self, result: session.Result) -> None:
        for folder in result.folders:
            run = load_run(folder)
            for sample in run.samples if run else ():
                item = QListWidgetItem(
                    f"{run.name} · {note_name(sample.note)} · Velocity {sample.velocity}")
                item.setData(Qt.ItemDataRole.UserRole, str(sample.path))
                self.sample_list.addItem(item)
        lines = [f"{'Gestoppt' if result.stopped else 'Fertig'}: {result.files} "
                 f"{'Sample' if result.files == 1 else 'Samples'} gespeichert."]
        lines += [f"Ordner: {folder}" for folder in result.folders]
        if result.silent:
            lines.append("Ohne Ton, nicht gespeichert: " + _short_list(result.silent))
        if result.clipped:
            lines.append("Übersteuert, bitte leiser aufnehmen: " + _short_list(result.clipped))
        self.message.setText("\n".join(lines))

    def _play_sample(self, item: QListWidgetItem) -> None:
        try:
            sd.play(*sf.read(item.data(Qt.ItemDataRole.UserRole), dtype="float32"))
        except (sf.SoundFileError, sd.PortAudioError) as error:
            self.show_error(f"Das Sample lässt sich nicht abspielen: {error}")

    def _open_sf2_dialog(self) -> None:
        Sf2Dialog(self._root() / "Samples", self).exec()

    def closeEvent(self, event) -> None:
        self._commit_open_edit()
        self._stop.set()
        if self.worker:
            self.worker.wait()
        self._level_timer.stop()
        self._close_monitor()
        save_settings(self._config_path, self.settings())
        super().closeEvent(event)


def _short_list(names: list[str], limit: int = 10) -> str:
    more = len(names) - limit
    return ", ".join(names[:limit]) + (f" und {more} weitere" if more > 0 else "")
