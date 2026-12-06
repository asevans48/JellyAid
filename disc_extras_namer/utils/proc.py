"""The one subprocess helper. No other module imports subprocess.

`Runner` is the protocol callers accept as an argument so tests can pass a fake.
"""
from __future__ import annotations

import logging
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable, Protocol, Sequence

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class RunResult:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    cancelled: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.cancelled


class ToolMissing(RuntimeError):
    """The executable could not be started."""


class Runner(Protocol):
    def run(self, args: Sequence[str], timeout: float) -> RunResult: ...

    def stream(
        self,
        args: Sequence[str],
        on_line: Callable[[str], None],
        cancel: threading.Event | None = None,
        idle_timeout: float | None = None,
        stderr_lines: bool = False,
    ) -> RunResult: ...


class SubprocessRunner:
    """Real implementation. Never uses a shell; hides the console on Windows."""

    def run(self, args: Sequence[str], timeout: float) -> RunResult:
        log.debug("run: %s", _fmt(args))
        try:
            proc = subprocess.run(
                list(args), capture_output=True, timeout=timeout,
                creationflags=CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
            )
        except FileNotFoundError as exc:
            raise ToolMissing(str(args[0])) from exc
        except subprocess.TimeoutExpired as exc:
            return RunResult(-1, _dec(exc.stdout), _dec(exc.stderr), timed_out=True)
        return RunResult(proc.returncode, _dec(proc.stdout), _dec(proc.stderr))

    def stream(self, args, on_line, cancel=None, idle_timeout=None, stderr_lines=False):
        """Call on_line for each output line. Kills the process on cancel or idle timeout.

        With stderr_lines=True, stderr lines are streamed and stdout is collected instead.
        """
        log.debug("stream: %s", _fmt(args))
        try:
            proc = subprocess.Popen(
                list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW,
            )
        except FileNotFoundError as exc:
            raise ToolMissing(str(args[0])) from exc
        live, other = (proc.stderr, proc.stdout) if stderr_lines else (proc.stdout, proc.stderr)
        collected: list[bytes] = []
        drain = threading.Thread(target=lambda: collected.append(other.read()), daemon=True)
        drain.start()
        last = [time.monotonic()]
        stopped = {"cancel": False, "idle": False}

        def watchdog() -> None:
            while proc.poll() is None:
                if cancel is not None and cancel.is_set():
                    stopped["cancel"] = True
                    proc.kill()
                    return
                if idle_timeout and time.monotonic() - last[0] > idle_timeout:
                    stopped["idle"] = True
                    proc.kill()
                    return
                time.sleep(0.2)

        threading.Thread(target=watchdog, daemon=True).start()
        lines: list[str] = []
        for raw in iter(live.readline, b""):
            last[0] = time.monotonic()
            line = _dec(raw).rstrip("\r\n")
            lines.append(line)
            on_line(line)
        proc.wait()
        drain.join(timeout=5)
        rest = _dec(collected[0]) if collected else ""
        streamed = "\n".join(lines)
        out, err = (rest, streamed) if stderr_lines else (streamed, rest)
        return RunResult(proc.returncode, out, err,
                         timed_out=stopped["idle"], cancelled=stopped["cancel"])


def _dec(data: bytes | str | None) -> str:
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    return data.decode("utf-8", errors="replace")


def _fmt(args: Sequence[str]) -> str:
    return " ".join(f'"{a}"' if " " in a else a for a in args)


DEFAULT_RUNNER = SubprocessRunner()
