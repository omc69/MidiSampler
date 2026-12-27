from sampler.settings import (Patch, Settings, load_settings, notes,
                              save_settings, validate, velocities)

OLD = """[MIDI]
midiport = 1
note_start = 61
note_stop = 64
note_length = 1
note_step = 1
velo_start = 10
velo_stop = 127
velo_step = 20 

[PATCH]
Vendor = YAMAHA
Device = Roland Fantom
Patchname = Grand Piano2

[AUDIO]
Device = SAMSUNG
Samplerate = 44100
Channels = 1
Format = WAV
Bitrate = 24
Normalize = off

[MISC]
Folder = /tmp/x
"""


def test_reads_old_config(tmp_path):
    path = tmp_path / "config.ini"
    path.write_text(OLD, encoding="utf-8")
    s = load_settings(path)
    assert (s.midi_port, s.audio_device, s.bit_depth, s.normalize) == ("1", "SAMSUNG", 24, False)
    assert (s.note_start, s.note_stop, s.note_length, s.channels) == (61, 64, 1.0, 1)
    assert (s.vendor, s.device, s.folder) == ("YAMAHA", "Roland Fantom", "/tmp/x")
    assert s.patches == [Patch("Grand Piano2")]


def test_missing_file_gives_defaults(tmp_path):
    assert load_settings(tmp_path / "fehlt.ini") == Settings()


def test_unreadable_value_falls_back_to_default(tmp_path):
    path = tmp_path / "config.ini"
    path.write_text("[MIDI]\nnote_start = abc\nnote_stop = 70\n", encoding="utf-8")
    s = load_settings(path)
    assert (s.note_start, s.note_stop) == (Settings().note_start, 70)


def test_last_velocity_once():
    assert velocities(Settings(velo_start=10, velo_stop=127, velo_step=20)) == [10, 30, 50, 70, 90, 110, 127]
    assert velocities(Settings(velo_start=7, velo_stop=127, velo_step=20)) == [7, 27, 47, 67, 87, 107, 127]


def test_notes_follow_step():
    assert notes(Settings(note_start=60, note_stop=67, note_step=3)) == [60, 63, 66]


def test_roundtrip_multiple_patches(tmp_path):
    s = Settings(note_length=1.5, normalize=True,
                 patches=[Patch("Piano 100%", 0, 1), Patch("Pad", 129, None, False)])
    save_settings(tmp_path / "c.ini", s)
    assert load_settings(tmp_path / "c.ini") == s


def test_validate_rejects_bad_values():
    a = [Patch("A")]
    assert validate(Settings(note_start=80, note_stop=40, patches=a))
    assert validate(Settings(note_step=0, patches=a))
    assert validate(Settings(velo_step=0, patches=a))
    assert validate(Settings(velo_start=0, patches=a))
    assert validate(Settings(note_length=0, patches=a))
    assert validate(Settings(patches=[]))
    assert validate(Settings(patches=[Patch("A", enabled=False)]))
    assert validate(Settings(patches=a)) == []
