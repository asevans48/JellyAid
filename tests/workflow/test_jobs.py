import threading

import pytest

from disc_extras_namer.workflow.jobs import Job, JobError, JobQueue


def blocking_job(kind, movie, gate, log, slot=""):
    def fn(cancel):
        log.append(f"start {movie}")
        while not gate.wait(0.01):
            if cancel.is_set():
                raise RuntimeError("cancelled")
        log.append(f"end {movie}")
        return movie
    states = []
    job = Job(kind, movie, fn, slot=slot, on_state=lambda j, s: states.append(s))
    job.states = states
    return job


def test_second_analyze_waits_while_apply_runs_alongside():
    q, log = JobQueue(), []
    g1, g2, g3 = threading.Event(), threading.Event(), threading.Event()
    a1 = q.submit(blocking_job("analyze", "alien", g1, log))
    a2 = q.submit(blocking_job("analyze", "aliens", g2, log))
    ap = q.submit(blocking_job("apply", "jaws", g3, log))
    assert a1.state == "running" and a2.state == "queued" and ap.state == "running"
    g1.set()
    q_wait_until(lambda: a2.state == "running")
    g2.set()
    g3.set()
    assert q.wait(5)
    assert a2.states == ["queued", "running", "done"]
    assert log.index("end alien") < log.index("start aliens")


def test_same_movie_same_kind_refused():
    q, gate = JobQueue(), threading.Event()
    q.submit(blocking_job("analyze", "alien", gate, []))
    with pytest.raises(JobError):
        q.submit(blocking_job("analyze", "alien", gate, []))
    gate.set()
    assert q.wait(5)


def test_cancel_queued_and_running():
    q, log = JobQueue(), []
    g = threading.Event()
    running = q.submit(blocking_job("analyze", "a", g, log))
    queued = q.submit(blocking_job("analyze", "b", g, log))
    q.cancel(queued)
    assert queued.states[-1] == "cancelled"
    q.cancel_movie("a")
    assert q.wait(5)
    assert running.states[-1] == "cancelled" and "start b" not in log


def test_failure_reported_and_queue_continues():
    q, errors = JobQueue(), []

    def boom(cancel):
        raise ValueError("bad")

    q.submit(Job("analyze", "a", boom, on_error=lambda j, e: errors.append(str(e))))
    done = []
    q.submit(Job("analyze", "b", lambda c: 42, on_done=lambda j, r: done.append(r)))
    assert q.wait(5)
    assert errors == ["bad"] and done == [42]


def test_separate_drive_slots_run_in_parallel():
    q, log = JobQueue(), []
    g = threading.Event()
    r1 = q.submit(blocking_job("read", "a", g, log, slot="read:E:"))
    r2 = q.submit(blocking_job("read", "b", g, log, slot="read:F:"))
    assert r1.state == r2.state == "running"
    assert q.slot_owner("read:E:") == "a"
    g.set()
    assert q.wait(5)


def q_wait_until(cond, timeout=5.0):
    import time
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "condition not met"
        time.sleep(0.01)


def test_wait_movie_ignores_other_movies():
    q, g = JobQueue(), threading.Event()
    q.submit(blocking_job("analyze", "other", g, []))
    q.submit(Job("apply", "mine", lambda c: None))
    assert q.wait_movie("mine", 5)
    assert q.busy()
    g.set()
    assert q.wait(5)
