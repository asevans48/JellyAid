import threading
from types import SimpleNamespace

import pytest

from disc_extras_namer.core.config import Settings
from disc_extras_namer.discs.disc import (DiscError, DiscInfo, DiscTitle, Drive, DriveBusy,
                                          DriveLocks)
from disc_extras_namer.discs.ffmpeg_disc import Capabilities, FfmpegDiscReader
from disc_extras_namer.discs.makemkv import MakeMkvReader
from disc_extras_namer.workflow import disc_read
from tests.fakes.runner import FakeRunner


def test_available_readers_and_preference():
    s = Settings()
    both = disc_read.available_readers(s, FakeRunner(), find=lambda p: "mk.exe",
                                       caps=Capabilities(dvd=True))
    assert isinstance(both["makemkv"], MakeMkvReader) and isinstance(both["builtin"], FfmpegDiscReader)
    none = disc_read.available_readers(s, FakeRunner(), find=lambda p: None, caps=Capabilities())
    assert none == {}
    assert disc_read.preferred(both, "auto") == "makemkv"
    assert disc_read.preferred(both, "builtin") == "builtin"
    assert disc_read.preferred(both, "ask") is None
    assert disc_read.preferred({"builtin": 1}, "makemkv") == "builtin"
    assert disc_read.preferred({"builtin": 1}, "auto") == "builtin"
    assert disc_read.preferred({}, "auto") is None


def info():
    return DiscInfo(drive="E:", reader="makemkv", volume_label="ALIEN", titles=[
        DiscTitle(id=0, duration=600, size_bytes=4_000_000_000, segment_map="1"),
        DiscTitle(id=1, duration=10, size_bytes=1_000),
        DiscTitle(id=2, duration=300, size_bytes=1_000_000_000, segment_map="2")])


def test_scan_analyzes_and_records():
    reader = SimpleNamespace(scan=lambda d, c: info())
    scanned = disc_read.scan(reader, Drive("E:"), 30, threading.Event())
    assert disc_read.default_selection(scanned) == [0, 2]
    rec = disc_read.scan_record(scanned)
    assert rec.volume_label == "ALIEN" and rec.titles[1]["skip_reason"].startswith("Shorter")
    rec = disc_read.record_outputs(rec, [0, 2], ["/s/title_00.mkv", "/s/title_02.mkv"])
    assert rec.titles[2]["output_file"] == "title_02.mkv"


def test_space_check(tmp_path):
    usage = lambda free: (lambda p: SimpleNamespace(free=free))  # noqa: E731
    i = info()
    assert disc_read.space_problem(str(tmp_path), i, [0], usage(5_000_000_000)) is None
    assert "Not enough free space" in disc_read.space_problem(str(tmp_path), i, [0, 2],
                                                              usage(5_000_000_000))
    assert disc_read.space_problem(str(tmp_path), DiscInfo(drive="E:", reader="b"), [], usage(0)) is None


def test_existing_videos(tmp_path):
    (tmp_path / "a.mkv").write_bytes(b"")
    (tmp_path / "notes.txt").write_bytes(b"")
    assert disc_read.existing_videos(str(tmp_path)) == ["a.mkv"]
    assert disc_read.existing_videos(str(tmp_path / "missing")) == []


class Recorder:
    def __init__(self, fail=False):
        self.fail, self.calls = fail, []

    def read(self, drive, ids, folder, on_progress, on_log, cancel):
        self.calls.append((drive.letter, ids, folder))
        if self.fail:
            raise DiscError("boom")
        return [f"{folder}/t{i}.mkv" for i in ids]


def provider(label):
    return lambda: [Drive("E:", volume_label=label, loaded=True)]


def request(reader, folder, owner="m1"):
    return disc_read.ReadRequest(reader, Drive("E:"), info(), [0, 2], folder, owner, "Alien")


def test_read_locks_checks_disc_and_releases(tmp_path):
    locks, rec = DriveLocks(), Recorder()
    out = disc_read.read(request(rec, str(tmp_path / "new")), locks, threading.Event(),
                         lambda *a: None, lambda m: None, provider("ALIEN"))
    assert len(out) == 2 and (tmp_path / "new").is_dir()
    assert locks.owner("E:") is None


def test_read_refuses_changed_disc_and_releases(tmp_path):
    locks, rec = DriveLocks(), Recorder()
    with pytest.raises(DiscError, match="changed"):
        disc_read.read(request(rec, str(tmp_path)), locks, threading.Event(), lambda *a: None,
                       lambda m: None, provider("JAWS"))
    assert rec.calls == [] and locks.owner("E:") is None


def test_read_releases_after_failure_and_respects_other_owner(tmp_path):
    locks = DriveLocks()
    with pytest.raises(DiscError, match="boom"):
        disc_read.read(request(Recorder(fail=True), str(tmp_path)), locks, threading.Event(),
                       lambda *a: None, lambda m: None, provider("ALIEN"))
    assert locks.owner("E:") is None
    locks.acquire("E:", "other", "Jaws")
    with pytest.raises(DriveBusy, match="Jaws"):
        disc_read.read(request(Recorder(), str(tmp_path)), locks, threading.Event(),
                       lambda *a: None, lambda m: None, provider("ALIEN"))
    assert locks.owner("E:") == "other"


def test_read_refuses_to_overwrite(tmp_path):
    i = info()
    i.titles[0].output_file = "title_t00.mkv"
    (tmp_path / "title_t00.mkv").write_bytes(b"x")
    assert disc_read.clashes(str(tmp_path), i, [0, 2], "makemkv") == ["title_t00.mkv"]
    (tmp_path / "title_02.mkv").write_bytes(b"x")
    assert disc_read.clashes(str(tmp_path), i, [0, 2], "builtin") == ["title_02.mkv"]
    rec = Recorder()
    rec.name = "makemkv"
    req = disc_read.ReadRequest(rec, Drive("E:"), i, [0], str(tmp_path), "m1", "Alien")
    locks = DriveLocks()
    with pytest.raises(DiscError, match="overwritten"):
        disc_read.read(req, locks, threading.Event(), lambda *a: None, lambda m: None,
                       provider("ALIEN"))
    assert rec.calls == [] and locks.owner("E:") is None
