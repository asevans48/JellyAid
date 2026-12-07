"""Step 6, Apply: destination preview, checks, copy/move with progress, undo, cleanup."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from disc_extras_namer.core import library
from disc_extras_namer.services import tmdb
from disc_extras_namer.ui.dialogs.mapping import open_mapping
from disc_extras_namer.ui.dialogs.player import release_player
from disc_extras_namer.ui.dialogs.remove_movie import RemoveMovieDialog
from disc_extras_namer.ui.workers import on_ui
from disc_extras_namer.utils.text import format_size
from disc_extras_namer.workflow import transfer
from disc_extras_namer.workflow.jobs import Job, JobError

STATE_TEXT = {"new": "", "already_present": "already in library – skipped",
              "renamed": "renamed: a different file has this name", "conflict": "CONFLICT"}


def image_lookup(ctx):
    client = ctx.tmdb()
    return lambda path, size: (client.cached_image(path, size) if client
                               else tmdb.cached_image(path, size))


class ApplyPage(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = None
        self.plan: transfer.Plan | None = None
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Destination", "Size", "Note"])
        self.tree.setColumnWidth(0, 520)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.errors = QLabel()
        self.errors.setWordWrap(True)
        self.errors.setStyleSheet("color:#b00;font-weight:600")
        self.mode = QComboBox()
        self.mode.addItems(["Copy", "Move (originals go to _processed)"])
        self.apply_btn = QPushButton("Check mapping and apply…")
        self.apply_btn.setToolTip("Opens the mapping window: edit folders, names, titles and "
                                  "descriptions, then write the files")
        self.apply_btn.clicked.connect(self.open_mapping)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.cancel)
        self.undo_btn = QPushButton("Undo last run")
        self.undo_btn.clicked.connect(self.undo)
        self.clean_btn = QPushButton("Clean up staging…")
        self.clean_btn.clicked.connect(self.clean_up)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        self.bar = QProgressBar()
        top = QVBoxLayout()  # the poster is on the project card above
        top.addWidget(self.info)
        top.addWidget(self.errors)
        row = QHBoxLayout()
        for w in (QLabel("Mode"), self.mode, self.apply_btn, self.cancel_btn, self.undo_btn,
                  self.clean_btn, refresh):
            row.addWidget(w)
        row.addWidget(self.bar, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.tree, 1)
        layout.addLayout(row)

    def bind(self, state) -> None:
        self.state = state
        if state is not None:
            self.mode.setCurrentIndex(0 if state.ctx.settings.transfer_mode == "copy" else 1)
        self.refresh()

    def shown(self) -> None:
        self.refresh()

    def on_changed(self, area: str) -> None:
        if area in ("job", "proposals", "title", "all", "review"):
            self.refresh()

    def refresh(self) -> None:
        state = self.state
        self.tree.clear()
        if state is None:
            return
        root = state.destination_root()
        self.plan = transfer.build(state.session, state.ctx.settings, root, image_lookup(state.ctx))
        check = library.check_plan(self.plan.items, root, self.plan.errors)
        self._fill_tree(root)
        free = format_size(check.free_bytes) if check.free_bytes is not None else "unknown"
        todo = [i for i in self.plan.items if i.state in ("new", "renamed")]
        lines = [f"Library: {root or '(not set: Settings > Library)'}",
                 f"{len(todo)} files to write, {format_size(check.new_bytes)}; free space {free}."]
        if self.plan.unapproved:
            lines.append(f"{self.plan.unapproved} rows are not approved and will not be written.")
        if self.plan.existing:
            lines.append("The movie folder already exists; only new files are added.")
        self.info.setText("\n".join(lines))
        self.errors.setText("\n".join(check.errors))
        running = state.job_status is not None
        self.apply_btn.setEnabled(not running and not check.errors and bool(todo))
        self.cancel_btn.setEnabled(running)
        self.undo_btn.setEnabled(not running and transfer.last_undoable(state.session) is not None)
        self.clean_btn.setEnabled(not running)
        done, total = state.job_progress
        self.bar.setRange(0, max(1, total))
        self.bar.setValue(done if total else 0)
        self.bar.setFormat(state.job_status or "")

    def _fill_tree(self, root: str) -> None:
        movie_dir = Path(self.plan.movie_dir)
        top = QTreeWidgetItem([str(movie_dir), "", ""])
        self.tree.addTopLevelItem(top)
        folders: dict[str, QTreeWidgetItem] = {"": top}
        planned = set()
        def folder(parts: tuple[str, ...]) -> QTreeWidgetItem:
            """Nested folders, e.g. Season 02/featurettes (decision 62)."""
            key = "/".join(parts).casefold()
            if key not in folders:
                folders[key] = QTreeWidgetItem(folder(parts[:-1]), [parts[-1] + "/", "", ""])
            return folders[key]

        for item in self.plan.items:
            rel = Path(item.destination).relative_to(movie_dir)
            planned.add(rel.as_posix().casefold())
            node = QTreeWidgetItem(folder(rel.parts[:-1]), [rel.name, format_size(item.size),
                                                            STATE_TEXT[item.state]])
            if item.state == "conflict":
                node.setForeground(2, Qt.GlobalColor.red)
        for rel, size in sorted(self.plan.existing.items()):
            if rel not in planned:
                parts = tuple(rel.split("/"))
                QTreeWidgetItem(folder(parts[:-1]), [parts[-1], format_size(size),
                                                     "already there (kept)"])
        self.tree.expandAll()

    def open_mapping(self) -> None:
        """Decision 59: files are only written from the mapping window."""
        if self.state is None:
            return
        action = open_mapping(self.state, image_lookup(self.state.ctx), self)
        self.refresh()
        if action == "apply" and self.apply_btn.isEnabled():
            self.apply()

    def apply(self) -> None:
        state = self.state
        if state is None or self.plan is None:
            return
        plan, mode = self.plan, "copy" if self.mode.currentIndex() == 0 else "move"
        snapshot = state.session.model_copy(deep=True)
        release_player(self)

        def run(cancel):
            def progress(done, total, name):
                on_ui(lambda: state.set_job(f"Applying: {name}", done, total))
            return transfer.apply(snapshot, plan, state.id, mode, str(state.staging), progress, cancel)

        def finish(_job, result):
            def merge():
                report, record = result
                transfer.merge_apply(state.session, report, record)
                state.set_job(None)
                state.touch("proposals")
                if report.failed:
                    QMessageBox.warning(self, "Some files failed", "\n".join(
                        f"{Path(d).name}: {e}" for d, e in report.failed[:10]) +
                        "\n\nNothing in the library was overwritten. Fix the cause and Apply "
                        "again; files already copied are skipped.")
            on_ui(merge)

        def failed(_job, exc):
            on_ui(lambda: (state.session.log("apply", f"Apply failed: {exc}"), state.set_job(None)))

        def job_state(_job, st):
            if st in ("queued", "running"):
                on_ui(lambda: state.set_job("Queued" if st == "queued" else "Applying…"))
            elif st == "cancelled":
                on_ui(lambda: (state.session.log("apply", "Apply cancelled; unfinished copies "
                                                          "were removed"), state.set_job(None)))

        try:
            state.ctx.jobs.submit(Job("apply", state.id, run, on_state=job_state, on_done=finish,
                                      on_error=failed))
        except JobError as exc:
            QMessageBox.information(self, "Apply", str(exc))

    def cancel(self) -> None:
        if self.state is not None:
            self.state.ctx.jobs.cancel_movie(self.state.id)

    def undo(self) -> None:
        state = self.state
        record = transfer.last_undoable(state.session) if state else None
        if record is None:
            return
        answer = QMessageBox.question(
            self, "Undo last run",
            f"Remove the {record.files} files written by the run of "
            f"{record.time[:16].replace('T', ' ')}"
            + (" and move the originals back from _processed" if record.mode == "move" else "")
            + "? Files changed since then are kept.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        report = transfer.undo_last(state.session)
        state.touch("proposals")
        if report and (report.errors or report.kept):
            QMessageBox.information(self, "Undo", "\n".join(
                [f"Kept (changed since): {k}" for k in report.kept] + report.errors))

    def clean_up(self) -> None:
        state = self.state
        if state is None:
            return
        dialog = RemoveMovieDialog(state, self, remove_from_project=False)
        if dialog.exec():
            state.session.log("cleanup", dialog.result_message)
            if state.staging.is_dir():
                state.touch("files")
            QMessageBox.information(self, "Clean up staging", dialog.result_message)
