"""Enlarged frame viewer: arrow keys step through a file's frames."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout


class ImageViewer(QDialog):
    def __init__(self, images: list[str], start: int = 0, title: str = "", parent=None) -> None:
        super().__init__(parent)
        self.images, self.index = images, start
        self.title = title
        self.label = QLabel()
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption = QLabel()
        self.caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(self)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.caption)
        self.resize(900, 600)
        self._show()

    def _show(self) -> None:
        if not self.images:
            self.label.setText("No frames")
            return
        path = self.images[self.index]
        pix = QPixmap(path)
        self.label.setPixmap(pix.scaled(860, 520, Qt.AspectRatioMode.KeepAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation))
        self.caption.setText(f"{self.title}  —  frame {self.index + 1} of {len(self.images)} "
                             f"({Path(path).name})  ←/→ to step, Esc to close")
        self.setWindowTitle(self.title or "Frames")

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_Space):
            self.index = (self.index + 1) % max(1, len(self.images))
            self._show()
        elif event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Up):
            self.index = (self.index - 1) % max(1, len(self.images))
            self._show()
        else:
            super().keyPressEvent(event)
