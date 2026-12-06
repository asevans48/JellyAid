"""Split a file that holds several episodes at chapters (decision 50), through the job queue."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QListWidget, QListWidgetItem, QMessageBox, QVBoxLayout,
)

from disc_extras_namer.core.models import MediaFile
from disc_extras_namer.services import mkvmerge
from disc_extras_namer.utils.text import format_duration
from disc_extras_namer.workflow import tv
from disc_extras_namer.workflow.jobs import Job, JobError
from disc_extras_namer.ui.dialogs.player import release_player
from disc_extras_namer.ui.workers import on_ui


class SplitDialog(QDialog):
    """Tick the chapters where a new episode starts. The proposal's suggestion is pre-ticked."""

    def __init__(self, state, path: str, parent=None) -> None:
        super().__init__(parent)
        self.prop = state.session.proposals[path]
        f = next((x for x in state.session.files if x.path == path), None)
        starts = f.probe.chapter_starts if f and f.probe else []
        episodes = (self.prop.episode_end or self.prop.episode or 0) - (self.prop.episode or 0) + 1
        self.episodes = episodes if self.prop.episode_end else 0
        self.setWindowTitle(f"Split {Path(path).name}")
        self.resize(460, 520)
        intro = QLabel(
            f"Tick the chapter where each new episode starts. This file is matched to "
            f"{tv_label(self.prop)}, so {max(self.episodes - 1, 1)} chapter(s) should be ticked. "
            "The streams are copied as they are; the original file stays in staging.")
        intro.setWordWrap(True)
        self.chapters = QListWidget()
        for i, start in enumerate(starts, start=1):
            item = QListWidgetItem(f"Chapter {i}   starts at {format_duration(start)}")
            item.setData(Qt.ItemDataRole.UserRole, i)
            if i == 1:
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            else:
                item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                item.setCheckState(Qt.CheckState.Checked if i in self.prop.split_chapters
                                   else Qt.CheckState.Unchecked)
            self.chapters.addItem(item)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.chapters.itemChanged.connect(self._update)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.buttons.addButton("Split", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.chapters, 1)
        layout.addWidget(self.note)
        layout.addWidget(self.buttons)
        self._update()

    def selected(self) -> list[int]:
        return [self.chapters.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(1, self.chapters.count())
                if self.chapters.item(i).checkState() == Qt.CheckState.Checked]

    def _update(self, _item=None) -> None:
        chosen = self.selected()
        pieces = len(chosen) + 1
        if not chosen:
            self.note.setText("Tick at least one chapter.")
        elif self.episodes and pieces != self.episodes:
            self.note.setText(f"This makes {pieces} files for {self.episodes} episodes; you will "
                              "set the episode numbers of the pieces in Review.")
        else:
            self.note.setText(f"This makes {pieces} files, numbered automatically.")
        self.ok.setEnabled(bool(chosen))


def tv_label(prop) -> str:
    if prop.season is None or prop.episode is None:
        return "no episode yet"
    last = prop.episode_end or prop.episode
    return f"episodes {prop.episode} to {last} of season {prop.season}" if last > prop.episode \
        else f"episode {prop.episode} of season {prop.season}"


def start_split(state, path: str, parent=None, chapters: list[int] | None = None) -> Job | None:
    """Ask for the chapters (unless given), then queue the split. Returns the job."""
    ctx = state.ctx
    f = next((x for x in state.session.files if x.path == path), None)
    if not f or not f.probe or len(f.probe.chapter_starts) < 2:
        QMessageBox.information(parent, "Split episodes",
                                "This file has no chapters to split at.")
        return None
    exe = mkvmerge.find_mkvmerge(ctx.settings.mkvmerge_path)
    if exe is None:
        QMessageBox.information(parent, "Split episodes", mkvmerge.INSTALL_HINT)
        return None
    if chapters is None:
        dialog = SplitDialog(state, path, parent)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        chapters = dialog.selected()
    release_player(parent)
    session, runner = state.session, ctx.runner
    titles = tv.episode_titles(session.movie)

    def progress(done, total, name):
        on_ui(lambda: state.set_job(f"Splitting ({done}%)", done, total))

    def run(cancel):
        rows = tv.run_split(session, path, chapters, exe, runner, titles, progress, cancel)
        files = []
        for piece in rows:
            if piece != path:
                st = os.stat(piece)
                files.append(MediaFile(path=piece, size=st.st_size, mtime=st.st_mtime))
        return rows, files

    def on_done(job, result):
        def merge():
            rows, files = result
            tv.merge_split(session, rows, files)
            state.set_job(None)
            state.touch("files")
        on_ui(merge)

    def on_error(job, exc):
        def show():
            session.log("split", f"Split failed: {exc}")
            state.set_job(None)
            state.touch("proposals")
            QMessageBox.warning(parent, "Split episodes", str(exc))
        on_ui(show)

    def on_state(job, st):
        if st in ("queued", "running"):
            on_ui(lambda: state.set_job("Splitting…" if st == "running" else "Queued"))
        elif st == "cancelled":
            on_ui(lambda: state.set_job(None))

    job = Job("split", state.id, run, on_state=on_state, on_done=on_done, on_error=on_error)
    try:
        return ctx.jobs.submit(job)
    except JobError as exc:
        QMessageBox.information(parent, "Split episodes", str(exc))
        return None
