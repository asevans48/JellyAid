from disc_extras_namer.utils import atomic


def test_json_round_trip_and_no_temp_left(tmp_path):
    target = tmp_path / "sub" / "a.json"
    atomic.write_json(target, {"x": [1, 2], "é": "ü"})
    assert atomic.read_json(target) == {"x": [1, 2], "é": "ü"}
    assert [p.name for p in target.parent.iterdir()] == ["a.json"]


def test_read_missing_returns_default(tmp_path):
    assert atomic.read_json(tmp_path / "nope.json", default={"d": 1}) == {"d": 1}


def test_overwrite_replaces_whole_file(tmp_path):
    target = tmp_path / "t.txt"
    atomic.write_text(target, "long original content")
    atomic.write_text(target, "short")
    assert target.read_text() == "short"
