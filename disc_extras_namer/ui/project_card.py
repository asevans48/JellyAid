"""Project card shown from step 2 onward (decision 64): poster, title, TMDB id, description and,
for a show, its seasons and episode counts. Edit… changes title, year, description and seasons."""
from __future__ import annotations

import html
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout,
)

from disc_extras_namer.workflow import transfer

POSTER_HEIGHT = 120
DESCRIPTION_LINES = 3
SOURCE_TEXT = {"name": "guessed from the disc name", "ai": "chosen by the AI",
               "user": "chosen by you"}
FOLDER_TEXT = {"existing": " (already in the library: reused)",
               "typed": " (typed in the mapping window)", "new": ""}


class ProjectCard(QFrame):
    edit_project = Signal(str, object, str, object)  # title, year, description, seasons or None
    reset_title = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("projectCard")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet("#projectCard{border:1px solid #bbb;border-radius:6px;}")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        self.poster = QLabel()
        self.poster.setFixedSize(int(POSTER_HEIGHT * 2 / 3), POSTER_HEIGHT)
        self.poster.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.poster.setStyleSheet("background:#222;color:#aaa;border-radius:3px")
        layout.addWidget(self.poster)
        text = QVBoxLayout()
        self.title = QLabel()
        self.title.setStyleSheet("font-size:16pt;font-weight:600")
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        id_row = QHBoxLayout()
        self.kind = QLabel()
        self.kind.setStyleSheet("color:#666")
        self.tmdb_id = QLineEdit()
        self.tmdb_id.setReadOnly(True)
        self.tmdb_id.setMaximumWidth(110)
        self.tmdb_id.setToolTip("The TMDB id; Jellyfin uses it to match the folder")
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.clicked.connect(self.copy_id)
        self.link = QLabel()
        self.link.setTextFormat(Qt.TextFormat.RichText)
        self.link.setOpenExternalLinks(True)  # the TMDB page opens in the browser
        self.id_label = QLabel("TMDB id")
        for w in (self.kind, self.id_label, self.tmdb_id, self.copy_btn, self.link):
            id_row.addWidget(w)
        id_row.addStretch()
        self.counts = QLabel()
        self.description = QLabel()
        self.description.setWordWrap(True)
        self.description.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.description.setMaximumHeight(self.fontMetrics().lineSpacing() * DESCRIPTION_LINES + 4)
        self.description.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.folder = QLabel()
        self.folder.setStyleSheet("color:#666")
        self.folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text.addWidget(self.title)
        text.addLayout(id_row)
        text.addWidget(self.counts)
        text.addWidget(self.description)
        text.addWidget(self.folder)
        text.addStretch()
        layout.addLayout(text, 1)
        buttons = QVBoxLayout()
        self.edit_btn = QPushButton("Edit…")
        self.edit_btn.setToolTip("Change the title, year, description and (TV) seasons")
        self.reset_btn = QPushButton("Reset to TMDB title")
        self.edit_btn.clicked.connect(self._edit)
        self.reset_btn.clicked.connect(self.reset_title)
        buttons.addWidget(self.edit_btn)
        buttons.addWidget(self.reset_btn)
        buttons.addStretch()
        layout.addLayout(buttons)
        self._values: tuple = ("", None, "", None, "movie")

    def show_project(self, state) -> None:
        s = state.session
        movie, title, year = s.movie, s.effective_title(), s.effective_year()
        tv = s.kind == "tv"
        overview = s.effective_overview()
        self._values = (title, year, overview, list(s.tv_seasons) if tv else None, s.kind)
        self._show_poster(state.entry.poster_file if title else None)
        if not title:
            self.title.setText(f"No {'show' if tv else 'movie'} chosen yet")
            self.kind.setText("Search TMDB or enter the title by hand.")
            for w in (self.id_label, self.tmdb_id, self.copy_btn, self.link, self.counts,
                      self.description, self.reset_btn):
                w.setVisible(False)
            self.folder.setText("")
            return
        self.title.setText(f"{title} ({year})" if year else title)
        edited = bool(s.title_override or s.year_override is not None)
        self.kind.setText(("TV show" if tv else "Movie") + (" · title edited" if edited else ""))
        tmdb_id = movie.tmdb_id if movie else None
        for w in (self.id_label, self.tmdb_id, self.copy_btn, self.link):
            w.setVisible(bool(tmdb_id))
        self.tmdb_id.setText(str(tmdb_id or ""))
        url = movie.tmdb_url if movie else None
        self.link.setText(f'<a href="{html.escape(url)}">Open on TMDB</a>' if url else "")
        if not tmdb_id:
            self.kind.setText(self.kind.text() + " · manual title (no TMDB match)")
        self.counts.setText(season_summary(s) if tv else "")
        self.counts.setVisible(tv)
        self.description.setText(overview or "No description. Edit… to add one.")
        self.description.setToolTip(overview)
        self.description.setVisible(True)
        self.reset_btn.setVisible(edited and tmdb_id is not None)
        name, why = transfer.folder_source(s, state.ctx.settings, state.destination_root())
        self.folder.setText(f"Library folder: {name}{FOLDER_TEXT[why]}")

    def _show_poster(self, poster_file: str | None) -> None:
        pix = QPixmap(poster_file) if poster_file else QPixmap()
        if pix.isNull():
            self.poster.setPixmap(QPixmap())
            self.poster.setText("No\nposter")
        else:
            self.poster.setPixmap(pix.scaledToHeight(POSTER_HEIGHT,
                                                     Qt.TransformationMode.SmoothTransformation))

    def copy_id(self) -> None:
        QGuiApplication.clipboard().setText(self.tmdb_id.text())

    def _edit(self) -> None:
        dialog = ProjectDialog(*self._values, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.edit_project.emit(*dialog.values())


def season_summary(s) -> str:
    """'4 seasons, 75 episodes on TMDB · This disc: Season 2 (20 episodes), chosen by the AI'."""
    movie = s.movie
    real = [x for x in (movie.seasons if movie else []) if x.number != 0]
    bits = []
    if real:
        total = sum(x.episode_count for x in real)
        bits.append(f"{len(real)} season{'s' if len(real) != 1 else ''}, {total} episodes on TMDB")
    here = []
    for n in s.tv_seasons:
        season = next((x for x in real if x.number == n), None)
        count = f" ({season.episode_count} episodes)" if season and season.episode_count else ""
        here.append(f"Season {n}{count}")
    if here:
        bits.append(f"This disc: {', '.join(here)}, {SOURCE_TEXT[s.tv_seasons_source]}")
    return " · ".join(bits)


def parse_seasons(text: str) -> list[int]:
    return sorted({int(n) for n in re.findall(r"\d+", text) if int(n) > 0})


class ProjectDialog(QDialog):
    def __init__(self, title: str, year: int | None, overview: str, seasons: list[int] | None,
                 kind: str = "movie", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit show" if kind == "tv" else "Edit movie")
        self.resize(520, 360)
        form = QFormLayout(self)
        self.title = QLineEdit(title)
        self.year = QSpinBox()
        self.year.setRange(0, 2100)
        self.year.setSpecialValueText("No year")
        self.year.setValue(year or 0)
        self.overview = QPlainTextEdit(overview)
        form.addRow("Title", self.title)
        form.addRow("Year", self.year)
        form.addRow("Description", self.overview)
        self.seasons = None
        if seasons is not None:
            self.seasons = QLineEdit(", ".join(str(n) for n in seasons))
            self.seasons.setPlaceholderText("e.g. 1 or 1, 2")
            form.addRow("Seasons on this disc", self.seasons)
            form.addRow(QLabel("Analyze lets the AI guess the season until you set it here."))
        form.addRow(QLabel("The TMDB id is kept. The library folder is built from the title."))
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                               QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)
        self._original_seasons = seasons

    def values(self) -> tuple[str, int | None, str, list[int] | None]:
        seasons = parse_seasons(self.seasons.text()) if self.seasons is not None else None
        if seasons == self._original_seasons:
            seasons = None  # unchanged: the AI may still guess
        return (self.title.text().strip(), self.year.value() or None,
                self.overview.toPlainText().strip(), seasons or None)
