"""The 'AI server is not in media mode' dialog: Retry or Continue without AI."""
from __future__ import annotations

from PySide6.QtWidgets import QMessageBox, QWidget

from disc_extras_namer.services.ai import MEDIA_MODE_MESSAGE

_open = False


def ask_media_mode(parent: QWidget | None, detail: str = "") -> str:
    """Returns 'retry' or 'continue'. Only one dialog is shown at a time (decision 22)."""
    global _open
    if _open:
        return "continue"
    _open = True
    try:
        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("AI server not ready")
        box.setText(MEDIA_MODE_MESSAGE)
        if detail:
            box.setInformativeText(detail)
        retry = box.addButton("Retry", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Continue without AI", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return "retry" if box.clickedButton() is retry else "continue"
    finally:
        _open = False
