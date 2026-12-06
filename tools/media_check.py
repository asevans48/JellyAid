"""Phase 2 command-line check: probe a file and extract frames and audio clips.

Usage: python tools/media_check.py <video file> [--out <folder>] [--budget 90]
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from disc_extras_namer.services import media  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--budget", type=float, default=media.SCENE_BUDGET)
    args = parser.parse_args()
    problem = media.check_tools()
    if problem:
        print(problem)
        return 2
    out = args.out or Path.cwd() / f"media_check_{args.file.stem}"
    info = media.probe(args.file)
    print(info.model_dump_json(indent=2))
    print(f"display aspect: {info.display_aspect}")
    duration = info.duration or 0
    t0 = time.monotonic()
    scenes = media.scene_times(args.file, duration, budget=args.budget)
    print(f"scene pass: {len(scenes)} changes in {time.monotonic() - t0:.1f} s")
    stamps = media.pick_timestamps(duration, scenes, media.frame_count(duration))
    print(f"frame timestamps: {stamps}")
    frames = media.extract_frames(args.file, duration, out / "frames", budget=args.budget)
    clips = media.extract_audio_clips(args.file, duration, info.audio_count > 0, out / "audio")
    print(f"frames: {[str(f) for f in frames]}")
    print(f"audio clips: {[str(c) for c in clips]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
