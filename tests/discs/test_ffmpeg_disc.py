import threading
from pathlib import Path

import pytest

from disc_extras_namer.discs import ffmpeg_disc
from disc_extras_namer.discs.disc import DiscError, DiscProtected, Drive
from disc_extras_namer.discs.ffmpeg_disc import Capabilities, FfmpegDiscReader
import json

from tests.fakes.files import FakeTitle
from tests.fakes.files import ffprobe_json as _probe_dict
from tests.fakes.runner import Canned, FakeRunner

FIX = Path(__file__).parents[1] / "fixtures" / "ffmpeg"
BOTH = Capabilities(dvd=True, bluray=True)


def ffprobe_json(duration, chapters=0):
    return json.dumps(_probe_dict(FakeTitle("t.mkv", duration, chapters=chapters)))


def test_parse_capabilities():
    caps = ffmpeg_disc.parse_capabilities((FIX / "demuxers.txt").read_text(),
                                          (FIX / "protocols.txt").read_text())
    assert caps == BOTH
    assert ffmpeg_disc.parse_capabilities(" D  dv   DV\n", "Input:\n  file\nOutput:\n  bluray\n") \
        == Capabilities()


def test_capabilities_with_missing_ffmpeg():
    assert ffmpeg_disc.capabilities(FakeRunner(missing=["ffmpeg"])) == Capabilities()


def test_capabilities_from_runner():
    runner = (FakeRunner().on("ffmpeg *-demuxers", stdout=(FIX / "demuxers.txt").read_text())
              .on("ffmpeg *-protocols", stdout=(FIX / "protocols.txt").read_text()))
    assert ffmpeg_disc.capabilities(runner) == BOTH


def test_detect_type(tmp_path):
    (tmp_path / "VIDEO_TS").mkdir()
    assert ffmpeg_disc.detect_type(Drive(str(tmp_path))) == "dvd"
    (tmp_path / "BDMV").mkdir()
    assert ffmpeg_disc.detect_type(Drive(str(tmp_path))) == "bluray"


def dvd_reader(runner, caps=BOTH):
    return FfmpegDiscReader(runner, caps, type_of=lambda d: "dvd")


def test_dvd_scan_stops_at_first_missing_title():
    runner = FakeRunner()
    runner.on("ffprobe *-title 1 *", stdout=ffprobe_json(duration=2537, chapters=12))
    runner.on("ffprobe *-title 2 *", stdout=ffprobe_json(duration=185))
    runner.on("ffprobe *", returncode=1, stderr="title not found")
    info = dvd_reader(runner).scan(Drive("E:", volume_label="ALIEN"), threading.Event())
    assert [(t.id, round(t.duration)) for t in info.titles] == [(1, 2537), (2, 185)]
    assert info.titles[0].chapters == 12 and info.volume_label == "ALIEN"
    assert len(runner.commands("ffprobe")) == 3
    assert runner.calls[0][-1] == "E:\\" and "-f" in runner.calls[0]


def test_scan_refuses_without_capability():
    with pytest.raises(DiscError, match="Use MakeMKV"):
        dvd_reader(FakeRunner(), Capabilities()).scan(Drive("E:"), threading.Event())


def test_protected_dvd_scan():
    runner = FakeRunner().on("ffprobe *", returncode=1, stderr="Error opening input")
    with pytest.raises(DiscProtected):
        dvd_reader(runner).scan(Drive("E:"), threading.Event())


def test_bluray_scan_uses_playlists(tmp_path):
    (tmp_path / "BDMV" / "PLAYLIST").mkdir(parents=True)
    for name in ("00800.mpls", "00010.mpls", "junk.txt"):
        (tmp_path / "BDMV" / "PLAYLIST" / name).write_bytes(b"")
    runner = FakeRunner().on("ffprobe *", stdout=ffprobe_json(duration=600))
    reader = FfmpegDiscReader(runner, BOTH)
    info = reader.scan(Drive(str(tmp_path)), threading.Event())
    assert info.disc_type == "bluray" and [t.id for t in info.titles] == [10, 800]
    assert runner.calls[0][-1].startswith("bluray:") and "-playlist" in runner.calls[0]


def test_read_copies_titles_with_progress(tmp_path):
    runner = FakeRunner()
    runner.on("ffmpeg *", lines=["out_time_us=60000000", "progress=continue"])
    runner.on("ffprobe *title_*", stdout=ffprobe_json(duration=100))
    progress = []
    out = dvd_reader(runner).read(Drive("E:"), [1, 3], str(tmp_path),
                                  lambda a, b, t: progress.append((a, b, t)), lambda m: None,
                                  threading.Event(), durations={1: 120, 3: 150})
    assert [Path(p).name for p in out] == ["title_01.mkv", "title_03.mkv"]
    assert progress[0] == (60, 120, "Title 1 (1 of 2)")
    cmd = runner.commands("ffmpeg")[0]
    assert cmd[cmd.index("-c") + 1] == "copy" and "-n" in cmd


def test_read_never_overwrites(tmp_path):
    (tmp_path / "title_01.mkv").write_bytes(b"x")
    with pytest.raises(DiscError, match="already exists"):
        dvd_reader(FakeRunner()).read(Drive("E:"), [1], str(tmp_path), lambda *a: None,
                                      lambda m: None, threading.Event())


def test_first_title_failure_reports_protection_and_cleans_up(tmp_path):
    runner = FakeRunner().on("ffmpeg *", Canned(returncode=1, stderr="Error while decoding",
                                                writes={str(tmp_path / "title_01.mkv"): b"j"}))
    with pytest.raises(DiscProtected):
        dvd_reader(runner).read(Drive("E:"), [1], str(tmp_path), lambda *a: None,
                                lambda m: None, threading.Event())
    assert list(tmp_path.iterdir()) == []


def test_cancel_removes_title_in_progress(tmp_path):
    cancel = threading.Event()
    runner = FakeRunner()
    runner.on("ffprobe *", stdout=ffprobe_json(duration=100))
    runner.on("ffmpeg *title_02*", Canned(lines=["out_time_us=1"],
                                          writes={str(tmp_path / "title_02.mkv"): b"half"}))
    reader = dvd_reader(runner)
    calls = []

    def on_progress(a, b, t):
        calls.append(t)
        cancel.set()

    with pytest.raises(DiscError, match="cancelled"):
        reader.read(Drive("E:"), [1, 2], str(tmp_path), on_progress, lambda m: None, cancel,
                    durations={2: 100})
    assert [p.name for p in tmp_path.iterdir()] == ["title_01.mkv"]
