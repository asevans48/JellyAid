"""Sidebar model and delegate: poster, title and year, status, progress bar."""
from __future__ import annotations

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionProgressBar, QApplication

STATE_ROLE = Qt.ItemDataRole.UserRole + 1
ROW_HEIGHT = 64


class MovieListModel(QAbstractListModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.states: list = []
        self._pix: dict[str, QPixmap] = {}

    def set_states(self, states: list) -> None:
        self.beginResetModel()
        self.states = list(states)
        self.endResetModel()
        for s in self.states:
            s.changed.connect(lambda _area, s=s: self._changed(s))

    def add(self, state) -> None:
        self.beginInsertRows(QModelIndex(), len(self.states), len(self.states))
        self.states.append(state)
        self.endInsertRows()
        state.changed.connect(lambda _area, s=state: self._changed(state))

    def remove(self, state) -> None:
        row = self.states.index(state)
        self.beginRemoveRows(QModelIndex(), row, row)
        self.states.pop(row)
        self.endRemoveRows()

    def _changed(self, state) -> None:
        if state in self.states:
            i = self.index(self.states.index(state))
            self.dataChanged.emit(i, i)

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.states)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        s = self.states[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            year = s.session.effective_year()
            return f"{s.display_title()} ({year})" if year else s.display_title()
        if role == Qt.ItemDataRole.ToolTipRole:
            return s.entry.staging_folder
        if role == STATE_ROLE:
            return s
        return None

    def poster(self, path: str | None) -> QPixmap | None:
        if not path:
            return None
        if path not in self._pix:
            pix = QPixmap(path)
            self._pix[path] = pix.scaledToHeight(ROW_HEIGHT - 8, Qt.TransformationMode.SmoothTransformation) \
                if not pix.isNull() else pix
        pix = self._pix[path]
        return None if pix.isNull() else pix


class MovieDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index) -> QSize:
        return QSize(240, ROW_HEIGHT)

    def paint(self, painter: QPainter, option, index) -> None:
        state = index.data(STATE_ROLE)
        model = index.model()
        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight())
            text_color = option.palette.highlightedText().color()
        else:
            text_color = option.palette.text().color()
        r = option.rect.adjusted(4, 4, -4, -4)
        thumb = QRect(r.left(), r.top(), int(r.height() * 2 / 3), r.height())
        pix = model.poster(state.entry.poster_file)
        if pix:
            painter.drawPixmap(thumb.topLeft(), pix)
        else:
            painter.fillRect(thumb, QColor("#444"))
        text_left = thumb.right() + 8
        painter.setPen(text_color)
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        title_rect = QRect(text_left, r.top(), r.right() - text_left, 20)
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(index.data(), Qt.TextElideMode.ElideRight,
                                                          title_rect.width()))
        font.setBold(False)
        painter.setFont(font)
        status_rect = QRect(text_left, r.top() + 20, r.right() - text_left, 18)
        painter.drawText(status_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         state.status())
        done, total = state.job_progress
        if state.job_status and total:
            bar = QStyleOptionProgressBar()
            bar.rect = QRect(text_left, r.bottom() - 12, r.right() - text_left, 10)
            bar.minimum, bar.maximum, bar.progress = 0, total, done
            QApplication.style().drawControl(QStyle.ControlElement.CE_ProgressBar, bar, painter)
        painter.restore()
