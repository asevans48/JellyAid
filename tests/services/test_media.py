import shutil
import threading

import pytest

from disc_extras_namer.services import media
from tests.fakes.files import FakeTitle, ffprobe_json
from tests.fakes.runner import FakeRunner

# --- unit tests on the fake runner -----------------------------------------


def test_check_tools_ok_and_missing():
    assert media.check_tools(FakeRunner()) is None
    msg = media.check_tools(FakeRunner(missing=["ffprobe"]))
    assert "ffprobe could not be started" in msg and "PATH" in msg


def test_probe_parses_streams_and_sends_exact_args():
    t = FakeTitle("t01.mkv", 425.5, audio_languages=["eng", "fra"], chapters=4)
    runner = FakeRunner().on_probe("t01.mkv", ffprobe_json(t))
    info = media.probe("/rip/t01.mkv", runner)
    assert runner.calls[0] == ["ffprobe", "-v", "error", "-show_format", "-show_streams",
                               "-show_chapters", "-of", "json", "/rip/t01.mkv"]
    assert info.duration == 425.5 and (info.width, info.height, info.sar) == (720, 480, "32:27")
    assert info.audio_languages == ["eng", "fra"] and info.chapter_count == 4


def test_probe_ignores_cover_art_and_handles_missing_tags():
    data = {"format": {"duration": "10"}, "streams": [
        {"codec_type": "video", "codec_name": "mjpeg", "disposition": {"attached_pic": 1}},
        {"codec_type": "video", "codec_name": "mpeg2video", "width": 720, "height": 576},
        {"codec_type": "audio"}, {"codec_type": "subtitle"}]}
    info = media.parse_probe(data)
    assert info.video_codec == "mpeg2video" and info.audio_languages == ["und"]
    assert info.subtitle_count == 1


def test_probe_failure_raises():
    runner = FakeRunner().on("ffprobe *", returncode=1, stderr="Invalid data")
    with pytest.raises(media.MediaError, match="Invalid data"):
        media.probe("/rip/bad.mkv", runner)


def test_pick_timestamps_buckets_and_fallback():
    stamps = media.pick_timestamps(130, [12.0, 13.0, 100.0], 6)
    assert len(stamps) == 6
    assert stamps[0] == 12.0  # first scene in bucket 1
    assert 100.0 in stamps
    assert all(10 <= s < 130 for s in stamps)
    assert media.pick_timestamps(40, [], 3) == sorted(media.pick_timestamps(40, [], 3))


def test_frame_count_and_audio_ranges():
    assert media.frame_count(59) == 3 and media.frame_count(60) == 6
    assert media.audio_clip_ranges(3600) == [(10.0, 60.0), (1800.0, 60.0)]
    assert media.audio_clip_ranges(50) == [(10.0, 40.0)]
    assert media.audio_clip_ranges(15) == [(0.0, 15.0)]


def test_scene_times_parses_showinfo_and_uses_keyframes_only():
    lines = ["[Parsed_showinfo_1 @ 0x1] n:0 pts:1 pts_time:15.2 duration:1",
             "frame=1 fps=0", "[Parsed_showinfo_1 @ 0x1] n:1 pts:2 pts_time:60.5 duration:1",
             "[Parsed_showinfo_1 @ 0x1] n:2 pts:3 pts_time:999 duration:1"]
    runner = FakeRunner().on("ffmpeg *showinfo*", lines=lines)
    assert media.scene_times("/rip/x.mkv", 120, runner) == [15.2, 60.5]
    args = runner.calls[0]
    assert args[args.index("-skip_frame") + 1] == "nokey"
    assert "-copyts" in args and args[args.index("-ss") + 1] == "10.000"


def test_scene_budget_stops_the_pass():
    runner = FakeRunner().on("ffmpeg *showinfo*", lines=["x"] * 100, delay=0.05)
    media.scene_times("/rip/x.mkv", 120, runner, budget=0.2)  # returns instead of hanging


def test_extract_frames_writes_files(tmp_path):
    runner = FakeRunner()
    frames = media.extract_frames("/rip/x.mkv", 130, tmp_path / "f", runner=runner)
    assert len(frames) == 6 and all(f.stat().st_size > 0 for f in frames)
    grab = runner.calls[1]
    assert grab[grab.index("-vf") + 1] == "scale=iw*sar:ih,setsar=1,scale=640:-2"
    assert grab.index("-ss") < grab.index("-i") and "-q:v" in grab


def test_extract_audio_clips(tmp_path):
    runner = FakeRunner()
    clips = media.extract_audio_clips("/rip/x.mkv", 3600, True, tmp_path / "a", runner)
    assert len(clips) == 2
    args = runner.calls[0]
    assert args[args.index("-map") + 1] == "0:a:0" and args[args.index("-ar") + 1] == "16000"
    assert media.extract_audio_clips("/rip/x.mkv", 3600, False, tmp_path / "b", runner) == []


def test_cancel_stops_frame_grabs(tmp_path):
    cancel = threading.Event()
    cancel.set()
    frames = media.extract_frames("/rip/x.mkv", 130, tmp_path, runner=FakeRunner(), cancel=cancel)
    assert frames == []


# --- real ffmpeg on generated clips ------------------------------------------

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    from tools.make_test_media import build
    folder = tmp_path_factory.mktemp("rip")
    build(folder, feature_seconds=70)
    return folder


@pytest.mark.media
@needs_ffmpeg
def test_real_probe_durations(generated):
    assert media.check_tools() is None
    for name, secs in {"t00.mkv": 70, "t01.mkv": 20, "t02.mkv": 45, "t05.mkv": 5}.items():
        info = media.probe(generated / name)
        assert info.duration == pytest.approx(secs, abs=0.5)
        assert info.audio_languages == ["eng"]


@pytest.mark.media
@needs_ffmpeg
def test_real_anamorphic_frames_are_proportioned(generated, tmp_path):
    info = media.probe(generated / "t01.mkv")
    assert info.display_aspect == pytest.approx(16 / 9, rel=0.02)
    frames = media.extract_frames(generated / "t01.mkv", info.duration, tmp_path)
    assert len(frames) == 3
    probe = media.probe(frames[0])
    assert probe.width == 640 and probe.height == 360


@pytest.mark.media
@needs_ffmpeg
def test_real_scene_pass_and_audio(generated, tmp_path):
    info = media.probe(generated / "t00.mkv")
    scenes = media.scene_times(generated / "t00.mkv", info.duration)
    assert any(30 <= s <= 40 for s in scenes)  # the source switch at 35 s
    clips = media.extract_audio_clips(generated / "t00.mkv", info.duration, True, tmp_path)
    assert len(clips) == 1
    assert media.probe(clips[0]).duration == pytest.approx(60, abs=0.5)
