"""Built-in reader using ffmpeg's own disc support (decision 35). Unprotected discs only.

DVD: the dvdvideo demuxer (`-f dvdvideo -title N -i <drive>`; needs libdvdnav/libdvdread).
Blu-ray: the bluray protocol (`-playlist N -i bluray:<mount>`; needs libbluray).
ffmpeg has no decryption code: protected discs fail, and we say so.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from disc_extras_namer.discs.disc import DiscError, DiscInfo, DiscProtected, DiscTitle, Drive
import disc_extras_namer.services.media as media
from disc_extras_namer.utils.proc import DEFAULT_RUNNER, Runner, ToolMissing

log = logging.getLogger(__name__)
MAX_DVD_TITLES = 99
_PROTECT_HINTS = ("encrypt", "css", "aacs", "scrambled", "decrypt", "bd+")


@dataclass
class Capabilities:
    dvd: bool = False
    bluray: bool = False


def parse_capabilities(demuxers: str, protocols: str) -> Capabilities:
    dvd = any(re.match(r"^\s*D\S*\s+dvdvideo\b", line) for line in demuxers.splitlines())
    inputs, section = set(), None
    for line in protocols.splitlines():
        low = line.strip().lower()
        if low.startswith("input"):
            section = "in"
        elif low.startswith("output"):
            section = "out"
        elif section == "in" and low:
            inputs.add(low)
    return Capabilities(dvd=dvd, bluray="bluray" in inputs)


def capabilities(runner: Runner = DEFAULT_RUNNER) -> Capabilities:
    try:
        d = runner.run([media.FFMPEG, "-hide_banner", "-demuxers"], timeout=30)
        p = runner.run([media.FFMPEG, "-hide_banner", "-protocols"], timeout=30)
    except ToolMissing:
        return Capabilities()
    return parse_capabilities(d.stdout, p.stdout)


def disc_root(drive: Drive) -> str:
    """'E:' -> 'E:\\'; a mount path (or a folder in tests) is used as it is."""
    return drive.letter + "\\" if re.fullmatch(r"[A-Za-z]:", drive.letter) else drive.letter


def detect_type(drive: Drive) -> str:
    root = Path(disc_root(drive))
    if (root / "BDMV").is_dir():
        return "bluray"
    if (root / "VIDEO_TS").is_dir():
        return "dvd"
    return "unknown"


class FfmpegDiscReader:
    name = "builtin"

    def __init__(self, runner: Runner = DEFAULT_RUNNER, caps: Capabilities | None = None,
                 type_of=detect_type) -> None:
        self.runner = runner
        self.caps = caps or Capabilities()
        self.type_of = type_of

    def _input(self, kind: str, drive: Drive, tid: int) -> list[str]:
        if kind == "dvd":
            return ["-f", "dvdvideo", "-title", str(tid), "-i", disc_root(drive)]
        return ["-playlist", str(tid), "-i", f"bluray:{disc_root(drive)}"]

    def _probe(self, kind: str, drive: Drive, tid: int):
        args = [media.FFPROBE, "-v", "error", *self._input(kind, drive, tid), "-show_format",
                "-show_streams", "-show_chapters", "-of", "json"]
        # ffprobe takes the input as the last plain argument; move "-i <x>" accordingly
        i = args.index("-i")
        target = args.pop(i + 1)
        args.pop(i)
        args.append(target)
        return self.runner.run(args, timeout=120)

    def scan(self, drive: Drive, cancel: threading.Event) -> DiscInfo:
        kind = self.type_of(drive)
        if kind == "dvd" and not self.caps.dvd or kind == "bluray" and not self.caps.bluray:
            raise DiscError("The installed ffmpeg cannot read this kind of disc. Use MakeMKV.")
        if kind == "unknown":
            raise DiscError("No DVD (VIDEO_TS) or Blu-ray (BDMV) structure found on this disc.")
        info = DiscInfo(drive=drive.letter, reader=self.name, disc_type=kind,
                        volume_label=drive.volume_label, disc_name=drive.volume_label)
        ids = self._candidate_ids(kind, drive)
        errors = []
        for tid in ids:
            if cancel.is_set():
                raise DiscError("Scan cancelled.")
            result = self._probe(kind, drive, tid)
            if not result.ok:
                errors.append(result.stderr)
                if kind == "dvd" and info.titles:
                    break  # titles are numbered 1..N; the first failure ends the list
                continue
            try:
                p = media.parse_probe(json.loads(result.stdout or "{}"))
            except ValueError:
                continue
            info.titles.append(DiscTitle(id=tid, name=f"Title {tid}", duration=p.duration or 0,
                                         chapters=p.chapter_count, audio_languages=p.audio_languages))
        if not info.titles:
            if errors:  # the structure is there but nothing opens: almost always encryption
                raise DiscProtected()
            raise DiscError("No readable titles found.")
        return info

    def _candidate_ids(self, kind: str, drive: Drive) -> list[int]:
        if kind == "dvd":
            return list(range(1, MAX_DVD_TITLES + 1))
        folder = Path(disc_root(drive)) / "BDMV" / "PLAYLIST"
        return sorted(int(p.stem) for p in folder.glob("*.mpls") if p.stem.isdigit())

    def read(self, drive: Drive, title_ids: list[int], folder: str, on_progress, on_log,
             cancel: threading.Event, durations: dict[int, float] | None = None) -> list[str]:
        kind = self.type_of(drive)
        written = []
        for n, tid in enumerate(title_ids, start=1):
            out = Path(folder) / f"title_{tid:02d}.mkv"
            if out.exists():
                raise DiscError(f"{out.name} already exists; not overwriting.")
            expected = (durations or {}).get(tid, 0.0)
            label = f"Title {tid} ({n} of {len(title_ids)})"

            def on_line(line: str) -> None:
                if line.startswith("out_time_us=") and expected:
                    try:
                        done = int(line.split("=", 1)[1]) / 1e6
                    except ValueError:
                        return
                    on_progress(int(done), int(expected), label)

            args = [media.FFMPEG, "-hide_banner", "-nostats", "-loglevel", "error",
                    *self._input(kind, drive, tid), "-map", "0", "-c", "copy",
                    "-progress", "pipe:1", "-n", str(out)]
            result = self.runner.stream(args, on_line, cancel=cancel, idle_timeout=300)
            if result.cancelled or cancel.is_set():
                out.unlink(missing_ok=True)
                raise DiscError("Read cancelled; the title in progress was removed.")
            if result.stderr:
                on_log(result.stderr.strip()[-500:])
            if not result.ok or not self._looks_complete(out, expected):
                out.unlink(missing_ok=True)
                low = (result.stderr or "").lower()
                if n == 1 or any(h in low for h in _PROTECT_HINTS):
                    raise DiscProtected()
                raise DiscError(f"Could not read title {tid}.")
            written.append(str(out))
        return written

    def _looks_complete(self, out: Path, expected: float) -> bool:
        if not out.exists() or out.stat().st_size == 0:
            return False
        try:
            probe = media.probe(out, self.runner)
        except media.MediaError:
            return False
        return not expected or (probe.duration or 0) >= expected * 0.5
