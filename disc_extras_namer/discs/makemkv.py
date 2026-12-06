"""MakeMKV reader: robot-mode (-r) parsing, detection, scan and read.

Attribute codes are the spec's best guesses; unknown codes are logged, never fatal.
"""
from __future__ import annotations

import csv
import logging
import os
import re
import shutil
import threading
from pathlib import Path
from typing import Callable

from disc_extras_namer.discs.disc import DiscError, DiscInfo, DiscTitle, Drive
from disc_extras_namer.utils.proc import DEFAULT_RUNNER, Runner, ToolMissing

log = logging.getLogger(__name__)

DEFAULT_PATHS = (r"C:\Program Files (x86)\MakeMKV\makemkvcon64.exe",
                 r"C:\Program Files\MakeMKV\makemkvcon64.exe")
TINFO = {2: "name", 8: "chapters", 9: "duration", 10: "size_text", 11: "size_bytes",
         16: "source_file", 26: "segment_map", 27: "output_file"}
KNOWN_TINFO = set(TINFO) | {3, 13, 15, 24, 25, 28, 29, 30, 31, 33, 49}
CINFO_TYPE, CINFO_NAME, CINFO_VOLUME = 1, 2, 32


def find_makemkv(configured: str = "", exists: Callable[[str], bool] = os.path.isfile,
                 which: Callable[[str], str | None] = shutil.which) -> str | None:
    """Spec order: Program Files (x86), then PATH, then the Settings path."""
    for path in DEFAULT_PATHS[:1]:
        if exists(path):
            return path
    for name in ("makemkvcon64", "makemkvcon"):
        found = which(name)
        if found:
            return found
    if configured and exists(configured):
        return configured
    return DEFAULT_PATHS[1] if exists(DEFAULT_PATHS[1]) else None


def split_fields(rest: str) -> list[str]:
    return next(csv.reader([rest], skipinitialspace=False))


def parse_lines(text: str):
    """Yield (prefix, fields) for every robot line; other lines are ignored."""
    for line in text.splitlines():
        m = re.match(r"^([A-Z]+):(.*)$", line.strip())
        if m:
            try:
                yield m.group(1), split_fields(m.group(2))
            except (csv.Error, StopIteration):
                log.debug("Unparsed MakeMKV line: %s", line)


def _duration(text: str) -> float:
    parts = [p for p in text.split(":") if p.strip().isdigit()]
    total = 0.0
    for p in parts:
        total = total * 60 + int(p)
    return total


def parse_info(text: str, drive: str = "") -> DiscInfo:
    info = DiscInfo(drive=drive, reader="makemkv")
    titles: dict[int, dict] = {}
    audio: dict[int, dict[int, dict]] = {}
    for prefix, f in parse_lines(text):
        try:
            if prefix == "CINFO" and len(f) >= 3:
                code, value = int(f[0]), f[2]
                if code == CINFO_TYPE:
                    low = value.lower()
                    info.disc_type = "bluray" if "blu" in low else "dvd" if "dvd" in low else "unknown"
                elif code == CINFO_NAME:
                    info.disc_name = value
                elif code == CINFO_VOLUME:
                    info.volume_label = value
            elif prefix == "TINFO" and len(f) >= 4:
                tid, code, value = int(f[0]), int(f[1]), f[3]
                t = titles.setdefault(tid, {"id": tid})
                if code in TINFO:
                    t[TINFO[code]] = value
                elif code not in KNOWN_TINFO:
                    log.debug("Unknown MakeMKV TINFO code %s: %r", code, value)
            elif prefix == "SINFO" and len(f) >= 5:
                tid, sid, code, value = int(f[0]), int(f[1]), int(f[2]), f[4]
                audio.setdefault(tid, {}).setdefault(sid, {})[code] = value
        except ValueError:
            log.debug("Bad MakeMKV %s fields: %s", prefix, f)
    for tid, raw in sorted(titles.items()):
        langs = [s.get(3, "und") for _sid, s in sorted(audio.get(tid, {}).items())
                 if str(s.get(1, "")).lower() == "audio"]
        info.titles.append(DiscTitle(
            id=tid, name=raw.get("name", ""), duration=_duration(raw.get("duration", "0")),
            chapters=int(raw.get("chapters") or 0), size_text=raw.get("size_text", ""),
            size_bytes=int(raw.get("size_bytes") or 0), source_file=raw.get("source_file", ""),
            segment_map=raw.get("segment_map", ""), output_file=raw.get("output_file", ""),
            audio_languages=langs))
    return info


