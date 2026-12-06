"""Session file load/save (in the staging folder, or under app data as a fallback)."""
from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path

from pydantic import ValidationError

from disc_extras_namer.core.models import SESSION_FILE_NAME, Session
from disc_extras_namer.utils import atomic, paths

log = logging.getLogger(__name__)


def fallback_path(staging_folder: str | Path) -> Path:
    key = hashlib.sha256(os.path.normcase(os.path.abspath(staging_folder)).encode()).hexdigest()[:16]
    return paths.sessions_dir() / f"{key}.json"


def session_path(staging_folder: str | Path) -> Path:
    return Path(staging_folder) / SESSION_FILE_NAME


def has_session(staging_folder: str | Path) -> bool:
    return session_path(staging_folder).exists() or fallback_path(staging_folder).exists()


def load_session(staging_folder: str | Path) -> Session | None:
    for path in (session_path(staging_folder), fallback_path(staging_folder)):
        data = atomic.read_json(path)
        if data is None:
            continue
        try:
            return Session.model_validate(data)
        except ValidationError as exc:
            log.warning("Session file %s is invalid: %s", path, exc)
    return None


def save_session(session: Session, staging_folder: str | Path) -> tuple[Path, bool]:
    """Returns (path written, used_fallback)."""
    data = session.model_dump(mode="json")
    primary = session_path(staging_folder)
    try:
        atomic.write_json(primary, data)
        return primary, False
    except OSError as exc:
        log.info("Staging folder not writable (%s); saving session under app data", exc)
        path = fallback_path(staging_folder)
        atomic.write_json(path, data)
        return path, True
