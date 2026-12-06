import sys
import threading
import time

import pytest

from disc_extras_namer.utils.proc import SubprocessRunner, ToolMissing

PY = sys.executable


def test_run_captures_output_and_code():
    r = SubprocessRunner().run([PY, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"], 30)
    assert r.returncode == 3 and r.stdout.strip() == "out" and r.stderr.strip() == "err"
    assert not r.ok


def test_run_timeout():
    r = SubprocessRunner().run([PY, "-c", "import time; time.sleep(5)"], 0.5)
    assert r.timed_out and not r.ok


def test_missing_tool_raises():
    with pytest.raises(ToolMissing):
        SubprocessRunner().run(["definitely-not-a-real-tool-xyz"], 5)


def test_stream_lines_in_order():
    lines = []
    r = SubprocessRunner().stream([PY, "-c", "for i in range(3): print(i, flush=True)"], lines.append)
    assert lines == ["0", "1", "2"] and r.ok


def test_stream_stderr_lines():
    lines = []
    SubprocessRunner().stream(
        [PY, "-c", "import sys; print('a', file=sys.stderr); print('b')"], lines.append,
        stderr_lines=True)
    assert lines == ["a"]


def test_stream_cancel_kills_process():
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    start = time.monotonic()
    r = SubprocessRunner().stream(
        [PY, "-c", "import time\nwhile True:\n print('x', flush=True); time.sleep(0.1)"],
        lambda _l: None, cancel=cancel)
    assert r.cancelled and time.monotonic() - start < 5
