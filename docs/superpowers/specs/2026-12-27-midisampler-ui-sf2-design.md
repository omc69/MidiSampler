# MidiSampler: Oberfläche und SF2-Export

Stand: 2026-12-27

## Absicht

Das vorhandene Python-Skript `midisampler.py` wird aufgeräumt, erhält eine
benutzerfreundliche Oberfläche. Hauptzweck ist das Sampeln in WAV-Dateien.
SF2 ist eine Option: Später lassen sich alle oder ausgewählte
Sample-Durchgänge in einem separaten Schritt zu einer SF2 zusammenfassen.
Der Nutzer hat ausdrücklich entschieden: alten Code optimieren, Python-UI,
Arbeit im bestehenden Projektordner.

## Ziele

- Bedienung ohne Bearbeiten der `config.ini`
- Aufnahme inklusive Ausklang nach Note-Off
- Mehrere Patches am Stück aufnehmen, Umschaltung per Bank/Program Change
- Jeder Durchgang bleibt als eigener WAV-Ordner erhalten
- Optional: beliebig viele Durchgänge in eine SF2, jeder ein eigenes Preset
- Vorhandene Ordner mit `Patch_Note_Velocity.wav` in SF2 umwandeln

## Nicht-Ziele in Version 1

- Automatische Loop-Erkennung (gehaltene Klänge enden mit dem Sample)
- SF2-Vorschau in der App (angehört werden die einzelnen WAVs)
- Fertig verpackte App, iOS

## Ansätze

| Ansatz | Abwägung | Ergebnis |
|---|---|---|
| Python + PySide6 | nutzt den vorhandenen Code, plattformübergreifend, weniger nativ | gewählt |
| SwiftUI | nativ, SF2-Vorschau im System, aber Neuschreiben und nur Apple | vom Nutzer verworfen |
| Web-UI + Python | schnell gebaut, aber Server und Browser für ein Studio-Werkzeug | verworfen |

## Verhalten

### Aufnahme
- Pro Patch: Bank/Program Change senden, kurz warten, dann alle Noten und
  Velocity-Stufen aufnehmen.
- Notenlänge und Ausklang sind getrennt einstellbar. Die Aufnahme läuft über
  beides hinweg.
- Die höchste Velocity wird immer genau einmal aufgenommen.
- Stille am Anfang und Ende wird geschnitten.
- Normalisieren ist optional und nutzt einen gemeinsamen Faktor pro Patch,
  damit Velocity-Unterschiede erhalten bleiben.
- WAV mit 16 oder 24 Bit, Mono oder Stereo, Samplerate einstellbar.
- Stopp bricht sauber ab, sendet Note-Off und All Notes Off und behält
  fertige Samples.
- Ein neuer Durchgang überschreibt nie einen alten: Enthält der Patch-Ordner
  schon WAVs, entsteht `Patch (2)`, `Patch (3)` und so weiter.

### Oberfläche (ein Fenster)
- Auswahl von MIDI-Out, MIDI-Kanal und Audio-In nach Namen, Pegelanzeige, Testnote
- Patch-Tabelle: aktiv, Name, Bank, Program
- Tastenbereich mit Schrittweite, Velocity-Stufen, Notenlänge, Ausklang
- Start, Stopp, Fortschritt mit aktueller Note und Restzeit
- Liste der Samples zum Anhören
- Eigener Dialog „SF2 erstellen“: listet alle Durchgänge im Samples-Ordner,
  Auswahl per Häkchen, weitere Ordner hinzufügbar
- Aufnahme und Export laufen außerhalb des UI-Threads
- Fehlende Geräte und Fehler erscheinen als verständliche Meldung

### SF2-Export (optional, unabhängig von der Aufnahme)
- Presets werden in Listenreihenfolge nummeriert (Bank 0, Program 0 aufwärts)
- Eigener Schreiber für SoundFont 2.01, 16 Bit, ohne externe Programme
- Je Durchgang ein Preset und ein Instrument, je Sample eine Zone (Stereo: zwei)
- Tastenzonen lückenlos: die Grenze liegt mittig zwischen den Grundtönen
- Velocity-Zonen lückenlos: ein Sample gilt von der vorigen Stufe + 1 bis zur
  eigenen Velocity, die unterste ab 0, die oberste bis 127
- Namen werden auf die SF2-Grenze von 20 Byte gekürzt und eindeutig gemacht

### Einstellungen
- `config.ini` bleibt das Format. Alte Schlüssel werden weiter gelesen.

## Aufbau

- Kern (Einstellungen, MIDI, Aufnahme, Audiobearbeitung, SF2) ohne Qt-Abhängigkeit
- Oberfläche als dünne Schicht darüber
- Kern mit künstlichen Signalen und ersetzten Geräten testbar
- `dummy.py` und `import rtmidi.py` entfallen
- `requirements.txt`: `python-rtmidi` statt `rtmidi`, ungenutzte Pakete raus

## Dem Umsetzer überlassen

Dateiaufteilung, genaue Schwellwerte beim Schneiden, Gestaltung im Detail.
