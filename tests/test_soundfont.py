import struct
from collections import namedtuple

import numpy as np
import pytest
import soundfile as sf

from sampler import soundfont
from sampler.library import load_run, sample_path
from sampler.soundfont import ranges, write_sf2

RECORDS = {b"phdr": "<20sHHHIII", b"pbag": "<HH", b"pmod": "<HHhHH", b"pgen": "<HH",
           b"inst": "<20sH", b"ibag": "<HH", b"imod": "<HHhHH", b"igen": "<HH",
           b"shdr": "<20sIIIIIBbHH"}
Header = namedtuple("Header", "name start end loop_start loop_end rate root correction link type")
KEY, VEL, PAN, RELEASE, INSTRUMENT, SAMPLE = 43, 44, 17, 38, 41, 53


class Riff:
    """Kleiner, vom Schreiber unabhängiger Leser."""

    def __init__(self, path):
        data = path.read_bytes()
        assert data[:4] == b"RIFF" and struct.unpack("<I", data[4:8])[0] == len(data) - 8
        self.form, self.chunks = data[8:12], {}
        self._read(data[12:])
        self.records = {}
        for name, layout in RECORDS.items():
            assert len(self.chunks[name]) % struct.calcsize(layout) == 0
            self.records[name] = list(struct.iter_unpack(layout, self.chunks[name]))
        self.samples = [Header(text(r[0]), *r[1:]) for r in self.records[b"shdr"][:-1]]
        self.presets = [(text(r[0]), r[2], r[1]) for r in self.records[b"phdr"][:-1]]
        self.instruments = [text(r[0]) for r in self.records[b"inst"][:-1]]

    def _read(self, data):
        while data:
            name, size = data[:4], struct.unpack("<I", data[4:8])[0]
            body = data[8:8 + size]
            assert len(body) == size and size % 2 == 0
            if name == b"LIST":
                self._read(body[4:])
            else:
                self.chunks[name] = body
            data = data[8 + size:]

    def pcm(self, index):
        header = self.samples[index]
        return np.frombuffer(self.chunks[b"smpl"], "<i2")[header.start:header.end]

    def zones(self, instrument):
        """Generatoren und Modulatoren je Zone eines Instruments."""
        inst, bags = self.records[b"inst"], self.records[b"ibag"]
        result = []
        for bag in range(inst[instrument][1], inst[instrument + 1][1]):
            (g0, m0), (g1, m1) = bags[bag], bags[bag + 1]
            result.append((self.records[b"igen"][g0:g1], self.records[b"imod"][m0:m1]))
        return result


def text(raw):
    return raw.split(b"\0")[0].decode("ascii")


def span(low, high):
    return low | high << 8


def make_run(root, name, notes=(60,), velocities=(127,), channels=1, frames=1000, level=0.5):
    folder = root / name
    folder.mkdir(parents=True)
    t = np.arange(frames) / 44100
    wave = level * np.sin(2 * np.pi * 441 * t)
    data = np.column_stack([wave * (1 if c == 0 else 0.5) for c in range(channels)])
    for note in notes:
        for velocity in velocities:
            sf.write(sample_path(folder, name, note, velocity), data, 44100, subtype="PCM_24")
    return load_run(folder)


def test_ranges():
    assert ranges([60, 63, 66], "middle") == {60: (0, 61), 63: (62, 64), 66: (65, 127)}
    assert ranges([31, 63, 127], "upper") == {31: (0, 31), 63: (32, 63), 127: (64, 127)}
    assert ranges([31, 90], "upper") == {31: (0, 31), 90: (32, 127)}
    assert ranges([60], "middle") == {60: (0, 127)}


def test_file_structure(tmp_path):
    runs = [make_run(tmp_path, n, (60, 63), (64, 127)) for n in ("Piano", "Pad")]
    result = write_sf2(tmp_path / "set.sf2", "Mein Set", runs)
    assert (result.presets, result.samples, result.skipped) == (2, 8, [])
    riff = Riff(tmp_path / "set.sf2")
    assert riff.form == b"sfbk" and riff.chunks[b"ifil"] == struct.pack("<HH", 2, 1)
    assert text(riff.chunks[b"INAM"]) == "Mein Set"
    assert riff.presets == [("Piano", 0, 0), ("Pad", 0, 1)]
    assert riff.instruments == ["Piano", "Pad"]
    assert riff.records[b"pgen"][:2] == [(INSTRUMENT, 0), (INSTRUMENT, 1)]
    assert len(riff.samples) == 8
    assert [(s.root, s.rate, s.type) for s in riff.samples[:3]] == [
        (60, 44100, 1), (60, 44100, 1), (63, 44100, 1)]
    for a, b in zip(riff.samples, riff.samples[1:]):
        assert b.start - a.end == 46
    for s in riff.samples:
        assert (s.loop_start, s.loop_end) == (s.start + 8, s.end - 8)


def test_zones(tmp_path):
    write_sf2(tmp_path / "a.sf2", "A", [make_run(tmp_path, "P", (60, 63), (64, 127))])
    common, *zones = Riff(tmp_path / "a.sf2").zones(0)
    assert common == ([(RELEASE, 65536 - 2084)], [(0x0502, 48, 0, 0, 0)])
    assert [z[0] for z in zones] == [
        [(KEY, span(0, 61)), (VEL, span(0, 64)), (SAMPLE, 0)],
        [(KEY, span(0, 61)), (VEL, span(65, 127)), (SAMPLE, 1)],
        [(KEY, span(62, 127)), (VEL, span(0, 64)), (SAMPLE, 2)],
        [(KEY, span(62, 127)), (VEL, span(65, 127)), (SAMPLE, 3)]]


