"""Extras step table: parsed (editable) and TMDB (read-only) candidates."""
from __future__ import annotations

import re

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QFont

from disc_extras_namer.core.models import Candidate
from disc_extras_namer.utils.text import format_duration

COLUMNS = ("#", "Title", "Runtime", "Source")


def parse_runtime(text: str) -> tuple[float | None, str]:
    """'7:05', '1:12:44', '2 min', '' -> (seconds or None, precision)."""
    text = text.strip().lower()
    if not text:
        return None, "s"
    if m := re.fullmatch(r"(\d+):(\d{2})(?::(\d{2}))?", text):
        a, b, c = m.groups()
        return (float(int(a) * 3600 + int(b) * 60 + int(c)) if c else float(int(a) * 60 + int(b))), "s"
    if m := re.fullmatch(r"(\d+)\s*(?:m|min|mins|minutes?)?", text):
        return float(int(m.group(1)) * 60), "min"
    raise ValueError(text)


class CandidateTableModel(QAbstractTableModel):
    edited = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = None

    def bind(self, state) -> None:
        self.beginResetModel()
        self.state = state
        self.endResetModel()

    def refresh(self) -> None:
        self.beginResetModel()
        self.endResetModel()

    def _rows(self) -> list[Candidate]:
        return self.state.session.candidates if self.state else []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows())

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return COLUMNS[section]
        return None

    def flags(self, index):
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.isValid() and index.column() in (1, 2) and self._rows()[index.row()].source == "pasted":
            base |= Qt.ItemFlag.ItemIsEditable
        return base

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        c = self._rows()[index.row()]
        col = index.column()
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            if col == 0:
                return str(index.row() + 1)
            if col == 1:
                return c.title
            if col == 2:
                if c.runtime_seconds is None:
                    return ""
                if c.precision == "min":
                    return f"{int(c.runtime_seconds // 60)} min"
                return format_duration(c.runtime_seconds)
            if col == 3:
                return "TMDB (title only)" if c.source == "tmdb" else "Pasted"
        if c.source == "tmdb":
            if role == Qt.ItemDataRole.ForegroundRole:
                return QColor("#777")
            if role == Qt.ItemDataRole.FontRole:
                f = QFont()
                f.setItalic(True)
                return f
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.EditRole or not index.isValid():
            return False
        c = self._rows()[index.row()]
        if index.column() == 1:
            if not str(value).strip():
                return False
            c.title = str(value).strip()
        elif index.column() == 2:
            try:
                c.runtime_seconds, c.precision = parse_runtime(str(value))
            except ValueError:
                return False
        else:
            return False
        self.dataChanged.emit(index, index)
        self.edited.emit()
        return True

    def insert_pasted(self, row: int) -> None:
        cands = self._rows()
        pasted = sum(1 for c in cands if c.source == "pasted")
        row = min(row, pasted)
        self.beginInsertRows(QModelIndex(), row, row)
        cands.insert(row, Candidate(title="New extra", source="pasted"))
        self.endInsertRows()
        self.edited.emit()

    def remove_rows(self, rows: list[int]) -> None:
        cands = self._rows()
        for row in sorted(set(rows), reverse=True):
            if 0 <= row < len(cands) and cands[row].source == "pasted":
                self.beginRemoveRows(QModelIndex(), row, row)
                cands.pop(row)
                self.endRemoveRows()
        self.edited.emit()
