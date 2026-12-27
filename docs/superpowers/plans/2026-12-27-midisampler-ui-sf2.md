# MidiSampler mit Oberfläche und optionalem SF2-Export: Umsetzungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Das Skript wird zu einer Desktop-App, die Synth-Patches als WAV sampelt und Durchgänge optional zu einer SF2 zusammenfasst.

**Architecture:** Das Paket `sampler/` enthält den Kern ohne Qt. `sampler/ui/` ist eine dünne Schicht darüber, `midisampler.py` nur noch der Starter. Die SF2-Erstellung liest ausschließlich fertige WAV-Ordner und kennt die Aufnahme nicht.

**Tech Stack:** Python 3.12, PySide6-Essentials, python-rtmidi, sounddevice, soundfile, numpy, pytest

**Spec:** `docs/superpowers/specs/2026-12-27-midisampler-ui-sf2-design.md`

## Global Constraints

- Python 3.12: `python-rtmidi` 1.5.8 hat keine fertigen Pakete für 3.13/3.14.
- Die virtuelle Umgebung liegt außerhalb der Dropbox: `~/.venvs/midisampler`.
- Alle Befehle laufen im Projektordner mit `~/.venvs/midisampler/bin/python`, unten `$PY`.
- Nur `sampler/ui/` und `midisampler.py` importieren PySide6.
- Tests brauchen weder MIDI- noch Audio-Hardware. UI-Tests laufen mit `QT_QPA_PLATFORM=offscreen`.
- UI-Texte und Fehlermeldungen sind deutsch.
- Dateiname eines Samples: `{Patch}_{Note}_{Velocity}.wav`, Ordner: `{Folder}/Samples/{Vendor}/{Device}/{Patch}/`.
- Commits enden mit der Attributionszeile der Session. Die gelöschte `.DS_Store` nicht mitcommitten.

## Review Focus

1. macOS verweigert den Mikrofonzugriff, die Aufnahme ist komplett null: verständlicher Hinweis statt leerer Dateien (Task 3).
2. Der Patchname enthält `/`, `:` oder ist leer: gültiger Ordnername statt Absturz (Task 1).
3. Ein Gerät aus der Config ist nicht angeschlossen: Meldung mit Gerätename, die App bleibt bedienbar (Task 2, Task 4).
4. Stopp oder Gerätefehler mitten in einer Note: kein hängender Ton, fertige Samples bleiben (Task 3).
5. Fremde, defekte oder stille WAVs im Ordner beim SF2-Bau: überspringen und benennen (Task 5).

## Dateien

| Datei | Aufgabe |
|---|---|
| `sampler/settings.py` | Einstellungen, `config.ini` lesen und schreiben |
| `sampler/library.py` | Ordner- und Dateinamen, Durchgänge finden |
| `sampler/audio.py` | Schneiden, Normalisieren, WAV schreiben |
| `sampler/devices.py` | MIDI-Ausgang und Audio-Eingang |
| `sampler/session.py` | Ablauf eines Sample-Durchgangs |
| `sampler/soundfont.py` | SF2-Datei schreiben |
| `sampler/ui/main_window.py`, `worker.py`, `sf2_dialog.py` | Oberfläche |

---

### Task 1: Einstellungen und Ablage

**Files:**
- Create: `sampler/__init__.py`, `sampler/settings.py`, `sampler/library.py`, `.gitignore`, `requirements-dev.txt`
- Modify: `requirements.txt`
- Test: `tests/test_settings.py`, `tests/test_library.py`

**Interfaces (Produces):**

