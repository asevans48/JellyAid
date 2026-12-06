"""Read disc: reader choice, scan, and copying chosen titles into staging (decisions 32-38).

Qt-free. The read-disc dialog drives these through the job queue, one slot per drive.
"""
from __future__ import annotations

import logging
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from disc_extras_namer.core.config import Settings
from disc_extras_namer.core.models import VIDEO_EXTENSIONS, DiscScan
from disc_extras_namer.discs import ffmpeg_disc, makemkv
from disc_extras_namer.discs.disc import (DiscError, DiscInfo, Drive, DriveLocks, analyze_titles,
                                          disc_unchanged)
from disc_extras_namer.utils.proc import DEFAULT_RUNNER, Runner

log = logging.getLogger(__name__)

READER_LABELS = {"makemkv": "MakeMKV", "builtin": "Built-in (unprotected discs only)"}
SPACE_MARGIN = 1.05  # 5 % head-room over the titles' reported size


def available_readers(settings: Settings, runner: Runner = DEFAULT_RUNNER,
                      find=makemkv.find_makemkv, caps=None) -> dict:
    """Readers usable on this PC: MakeMKV when installed, built-in when ffmpeg can read discs."""
    out: dict = {}
    exe = find(settings.makemkv_path)
    if exe:
        out["makemkv"] = makemkv.MakeMkvReader(exe, runner, settings.min_title_seconds)
    caps = caps if caps is not None else ffmpeg_disc.capabilities(runner)
    if caps.dvd or caps.bluray:
        out["builtin"] = ffmpeg_disc.FfmpegDiscReader(runner, caps)
    return out


def preferred(readers: dict, preference: str) -> str | None:
    """The reader to use, or None when the user should be asked (or nothing is available)."""
    if not readers or preference == "ask":
        return None
    if preference in readers:
        return preference
    if preference == "auto":
        return "makemkv" if "makemkv" in readers else "builtin"
    return next(iter(readers))  # the chosen reader is missing: fall back to what is there


def scan(reader, drive: Drive, min_seconds: float, cancel: threading.Event) -> DiscInfo:
    return analyze_titles(reader.scan(drive, cancel), min_seconds)


def scan_record(info: DiscInfo) -> DiscScan:
    """What the movie keeps about the disc; analysis uses skip_reason/obfuscated/output_file."""
    return DiscScan(drive=info.drive, volume_label=info.volume_label, disc_name=info.disc_name,
                    reader=info.reader, titles=[t.model_dump() for t in info.titles])


def default_selection(info: DiscInfo) -> list[int]:
    return [t.id for t in info.titles if not t.skip_reason]


def needed_bytes(info: DiscInfo, ids: list[int]) -> int:
    return int(sum(t.size_bytes for t in info.titles if t.id in ids) * SPACE_MARGIN)


def space_problem(folder: str, info: DiscInfo, ids: list[int],
                  disk_usage=shutil.disk_usage) -> str | None:
    need = needed_bytes(info, ids)
    if not need:
        return None  # size unknown (built-in reader): nothing to check against
    try:
        free = disk_usage(folder).free
    except OSError as exc:
        return f"Could not check free space: {exc}"
    if free < need:
        return (f"Not enough free space in the staging folder: {need / 1e9:.1f} GB needed, "
                f"{free / 1e9:.1f} GB free.")
    return None


def existing_videos(folder: str) -> list[str]:
    p = Path(folder)
    if not p.is_dir():
        return []
    return sorted(f.name for f in p.iterdir() if f.is_file() and f.suffix.lower() in VIDEO_EXTENSIONS)


def clashes(folder: str, info: DiscInfo, ids: list[int], reader_name: str) -> list[str]:
    """Output names that already exist in staging; a read never overwrites a file."""
    p = Path(folder)
    names = []
    for t in info.titles:
        if t.id not in ids:
            continue
        name = t.output_file if reader_name == "makemkv" else f"title_{t.id:02d}.mkv"
        if name and (p / name).exists():
            names.append(name)
    return names


@dataclass
class ReadRequest:
    reader: object
    drive: Drive
    info: DiscInfo
    title_ids: list[int]
    folder: str
    owner: str  # movie id
    owner_name: str


def read(req: ReadRequest, locks: DriveLocks, cancel: threading.Event,
         on_progress: Callable[[int, int, str], None], on_log: Callable[[str], None],
         drives_provider=None) -> list[str]:
    """Lock the drive, re-check the disc, copy the titles; the lock is always released."""
    locks.acquire(req.drive.letter, req.owner, req.owner_name)
    try:
        if not disc_unchanged(req.drive, req.info.volume_label, drives_provider):
            raise DiscError("The disc in this drive changed since it was scanned. Scan it again.")
        Path(req.folder).mkdir(parents=True, exist_ok=True)
        taken = clashes(req.folder, req.info, req.title_ids, getattr(req.reader, "name", ""))
        if taken:
            raise DiscError("These files are already in the staging folder and would be "
                            f"overwritten: {', '.join(taken)}. Move or rename them first.")
        kwargs = {}
        if isinstance(req.reader, ffmpeg_disc.FfmpegDiscReader):
            kwargs["durations"] = {t.id: t.duration for t in req.info.titles}
        written = req.reader.read(req.drive, req.title_ids, req.folder, on_progress, on_log,
                                  cancel, **kwargs)
        log.info("Read %d title(s) from %s into %s", len(written), req.drive.letter, req.folder)
        return written
    finally:
        locks.release(req.drive.letter, req.owner)


def record_outputs(record: DiscScan, ids: list[int], written: list[str]) -> DiscScan:
    """Built-in reads name files title_NN.mkv; remember the real file name per title."""
    by_id = dict(zip(ids, written)) if len(ids) == len(written) else {}
    for t in record.titles:
        if t["id"] in by_id:
            t["output_file"] = Path(by_id[t["id"]]).name
    return record
