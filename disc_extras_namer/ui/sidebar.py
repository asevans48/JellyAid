"""Sidebar: the movies in progress, with Add movie and Remove from project."""
from __future__ import annotations

from PySide6.QtCore import QItemSelectionModel, Signal
from PySide6.QtWidgets import QHBoxLayout, QListView, QPushButton, QVBoxLayout, QWidget

from disc_extras_namer.ui.models.movie_list import STATE_ROLE, MovieDelegate, MovieListModel


class Sidebar(QWidget):
    selected = Signal(object)  # MovieState or None
    add_clicked = Signal()
    remove_clicked = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.model = MovieListModel(self)
        self.view = QListView()
        self.view.setModel(self.model)
        self.view.setItemDelegate(MovieDelegate(self.view))
        self.view.setUniformItemSizes(True)
        self.view.selectionModel().currentChanged.connect(self._current_changed)
        add = QPushButton("Add movie…")
        self.remove_btn = QPushButton("Remove from project…")
        add.clicked.connect(self.add_clicked)
        self.remove_btn.clicked.connect(lambda: self.remove_clicked.emit(self.current()))
        self.remove_btn.setEnabled(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view, 1)
        buttons = QHBoxLayout()
        buttons.addWidget(add)
        buttons.addWidget(self.remove_btn)
        layout.addLayout(buttons)
        self.setMinimumWidth(260)

    def current(self):
        index = self.view.currentIndex()
        return index.data(STATE_ROLE) if index.isValid() else None

    def select(self, state) -> None:
        if state in self.model.states:
            index = self.model.index(self.model.states.index(state))
            self.view.selectionModel().setCurrentIndex(
                index, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def _current_changed(self, current, _previous) -> None:
        state = current.data(STATE_ROLE) if current.isValid() else None
        self.remove_btn.setEnabled(state is not None)
        self.selected.emit(state)
