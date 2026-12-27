"""Zugriff auf MIDI-Ausgang und Audio-Eingang."""
import threading

import numpy as np
import rtmidi
import sounddevice as sd

START_TIMEOUT = 5  # s, so lange darf ein Eingang (z. B. Bluetooth) zum Anlaufen brauchen


class DeviceError(Exception):
    """Ein Gerät fehlt oder lässt sich nicht verwenden; Text ist für Nutzer gedacht."""


def midi_outputs() -> list[str]:
    midi = rtmidi.MidiOut()
    try:
        return midi.get_ports()
    finally:
        midi.delete()


def audio_inputs() -> list[str]:
    return [name for _, name in _inputs()]


def _inputs() -> list[tuple[int, str]]:
    return [(index, device["name"]) for index, device in enumerate(sd.query_devices())
            if device["max_input_channels"] > 0]


def rescan_audio() -> None:
    """PortAudio merkt sich die Geräteliste; nur ohne offenen Eingang aufrufen."""
    sd._terminate()
    sd._initialize()


def resolve(wanted: str, available: list[str]) -> int:
    """Position eines Geräts: exakter Name, dann Nummer, dann Teil des Namens."""
    if wanted in available:
        return available.index(wanted)
    if wanted.isdecimal():
        if int(wanted) < len(available):
            return int(wanted)
    elif wanted:
        for index, name in enumerate(available):
            if wanted.lower() in name.lower():
                return index
    raise DeviceError(f"Gerät „{wanted}“ wurde nicht gefunden." if wanted
                      else "Es ist kein Gerät ausgewählt.")


class MidiOut:
    def __init__(self, port: str, channel: int):
        self._name = port
        self._channel = channel - 1
        self._midi = None

    def __enter__(self):
        midi = rtmidi.MidiOut()
        try:
            midi.open_port(resolve(self._name, midi.get_ports()))
        except rtmidi.RtMidiError as error:
            midi.delete()
            raise DeviceError(f"MIDI-Ausgang „{self._name}“: {error}") from error
        except DeviceError:
            midi.delete()
            raise
        self._midi = midi
        return self

    def __exit__(self, *_):
        self._midi.close_port()
        self._midi.delete()

    def _send(self, status: int, *data: int) -> None:
        try:
            self._midi.send_message([status | self._channel, *data])
        except rtmidi.RtMidiError as error:
            raise DeviceError(f"MIDI-Ausgang „{self._name}“: {error}") from error

    def select(self, bank: int, program: int | None) -> None:
        if program is None:
            return
        self._send(0xB0, 0, bank >> 7)
        self._send(0xB0, 32, bank & 0x7F)
        self._send(0xC0, program)

    def note_on(self, note: int, velocity: int) -> None:
        self._send(0x90, note, velocity)

    def note_off(self, note: int) -> None:
        self._send(0x80, note, 0)

    def panic(self) -> None:
        """Sustain aus, All Notes Off, All Sound Off."""
        for controller in (64, 123, 120):
            self._send(0xB0, controller, 0)


class AudioIn:
    """Offener Audio-Eingang: misst ständig den Pegel und schneidet auf Wunsch mit."""

    def __init__(self, device: str, samplerate: int, channels: int):
        self._name = device
        self._samplerate = samplerate
        self._channels = channels
        self._blocks = []
        self._recording = False
        self._stream = None
        self._running = threading.Event()
        self.level = 0.0

    def __enter__(self):
        inputs = _inputs()
        index = inputs[resolve(self._name, [name for _, name in inputs])][0]
        try:
            self._stream = sd.InputStream(
                device=index, samplerate=self._samplerate, channels=self._channels,
                dtype="float32", callback=self._receive)
            self._stream.start()
        except sd.PortAudioError as error:
            if self._stream:
                self._stream.close()
            raise DeviceError(f"Audio-Eingang „{self._name}“: {error}") from error
        return self

    def __exit__(self, *_):
        self._stream.close()

    def _receive(self, data, frames, time, status) -> None:
        self.level = float(np.max(np.abs(data)))
        self._running.set()
        if self._recording:
            self._blocks.append(data.copy())

    def start(self) -> None:
        self._running.wait(START_TIMEOUT)
        self._blocks = []
        self._recording = True

    def stop(self) -> np.ndarray:
        self._recording = False
        blocks, self._blocks = self._blocks, []
        return np.concatenate(blocks) if blocks else np.zeros((0, self._channels), "float32")
