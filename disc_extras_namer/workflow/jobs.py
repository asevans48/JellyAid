"""Job queue shared by all movies (decision 22). Qt-free; callbacks run on worker threads."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from disc_extras_namer.core.models import new_id

log = logging.getLogger(__name__)

QUEUED, RUNNING, DONE, FAILED, CANCELLED = "queued", "running", "done", "failed", "cancelled"


class JobError(RuntimeError):
    pass


@dataclass(eq=False)
class Job:
    kind: str  # analyze | apply | read
    movie_id: str
    fn: Callable[[threading.Event], Any]
    slot: str = ""  # jobs sharing a slot run one at a time; defaults to kind
    on_state: Callable[["Job", str], None] | None = None
    on_done: Callable[["Job", Any], None] | None = None
    on_error: Callable[["Job", BaseException], None] | None = None
    id: str = field(default_factory=new_id)
    cancel: threading.Event = field(default_factory=threading.Event)
    state: str = QUEUED

    def __post_init__(self) -> None:
        self.slot = self.slot or self.kind


class JobQueue:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: list[Job] = []
        self._threads: dict[str, threading.Thread] = {}

    def submit(self, job: Job) -> Job:
        with self._lock:
            if any(j.movie_id == job.movie_id and j.kind == job.kind and j.state in (QUEUED, RUNNING)
                   for j in self._jobs):
                raise JobError(f"This movie already has a {job.kind} job waiting or running.")
            self._jobs.append(job)
        self._notify(job, QUEUED)
        self._pump()
        return job

    def _notify(self, job: Job, state: str) -> None:
        job.state = state
        if job.on_state:
            try:
                job.on_state(job, state)
            except Exception:
                log.exception("Job state callback failed")

    def _pump(self) -> None:
        to_start = []
        with self._lock:
            busy = {j.slot for j in self._jobs if j.state == RUNNING}
            for job in self._jobs:
                if job.state == QUEUED and job.slot not in busy:
                    job.state = RUNNING
                    busy.add(job.slot)
                    to_start.append(job)
        for job in to_start:
            thread = threading.Thread(target=self._run, args=(job,), daemon=True,
                                      name=f"job-{job.kind}-{job.movie_id}")
            self._threads[job.id] = thread
            self._notify(job, RUNNING)
            thread.start()

    def _run(self, job: Job) -> None:
        try:
            result = job.fn(job.cancel)
        except BaseException as exc:  # reported, never lost
            final = CANCELLED if job.cancel.is_set() else FAILED
            if final == FAILED:
                log.exception("Job %s for %s failed", job.kind, job.movie_id)
            if job.on_error and final == FAILED:
                job.on_error(job, exc)
        else:
            final = CANCELLED if job.cancel.is_set() else DONE
            if job.on_done:
                job.on_done(job, result)
        finally:
            with self._lock:
                self._jobs.remove(job)
                self._threads.pop(job.id, None)
        self._notify(job, final)
        self._pump()

    def cancel(self, job: Job) -> None:
        job.cancel.set()
        with self._lock:
            if job.state == QUEUED and job in self._jobs:
                self._jobs.remove(job)
            else:
                return
        self._notify(job, CANCELLED)

    def cancel_movie(self, movie_id: str) -> None:
        for job in self.jobs_for(movie_id):
            self.cancel(job)

    def cancel_all(self) -> None:
        for job in list(self._jobs):
            self.cancel(job)

    def jobs_for(self, movie_id: str) -> list[Job]:
        with self._lock:
            return [j for j in self._jobs if j.movie_id == movie_id]

    def slot_owner(self, slot: str) -> str | None:
        with self._lock:
            return next((j.movie_id for j in self._jobs if j.slot == slot and j.state == RUNNING), None)

    def busy(self) -> bool:
        with self._lock:
            return bool(self._jobs)

    def wait(self, timeout: float = 30.0) -> bool:
        end = time.monotonic() + timeout
        while self.busy() and time.monotonic() < end:
            time.sleep(0.05)
        return not self.busy()

    def wait_movie(self, movie_id: str, timeout: float = 30.0) -> bool:
        end = time.monotonic() + timeout
        while self.jobs_for(movie_id) and time.monotonic() < end:
            time.sleep(0.05)
        return not self.jobs_for(movie_id)
