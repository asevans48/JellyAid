"""Add a movie: choose the staging folder and the destination library (decision 19)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QWidget,
)

from disc_extras_namer.core import session as session_io
from disc_extras_namer.core.project import ProjectError, Registry


class AddMovieDialog(QDialog):
    def __init__(self, registry: Registry, default_library: str, parent=None) -> None:
        super().__init__(parent)
        self.registry = registry
        self.setWindowTitle("Add movie")
        self.setMinimumWidth(560)
        self.staging = QLineEdit()
        self.staging.setPlaceholderText("Folder you ripped (or will rip) the disc into")
        self.staging.textChanged.connect(self._validate)
        self.library = QLineEdit(default_library)
        self.message = QLabel()
        self.message.setWordWrap(True)
        form = QFormLayout(self)
        form.addRow("Staging folder", self._row(self.staging, "Choose staging folder"))
        form.addRow("Jellyfin library", self._row(self.library, "Choose library folder"))
        form.addRow(self.message)
        self.box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                    QDialogButtonBox.StandardButton.Cancel)
        self.box.accepted.connect(self.accept)
        self.box.rejected.connect(self.reject)
        form.addRow(self.box)
        self._validate()

    def _row(self, edit: QLineEdit, title: str) -> QWidget:
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(edit, 1)
        b = QPushButton("Browse…")
        b.clicked.connect(lambda: (p := QFileDialog.getExistingDirectory(self, title, edit.text()))
                          and edit.setText(p))
        row.addWidget(b)
        return w

    def _validate(self) -> None:
        path = self.staging.text().strip()
        ok = False
        if not path:
            self.message.setText("")
        elif not Path(path).is_dir():
            self.message.setText("That folder does not exist. Create it first (Browse lets you "
                                 "make a new folder).")
        else:
            try:
                self.registry.check_folder(path)
                ok = True
                self.message.setText("Saved work was found in this folder; it will be resumed."
                                     if session_io.has_session(path) else "")
            except ProjectError as exc:
                self.message.setText(str(exc))
        self.box.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)

    def values(self) -> tuple[str, str]:
        return self.staging.text().strip(), self.library.text().strip()
