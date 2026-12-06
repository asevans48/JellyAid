"""Remove a movie from the project, optionally cleaning its staging folder (decisions 27-30).

Both questions default to No. A No is never overridden. The library is never touched.
"""
from __future__ import annotations

import shutil

from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout, QLabel, QMessageBox,
    QRadioButton, QVBoxLayout,
)

from disc_extras_namer.core import staging
from disc_extras_namer.utils import paths
from disc_extras_namer.utils.text import format_size


def unapplied_count(state) -> int:
    return sum(1 for p in state.session.proposals.values()
               if p.approved and p.role != "skip" and not p.applied_name)


def _question(text: str) -> tuple[QGroupBox, QRadioButton]:
    box = QGroupBox(text)
    yes, no = QRadioButton("Yes"), QRadioButton("No")
    no.setChecked(True)
    group = QButtonGroup(box)
    group.addButton(yes)
    group.addButton(no)
    row = QHBoxLayout(box)
    row.addWidget(yes)
    row.addWidget(no)
    row.addStretch()
    return box, yes


class RemoveMovieDialog(QDialog):
    def __init__(self, state, parent=None, remove_from_project: bool = True) -> None:
        super().__init__(parent)
        self.state = state
        self.remove_from_project = remove_from_project
        self.result_message = ""
        self.setWindowTitle("Remove from project" if remove_from_project else "Clean up staging")
        self.setMinimumWidth(560)
        folder = state.staging
        layout = QVBoxLayout(self)
        if remove_from_project:
            layout.addWidget(QLabel(f"<b>Remove “{state.display_title()}” from the project.</b> "
                                    "The Jellyfin library is never touched."))
        if folder.is_dir():
            inv = staging.inventory(folder)
            layout.addWidget(QLabel(f"Staging folder: {folder}\n{inv.files} files, "
                                    f"{format_size(inv.bytes)}"))
        else:
            layout.addWidget(QLabel(f"Staging folder: {folder} (no longer exists)"))
        missing = unapplied_count(state)
        if missing:
            warn = QLabel(f"{missing} approved files were never moved to the library.")
            warn.setStyleSheet("color:#b00;font-weight:600")
            layout.addWidget(warn)
        box1, self.delete_yes = _question("Delete the files in the staging folder?")
        box2, self.folder_yes = _question("Also remove the staging folder itself?")
        layout.addWidget(box1)
        layout.addWidget(box2)
        note = ("Deleting is permanent (not to the Recycle Bin), to free disk space. "
                "Everything inside the folder is deleted, including _processed and the saved "
                "session.")
        if remove_from_project:
            note += (" Once removed from the project, this movie's library copy can no longer be "
                     "undone from the app.")
        hint = QLabel(note)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.ok = buttons.addButton("Remove" if remove_from_project else "Clean up",
                                    QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def answers(self) -> tuple[bool, bool]:
        return self.delete_yes.isChecked(), self.folder_yes.isChecked()

    def accept(self) -> None:
        delete_files, remove_folder = self.answers()
        folder = self.state.staging
        if (delete_files or remove_folder) and folder.exists():
            ok, reason = staging.is_safe_to_clean(folder, self.state.destination_root() or None)
            if not ok:
                QMessageBox.warning(self, "Not deleting", f"{reason} Nothing was deleted.")
                return
        if self.state.ctx.jobs and self.state.ctx.jobs.jobs_for(self.state.id):
            self.state.ctx.jobs.cancel_movie(self.state.id)
            self.state.ctx.jobs.wait_movie(self.state.id, 30)
        if self.remove_from_project:
            if not delete_files:
                self.state.save_now()  # adding the folder again resumes from here
            self.state.dispose()
        if delete_files or remove_folder:
            if folder.exists():
                result = staging.cleanup(folder, delete_files, remove_folder,
                                         self.state.destination_root() or None)
                self.result_message = result.message
                if result.failed:
                    self.result_message += "\n\nCould not delete:\n" + "\n".join(result.failed[:10])
            else:
                self.result_message = "The staging folder no longer exists."
        else:
            self.result_message = "Nothing was deleted."
        if self.remove_from_project:
            shutil.rmtree(paths.undo_dir(self.state.id), ignore_errors=True)
        super().accept()
