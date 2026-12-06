import threading
from pathlib import Path

import pytest

from disc_extras_namer.services import mkvmerge
from disc_extras_namer.utils.proc import RunResult
from tests.fakes.runner import Canned, FakeRunner


def test_find_mkvmerge_order():
    assert mkvmerge.find_mkvmerge("C:/x.exe", lambda p: True, lambda n: "/bin/mk") == "C:/x.exe"
    assert mkvmerge.find_mkvmerge("C:/x.exe", lambda p: False, lambda n: "/bin/mk") == "/bin/mk"
    assert mkvmerge.find_mkvmerge("", lambda p: p == mkvmerge.DEFAULT_PATHS[0],
                                  lambda n: None) == mkvmerge.DEFAULT_PATHS[0]
    assert mkvmerge.find_mkvmerge("", lambda p: False, lambda n: None) is None


def writer(src: Path, count: int, code=0):
    def act(args):
        for i in range(1, count + 1):
            (src.parent / f".{src.stem}.splitting-{i:03d}.mkv").write_bytes(b"piece")
        return RunResult(code, "#GUI#progress 100%", "")
    return act


def test_split_renames_pieces_in_order(tmp_path):
    src = tmp_path / "title_t00.mkv"
    src.write_bytes(b"whole")
    runner = FakeRunner().on("mkvmerge *", Canned(action=writer(src, 2)))
    out = mkvmerge.split("mkvmerge", str(src), [9], runner)
    assert [Path(p).name for p in out] == ["title_t00 [split 1 of 2].mkv",
                                           "title_t00 [split 2 of 2].mkv"]
    cmd = runner.calls[0]
    assert cmd[cmd.index("--split") + 1] == "chapters:9" and cmd[-1] == str(src)
    assert src.read_bytes() == b"whole"


def test_split_with_warnings_is_accepted_but_wrong_count_cleans_up(tmp_path):
    src = tmp_path / "t.mkv"
    src.write_bytes(b"x")
    ok = FakeRunner().on("mkvmerge *", Canned(action=writer(src, 3, code=1)))
    assert len(mkvmerge.split("mkvmerge", str(src), [3, 7], ok)) == 3
    src2 = tmp_path / "u.mkv"
    src2.write_bytes(b"x")
    bad = FakeRunner().on("mkvmerge *", Canned(action=writer(src2, 1, code=2)))
    with pytest.raises(mkvmerge.SplitError, match="expected 2"):
        mkvmerge.split("mkvmerge", str(src2), [3], bad)
    assert sorted(p.name for p in tmp_path.iterdir() if p.name.startswith((".u", "u "))) == []


def test_split_refuses_bad_points_existing_pieces_and_reports_missing_tool(tmp_path):
    src = tmp_path / "t.mkv"
    src.write_bytes(b"x")
    with pytest.raises(mkvmerge.SplitError, match="increasing"):
        mkvmerge.split("mkvmerge", str(src), [5, 3], FakeRunner())
    with pytest.raises(mkvmerge.SplitError, match="increasing"):
        mkvmerge.split("mkvmerge", str(src), [1], FakeRunner())
    with pytest.raises(mkvmerge.SplitError, match="MKVToolNix"):
        mkvmerge.split("mkvmerge", str(src), [2], FakeRunner(missing=["mkvmerge"]))
    (tmp_path / "t [split 2 of 2].mkv").write_bytes(b"mine")
    with pytest.raises(mkvmerge.SplitError, match="not overwriting"):
        mkvmerge.split("mkvmerge", str(src), [2], FakeRunner())


def test_split_cancel_removes_pieces(tmp_path):
    src = tmp_path / "t.mkv"
    src.write_bytes(b"x")
    cancel = threading.Event()

    def act(args):
        (tmp_path / ".t.splitting-001.mkv").write_bytes(b"half")
        cancel.set()
        return RunResult(-9, "", "", cancelled=True)

    with pytest.raises(mkvmerge.SplitError, match="cancelled"):
        mkvmerge.split("mkvmerge", str(src), [2], FakeRunner().on("mkvmerge *", Canned(action=act)),
                       cancel=cancel)
    assert [p.name for p in tmp_path.iterdir()] == ["t.mkv"]
