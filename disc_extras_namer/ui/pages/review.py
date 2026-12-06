"""Step 5, Review: edit, exclude and approve each proposal. Saved after every change."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
    QTableView,
    QVBoxLayout, QWidget,
)

from disc_extras_namer.core.models import CATEGORIES
from disc_extras_namer.core.naming import VERSION_PRESETS
from disc_extras_namer.ui.dialogs.image_viewer import ImageViewer
from disc_extras_namer.ui.dialogs.player import show_player
from disc_extras_namer.ui.dialogs.split import start_split
from disc_extras_namer.ui.models.delegates import ComboDelegate, ThumbDelegate
from disc_extras_namer.ui.models.review_table import (
    C_CAT, C_FILE, C_FRAMES, C_NAME, C_REASON, C_ROLE, C_TITLE, C_VERSION,
    ROLE_LABELS, THUMBS_ROLE, ReviewTableModel,
)


class ReviewPage(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = None
        self.model = ReviewTableModel(self)
        self.model.edited.connect(self._edited)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked |
                                   QAbstractItemView.EditTrigger.SelectedClicked |
                                   QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(56)
        self.table.setItemDelegateForColumn(C_FRAMES, ThumbDelegate(THUMBS_ROLE, self.table))
        self.table.setItemDelegateForColumn(C_ROLE, ComboDelegate(self._role_options,
                                                                  parent=self.table))
        self.table.setItemDelegateForColumn(C_CAT, ComboDelegate(
            lambda: list(CATEGORIES), parent=self.table,
            plain=lambda index: self.model.prop(index.row()).role == "episode"))
        self.table.setItemDelegateForColumn(C_VERSION, ComboDelegate(lambda: list(VERSION_PRESETS),
                                                                     editable=True, parent=self.table))
        self.table.clicked.connect(self._clicked)
        self.table.doubleClicked.connect(
            lambda index: self.play(index.row()) if index.column() == C_FILE else None)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for col, width in ((C_FRAMES, 270), (C_FILE, 110), (C_TITLE, 240), (C_NAME, 260),
                           (C_REASON, 260), (C_CAT, 130), (C_ROLE, 110)):
            self.table.setColumnWidth(col, width)
        self.only_review = QCheckBox("Show only rows that need review")
        self.only_review.toggled.connect(self._filter)
        green = QPushButton("Approve all green")
        green.clicked.connect(self.approve_green)
        play = QPushButton("Play")
        play.setToolTip("Play the selected file in the built-in player (or double-click its name)")
        play.clicked.connect(lambda: self.play())
        up = QPushButton("Move up in series")
        up.clicked.connect(lambda: self._move(-1))
        down = QPushButton("Move down in series")
        down.clicked.connect(lambda: self._move(1))
        self.split_btn = QPushButton("Split episodes…")
        self.split_btn.setToolTip("Cut a file that holds several episodes at chapters (MKVToolNix)")
        self.split_btn.clicked.connect(self.split)
        self.summary = QLabel()
        bar = QHBoxLayout()
        for w in (green, play, up, down, self.split_btn, self.only_review):
            bar.addWidget(w)
        bar.addStretch()
        bar.addWidget(self.summary)
        hint = QLabel("Double-click a cell to edit. “Use as” switches between Main feature (or "
                      "Episode for a TV show), Extra and Excluded. For an episode, type its code "
                      "in Category / Episode (S01E03, or S01E01-E02 for a file holding two). "
                      "Several versions need a version label each (Widescreen, Extended Cut…). "
                      "Click the frames to enlarge them.")
        hint.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(hint)
        layout.addWidget(self.table, 1)

    def bind(self, state) -> None:
        self.state = state
        self.model.bind(state)
        self._summary()

    def _role_options(self) -> list[str]:
        tv = self.state is not None and self.state.session.kind == "tv"
        return [label for key, label in ROLE_LABELS.items()
                if key != ("main" if tv else "episode")]

    def split(self):
        row = self._current_row()
        if self.state is None or row < 0:
            QMessageBox.information(self, "Split episodes", "Select the file to split first.")
            return None
        return start_split(self.state, self.model.rows[row], self)

    def on_changed(self, area: str) -> None:
        if area in ("proposals", "title", "all", "files") and not self.table.state() == \
                QAbstractItemView.State.EditingState:
            self.model.refresh()
            self._summary()

    def shown(self) -> None:
        self.model.refresh()
        self._summary()

    def _edited(self) -> None:
        if self.state is None:
            return
        self.model.refresh()
        self._summary()
        self.state.touch("review")

    def _summary(self) -> None:
        self.split_btn.setVisible(bool(self.state and self.state.session.kind == "tv"))
        if self.state is None:
            return
        props = [p for p in self.state.session.proposals.values() if p.role != "skip"]
        approved = sum(1 for p in props if p.approved)
        excluded = sum(1 for p in self.state.session.proposals.values() if p.role == "skip")
        self.summary.setText(f"{approved} of {len(props)} approved · {excluded} excluded")

    def _filter(self, on: bool) -> None:
        self.model.only_review = on
        self.model.refresh()

    def approve_green(self) -> None:
        if self.state is None:
            return
        for p in self.state.session.proposals.values():
            if p.role != "skip" and p.confidence >= 0.8 and p.status not in ("ai_failed",):
                p.approved = True
        self._edited()

    def _current_row(self) -> int:
        index = self.table.currentIndex()
        return index.row() if index.isValid() else -1

    def play(self, row: int | None = None):
        """Built-in player; the title shows each file's library name, Next steps down the table."""
        if row is None:
            row = max(self._current_row(), 0)
        if not self.model.rows:
            return None
        return show_player(self, self.model.rows, row, dict(self.model.names))

    def _move(self, delta: int) -> None:
        row = self._current_row()
        if row >= 0 and self.model.prop(row).role == "extra":
            path = self.model.rows[row]
            self.model.move_in_series(row, delta)
            if path in self.model.rows:
                self.table.selectRow(self.model.rows.index(path))

    def _clicked(self, index) -> None:
        if index.column() == C_FRAMES:
            thumbs = index.data(THUMBS_ROLE) or []
            if thumbs:
                ImageViewer(thumbs, 0, Path(self.model.rows[index.row()]).name, self).exec()
