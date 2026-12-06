"""Step 3, Extras list: paste from DVDCompare/Blu-ray.com, then fix the parsed table."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit, QPushButton, QSplitter, QTableView,
    QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt

from disc_extras_namer.core.extras_parser import parse_extras
from disc_extras_namer.ui.models.candidate_table import CandidateTableModel


class ExtrasPage(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = None
        self.paste = QPlainTextEdit()
        self.paste.setPlaceholderText(
            "Paste extras list here, one per line, for example:\n"
            "The Beast Within: Making Alien (1:12:44)\nDeleted scenes (7:05)\nTrailer - 2 min")
        parse = QPushButton("Parse list")
        parse.clicked.connect(self.parse)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(QLabel("Paste extras list"))
        lv.addWidget(self.paste, 1)
        lv.addWidget(parse)
        self.model = CandidateTableModel(self)
        self.model.edited.connect(self._edited)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        add = QPushButton("Add row")
        add.clicked.connect(self._add)
        delete = QPushButton("Delete selected")
        delete.clicked.connect(self._delete)
        self.note = QLabel()
        self.note.setWordWrap(True)
        buttons = QHBoxLayout()
        buttons.addWidget(add)
        buttons.addWidget(delete)
        buttons.addStretch()
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(QLabel("Candidates (double-click to edit; grey rows come from TMDB and are "
                            "used for names only, never matched by runtime)"))
        rv.addWidget(self.table, 1)
        rv.addLayout(buttons)
        rv.addWidget(self.note)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([350, 550])
        QVBoxLayout(self).addWidget(split)

    def bind(self, state) -> None:
        self.state = state
        self.model.bind(state)
        self.note.setText("")
        if state is not None:
            self.paste.setPlainText(state.session.extras_text)

    def parse(self) -> None:
        state = self.state
        if state is None:
            return
        text = self.paste.toPlainText()
        parsed = parse_extras(text)
        tmdb_rows = [c for c in state.session.candidates if c.source == "tmdb"]
        state.session.extras_text = text
        state.session.candidates = parsed + tmdb_rows
        state.session.log("extras", f"Parsed {len(parsed)} extras from the pasted list "
                                    f"({sum(1 for c in parsed if c.runtime_seconds)} with runtimes)")
        self.model.refresh()
        self._edited()

    def _edited(self) -> None:
        if self.state is None:
            return
        if self.state.session.proposals:
            self.note.setText("The list changed after Analyze. Run Analyze again to use it.")
        self.state.touch("candidates")

    def _add(self) -> None:
        row = self.table.currentIndex().row()
        self.model.insert_pasted(row + 1 if row >= 0 else len(self.model._rows()))

    def _delete(self) -> None:
        rows = [i.row() for i in self.table.selectionModel().selectedRows()]
        self.model.remove_rows(rows)
