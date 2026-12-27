import threading

import numpy as np
import pytest

from sampler import devices
from sampler.devices import AudioIn, DeviceError, MidiOut, resolve


def test_resolve():
    ports = ["IAC Bus 1", "FANTOM", "FANTOM DAW"]
    assert resolve("FANTOM", ports) == 1
    assert resolve("daw", ports) == 2
    assert resolve("1", ports) == 1
    with pytest.raises(DeviceError, match="SAMSUNG"):
        resolve("SAMSUNG", ports)
    with pytest.raises(DeviceError):
        resolve("9", ports)
    with pytest.raises(DeviceError):
        resolve("", ports)


class FakePort:
    def __init__(self):
        self.sent = []
        self.opened = None

    def get_ports(self):
        return ["IAC", "FANTOM"]

    def open_port(self, index):
        self.opened = index

    def send_message(self, message):
        self.sent.append(message)

    def close_port(self):
        self.opened = None

    def delete(self):
        pass


@pytest.fixture
def port(monkeypatch):
    fake = FakePort()
    monkeypatch.setattr(devices.rtmidi, "MidiOut", lambda: fake)
    return fake


def test_bank_select_messages(port):
    with MidiOut("FANTOM", 2) as midi:
        assert port.opened == 1
        midi.select(129, 5)
    assert port.sent == [[0xB1, 0, 1], [0xB1, 32, 1], [0xC1, 5]]
    assert port.opened is None


def test_no_program_sends_nothing(port):
    with MidiOut("FANTOM", 1) as midi:
        midi.select(3, None)
    assert port.sent == []


def test_note_messages(port):
    with MidiOut("FANTOM", 1) as midi:
        midi.note_on(60, 100)
        midi.note_off(60)
    assert port.sent == [[0x90, 60, 100], [0x80, 60, 0]]


def test_panic_messages(port):
    with MidiOut("FANTOM", 1) as midi:
        midi.panic()
    assert port.sent == [[0xB0, 64, 0], [0xB0, 123, 0], [0xB0, 120, 0]]


class FakeStream:
    def __init__(self, **options):
        self.options = options
        FakeStream.last = self

    def start(self):
        pass

    def close(self):
        self.closed = True

    def feed(self, value, frames=4):
        block = np.full((frames, self.options["channels"]), value, "float32")
        self.options["callback"](block, frames, None, None)
        block[:] = 9  # PortAudio verwendet den Puffer wieder


@pytest.fixture
def stream(monkeypatch):
    monkeypatch.setattr(devices.sd, "query_devices", lambda: [
        {"name": "Lautsprecher", "max_input_channels": 0},
        {"name": "Interface", "max_input_channels": 2}])
    monkeypatch.setattr(devices.sd, "InputStream", FakeStream)
    monkeypatch.setattr(devices, "START_TIMEOUT", 0.05, raising=False)


def test_audio_in_records_only_between_start_and_stop(stream):
    with AudioIn("Interface", 48000, 2) as audio:
        FakeStream.last.feed(0.1)
        audio.start()
        FakeStream.last.feed(0.2)
        FakeStream.last.feed(-0.5)
        data = audio.stop()
        FakeStream.last.feed(0.3)
        assert audio.level == pytest.approx(0.3)
    assert FakeStream.last.options["device"] == 1
    assert data.shape == (8, 2) and data.dtype == np.float32
    assert data[0, 0] == pytest.approx(0.2) and data[-1, 0] == pytest.approx(-0.5)
    assert FakeStream.last.closed


def test_audio_in_without_data_is_empty(stream):
    with AudioIn("Interface", 48000, 2) as audio:
        audio.start()
        assert audio.stop().shape == (0, 2)


def test_audio_open_failure_is_device_error(stream, monkeypatch):
    def broken(**options):
        raise devices.sd.PortAudioError("Invalid number of channels")
    monkeypatch.setattr(devices.sd, "InputStream", broken)
    with pytest.raises(DeviceError, match="Interface"):
        AudioIn("Interface", 48000, 2).__enter__()


def test_recording_waits_for_slow_input(stream, monkeypatch):
    monkeypatch.setattr(devices, "START_TIMEOUT", 5, raising=False)
    with AudioIn("Interface", 48000, 2) as audio:
        timer = threading.Timer(0.1, FakeStream.last.feed, (0.1,))
        timer.start()
        audio.start()
        assert audio.level == pytest.approx(0.1)  # erster Block kam vor dem Mitschnitt
        timer.join()
