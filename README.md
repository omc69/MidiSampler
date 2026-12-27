# MidiSampler

Sampelt Synthesizer, Keyboards und Soundmodule automatisch: Die App spielt Noten
per MIDI, nimmt den Ton auf und speichert jede Note und Velocity als WAV.

## Installation

Benötigt [uv](https://docs.astral.sh/uv/) und Python 3.12 (für neuere Versionen gibt
es `python-rtmidi` noch nicht fertig gebaut). Die Umgebung liegt bewusst außerhalb
des Projektordners, damit Dropbox sie nicht synchronisiert.

```bash
uv venv --python 3.12 ~/.venvs/midisampler
uv pip install --python ~/.venvs/midisampler/bin/python -r requirements-dev.txt
```

## Start

```bash
~/.venvs/midisampler/bin/python midisampler.py
```

Beim ersten Start fragt macOS nach dem Mikrofonzugriff. Ohne Freigabe bleibt jede
Aufnahme stumm.

## Ablauf

1. MIDI-Ausgang und Audio-Eingang wählen, mit „Testnote“ Ton und Pegel prüfen.
2. Patches eintragen. Bank als Zahl oder MSB/LSB (`87/64`), Program 1 bis 128.
   Ein leeres Program schaltet am Synth nicht um.
3. Tasten, Velocity, Notenlänge und Ausklang einstellen.
4. „Aufnahme starten“. „Stopp“ behält alle fertigen Samples.
5. Samples per Doppelklick anhören.

Die Dateien liegen unter `Samples/Hersteller/Gerät/Patch/Patch_Note_Velocity.wav`.
Ein neuer Durchgang überschreibt keinen alten, sondern landet in `Patch (2)` usw.

## Optional: alles in eine SF2

„SF2 erstellen…“ listet alle Durchgänge im Samples-Ordner. Jeder angehakte wird ein
Preset in einer gemeinsamen SF2-Datei (16 Bit), weitere Ordner lassen sich hinzufügen.

- Es gibt keine Loops: Gehaltene Klänge enden mit dem Sample, also lang genug aufnehmen.
- Player auf Basis des Apple-Samplers ignorieren die SF2-Angabe, dass die Dynamik schon
  in den Samples steckt. Leise Noten klingen dort leiser als in FluidSynth.
- Eine SF2 fasst höchstens 4 GB und rund 8000 Stereo-Samples.

## Tests

```bash
~/.venvs/midisampler/bin/python -m pytest tests
```
