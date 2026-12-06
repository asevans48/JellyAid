"""Split one MKV into pieces at chapters with MKVToolNix's mkvmerge (decision 50).

`mkvmerge -o out.mkv --split chapters:5,9 in.mkv` starts a new file right before each listed
chapter (numbered from 1) and writes out-001.mkv, out-002.mkv, ... Streams are copied, not
re-encoded. With --gui-mode, progress lines read "#GUI#progress 45%".
"""
from __future__ import annotations

import os
import re
import shutil
import threading
from pathlib import Path
from typing import Callable

from disc_extras_namer.utils.proc import DEFAULT_RUNNER, Runner, ToolMissing

DEFAULT_PATHS = (r"C:\Program Files\MKVToolNix\mkvmerge.exe",
                 r"C:\Program Files (x86)\MKVToolNix\mkvmerge.exe")
INSTALL_HINT = ("Splitting needs MKVToolNix. Install it (for example: winget install "
                "MoritzBunkus.MKVToolNix), or set where mkvmerge.exe is in Settings > Discs.")
_PROGRESS = re.compile(r"#GUI#progress\s+(\d+)%")


class SplitError(RuntimeError):
    pass


def find_mkvmerge(configured: str = "", exists: Callable[[str], bool] = os.path.isfile,
                  which: Callable[[str], str | None] = shutil.which) -> str | None:
    if configured and exists(configured):
        return configured
    found = which("mkvmerge")
    if found:
        return found
    return next((p for p in DEFAULT_PATHS if exists(p)), None)


def piece_names(source: Path, count: int) -> list[Path]:
    """Where the pieces end up in staging: 'title_t00 [split 1 of 2].mkv' and so on."""
    return [source.with_name(f"{source.stem} [split {i} of {count}]{source.suffix}")
            for i in range(1, count + 1)]


def split(exe: str, source: str, chapters: list[int], runner: Runner = DEFAULT_RUNNER,
          on_progress: Callable[[int, int, str], None] | None = None,
          cancel: threading.Event | None = None) -> list[str]:
    """Split source before each chapter number; returns the pieces in order.

    Pieces are written next to the source under temporary names, checked, then renamed. On
    failure or cancel every piece is removed and the source is untouched. Nothing is overwritten.
    """
    if not chapters or sorted(set(chapters)) != chapters or chapters[0] < 2:
        raise SplitError("Split points must be increasing chapter numbers after chapter 1.")
    src = Path(source)
    final = piece_names(src, len(chapters) + 1)
    taken = [p.name for p in final if p.exists()]
    if taken:
        raise SplitError(f"{', '.join(taken)} already exists; not overwriting.")
    temp = src.with_name(f".{src.stem}.splitting.mkv")
    pattern = f".{src.stem}.splitting-*.mkv"

    def cleanup() -> None:
        for p in src.parent.glob(pattern):
            p.unlink(missing_ok=True)

    cleanup()

    def on_line(line: str) -> None:
        m = _PROGRESS.search(line)
        if m and on_progress:
            on_progress(int(m.group(1)), 100, src.name)

    args = [exe, "--gui-mode", "-o", str(temp), "--split",
            "chapters:" + ",".join(str(c) for c in chapters), str(src)]
    try:
        result = runner.stream(args, on_line, cancel=cancel, idle_timeout=600)
    except ToolMissing as exc:
        raise SplitError(INSTALL_HINT) from exc
    pieces = sorted(src.parent.glob(pattern))
    if result.cancelled or (cancel is not None and cancel.is_set()):
        cleanup()
        raise SplitError("Split cancelled; no pieces were kept.")
    # mkvmerge exits 1 for warnings (files written), 2 for errors
    if result.returncode not in (0, 1) or len(pieces) != len(final):
        cleanup()
        detail = (result.stdout or result.stderr or "").strip().splitlines()[-1:] or [""]
        raise SplitError(f"mkvmerge made {len(pieces)} piece(s), expected {len(final)}. "
                         f"{detail[0]}".strip())
    for piece, dest in zip(pieces, final):
        os.rename(piece, dest)
    return [str(p) for p in final]
