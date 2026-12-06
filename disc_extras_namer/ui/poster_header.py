"""Poster strip shown from step 2 onward: poster, title, year, TMDB id, title editing."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

POSTER_HEIGHT = 96


class PosterHeader(QWidget):
    edit_title = Signal(str, object)  # title, year or None
    reset_title = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        self.poster = QLabel()
        self.poster.setFixedSize(int(POSTER_HEIGHT * 2 / 3), POSTER_HEIGHT)
        self.poster.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.poster.setStyleSheet("background:#222;color:#aaa;border-radius:3px")
        layout.addWidget(self.poster)
        text = QVBoxLayout()
        self.title = QLabel()
        self.title.setStyleSheet("font-size:16pt;font-weight:600")
        self.detail = QLabel()
        self.detail.setStyleSheet("color:#666")
        self.folder = QLabel()
        self.folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text.addWidget(self.title)
        text.addWidget(self.detail)
        text.addWidget(self.folder)
        text.addStretch()
        layout.addLayout(text, 1)
        buttons = QVBoxLayout()
        self.edit_btn = QPushButton("Edit title…")
        self.reset_btn = QPushButton("Reset to TMDB title")
        self.edit_btn.clicked.connect(self._edit)
        self.reset_btn.clicked.connect(self.reset_title)
        buttons.addWidget(self.edit_btn)
        buttons.addWidget(self.reset_btn)
        buttons.addStretch()
        layout.addLayout(buttons)
        self._title, self._year = "", None

    def show_movie(self, title: str, year: int | None, tmdb_id: int | None, folder_name: str,
                   poster_file: str | None, overridden: bool) -> None:
        self._title, self._year = title, year
        if not title:
            self.title.setText("No movie chosen yet")
            self.detail.setText("Search TMDB or enter the title by hand.")
            self.folder.setText("")
            self.reset_btn.setVisible(False)
            self.poster.setPixmap(QPixmap())
            self.poster.setText("No\nposter")
            return
        self.title.setText(f"{title} ({year})" if year else title)
        bits = [f"TMDB id {tmdb_id}" if tmdb_id else "Manual title (no TMDB match)"]
        if overridden:
            bits.append("title edited")
        self.detail.setText(" · ".join(bits))
        self.folder.setText(f"Library folder: {folder_name}")
        self.reset_btn.setVisible(overridden and tmdb_id is not None)
        pix = QPixmap(poster_file) if poster_file else QPixmap()
        if pix.isNull():
            self.poster.setPixmap(QPixmap())
            self.poster.setText("No\nposter")
        else:
            self.poster.setPixmap(pix.scaledToHeight(POSTER_HEIGHT, Qt.TransformationMode.SmoothTransformation))

    def _edit(self) -> None:
        dialog = TitleDialog(self._title, self._year, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.edit_title.emit(*dialog.values())


class TitleDialog(QDialog):
    def __init__(self, title: str, year: int | None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit movie title")
        form = QFormLayout(self)
        self.title = QLineEdit(title)
        self.year = QSpinBox()
        self.year.setRange(0, 2100)
        self.year.setSpecialValueText("No year")
        self.year.setValue(year or 0)
        form.addRow("Title", self.title)
        form.addRow("Year", self.year)
        form.addRow(QLabel("The TMDB id is kept. Library paths are recomputed."))
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def values(self) -> tuple[str, int | None]:
        return self.title.text().strip(), (self.year.value() or None)
