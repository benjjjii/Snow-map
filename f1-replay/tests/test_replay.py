import gzip
import json
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from demo import make_session  # noqa: E402
from process import NoUsableData, build_race  # noqa: E402

META = {"year": 0, "round": 1, "name": "Test", "date": "", "demo": True}


def header(data):
    raw = gzip.decompress(data)
    size = struct.unpack("<I", raw[4:8])[0]
    return json.loads(raw[8:8 + size])


@pytest.mark.parametrize("options", [{}, {"incident": True, "seed": 2}, {"laps": 60, "seed": 3}])
def test_acceptance_checks(tmp_path, options):
    path = tmp_path / "race.f1r"
    path.write_bytes(build_race(make_session(**options), META))
    done = subprocess.run([shutil.which("node"), ROOT / "tests" / "check_race.mjs", path], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_header():
    head = header(build_race(make_session(incident=True, seed=2), META))
    assert [s for _, s in head["status"]] == ["green", "yellow", "sc", "green", "red", "green", "vsc", "green"]
    out = [d for d in head["drivers"] if d["retired"] is not None]
    assert [d["code"] for d in out] == ["D08"]
    assert len(out[0]["cross"]) == 7
    assert 0 < out[0]["retired"] - out[0]["cross"][-1] < 60
    dropout = next(d for d in head["drivers"] if d["code"] == "D04")["gaps"]
    assert any(abs(a - 300) < 1 and abs(b - 305) < 1 for a, b in dropout)
    assert head["drivers"][0]["tyres"][0][1] == "M"


def test_missing_data_is_reported():
    session = make_session()
    session.pos_data = {}
    with pytest.raises(NoUsableData):
        build_race(session, META)
