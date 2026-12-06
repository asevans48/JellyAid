"""Step 1, Source: the staging folder's video files, watched and probed in the background."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableView, QVBoxLayout, QWidget,
)

from disc_extras_namer.core import matching, staging
from disc_extras_namer.core.models import MediaFile
from disc_extras_namer.services import media
from disc_extras_namer.ui.dialogs.player import show_player
from disc_extras_namer.ui.models.file_table import FileTableModel
from disc_extras_namer.ui.workers import run_in_background

TV_MESSAGE = ("This disc looks like a TV season (several titles of similar episode length and no "
              "feature-length title). On the Title step, choose “TV show or miniseries”.")


def is_tv_season(session) -> bool:
    """A TV-looking disc still set up as a movie (section 3d: the user switches it to TV)."""
    if session.kind == "tv":
        return False
    durations = [f.probe.duration for f in session.files if f.probe and f.probe.duration]
    return matching.looks_like_tv_season(durations)


class SourcePage(QWidget):
    read_disc_clicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = None
        self.tracker = staging.GrowthTracker(5.0)
        self._probing: set[str] = set()
        self.folder = QLabel()
        self.folder.setWordWrap(True)
        open_btn = QPushButton("Open folder")
        open_btn.clicked.connect(self._open_folder)
        self.play_btn = QPushButton("Play")
        self.play_btn.setToolTip("Play the selected file in the built-in player (or double-click a row)")
        self.play_btn.clicked.connect(lambda: self.play())
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.rescan)
        self.read_btn = QPushButton("Read disc…")
        self.read_btn.clicked.connect(self.read_disc_clicked)
        self.read_btn.setVisible(False)
        top = QHBoxLayout()
        top.addWidget(self.folder, 1)
        top.addWidget(self.read_btn)
        top.addWidget(self.play_btn)
        top.addWidget(open_btn)
        top.addWidget(refresh)
        self.hint = QLabel("Rip the disc into this folder (with the MakeMKV application or Read "
                           "disc). New files appear here automatically.")
        self.hint.setWordWrap(True)
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        self.warning.setStyleSheet("color:#b00;font-weight:600")
        self.model = FileTableModel(self)
        self.table = QTableView()
        self.table.doubleClicked.connect(lambda index: self.play(index.row()))
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.hint)
        layout.addWidget(self.warning)
        layout.addWidget(self.table, 1)
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(lambda _p: self.rescan())
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.rescan)

    def bind(self, state) -> None:
        self.state = state
        self.model.bind(state)
        if self.watcher.directories():
            self.watcher.removePaths(self.watcher.directories())
        if state is None:
            self.timer.stop()
            return
        self.folder.setText(f"Staging folder: {state.entry.staging_folder}")
        if state.staging.is_dir():
            self.watcher.addPath(str(state.staging))
        self.rescan()

    def set_disc_available(self, available: bool) -> None:
        self.read_btn.setVisible(available)

    def play(self, row: int | None = None):
        """Open the built-in player on a file; Previous/Next step through the whole folder."""
        if self.state is None or not self.state.session.files:
            return None
        if row is None:
            index = self.table.currentIndex()
            row = index.row() if index.isValid() else 0
        files = [f.path for f in self.state.session.files]
        return show_player(self, files, row)

    def _open_folder(self) -> None:
        if self.state:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.state.staging)))

    def rescan(self) -> None:
        state = self.state
        if state is None:
            return
        if not state.staging.is_dir():
            self.warning.setText("The staging folder no longer exists.")
            return
        now = time.monotonic()
        listed = staging.list_videos(state.staging)
        old = {f.path: f for f in state.session.files}
        files, unstable, to_probe = [], False, []
        for path, size, mtime in listed:
            f = old.get(path)
            if f is None or f.size != size or abs(f.mtime - mtime) > 1e-6:
                f = MediaFile(path=path, size=size, mtime=mtime)
            stable = self.tracker.observe(path, size, now, age=time.time() - mtime)
            if not stable:
                unstable = True
                state.file_status[path] = "Still copying…"
            elif f.probe is None and path not in self._probing:
                to_probe.append(path)
            elif state.file_status.get(path) == "Still copying…":
                state.file_status.pop(path, None)
            files.append(f)
        listed_paths = {p for p, _s, _m in listed}
        for path, f in old.items():  # keep files moved to _processed that were applied
            if path not in listed_paths:
                prop = state.session.proposals.get(path)
                if prop and prop.applied_name:
                    files.append(f)
        changed = [f.path for f in files] != [f.path for f in state.session.files] or any(
            old.get(f.path) is not f for f in files)
        state.session.files = files
        if to_probe:
            self._probe(state, to_probe)
        if unstable or to_probe or self._probing:
            self.timer.start()
        else:
            self.timer.stop()
        self._update_warning()
        if changed:
            state.touch("files")
        else:
            self.model.refresh()

    def _probe(self, state, paths: list[str]) -> None:
        self._probing.update(paths)
        for p in paths:
            state.file_status[p] = "Probing…"
        runner = state.ctx.runner

        def work(_ctx):
            def one(path):
                try:
                    return path, media.probe(path, runner), None
                except Exception as exc:  # report per file
                    return path, None, str(exc)
            with ThreadPoolExecutor(max_workers=3) as pool:
                return list(pool.map(one, paths))

        def done(results):
            self._probing.difference_update(paths)
            by_path = {f.path: f for f in state.session.files}
            for path, info, error in results:
                f = by_path.get(path)
                if f is None:
                    continue
                if info is not None:
                    f.probe = info
                    state.file_status.pop(path, None)
                else:
                    state.file_status[path] = f"Probe failed: {error}"
            state.touch("files")
            if state is self.state:
                self._update_warning()

        def failed(exc):
            self._probing.difference_update(paths)
            for p in paths:
                state.file_status[p] = f"Probe failed: {exc}"
            state.touch("files")

        run_in_background(work, on_result=done, on_error=failed)

    def _update_warning(self) -> None:
        state = self.state
        if state is None:
            return
        if is_tv_season(state.session):
            self.warning.setText(TV_MESSAGE)
        elif not state.session.files:
            self.warning.setText("No video files (.mkv, .m2ts, .vob) in this folder yet.")
        else:
            self.warning.setText("")
        self.hint.setVisible(not state.session.files)
