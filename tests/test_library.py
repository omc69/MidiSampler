from sampler.library import (find_runs, load_run, new_run_folder, safe_name,
                             sample_path)


def test_safe_name():
    assert safe_name("Pad/Strings: A") == "Pad-Strings- A"
    assert safe_name("  ") == "Unbenannt"
    assert safe_name("..") == "Unbenannt"


def test_new_run_keeps_old_samples(tmp_path):
    first = new_run_folder(tmp_path, "Roland", "Fantom", "Piano")
    assert first == tmp_path / "Samples" / "Roland" / "Fantom" / "Piano"
    sample_path(first, "Piano", 60, 127).touch()
    second = new_run_folder(tmp_path, "Roland", "Fantom", "Piano")
    assert second.name == "Piano (2)"
    sample_path(second, "Piano", 60, 127).touch()
    assert new_run_folder(tmp_path, "Roland", "Fantom", "Piano").name == "Piano (3)"


def test_sample_path_is_safe(tmp_path):
    assert sample_path(tmp_path, "A/B", 60, 90) == tmp_path / "A-B_60_90.wav"


def test_find_runs_parses_names(tmp_path):
    f = new_run_folder(tmp_path, "R", "F", "EP_2")
    sample_path(f, "EP_2", 60, 90).touch()
    (f / "notiz.wav").touch()
    (f / "EP_2_200_90.wav").touch()
    (f / "EP_2_60_0.wav").touch()
    (run,) = find_runs(tmp_path)
    assert run.name == "EP_2"
    assert [(x.note, x.velocity) for x in run.samples] == [(60, 90)]


def test_second_run_keeps_its_folder_name(tmp_path):
    f = tmp_path / "Piano (2)"
    f.mkdir()
    sample_path(f, "Piano", 60, 90).touch()
    assert load_run(f).name == "Piano (2)"


def test_folder_without_samples_is_no_run(tmp_path):
    assert load_run(tmp_path) is None
    assert find_runs(tmp_path / "fehlt") == []