def test_single_velocity_keeps_player_dynamics(tmp_path):
    write_sf2(tmp_path / "a.sf2", "A", [make_run(tmp_path, "P")])
    assert Riff(tmp_path / "a.sf2").zones(0)[0][1] == []


def test_missing_sample_leaves_no_gap(tmp_path):
    run = make_run(tmp_path, "P", (60, 63), (64, 127))
    run.samples[1].path.unlink()  # Note 60, Velocity 127
    write_sf2(tmp_path / "a.sf2", "A", [load_run(run.folder)])
    zones = Riff(tmp_path / "a.sf2").zones(0)
    assert zones[1][0][1] == (VEL, span(0, 127))


def test_pcm_survives(tmp_path):
    run = make_run(tmp_path, "P", frames=200_000)
    write_sf2(tmp_path / "a.sf2", "A", [run])
    expected = sf.read(run.samples[0].path, dtype="float64")[0] * 32768
    assert np.max(np.abs(Riff(tmp_path / "a.sf2").pcm(0) - expected)) <= 1


def test_full_scale_does_not_wrap(tmp_path):
    folder = tmp_path / "P"
    folder.mkdir()
    sf.write(folder / "P_60_127.wav", np.full(100, 1.5, "float32"), 44100, subtype="FLOAT")
    write_sf2(tmp_path / "a.sf2", "A", [load_run(folder)])
    assert set(Riff(tmp_path / "a.sf2").pcm(0)) == {32767}


def test_stereo_pair(tmp_path):
    write_sf2(tmp_path / "a.sf2", "A", [make_run(tmp_path, "P", channels=2)])
    riff = Riff(tmp_path / "a.sf2")
    left, right = riff.samples
    assert (left.type, right.type) == (4, 2) and (left.link, right.link) == (1, 0)
    assert riff.pcm(0).max() == pytest.approx(2 * riff.pcm(1).max(), abs=2)
    pans = [dict(gens)[PAN] for gens, _ in riff.zones(0)[1:]]
    assert pans == [65536 - 500, 500]


def test_long_names_stay_unique(tmp_path):
    runs = [make_run(tmp_path, "Übergroßes Streicherensemble " + x, channels=2) for x in "AB"]
    write_sf2(tmp_path / "a.sf2", "Ä", runs)
    riff = Riff(tmp_path / "a.sf2")
    for names in ([p[0] for p in riff.presets], [s.name for s in riff.samples]):
        assert len(set(names)) == len(names) and all(len(n) <= 19 for n in names)
    assert riff.presets[0][0].startswith("Uebergrosses")


def test_skips_broken_files(tmp_path):
    run = make_run(tmp_path, "P")
    (run.folder / "P_61_127.wav").write_text("kein Audio")
    sf.write(run.folder / "P_62_127.wav", np.zeros((0, 1)), 44100)
    sf.write(run.folder / "Q_60_127.wav", np.ones(100) / 2, 44100)  # gleiche Note und Velocity
    result = write_sf2(tmp_path / "a.sf2", "A", [load_run(run.folder)])
    assert result.samples == 1
    assert sorted(result.skipped) == ["P/P_61_127.wav", "P/P_62_127.wav", "P/Q_60_127.wav"]


def test_failure_keeps_existing_file(tmp_path):
    folder = tmp_path / "P"
    folder.mkdir()
    (folder / "P_60_127.wav").write_text("kein Audio")
    target = tmp_path / "a.sf2"
    target.write_bytes(b"alt")
    with pytest.raises(ValueError):
        write_sf2(target, "X", [load_run(folder)])
    assert target.read_bytes() == b"alt"


def test_error_while_writing_leaves_no_temporary_file(tmp_path):
    run = make_run(tmp_path, "P")

    def broken(done, total):
        raise RuntimeError("Abbruch")
    with pytest.raises(RuntimeError):
        write_sf2(tmp_path / "a.sf2", "A", [run], broken)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["P"]


def test_limits_are_reported(tmp_path, monkeypatch):
    run = make_run(tmp_path, "P", (60, 61, 62))
    monkeypatch.setattr(soundfont, "MAX_BYTES", 1000)
    with pytest.raises(ValueError, match="4 GB"):
        write_sf2(tmp_path / "a.sf2", "A", [run])
    monkeypatch.undo()
    monkeypatch.setattr(soundfont, "MAX_RECORDS", 5)
    with pytest.raises(ValueError, match="zu viele"):
        write_sf2(tmp_path / "a.sf2", "A", [run])


def test_presets_continue_in_next_bank(tmp_path):
    run = make_run(tmp_path, "P", frames=50)
    write_sf2(tmp_path / "a.sf2", "A", [run] * 129)
    assert Riff(tmp_path / "a.sf2").presets[128][1:] == (1, 0)


def test_progress(tmp_path):
    seen = []
    write_sf2(tmp_path / "a.sf2", "A", [make_run(tmp_path, "P", (60, 61))],
              lambda done, total: seen.append((done, total)))
    assert seen == [(1, 2), (2, 2)]


def test_skips_silent_and_damaged_audio(tmp_path):
    run = make_run(tmp_path, "P", (60,))
    sf.write(run.folder / "P_64_127.wav", np.zeros(1000), 44100)
    noise = np.random.default_rng(1).uniform(-0.5, 0.5, 200_000)
    whole = tmp_path / "whole.flac"
    sf.write(whole, noise, 44100)
    (run.folder / "P_67_127.wav").write_bytes(whole.read_bytes()[:100_000])
    result = write_sf2(tmp_path / "a.sf2", "A", [load_run(run.folder)])
    assert sorted(result.skipped) == ["P/P_64_127.wav", "P/P_67_127.wav"]
    assert Riff(tmp_path / "a.sf2").zones(0)[1][0][0] == (KEY, span(0, 127))
