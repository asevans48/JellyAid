"""Build a synthetic rip folder with ffmpeg lavfi sources (developer tool).

Usage: python tools/make_test_media.py <folder> [--feature-seconds 180]

Creates: a "feature" (t00), four extras with exact known durations (t01-t04), one 5 s junk
file (t05), and a byte-identical duplicate of t01 (t06). t01 is anamorphic (720x480, SAR 32:27).
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

EXTRAS = {"t01.mkv": 20, "t02.mkv": 45, "t03.mkv": 75, "t04.mkv": 95}
JUNK = {"t05.mkv": 5}


def make_clip(out: Path, seconds: float, size: str = "640x360", sar: str = "1/1",
              tone: int = 440) -> None:
    # Alternate two sources so scene detection has something to find.
    half = max(1.0, seconds / 2)
    vf = (f"[0:v][1:v]concat=n=2:v=1:a=0,setsar={sar}[v]")
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", f"testsrc=size={size}:rate=24:duration={half}",
        "-f", "lavfi", "-i", f"smptebars=size={size}:rate=24:duration={seconds - half}",
        "-f", "lavfi", "-i", f"sine=frequency={tone}:duration={seconds}",
        "-filter_complex", vf, "-map", "[v]", "-map", "2:a",
        "-c:v", "libx264", "-preset", "ultrafast", "-g", "24", "-c:a", "aac",
        "-metadata:s:a:0", "language=eng", "-t", str(seconds), str(out),
    ]
    subprocess.run(cmd, check=True)


def build(folder: Path, feature_seconds: float = 180) -> dict[str, float]:
    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg is not on PATH")
    folder.mkdir(parents=True, exist_ok=True)
    made = {"t00.mkv": feature_seconds}
    make_clip(folder / "t00.mkv", feature_seconds)
    for i, (name, secs) in enumerate(EXTRAS.items()):
        kwargs = {"size": "720x480", "sar": "32/27"} if name == "t01.mkv" else {}
        make_clip(folder / name, secs, tone=300 + 100 * i, **kwargs)
        made[name] = secs
    for name, secs in JUNK.items():
        make_clip(folder / name, secs)
        made[name] = secs
    shutil.copyfile(folder / "t01.mkv", folder / "t06.mkv")
    made["t06.mkv"] = EXTRAS["t01.mkv"]
    return made


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--feature-seconds", type=float, default=180)
    args = parser.parse_args()
    for name, secs in build(args.folder, args.feature_seconds).items():
        print(f"{name}\t{secs:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