```python
# settings.py
@dataclass
class Patch: name: str; bank: int = 0; program: int | None = None; enabled: bool = True
@dataclass
class Settings:
    midi_port: str = ""; midi_channel: int = 1; audio_device: str = ""
    note_start: int = 36; note_stop: int = 96; note_step: int = 3
    note_length: float = 4.0; release: float = 2.0
    velo_start: int = 31; velo_stop: int = 127; velo_step: int = 32
    samplerate: int = 44100; channels: int = 2; bit_depth: int = 24; normalize: bool = False
    vendor: str = "Vendor"; device: str = "Device"; folder: str = "."
    patches: list[Patch] = field(default_factory=list)
def load_settings(path: Path) -> Settings      # fehlende Datei -> Defaults
def save_settings(path: Path, s: Settings) -> None
def validate(s: Settings) -> list[str]         # deutsche Meldungen, leer = gültig
def notes(s: Settings) -> list[int]
def velocities(s: Settings) -> list[int]       # aufsteigend, velo_stop genau einmal

# library.py
@dataclass(frozen=True)
class Sample: path: Path; note: int; velocity: int
@dataclass(frozen=True)
class Run: folder: Path; name: str; samples: tuple[Sample, ...]
def safe_name(name: str) -> str
def new_run_folder(root: Path, vendor: str, device: str, patch: str) -> Path   # legt an
def sample_path(folder: Path, patch: str, note: int, velocity: int) -> Path
def load_run(folder: Path) -> Run | None       # None ohne passende WAVs
def find_runs(root: Path) -> list[Run]         # rekursiv, nach Pfad sortiert
```

- [ ] **Step 1: Umgebung anlegen.** `requirements.txt`: `numpy`, `sounddevice`, `soundfile`, `python-rtmidi==1.5.8`, `PySide6-Essentials`. `requirements-dev.txt`: `-r requirements.txt`, `pytest`. `.gitignore`: `Samples/`, `__pycache__/`, `.DS_Store`, `*.sf2`.

```bash
uv venv --python 3.12 ~/.venvs/midisampler
uv pip install --python ~/.venvs/midisampler/bin/python -r requirements-dev.txt
```

- [ ] **Step 2: Tests schreiben**

```python
def test_reads_old_config(tmp_path):   # Inhalt der bisherigen config.ini als Text im Test
    s = load_settings(old_config(tmp_path))
    assert (s.midi_port, s.audio_device, s.bit_depth, s.normalize) == ("1", "SAMSUNG", 24, False)
    assert s.patches == [Patch("Grand Piano2")]
def test_last_velocity_once():
    assert velocities(Settings(velo_start=10, velo_stop=127, velo_step=20)) == [10, 30, 50, 70, 90, 110, 127]
    assert velocities(Settings(velo_start=7, velo_stop=127, velo_step=20)) == [7, 27, 47, 67, 87, 107, 127]
def test_roundtrip_multiple_patches(tmp_path):
    s = Settings(patches=[Patch("Piano 100%", 0, 1), Patch("Pad", 129, None, False)])
    save_settings(tmp_path / "c.ini", s)
    assert load_settings(tmp_path / "c.ini") == s
def test_validate_rejects_bad_values():
    assert validate(Settings(note_start=80, note_stop=40, patches=[Patch("A")]))
    assert validate(Settings(note_step=0, patches=[Patch("A")]))
    assert validate(Settings(patches=[]))
    assert validate(Settings(patches=[Patch("A")])) == []
def test_safe_name():
    assert safe_name("Pad/Strings: A") == "Pad-Strings- A"
    assert safe_name("  ") == "Unbenannt"
    assert safe_name("..") == "Unbenannt"
def test_new_run_keeps_old_samples(tmp_path):
    first = new_run_folder(tmp_path, "Roland", "Fantom", "Piano")
    sample_path(first, "Piano", 60, 127).touch()
    assert new_run_folder(tmp_path, "Roland", "Fantom", "Piano").name == "Piano (2)"
def test_find_runs_parses_names(tmp_path):   # Patchname enthält selbst Unterstrich und Ziffern
    f = new_run_folder(tmp_path, "R", "F", "EP_2"); sample_path(f, "EP_2", 60, 90).touch()
    (f / "notiz.wav").touch()
    (run,) = find_runs(tmp_path)
    assert run.name == "EP_2" and [(x.note, x.velocity) for x in run.samples] == [(60, 90)]
```

- [ ] **Step 3:** `$PY -m pytest tests -v`, erwartet: FAIL (Import fehlt).
- [ ] **Step 4: Umsetzen.** `ConfigParser(interpolation=None)` wegen `%` in Namen. Alte Schlüssel bleiben. Neu: `MIDI.channel`, `MIDI.release`, Abschnitte `[PATCH.1]`, `[PATCH.2]` mit `name`, `bank`, `program`, `enabled`. Ohne diese Abschnitte gilt `PATCH.Patchname`. Noten und Velocitys außerhalb 0–127 bzw. 1–127 ignoriert `load_run`.
- [ ] **Step 5:** Tests erneut, erwartet: PASS.
- [ ] **Step 6:** Commit `feat: add settings and sample library`.

