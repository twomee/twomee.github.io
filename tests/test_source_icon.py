"""The checked-in icon matches its generator, and the generator's checks work."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("gen", ROOT / "tools" / "gen_source_icon.py")
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


def test_the_committed_icon_matches_the_generator():
    assert gen.main(["--check", str(ROOT / "static" / "CydiaIcon.png")]) == 0


def test_check_fails_on_drift_and_on_a_missing_file(tmp_path, capsys):
    drifted = tmp_path / "icon.png"
    drifted.write_bytes(gen.png(bytes(len(gen.pixels()))))
    assert gen.main(["--check", str(drifted)]) == 1
    assert gen.main(["--check", str(tmp_path / "missing.png")]) == 1
    assert "drifted" in capsys.readouterr().err


def test_writing_then_checking_round_trips(tmp_path):
    path = tmp_path / "out" / "CydiaIcon.png"
    assert gen.main([str(path)]) == 0
    assert path.read_bytes().startswith(b"\x89PNG")
    assert gen.main(["--check", str(path)]) == 0
