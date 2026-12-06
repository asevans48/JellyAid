import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QThreadPool  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def settle(qapp, rounds: int = 5) -> None:
    """Let background workers finish and their queued signals arrive."""
    for _ in range(rounds):
        QThreadPool.globalInstance().waitForDone(5000)
        qapp.processEvents()
