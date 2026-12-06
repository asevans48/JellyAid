"""About box with the TMDB notice TMDB requires."""
from __future__ import annotations

from PySide6.QtWidgets import QMessageBox, QWidget

from disc_extras_namer import __version__
from disc_extras_namer.services.tmdb import NOTICE


def show_about(parent: QWidget) -> None:
    QMessageBox.about(
        parent, "About Disc Extras Namer",
        f"<h3>Disc Extras Namer {__version__}</h3>"
        "<p>Names the main feature and bonus features of a ripped DVD or Blu-ray and files them "
        "into a Jellyfin Movies library, with the movie's poster.</p>"
        f"<p>{NOTICE}</p>"
        "<p>Movie data and images: <a href='https://www.themoviedb.org'>themoviedb.org</a></p>")
