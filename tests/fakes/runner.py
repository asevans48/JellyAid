"""FakeRunner: canned results for ffmpeg, ffprobe and makemkvcon, keyed by command pattern."""
from __future__ import annotations

import fnmatch
import json
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from disc_extras_namer.utils.proc import RunResult, ToolMissing
from tests.fakes.media import TINY_JPEG, tiny_wav


@dataclass
class Canned:
    stdout: str = ""
    stderr: str = ""
    returncode: int = 0
    lines: list[str] = field(default_factory=list)  # streamed lines
    delay: float = 0.0  # seconds between streamed lines
    writes: dict[str, bytes] | None = None  # extra files to create: path -> bytes
    action: Callable[[list[str]], RunResult | None] | None = None


class FakeRunner:
    """Rules are (glob over the joined command, Canned). First match wins.

    By default, ffmpeg commands whose last argument ends in .jpg/.wav/.mkv write a tiny
    valid file there, so pipelines can run with no real ffmpeg.
    """

    def __init__(self, missing: Sequence[str] = ()) -> None:
        self.rules: list[tuple[str, Canned]] = []
        self.calls: list[list[str]] = []
        self.missing = set(missing)

    def on(self, pattern: str, canned: Canned | None = None, **kw) -> "FakeRunner":
        self.rules.append((pattern, canned or Canned(**kw)))
        return self

    def on_probe(self, name: str, data: dict) -> "FakeRunner":
        return self.on(f"ffprobe *{name}*", stdout=json.dumps(data))

    def _match(self, args: list[str]) -> Canned:
        exe = Path(args[0]).name.lower().removesuffix(".exe")
        if exe in self.missing:
            raise ToolMissing(args[0])
        joined = " ".join([exe, *args[1:]])
        for pattern, canned in self.rules:
            if fnmatch.fnmatchcase(joined, pattern):
                return canned
        return Canned()

    def _side_effects(self, args: list[str], canned: Canned) -> None:
        exe = Path(args[0]).name.lower()
        if exe.startswith("ffmpeg") and canned.returncode == 0 and args:
            out = args[-1]
            if out.endswith(".jpg"):
                _write(out, TINY_JPEG)
            elif out.endswith(".wav"):
                _write(out, tiny_wav(0.5))
            elif out.endswith(".mkv"):
                _write(out, b"\x1aE\xdf\xa3fake-mkv")
        for path, data in (canned.writes or {}).items():
            _write(path, data)

    def run(self, args: Sequence[str], timeout: float) -> RunResult:
        args = list(args)
        self.calls.append(args)
        canned = self._match(args)
        if canned.action:
            res = canned.action(args)
            if res is not None:
                return res
        self._side_effects(args, canned)
        return RunResult(canned.returncode, canned.stdout, canned.stderr)

    def stream(self, args, on_line, cancel: threading.Event | None = None, idle_timeout=None,
               stderr_lines: bool = False) -> RunResult:
        args = list(args)
        self.calls.append(args)
        canned = self._match(args)
        if canned.action:
            res = canned.action(args)
            if res is not None:
                return res
        sent = []
        for line in canned.lines:
            if cancel is not None and cancel.is_set():
                return RunResult(-9, "", "", cancelled=True)
            on_line(line)
            sent.append(line)
            if canned.delay:
                time.sleep(canned.delay)
        if cancel is not None and cancel.is_set():
            return RunResult(-9, "", "", cancelled=True)
        self._side_effects(args, canned)
        text = "\n".join(sent)
        if stderr_lines:
            return RunResult(canned.returncode, canned.stdout, text)
        return RunResult(canned.returncode, text, canned.stderr)

    def commands(self, exe: str) -> list[list[str]]:
        return [c for c in self.calls if Path(c[0]).name.lower().startswith(exe)]


def _write(path: str, data: bytes) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