### Task 2: Audiobearbeitung und Geräte

**Files:**
- Create: `sampler/audio.py`, `sampler/devices.py`
- Test: `tests/test_audio.py`, `tests/test_devices.py`

**Interfaces (Produces):** Audiodaten sind immer `float32`, Form `(frames, channels)`.

```python
# audio.py
def trim(data: np.ndarray, samplerate: int, threshold_db: float = -60.0, pad_ms: float = 5.0) -> np.ndarray
def peak(data: np.ndarray) -> float
def write_wav(path: Path, data: np.ndarray, samplerate: int, subtype: str) -> None  # PCM_16, PCM_24, FLOAT
def finish_files(paths: list[Path], bit_depth: int, normalize: bool) -> None
# devices.py
class DeviceError(Exception): ...
def midi_outputs() -> list[str]
def audio_inputs() -> list[str]
def resolve(wanted: str, available: list[str]) -> int   # exakt, dann Teilstring, dann Ziffer als Index
class MidiOut:      # MidiOut(port: str, channel: int), Context Manager
    def select(self, bank: int, program: int | None) -> None
    def note_on(self, note: int, velocity: int) -> None
    def note_off(self, note: int) -> None
    def panic(self) -> None
class AudioIn:      # AudioIn(device: str, samplerate: int, channels: int), Context Manager
    level: float    # Spitzenwert des letzten Blocks
    def start(self) -> None          # Mitschnitt beginnen
    def stop(self) -> np.ndarray     # Mitschnitt beenden und liefern
```

- [ ] **Step 1: Tests schreiben**

```python
def test_trim_cuts_both_ends():        # 0,5 s Stille + 1 s Sinus 0.5 + 0,5 s Stille, 44100 Hz
    assert abs(len(trim(signal, 44100)) - 44100) <= 2 * 0.005 * 44100 + 2
def test_trim_silence_is_empty():
    assert len(trim(np.zeros((1000, 2), "float32"), 44100)) == 0
def test_normalize_keeps_dynamics(tmp_path):   # zwei FLOAT-Dateien mit Peak 0.1 und 0.4
    finish_files([quiet, loud], 24, True)
    assert peak_of(loud) == pytest.approx(10 ** (-1 / 20), abs=1e-3)      # -1 dBFS
    assert peak_of(loud) / peak_of(quiet) == pytest.approx(4, rel=1e-2)
    assert sf.info(loud).subtype == "PCM_24"
def test_resolve():
    ports = ["IAC Bus 1", "FANTOM", "FANTOM DAW"]
    assert resolve("FANTOM", ports) == 1
    assert resolve("daw", ports) == 2
    assert resolve("1", ports) == 1    # alte config.ini: Index vor Teilstring "Bus 1"
    with pytest.raises(DeviceError, match="SAMSUNG"): resolve("SAMSUNG", ports)
def test_bank_select_messages(fake_rtmidi):   # bank=129, program=5, channel=2
    assert fake_rtmidi.sent == [[0xB1, 0, 1], [0xB1, 32, 1], [0xC1, 5]]
def test_panic_messages(fake_rtmidi):         # channel=1
    assert fake_rtmidi.sent == [[0xB0, 64, 0], [0xB0, 123, 0], [0xB0, 120, 0]]
```

- [ ] **Step 2:** Tests laufen lassen, erwartet: FAIL.
- [ ] **Step 3: Umsetzen.** Reihenfolge in `resolve`: exakt, reine Ziffer als Index, Teilstring ohne Groß-/Kleinschreibung. `resolve` liefert die Position in der übergebenen Liste, `AudioIn` übersetzt sie in den sounddevice-Index. `program=None` sendet nichts. Program zählt intern 0–127. `AudioIn` hält einen `sd.InputStream` offen und sammelt Kopien der Blöcke im Callback. Fehler von rtmidi und PortAudio werden zu `DeviceError`.
- [ ] **Step 4:** Tests erneut, erwartet: PASS.
- [ ] **Step 5:** Commit `feat: add audio processing and device access`.

### Task 3: Sample-Durchgang

**Files:**
- Create: `sampler/session.py`
- Test: `tests/test_session.py` (mit `FakeMidi`, `FakeAudio`)

