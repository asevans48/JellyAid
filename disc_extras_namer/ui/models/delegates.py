"""Delegates for the Review table: dropdowns and the thumbnail strip."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QComboBox, QStyledItemDelegate

THUMB_H = 48


class ComboDelegate(QStyledItemDelegate):
    """A dropdown; rows for which plain(index) is true get an ordinary text box instead."""

    def __init__(self, options: Callable[[], list[str]], editable: bool = False, parent=None,
                 plain: Callable | None = None) -> None:
        super().__init__(parent)
        self.options, self.editable, self.plain = options, editable, plain

    def createEditor(self, parent, option, index):
        if self.plain is not None and self.plain(index):
            return super().createEditor(parent, option, index)
        combo = QComboBox(parent)
        combo.setEditable(self.editable)
        combo.addItems(self.options())
        return combo

    def setEditorData(self, editor, index):
        if not isinstance(editor, QComboBox):
            return super().setEditorData(editor, index)
        value = index.data(Qt.ItemDataRole.EditRole) or ""
        i = editor.findText(value)
        if i >= 0:
            editor.setCurrentIndex(i)
        elif self.editable:
            editor.setEditText(value)

    def setModelData(self, editor, model, index):
        if not isinstance(editor, QComboBox):
            return super().setModelData(editor, model, index)
        model.setData(index, editor.currentText(), Qt.ItemDataRole.EditRole)


class ThumbDelegate(QStyledItemDelegate):
    """Paints up to three small frames; pixmaps are loaded lazily and cached by path."""

    def __init__(self, role, parent=None) -> None:
        super().__init__(parent)
        self.role = role
        self._cache: dict[str, QPixmap] = {}

    def _pix(self, path: str) -> QPixmap:
        if path not in self._cache:
            pix = QPixmap(path)
            self._cache[path] = pix.scaledToHeight(THUMB_H, Qt.TransformationMode.SmoothTransformation) \
                if not pix.isNull() else pix
        return self._cache[path]

    def sizeHint(self, option, index) -> QSize:
        return QSize(3 * 86 + 8, THUMB_H + 6)

    def paint(self, painter, option, index) -> None:
        thumbs = index.data(self.role) or []
        x = option.rect.left() + 2
        for path in thumbs[:3]:
            pix = self._pix(path)
            if pix.isNull():
                continue
            target = QRect(x, option.rect.top() + 3, pix.width(), pix.height())
            if target.right() > option.rect.right():
                break
            painter.drawPixmap(target, pix)
            x = target.right() + 3
        if not thumbs:
            painter.drawText(option.rect, Qt.AlignmentFlag.AlignCenter, "no frames")
