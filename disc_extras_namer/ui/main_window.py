"""Main window: sidebar of movies on the left, the selected movie's workspace on the right."""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QDialog, QMainWindow, QMessageBox, QSplitter

from disc_extras_namer.core import session as session_io
from disc_extras_namer.core.models import ProjectEntry, Session
from disc_extras_namer.ui.dialogs.about import show_about
from disc_extras_namer.ui.dialogs.add_movie import AddMovieDialog
from disc_extras_namer.ui.dialogs.read_disc import ReadDiscDialog
from disc_extras_namer.ui.dialogs.remove_movie import RemoveMovieDialog
from disc_extras_namer.ui.dialogs.settings import SettingsDialog
from disc_extras_namer.ui.movie_state import AppContext, MovieState
from disc_extras_namer.ui.sidebar import Sidebar
from disc_extras_namer.ui.workspace import Workspace

log = logging.getLogger(__name__)


def load_state(ctx: AppContext, entry: ProjectEntry) -> MovieState:
    session = session_io.load_session(entry.staging_folder) or Session(
        destination_root=entry.destination_root)
    return MovieState(ctx, entry, session)


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("Disc Extras Namer")
        self.resize(1280, 800)
        self.sidebar = Sidebar()
        self.workspace = Workspace()
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.sidebar)
        split.addWidget(self.workspace)
        split.setStretchFactor(1, 1)
        split.setSizes([280, 1000])
        self.setCentralWidget(split)
        self.sidebar.selected.connect(self.workspace.bind)
        self.sidebar.add_clicked.connect(self.add_movie)
        self.sidebar.remove_clicked.connect(self.remove_movie)
        ctx.status_message.connect(lambda text: self.statusBar().showMessage(text, 15000))
        self.workspace.source.read_disc_clicked.connect(self.read_disc)
        self.workspace.source.set_disc_available(bool(ctx.disc_readers))
        self._menus()
        self.states = [load_state(ctx, e) for e in ctx.registry.entries]
        self.sidebar.model.set_states(self.states)
        if self.states:
            self.sidebar.select(self.states[0])
        self.statusBar().showMessage("Ready")

    def _menus(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        for text, slot, key in (("&Add movie…", self.add_movie, QKeySequence.StandardKey.New),
                                ("&Settings…", self.open_settings, QKeySequence.StandardKey.Preferences),
                                ("&Quit", self.close, QKeySequence.StandardKey.Quit)):
            action = QAction(text, self)
            action.setShortcut(key)
            action.triggered.connect(slot)
            file_menu.addAction(action)
        help_menu = self.menuBar().addMenu("&Help")
        about = QAction("&About", self)
        about.triggered.connect(lambda: show_about(self))
        help_menu.addAction(about)

    def open_settings(self) -> None:
        dialog = SettingsDialog(self.ctx.settings, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            dialog.save_secrets()
            self.ctx.save_settings(dialog.result_settings())
            self.ctx.refresh_disc_readers()
            self.workspace.source.set_disc_available(bool(self.ctx.disc_readers))
            for state in self.states:
                state.changed.emit("title")  # folder names depend on settings

    def read_disc(self) -> ReadDiscDialog | None:
        state = self.workspace.state
        if state is None:
            return None
        dialog = ReadDiscDialog(state, self)
        dialog.show()  # modeless: reading can go on while other movies are worked on
        self._read_dialogs = [d for d in getattr(self, "_read_dialogs", []) if d.isVisible()]
        self._read_dialogs.append(dialog)
        return dialog

    def add_movie(self) -> MovieState | None:
        dialog = AddMovieDialog(self.ctx.registry, self.ctx.settings.library_root, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        staging, library = dialog.values()
        return self.add_movie_folder(staging, library)

    def add_movie_folder(self, staging: str, library: str) -> MovieState:
        entry = self.ctx.registry.add(staging, library)
        state = load_state(self.ctx, entry)
        if state.session.movie:
            state.session.destination_root = state.session.destination_root or library
            state.session.log("project", "Added to the project; saved work resumed")
        else:
            state.session.destination_root = library
            state.session.log("project", "Added to the project")
        self.states.append(state)
        self.sidebar.model.add(state)
        self.sidebar.select(state)
        state.save_now()
        return state

    def remove_movie(self, state: MovieState | None) -> None:
        if state is None:
            return
        dialog = RemoveMovieDialog(state, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.forget(state)
        QMessageBox.information(self, "Removed from project", dialog.result_message)

    def forget(self, state: MovieState) -> None:
        if state.job_status and self.ctx.jobs:
            self.ctx.jobs.cancel_movie(state.id)
        state.dispose()
        self.ctx.registry.remove(state.id)
        self.sidebar.model.remove(state)
        self.states.remove(state)
        if self.workspace.state is state:
            self.workspace.bind(None)
        if self.states:
            self.sidebar.select(self.states[0])

    def closeEvent(self, event) -> None:
        if self.ctx.jobs and self.ctx.jobs.busy():
            answer = QMessageBox.question(
                self, "Work in progress",
                "Some jobs are still running. Cancel them and quit? Finished files are kept and "
                "unfinished copies are removed.")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.ctx.jobs.cancel_all()
            self.ctx.jobs.wait(30)
        for state in self.states:
            state.save_now()
        event.accept()
