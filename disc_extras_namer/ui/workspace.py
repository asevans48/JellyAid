"""One workspace widget re-bound to the selected MovieState (decision 21)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel, QListWidget, QSplitter, QStackedWidget, QVBoxLayout, QWidget,
)

from disc_extras_namer.ui.pages.analyze import AnalyzePage
from disc_extras_namer.ui.pages.apply import ApplyPage
from disc_extras_namer.ui.pages.extras import ExtrasPage
from disc_extras_namer.ui.pages.movie import MoviePage
from disc_extras_namer.ui.pages.review import ReviewPage
from disc_extras_namer.ui.pages.source import SourcePage
from disc_extras_namer.ui.project_card import ProjectCard
from disc_extras_namer.ui.step_bar import StepBar

ACTIVITY_LIMIT = 200


def reachable_steps(state) -> list[bool]:
    s = state.session
    has_files = bool(s.files)  # a TV-looking disc gets a hint on Source, not a block
    has_movie = has_files and bool(s.effective_title())
    analysed = has_movie and bool(s.proposals)
    return [True, has_files, has_movie, has_movie, analysed, analysed]


class Workspace(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = None
        self.steps = StepBar()
        self.steps.step_clicked.connect(self.go)
        self.header = ProjectCard()
        self.header.edit_project.connect(self._edit_project)
        self.header.reset_title.connect(self._reset_title)
        self.source = SourcePage()
        self.movie = MoviePage()
        self.extras = ExtrasPage()
        self.analyze = AnalyzePage()
        self.review = ReviewPage()
        self.apply = ApplyPage()
        self.pages = [self.source, self.movie, self.extras, self.analyze, self.review, self.apply]
        self.stack = QStackedWidget()
        for page in self.pages:
            self.stack.addWidget(page)
        self.activity = QListWidget()
        self.activity.setAlternatingRowColors(True)
        activity_box = QWidget()
        av = QVBoxLayout(activity_box)
        av.setContentsMargins(0, 0, 0, 0)
        av.addWidget(QLabel("Activity"))
        av.addWidget(self.activity)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.stack)
        split.addWidget(activity_box)
        split.setSizes([600, 120])
        self.empty = QLabel("Add a movie to get started: click “Add movie…” and choose the folder "
                            "you ripped (or will rip) the disc into.")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(self.empty)
        layout.addWidget(self.steps)
        layout.addWidget(self.header)
        layout.addWidget(split, 1)
        self._body = [self.steps, self.header, split]
        self.bind(None)

    def bind(self, state) -> None:
        if self.state is not None:
            try:
                self.state.changed.disconnect(self._on_changed)
            except (RuntimeError, TypeError):
                pass
        self.state = state
        self.empty.setVisible(state is None)
        for w in self._body:
            w.setVisible(state is not None)
        for page in self.pages:
            page.bind(state)
        if state is None:
            return
        state.changed.connect(self._on_changed)
        self._refresh_chrome()
        self.go(min(state.session.step, self._last_reachable()))

    def _last_reachable(self) -> int:
        reach = reachable_steps(self.state)
        return max(i for i, ok in enumerate(reach) if ok)

    def go(self, index: int) -> None:
        if self.state is None:
            return
        if not reachable_steps(self.state)[index]:
            index = self._last_reachable()
        self.stack.setCurrentIndex(index)
        self.steps.set_current(index)
        self.header.setVisible(index >= 1)
        if self.state.session.step != index:
            self.state.session.step = index
            self.state.touch("step")
        page = self.pages[index]
        if hasattr(page, "shown"):
            page.shown()

    def _on_changed(self, area: str) -> None:
        if area in ("files", "all"):
            self.source.model.refresh()
        if area in ("movie", "all", "candidates"):
            self.extras.model.refresh()
        for page in self.pages:
            if hasattr(page, "on_changed"):
                page.on_changed(area)
        self._refresh_chrome()

    def _refresh_chrome(self) -> None:
        state = self.state
        if state is None:
            return
        self.steps.set_reachable(reachable_steps(state))
        self.header.show_project(state)
        self.activity.clear()
        for entry in reversed(state.session.activity[-ACTIVITY_LIMIT:]):
            self.activity.addItem(f"{entry.time.replace('T', ' ')[:19]}  {entry.message}")

    def _edit_project(self, title: str, year, overview: str, seasons) -> None:
        if self.state and title:
            self.state.set_project(title, year, overview, seasons)

    def _reset_title(self) -> None:
        if self.state:
            self.state.set_title_override(None, None)