def parse_drives(text: str) -> list[Drive]:
    """DRV:index,visible,enabled,flags,"drive name","disc name","device" (empty slots skipped)."""
    out = []
    for prefix, f in parse_lines(text):
        if prefix != "DRV" or len(f) < 7:
            continue
        try:
            index, visible = int(f[0]), int(f[1])
        except ValueError:
            continue
        if visible == 256 or not f[4]:
            continue
        out.append(Drive(letter=f[6].rstrip("\\/"), device_name=f[4], volume_label=f[5],
                         loaded=visible == 2, makemkv_index=index))
    return out


def parse_progress(fields: list[str]) -> tuple[int, int] | None:
    """PRGV:current,total,max -> (total, max) as the overall progress of this title."""
    try:
        return int(fields[1]), int(fields[2])
    except (IndexError, ValueError):
        return None


class MakeMkvReader:
    name = "makemkv"

    def __init__(self, exe: str, runner: Runner = DEFAULT_RUNNER, min_seconds: int = 30) -> None:
        self.exe, self.runner, self.min_seconds = exe, runner, min_seconds

    def _index(self, drive: Drive) -> int:
        if drive.makemkv_index is not None:
            return drive.makemkv_index
        for d in self.drives():
            if d.letter.upper() == drive.letter.upper():
                return d.makemkv_index or 0
        raise DiscError(f"MakeMKV does not see drive {drive.letter}.")

    def drives(self) -> list[Drive]:
        result = self.runner.run([self.exe, "-r", "--cache=1", "info", "disc:9999"], timeout=120)
        return parse_drives(result.stdout)

    def scan(self, drive: Drive, cancel: threading.Event) -> DiscInfo:
        args = [self.exe, "-r", "--cache=1", f"--minlength={self.min_seconds}", "info",
                f"disc:{self._index(drive)}"]
        lines: list[str] = []
        try:
            result = self.runner.stream(args, lines.append, cancel=cancel, idle_timeout=600)
        except ToolMissing as exc:
            raise DiscError("makemkvcon64 could not be started.") from exc
        if result.cancelled:
            raise DiscError("Scan cancelled.")
        info = parse_info("\n".join(lines), drive.letter)
        if not info.titles:
            msgs = [f[3] for p, f in parse_lines("\n".join(lines)) if p == "MSG" and len(f) > 3]
            raise DiscError("MakeMKV found no titles. " + (msgs[-1] if msgs else ""))
        return info

    def read(self, drive: Drive, title_ids: list[int], folder: str, on_progress, on_log,
             cancel: threading.Event) -> list[str]:
        """One mkv call per selected title, in order. Cancel deletes only the title in progress."""
        index = self._index(drive)
        out_dir = Path(folder)
        written: list[str] = []
        for n, tid in enumerate(title_ids, start=1):
            before = {p.name for p in out_dir.glob("*.mkv")}

            def on_line(line: str, n=n) -> None:
                prefix, _, rest = line.partition(":")
                if prefix == "PRGV":
                    prog = parse_progress(split_fields(rest))
                    if prog and prog[1]:
                        on_progress(prog[0], prog[1], f"Title {tid} ({n} of {len(title_ids)})")
                elif prefix == "MSG":
                    f = split_fields(rest)
                    if len(f) > 3:
                        on_log(f[3])

            args = [self.exe, "-r", "--progress=-same", f"--minlength={self.min_seconds}", "mkv",
                    f"disc:{index}", str(tid), str(out_dir)]
            result = self.runner.stream(args, on_line, cancel=cancel, idle_timeout=900)
            new = sorted(p for p in out_dir.glob("*.mkv") if p.name not in before)
            if result.cancelled or cancel.is_set():
                for p in new:
                    p.unlink(missing_ok=True)
                raise DiscError("Read cancelled; the title in progress was removed.")
            if result.returncode != 0 or not new:
                for p in new:
                    p.unlink(missing_ok=True)
                raise DiscError(f"MakeMKV could not read title {tid}.")
            written += [str(p) for p in new]
        return written
