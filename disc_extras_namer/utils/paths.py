"""App data locations and the Windows long-path helper."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "DiscExtrasNamer"


def app_dir() -> Path:
    """%APPDATA%\\DiscExtrasNamer on Windows, ~/.config/DiscExtrasNamer elsewhere.

    The DEN_HOME environment variable overrides both (tests set it).
    """
    override = os.environ.get("DEN_HOME")
    if override:
        base = Path(override)
    elif sys.platform == "win32" and os.environ.get("APPDATA"):
        base = Path(os.environ["APPDATA"]) / APP_NAME
    else:
        base = Path.home() / ".config" / APP_NAME
    return base


def _sub(name: str) -> Path:
    path = app_dir() / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_file() -> Path:
    return app_dir() / "config.json"


def prompt_file() -> Path:
    return app_dir() / "system_prompt.txt"


def projects_file() -> Path:
    return app_dir() / "projects.json"


def cache_dir(kind: str) -> Path:
    return _sub(f"cache/{kind}")


def logs_dir() -> Path:
    return _sub("logs")


def undo_dir(movie_id: str) -> Path:
    return _sub(f"undo/{movie_id}")


def sessions_dir() -> Path:
    return _sub("sessions")


def long_path(path: str | os.PathLike, *, windows: bool | None = None) -> str:
    r"""Add the \\?\ prefix (or \\?\UNC\ for shares) on Windows; unchanged elsewhere."""
    text = os.fspath(path)
    if windows is None:
        windows = sys.platform == "win32"
    if not windows or text.startswith("\\\\?\\"):
        return text
    if text.startswith("\\\\"):
        return "\\\\?\\UNC\\" + text[2:]
    return "\\\\?\\" + text