**Interfaces:**
- Consumes: alles aus Task 1 und 2
- Produces:

```python
@dataclass(frozen=True)
class Progress: patch: str; note: int; velocity: int; done: int; total: int; seconds_left: float
@dataclass
class Result: folders: list[Path]; files: int; silent: list[str]; clipped: list[str]; stopped: bool
class NoSignalError(Exception): ...
def run(s: Settings, midi, audio, on_progress: Callable[[Progress], None],
        stop: threading.Event, wait: Callable[[float], object] | None = None) -> Result
def play_test_note(s: Settings, midi, note: int = 60, velocity: int = 100) -> None
```

- [ ] **Step 1: Tests schreiben**

```python
def test_records_every_step():         # 2 aktive + 1 inaktiver Patch, 3 Noten, 2 Velocitys
    assert result.files == 12 and len(result.folders) == 2
def test_capture_covers_release():     # note_length=1, release=2
    assert events == ["start", "wait 0.1", "on", "wait 1", "off", "wait 2", "stop"]
def test_stop_keeps_finished_and_silences():   # stop wird während der 3. Note gesetzt
    assert result.stopped and result.files == 2
    assert midi.log[-1] == "panic"
    assert all(sf.info(p).subtype == "PCM_24" for p in written)
def test_device_error_sends_panic():   # audio.stop wirft DeviceError
    with pytest.raises(DeviceError): run(...)
    assert midi.log[-1] == "panic"
def test_digital_silence_aborts():     # erste Aufnahme exakt 0.0
    with pytest.raises(NoSignalError, match="Mikrofon"): run(...)
def test_reports_silent_and_clipped():
    assert result.silent == ["Piano_60_1"] and result.clipped == ["Piano_60_127"]
```

- [ ] **Step 2:** Tests laufen lassen, erwartet: FAIL.
- [ ] **Step 3: Umsetzen.** Standard für `wait` ist `stop.wait`, damit Stopp sofort greift. Nach `select` 0,5 s warten. Eine abgebrochene Note wird verworfen, `panic` steht im `finally`. Während des Durchgangs wird FLOAT geschrieben, `finish_files` läuft je Patch am Ende und auch nach Stopp oder Fehler. Leere Ergebnisse von `trim` werden nicht geschrieben, sondern in `silent` gemeldet. Als übersteuert gilt ein Peak ab 0,999. Meldung bei `NoSignalError`: „Es kommt kein Audiosignal an. Prüfe Audio-Eingang und Kabel sowie unter Systemeinstellungen > Datenschutz & Sicherheit > Mikrofon die Freigabe.“
- [ ] **Step 4:** Tests erneut, erwartet: PASS.
- [ ] **Step 5:** Commit `feat: add sampling session`.

### Task 4: Hauptfenster

Danach ist die App ohne SF2 vollständig nutzbar.

**Files:**
- Create: `sampler/ui/__init__.py`, `sampler/ui/worker.py`, `sampler/ui/main_window.py`
- Modify: `midisampler.py` (nur noch Starter), `README.md`
- Delete: `dummy.py`, `import rtmidi.py`
- Test: `tests/test_main_window.py`

**Interfaces:**
- Consumes: Task 1 bis 3
- Produces:

```python
class Worker(QThread):     # Worker(job: Callable[[Callable[[object], None]], object])
    progressed = Signal(object); succeeded = Signal(object); failed = Signal(str)
class MainWindow(QMainWindow):   # MainWindow(config_path: Path)
    def settings(self) -> Settings
    def show_error(self, text: str) -> None    # Meldungsleiste im Fenster, kein modaler Dialog
```

Aufbau von oben nach unten:

```
MIDI-Out [▾]  Kanal [1]   Audio-In [▾]  [Geräte neu laden]  Pegel ▓▓▓░░
Hersteller [ ]  Gerät [ ]  Speicherort [ ] [Wählen…]
Patches: Aktiv | Name | Bank | Program       [+] [−]
Tasten von/bis/Schritt     Velocity von/bis/Schritt  → 31, 63, 95, 127
Notenlänge  Ausklang       Samplerate  Kanäle  Bit  ☐ Normalisieren
84 Samples, ca. 9 min
[Testnote] [Aufnahme starten] [Stopp]  ▓▓▓░ Piano · C4 · Velocity 95 · noch 6 min
Samples dieses Durchgangs (Doppelklick spielt ab)        [SF2 erstellen…]
```

