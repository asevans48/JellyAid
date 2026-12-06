"""Source step table: one row per video file in the staging folder."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from disc_extras_namer.utils.text import format_duration, format_size

COLUMNS = ("File", "Size", "Duration", "Picture", "Audio", "Subs", "Chapters", "Status")


class FileTableModel(QAbstractTableModel):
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

    def _files(self):
        return self.state.session.files if self.state else []

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._files())

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return COLUMNS[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        f = self._files()[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.ToolTipRole:
            return f.path
        if role == Qt.ItemDataRole.TextAlignmentRole and col in (1, 2, 5, 6):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        p = f.probe
        if col == 0:
            return str(Path(f.path).relative_to(self.state.staging)) \
                if Path(f.path).is_relative_to(self.state.staging) else Path(f.path).name
        if col == 1:
            return format_size(f.size)
        if col == 2:
            return format_duration(p.duration) if p else ""
        if col == 3:
            if not p or not p.width:
                return ""
            aspect = p.display_aspect
            return f"{p.width}×{p.height}" + (f" ({aspect:.2f}:1)" if aspect else "")
        if col == 4:
            return ", ".join(p.audio_languages) if p else ""
        if col == 5:
            return str(p.subtitle_count) if p else ""
        if col == 6:
            return str(p.chapter_count) if p else ""
        if col == 7:
            return self.state.file_status.get(f.path) or ("Probed" if p else "Waiting")
        return None
