"""Registry of movies in progress (projects.json). The session file holds the full state."""
from __future__ import annotations

import os
from pathlib import Path

from disc_extras_namer.core.models import ProjectEntry, Session, now_iso
from disc_extras_namer.utils import atomic, paths


class ProjectError(ValueError):
    pass


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(os.path.realpath(path)))


def _contains(parent: str, child: str) -> bool:
    try:
        return os.path.commonpath([parent, child]) == parent
    except ValueError:  # different drives
        return False


def summarize_status(session: Session, job_status: str | None = None) -> str:
    """Sidebar status (decision 20). A running or queued job wins."""
    if job_status:
        return job_status
    if not session.files:
        return "New"
    if not session.effective_title():
        return "Needs movie"
    if not session.proposals:
        return "Ready to analyze"
    active = [p for p in session.proposals.values() if p.role != "skip"]
    pending = [p for p in active if not p.approved]
    if pending:
        return f"Needs review ({len(pending)} left)"
    if active and all(p.applied_name for p in active):
        return "Done"
    return "Ready to apply"


class Registry:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or paths.projects_file()
        self.entries: list[ProjectEntry] = []

    def load(self) -> "Registry":
        data = atomic.read_json(self.path, default={"movies": []}) or {"movies": []}
        self.entries = [ProjectEntry.model_validate(m) for m in data.get("movies", [])]
        return self

    def save(self) -> None:
        atomic.write_json(self.path, {"movies": [e.model_dump() for e in self.entries]})

    def get(self, movie_id: str) -> ProjectEntry | None:
        return next((e for e in self.entries if e.id == movie_id), None)

    def check_folder(self, staging_folder: str) -> None:
        """Decision 19: one staging folder per movie, and no nesting."""
        new = _norm(staging_folder)
        for e in self.entries:
            old = _norm(e.staging_folder)
            title = e.display_title or Path(e.staging_folder).name
            if new == old:
                raise ProjectError(f'This folder is already in the project as "{title}".')
            if _contains(old, new):
                raise ProjectError(f'This folder is inside the staging folder of "{title}".')
            if _contains(new, old):
                raise ProjectError(f'This folder contains the staging folder of "{title}".')

    def add(self, staging_folder: str, destination_root: str, display_title: str = "") -> ProjectEntry:
        self.check_folder(staging_folder)
        entry = ProjectEntry(staging_folder=os.path.abspath(staging_folder),
                             destination_root=destination_root,
                             display_title=display_title or Path(staging_folder).name)
        self.entries.append(entry)
        self.save()
        return entry

    def remove(self, movie_id: str) -> ProjectEntry | None:
        entry = self.get(movie_id)
        if entry:
            self.entries.remove(entry)
            self.save()
        return entry

    def update(self, movie_id: str, **fields) -> ProjectEntry:
        entry = self.get(movie_id)
        if entry is None:
            raise ProjectError("No such movie in the project.")
        for key, value in fields.items():
            setattr(entry, key, value)
        entry.last_activity = now_iso()
        self.save()
        return entry