- [ ] **Step 1: Tests schreiben** (Gerätelisten per monkeypatch)

```python
def test_loads_and_saves_settings(window, config):   # Notenlänge auf 3 ändern, Fenster schließen
    assert load_settings(config).note_length == 3
def test_missing_device_keeps_window_usable(window):  # Config nennt "SAMSUNG", nicht vorhanden
    assert "SAMSUNG" in window.message.text() and window.start_button.isEnabled()
def test_invalid_settings_do_not_start(window):       # keine Patches
    window.start_button.click(); assert window.worker is None and window.message.text()
def test_buttons_while_running(window):
    assert not window.start_button.isEnabled() and window.stop_button.isEnabled()
def test_program_shown_from_one(window):              # Patch(program=0)
    assert window.patch_table.item(0, 3).text() == "1"
```

- [ ] **Step 2:** `QT_QPA_PLATFORM=offscreen $PY -m pytest tests/test_main_window.py -v`, erwartet: FAIL.
- [ ] **Step 3: Umsetzen.** Program wird als 1–128 angezeigt, leer bedeutet „nicht umschalten“. Notennamen nutzen C4 = 60. Die Pegelanzeige liest `AudioIn.level` alle 50 ms per `QTimer`. Außerhalb der Aufnahme gehört der Eingang der Anzeige, vor dem Start gibt sie ihn frei. Abspielen über `sounddevice.play`. Schließen während der Aufnahme setzt Stopp und wartet auf den Worker. „SF2 erstellen…“ bleibt bis Task 6 ausgeblendet. `config.ini` liegt neben `midisampler.py`, unabhängig vom Arbeitsverzeichnis.
- [ ] **Step 4:** Alle Tests, erwartet: PASS.
- [ ] **Step 5: README:** Installation (Befehle aus Task 1), Start mit `~/.venvs/midisampler/bin/python midisampler.py`, Ablauf in fünf Sätzen.
- [ ] **Step 6: Am Gerät prüfen (Nutzer):** Testnote hörbar, Pegel schlägt aus, 2 Noten × 2 Velocitys aufnehmen, Ausklang vollständig, Stopp ohne hängenden Ton.
- [ ] **Step 7:** Commit `feat: add main window`.

### Task 5: SF2-Schreiber

**Files:**
- Create: `sampler/soundfont.py`
- Test: `tests/test_soundfont.py` (mit kleinem RIFF-Leser als Testhelfer)

**Interfaces:**
- Consumes: `Run`, `Sample` aus Task 1
- Produces:

```python
def ranges(values: list[int], split: Literal["middle", "upper"]) -> dict[int, tuple[int, int]]
@dataclass
class Sf2Result: path: Path; presets: int; samples: int; skipped: list[str]
def write_sf2(path: Path, name: str, runs: list[Run],
              on_progress: Callable[[int, int], None] = lambda done, total: None) -> Sf2Result
```

- [ ] **Step 1: Tests schreiben**

```python
def test_ranges():
    assert ranges([60, 63, 66], "middle") == {60: (0, 61), 63: (62, 64), 66: (65, 127)}
    assert ranges([31, 63, 127], "upper") == {31: (0, 31), 63: (32, 63), 127: (64, 127)}
    assert ranges([60], "middle") == {60: (0, 127)}
def test_file_structure(tmp_path):     # 2 Durchgänge, mono, je 2 Noten × 2 Velocitys
    assert riff.form == b"sfbk" and riff.ifil == (2, 1)
    assert [(p.name, p.bank, p.program) for p in riff.presets] == [("Piano", 0, 0), ("Pad", 0, 1)]
    assert len(riff.samples) == 8
    assert all(len(riff.chunk(c)) % size == 0 for c, size in RECORD_SIZES.items())
    # phdr 38, pbag 4, pmod 10, pgen 4, inst 22, ibag 4, imod 10, igen 4, shdr 46
def test_pcm_survives():               # 24-Bit-Sinus, Abweichung höchstens 1 LSB bei 16 Bit
    assert np.max(np.abs(riff.pcm(0).astype(int) - expected)) <= 1
def test_stereo_pair():
    left, right = riff.samples
    assert (left.type, right.type) == (4, 2) and (left.link, right.link) == (1, 0)
def test_long_names_stay_unique():     # zwei Durchgänge mit denselben ersten 25 Zeichen, Umlaute
    assert len(set(names)) == 2 and all(len(n) <= 20 for n in names)
def test_skips_broken_files():         # eine Textdatei als .wav, eine leere WAV
    assert len(result.skipped) == 2 and result.samples == 1
def test_failure_keeps_existing_file(tmp_path):   # nur defekte WAVs, Zieldatei existiert
    with pytest.raises(ValueError): write_sf2(target, "X", runs)
    assert target.read_bytes() == b"alt"
```

