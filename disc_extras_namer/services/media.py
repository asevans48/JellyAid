"""ffprobe and ffmpeg: probing, frame extraction and audio clips. All calls go through a Runner."""
from __future__ import annotations

import json
import logging
import re
import shutil
import threading
from pathlib import Path

from disc_extras_namer.core.models import ProbeInfo
from disc_extras_namer.utils.proc import DEFAULT_RUNNER, Runner, ToolMissing

log = logging.getLogger(__name__)

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"
DOWNLOAD_HINT = ("Install ffmpeg (it includes ffprobe) and add its bin folder to PATH. Windows "
                 "builds: https://www.gyan.dev/ffmpeg/builds/ or https://ffmpeg.org/download.html")
SCENE_BUDGET = 90.0
FRAME_FILTER = "scale=iw*sar:ih,setsar=1,scale=640:-2"
_PTS = re.compile(r"pts_time:\s*([0-9.]+)")


class MediaError(RuntimeError):
    pass


def check_tools(runner: Runner = DEFAULT_RUNNER) -> str | None:
    """None when ffmpeg and ffprobe both run, otherwise a message for the user."""
    missing = []
    for tool in (FFMPEG, FFPROBE):
        try:
            if not runner.run([tool, "-version"], timeout=20).ok:
                missing.append(tool)
        except ToolMissing:
            missing.append(tool)
    if not missing:
        return None
    return f"{' and '.join(missing)} could not be started. {DOWNLOAD_HINT}"


def probe(path: str | Path, runner: Runner = DEFAULT_RUNNER, timeout: float = 120) -> ProbeInfo:
    args = [FFPROBE, "-v", "error", "-show_format", "-show_streams", "-show_chapters",
            "-of", "json", str(path)]
    result = runner.run(args, timeout=timeout)
    if not result.ok:
        raise MediaError(f"ffprobe failed for {Path(path).name}: {result.stderr.strip()[-300:]}")
    try:
        return parse_probe(json.loads(result.stdout or "{}"))
    except (ValueError, TypeError) as exc:
        raise MediaError(f"ffprobe output for {Path(path).name} was not valid JSON") from exc


def parse_probe(data: dict) -> ProbeInfo:
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]
    duration = _float((data.get("format") or {}).get("duration"))
    if duration is None and video:
        duration = _float(video.get("duration"))
    langs = [((s.get("tags") or {}).get("language") or "und") for s in audio]
    return ProbeInfo(
        duration=duration,
        width=video.get("width") if video else None,
        height=video.get("height") if video else None,
        sar=(video.get("sample_aspect_ratio") if video else None) or None,
        video_codec=video.get("codec_name") if video else None,
        audio_count=len(audio), audio_languages=langs, subtitle_count=len(subs),
        chapter_count=len(data.get("chapters") or []),
        chapter_starts=[t for c in data.get("chapters") or []
                        if (t := _float(c.get("start_time"))) is not None],
    )


def _float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def frame_count(duration: float) -> int:
    return 3 if duration < 60 else 6


def start_offset(duration: float) -> float:
    return 10.0 if duration > 30 else duration * 0.1


def scene_times(path: str | Path, duration: float, runner: Runner = DEFAULT_RUNNER,
                budget: float = SCENE_BUDGET, cancel: threading.Event | None = None) -> list[float]:
    """Keyframe-only scene detection with a wall-clock budget (decision 12)."""
    start = start_offset(duration)
    args = [FFMPEG, "-hide_banner", "-nostats", "-skip_frame", "nokey", "-ss", f"{start:.3f}",
            "-copyts", "-i", str(path), "-an", "-sn", "-dn",
            "-vf", "select='gt(scene,0.4)',showinfo", "-f", "null", "-"]
    stop = threading.Event()
    timer = threading.Timer(budget, stop.set)
    if cancel is not None:
        def link_cancel() -> None:
            if cancel.wait(budget):
                stop.set()

        threading.Thread(target=link_cancel, daemon=True).start()
    times: list[float] = []

    def on_line(line: str) -> None:
        if "Parsed_showinfo" in line and (m := _PTS.search(line)):
            times.append(float(m.group(1)))

    timer.start()
    try:
        runner.stream(args, on_line, cancel=stop, idle_timeout=budget, stderr_lines=True)
    finally:
        timer.cancel()
    if stop.is_set() and not (cancel and cancel.is_set()):
        log.info("Scene pass for %s hit the %.0f s budget; using what was found", Path(path).name, budget)
    return sorted(t for t in times if start <= t < duration)


def pick_timestamps(duration: float, scenes: list[float], count: int) -> list[float]:
    """Split the timeline into buckets; first scene change per bucket, else bucket midpoint."""
    start = start_offset(duration)
    end = max(start + 0.1, duration - 0.5)
    width = (end - start) / count
    out = []
    for i in range(count):
        lo, hi = start + i * width, start + (i + 1) * width
        hit = next((t for t in scenes if lo <= t < hi), None)
        out.append(round(hit if hit is not None else (lo + hi) / 2, 3))
    return out


def grab_frame(path: str | Path, at: float, out: Path, runner: Runner = DEFAULT_RUNNER) -> bool:
    args = [FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", f"{at:.3f}", "-i", str(path),
            "-frames:v", "1", "-vf", FRAME_FILTER, "-q:v", "4", "-y", str(out)]
    result = runner.run(args, timeout=60)
    return result.ok and out.exists() and out.stat().st_size > 0


def extract_frames(path: str | Path, duration: float, out_dir: Path, count: int | None = None,
                   runner: Runner = DEFAULT_RUNNER, budget: float = SCENE_BUDGET,
                   cancel: threading.Event | None = None, use_scenes: bool = True) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    count = count or frame_count(duration)
    scenes = scene_times(path, duration, runner, budget, cancel) if use_scenes else []
    frames = []
    for i, at in enumerate(pick_timestamps(duration, scenes, count)):
        if cancel is not None and cancel.is_set():
            break
        out = out_dir / f"frame_{i:02d}.jpg"
        if grab_frame(path, at, out, runner):
            frames.append(out)
    return frames


def audio_clip_ranges(duration: float) -> list[tuple[float, float]]:
    """Two 60 s clips: from 10 s and from the midpoint, clamped; one clip for short files."""
    first_start = 10.0 if duration > 20 else 0.0
    ranges = [(first_start, min(60.0, duration - first_start))]
    mid = duration / 2
    if mid >= first_start + 60:
        ranges.append((mid, min(60.0, duration - mid)))
    return [(s, length) for s, length in ranges if length >= 1]


def extract_audio_clips(path: str | Path, duration: float, has_audio: bool, out_dir: Path,
                        runner: Runner = DEFAULT_RUNNER) -> list[Path]:
    if not has_audio:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    clips = []
    for i, (start, length) in enumerate(audio_clip_ranges(duration)):
        out = out_dir / f"clip_{i}.wav"
        args = [FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}",
                "-t", f"{length:.3f}", "-i", str(path), "-map", "0:a:0", "-vn",
                "-ac", "1", "-ar", "16000", "-y", str(out)]
        result = runner.run(args, timeout=180)
        if result.ok and out.exists() and out.stat().st_size > 44:
            clips.append(out)
        else:
            log.info("Audio clip %d failed for %s: %s", i, Path(path).name, result.stderr[-200:])
    return clips


def save_thumbs(frames: list[Path], dest: Path) -> list[str]:
    """Keep copies of frames for the Review strip (decision 11)."""
    dest.mkdir(parents=True, exist_ok=True)
    out = []
    for f in frames:
        target = dest / f.name
        shutil.copyfile(f, target)
        out.append(str(target))
    return out
