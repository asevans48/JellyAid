"""Step 4, Analyze: runs the pipeline through the shared job queue (decision 22)."""
from __future__ import annotations

import logging
import shutil
import tempfile
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QMessageBox, QProgressBar, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from disc_extras_namer.core.matching import Tolerance
from disc_extras_namer.utils import paths
from disc_extras_namer.workflow import pipeline, seasons
from disc_extras_namer.workflow.jobs import Job, JobError
from disc_extras_namer.ui.dialogs.media_mode import ask_media_mode
from disc_extras_namer.ui.workers import ask_on_ui, on_ui

log = logging.getLogger(__name__)


def start_analyze(state, parent=None) -> Job | None:
    """Queue an Analyze job for this movie. Callbacks update the MovieState, never widgets."""
    ctx = state.ctx
    s = ctx.settings
    deps = pipeline.PipelineDeps(
        runner=ctx.runner, ai=ctx.ai(), prompt=ctx.prompt(), cache_dir=paths.cache_dir("ai"),
        thumbs_dir=paths.cache_dir("thumbs"), temp_dir=Path("."),
        tolerance=Tolerance(s.tolerance_seconds, s.tolerance_percent),
        min_seconds=s.min_title_seconds, vision_model=s.vision_model)
    snapshot = state.session.model_copy(deep=True)
    movie, client = snapshot.movie, ctx.tmdb()
    if snapshot.kind == "tv" and movie and movie.tmdb_id and client is not None:
        deps.fetch_season = lambda n: client.season(movie.tmdb_id, n, movie.runtime_minutes)

    def status(path: str, text: str) -> None:
        def apply():
            state.file_status[path] = text
            state.changed.emit("status")
        on_ui(apply)

    def progress(done: int, total: int, name: str) -> None:
        on_ui(lambda: state.set_job(f"Analyzing ({done} of {total})", done, total))

    def media_mode(exc) -> str:
        answer = ask_on_ui(lambda: ask_media_mode(parent, str(exc)))
        if answer != "retry":
            ctx.ai_disabled_for_session = True
        return answer or "continue"

    deps.on_status, deps.on_progress, deps.ask_media_mode = status, progress, media_mode

    def run(cancel):
        temp = Path(tempfile.mkdtemp(prefix="den-run-"))
        deps.temp_dir = temp
        try:
            return pipeline.analyze(snapshot, deps, cancel)
        finally:
            shutil.rmtree(temp, ignore_errors=True)

    def on_state(job, st):
        text = {"queued": "Queued", "running": "Analyzing…"}.get(st)
        on_ui(lambda: state.set_job(text) if text else state.set_job(None))

    def on_done(job, result):
        on_ui(lambda: merge_result(state, result))

    def on_error(job, exc):
        def show():
            state.session.log("analyze", f"Analyze failed: {exc}")
            state.set_job(None)
            state.touch("proposals")
        on_ui(show)

    job = Job("analyze", state.id, run, on_state=on_state, on_done=on_done, on_error=on_error)
    try:
        return ctx.jobs.submit(job)
    except JobError as exc:
        QMessageBox.information(parent, "Analyze", str(exc))
        return None


def merge_result(state, result: pipeline.AnalyzeResult) -> None:
    """Apply an AnalyzeResult on the UI thread, keeping files that changed meanwhile."""
    s = state.session
    fresh = {f.path: f for f in result.files}
    for f in s.files:
        new = fresh.get(f.path)
        if new and new.size == f.size and new.mtime == f.mtime:
            f.probe = new.probe or f.probe
            f.thumbs = new.thumbs or f.thumbs
    if result.seasons is not None and s.kind == "tv" and seasons.apply_choice(s, result.seasons):
        state.touch("movie")
    if not result.tv_season:  # the pipeline's log explains how to switch to TV show
        s.proposals = {p: prop for p, prop in result.proposals.items()
                       if p in {f.path for f in s.files}}
    for kind, message in result.log:
        s.log(kind, message)
    if result.warning:
        s.log("analyze", result.warning)
    s.log("analyze", f"Analyze finished ({result.ai_calls} AI requests)")
    state.analyze_warning = result.warning
    state.set_job(None)
    state.touch("proposals")


class AnalyzePage(QWidget):
    finished = Signal(object)  # MovieState

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = None
        self.job: Job | None = None
        self.run_btn = QPushButton("Analyze")
        self.run_btn.clicked.connect(self.run)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.cancel)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.bar = QProgressBar()
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["File", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        self.warning.setStyleSheet("color:#a60")
        row = QHBoxLayout()
        row.addWidget(self.run_btn)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.bar, 1)
        layout = QVBoxLayout(self)
        layout.addWidget(self.summary)
        layout.addLayout(row)
        layout.addWidget(self.warning)
        layout.addWidget(self.table, 1)

    def bind(self, state) -> None:
        self.state = state
        self.refresh()

    def on_changed(self, area: str) -> None:
        if area in ("job", "status", "proposals", "files", "all"):
            self.refresh()

    def refresh(self) -> None:
        state = self.state
        if state is None:
            return
        ai_on = state.ctx.ai() is not None
        n = len(state.session.candidates)
        self.summary.setText(
            f"Analyze probes every file, picks the main feature, proposes excluding junk and "
            f"duplicates, matches extras by runtime against the {n} listed candidates, and asks "
            f"the AI server about the rest. AI is {'on' if ai_on else 'off (manual naming)'}.")
        running = state.job_status is not None
        self.run_btn.setEnabled(not running)
        self.run_btn.setText("Analyze again" if state.session.proposals else "Analyze")
        self.cancel_btn.setEnabled(running)
        done, total = state.job_progress
        self.bar.setRange(0, total or (0 if running else 1))
        self.bar.setValue(done if total else (0 if running else 1))
        self.bar.setFormat(state.job_status or ("Done" if state.session.proposals else "Not run"))
        self.warning.setText(getattr(state, "analyze_warning", None) or "")
        files = state.session.files
        self.table.setRowCount(len(files))
        for i, f in enumerate(files):
            prop = state.session.proposals.get(f.path)
            text = state.file_status.get(f.path) or (_describe(prop) if prop else "Waiting")
            self.table.setItem(i, 0, QTableWidgetItem(Path(f.path).name))
            self.table.setItem(i, 1, QTableWidgetItem(text))

    def run(self) -> None:
        if self.state is None:
            return
        self.state.file_status.clear()
        self.job = start_analyze(self.state, self)

    def cancel(self) -> None:
        if self.state is not None:
            self.state.ctx.jobs.cancel_movie(self.state.id)


def _describe(p) -> str:
    if p.role == "main":
        return "Main feature"
    if p.role == "skip":
        return f"Exclude: {p.reason}"
    return f"{p.category}: {p.title} ({p.source}, {p.confidence:.2f})"