- [ ] **Step 2:** Tests laufen lassen, erwartet: FAIL.
- [ ] **Step 3: Umsetzen** nach SoundFont 2.01, Little Endian, Abschlusseinträge `EOP`, `EOI`, `EOS`:
  - Velocity-Bereiche je Grundton getrennt berechnen, damit fehlende Samples keine Lücke lassen.
  - WAV als `float32` lesen und selbst mit Begrenzung nach `int16` wandeln, blockweise in eine Temp-Datei neben dem Ziel. Am Ende `os.replace`.
  - Nach jedem Sample 46 Nullwerte. `sampleModes` = 0, Loop-Felder auf Anfang + 8 und Ende − 8.
  - Generatoren je Zone: `keyRange` (43) zuerst, `velRange` (44), `pan` (17, Stereo −500/500), `releaseVolEnv` (38) = −2084 für 0,3 s, `overridingRootKey` (58), `sampleID` (53) zuletzt.
  - Ab zwei Velocity-Stufen in einem Durchgang hebt ein Instrument-Modulator (Quelle `0x0502`, Ziel 48, Menge 0) die eingebaute Velocity-Lautstärke auf. Sonst würde die Dynamik doppelt wirken.
  - Über 4 GB Gesamtgröße vor dem Schreiben `ValueError` mit der Bitte, die Auswahl aufzuteilen.
- [ ] **Step 4:** Tests erneut, erwartet: PASS.
- [ ] **Step 5:** Commit `feat: add SF2 writer`.

### Task 6: Dialog „SF2 erstellen“

**Files:**
- Create: `sampler/ui/sf2_dialog.py`
- Modify: `sampler/ui/main_window.py`, `README.md`
- Test: `tests/test_sf2_dialog.py`

**Interfaces:**
- Consumes: `find_runs`, `load_run`, `write_sf2`, `Worker`
- Produces: `class Sf2Dialog(QDialog)`, `Sf2Dialog(samples_root: Path)`, `def selected_runs(self) -> list[Run]`

```
☑ 1  Grand Piano2   84 Samples   Roland / Fantom
☑ 2  Strings        84 Samples   Roland / Fantom
[Alle] [Keine] [Ordner hinzufügen…] [▲] [▼]
Name der Bank [Fantom Set]          [SF2 erstellen…]  ▓▓▓░░
```

- [ ] **Step 1: Tests schreiben**

```python
def test_lists_all_runs_checked(dialog):       # drei Durchgänge im Ordner
    assert [r.name for r in dialog.selected_runs()] == ["A", "B", "C"]
def test_uncheck_and_reorder(dialog):          # B abwählen, C nach oben
    assert [r.name for r in dialog.selected_runs()] == ["C", "A"]
def test_empty_selection_disables_export(dialog):
    assert not dialog.export_button.isEnabled()
def test_export_writes_one_file(dialog, tmp_path):   # Speicherdialog per monkeypatch
    assert target.exists() and "3 Presets" in dialog.message.text()
```

- [ ] **Step 2:** Tests laufen lassen, erwartet: FAIL.
- [ ] **Step 3: Umsetzen.** Export läuft im `Worker`. Übersprungene Dateien erscheinen in der Meldung. Den Knopf im Hauptfenster einblenden.
- [ ] **Step 4:** `QT_QPA_PLATFORM=offscreen $PY -m pytest tests -v`, erwartet: alles PASS.
- [ ] **Step 5: README** um den SF2-Abschnitt ergänzen, inklusive der Grenze „keine Loops“.
- [ ] **Step 6: Im Player prüfen (Nutzer):** SF2 laden, Presets umschalten, leise und laut spielen, Stereo-Seiten prüfen.
- [ ] **Step 7:** Commit `feat: add SF2 dialog`.
