"""Builds the QApplication: single-instance guard, logging, settings, main window."""
from __future__ import annotations

import logging
import sys

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox

from disc_extras_namer import __version__
from disc_extras_namer.core import config
from disc_extras_namer.core.project import Registry
from disc_extras_namer.services import media
from disc_extras_namer.utils import paths
from disc_extras_namer.utils.logging_setup import setup_logging

log = logging.getLogger(__name__)


def build(argv: list[str] | None = None):
    """Create app, context and window without starting the event loop (used by tests)."""
    from disc_extras_namer.ui.main_window import MainWindow
    from disc_extras_namer.ui.movie_state import AppContext
    from disc_extras_namer.workflow.jobs import JobQueue

    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Disc Extras Namer")
    app.setOrganizationName("DiscExtrasNamer")
    app.setApplicationVersion(__version__)
    settings = config.load_settings()
    config.load_secrets()
    ctx = AppContext(Registry().load(), settings)
    ctx.jobs = JobQueue()
    ctx.refresh_disc_readers()
    window = MainWindow(ctx)
    return app, ctx, window


def run(argv: list[str] | None = None) -> int:
    paths.app_dir().mkdir(parents=True, exist_ok=True)
    setup_logging(paths.logs_dir())
    log.info("Disc Extras Namer %s starting", __version__)
    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    lock = QLockFile(str(paths.app_dir() / "app.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.warning(None, "Disc Extras Namer",
                            "Disc Extras Namer is already running. Use the open window; a second "
                            "copy could clash over disc drives and files.")
        return 1
    problem = media.check_tools()
    if problem:
        QMessageBox.critical(None, "ffmpeg is missing",
                             f"{problem}\n\nYou can still add movies and name files by hand, but "
                             "probing and Analyze need ffmpeg and ffprobe. Install ffmpeg (for "
                             "example: winget install Gyan.FFmpeg), make sure it is on PATH, then "
                             "restart the app.")
    _app, _ctx, window = build(argv)
    window.show()
    code = app.exec()
    lock.unlock()
    return code
