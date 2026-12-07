"""The mapping window's rows and edits (section 3f, decisions 59-61). Qt-free.

The dialog edits a copy of the session; merge_edits copies only what the user changed back onto
the live session, so an Analyze that finished meanwhile is not undone.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePath

from disc_extras_namer.core import naming
from disc_extras_namer.core.folders import clean_rel_folder
from disc_extras_namer.core.models import CATEGORIES, Session
from disc_extras_namer.core.config import Settings
from disc_extras_namer.workflow import transfer

FIELDS = ("title", "category", "season", "target_folder", "target_name", "description", "source",
          "version_label")
SESSION_FIELDS = ("title_override", "year_override", "overview_override", "folder_override")
_SEASON = re.compile(r"^season[ _.-]*0*(\d+)$", re.IGNORECASE)
_CODE = re.compile(r"(?<![a-z0-9])s\d{1,3}e\d{1,4}", re.IGNORECASE)
KIND_TEXT = {"main": "Movie", "episode": "Episode", "extra": "Extra", "artwork": "Artwork",
             "metadata": "Metadata"}


@dataclass
class MapRow:
    key: str  # proposal path, or the destination for artwork and metadata
    kind: str
    source_name: str
    folder: str  # relative to the title folder; "" is the title folder itself
    name: str  # without extension
    ext: str
    title: str = ""
    description: str = ""
    state: str = "new"
    note: str = ""
    warnings: list[str] = field(default_factory=list)
    edited: bool = False  # has a folder or name override
    version: str = ""  # movie and episode rows (decision 65)
    base: str = ""  # the automatic name without a version, e.g. the folder name for a movie

    @property
    def editable(self) -> bool:
        return self.kind in ("main", "episode", "extra")


def rows(session: Session, plan: transfer.Plan) -> list[MapRow]:
    base = PurePath(plan.movie_dir)
    folder_name = base.name
    out = []
    for item in plan.items:
        rel = PurePath(item.destination).relative_to(base)
        parent = rel.parent.as_posix()
        row = MapRow(key=item.proposal_path or item.destination, kind=item.kind,
                     source_name=PurePath(item.source).name if item.source else "(written by the app)",
                     folder="" if parent == "." else parent, name=rel.stem, ext=rel.suffix,
                     state=item.state, note=item.note)
        p = session.proposals.get(item.proposal_path or "")
        if p is not None:
            row.title = session.effective_title() if p.role == "main" else p.title
            row.description = transfer.file_description(p, session)
            row.edited = p.target_folder is not None or bool(p.target_name)
            row.version = p.version_label or ""
            row.base = version_base(session, p, folder_name)
            row.warnings = warnings(row, folder_name)
        out.append(row)
    return out


def warnings(row: MapRow, folder_name: str) -> list[str]:
    """Places Jellyfin would not read the way the user expects. They do not block Apply."""
    out = []
    parts = [x for x in row.folder.split("/") if x]
    if row.kind == "main":
        if parts:
            out.append("Jellyfin expects the movie file directly in the title folder.")
        if not row.name.casefold().startswith(folder_name.casefold()):
            out.append("Jellyfin matches versions by the folder name; keep it at the start.")
    elif row.kind == "episode":
        if not parts or not (_SEASON.match(parts[0]) or parts[0].casefold() == "specials"):
            out.append("Jellyfin expects episodes in a Season folder.")
        if not _CODE.search(row.name):
            out.append("The name has no SxxEyy code; Jellyfin may not find the episode.")
    elif row.kind == "extra":
        if not parts or parts[-1].casefold() not in CATEGORIES:
            out.append("Not an extras folder Jellyfin knows (featurettes, trailers, …).")
    if row.kind in ("main", "episode") and naming.has_part_marker(row.name.replace(folder_name, "")):
        out.append("“Part”, “Disc” or “CD” and a number make Jellyfin join files into one video.")
    return out


def set_folder(session: Session, path: str, text: str) -> None:
    """A typed folder. A Season or extras folder sets the season and category instead."""
    p = session.proposals[path]
    clean = clean_rel_folder(text)
    parts = clean.split("/") if clean else []
    season = _SEASON.match(parts[0]) if parts else None
    p.source = "manual"
    p.target_folder = None
    if p.role == "extra" and parts and parts[-1].casefold() in CATEGORIES:
        if len(parts) == 1:
            p.category, p.season = parts[0].casefold(), None
            return
        if len(parts) == 2 and season and session.kind == "tv":
            p.category, p.season = parts[1].casefold(), int(season.group(1))
            return
    if p.role == "episode" and len(parts) == 1 and season:
        p.season = int(season.group(1))
        return
    if p.role == "main" and not parts:
        return
    p.target_folder = clean


def version_base(session: Session, p, folder_name: str) -> str:
    """The name a version label is added to: the folder name for a movie (Jellyfin requires
    each version to start with it), `Show (Year) - S01E02 - Title` for an episode."""
    if p.role == "main":
        return folder_name
    if p.role == "episode" and p.season is not None and p.episode is not None:
        prefix = naming.show_prefix(session.effective_title() or "Untitled",
                                    session.effective_year())
        return naming.episode_stem(prefix, p.season, p.episode, p.title, p.episode_end)
    return ""


def set_version(session: Session, path: str, text: str) -> None:
    p = session.proposals[path]
    if p.role not in ("main", "episode"):
        return
    p.version_label = naming.clean_version_label(text) or None
    p.source = "manual"


def set_name(session: Session, path: str, text: str, shown: str, base: str = "") -> None:
    """A typed file name; empty goes back to the automatic name. '<automatic name> - Label' on
    a movie or episode row sets its version label instead of fixing the name."""
    p = session.proposals[path]
    text = text.strip()
    for ext in (".mkv", ".m2ts", ".vob", ".mp4"):
        if text.casefold().endswith(ext):
            text = text[: -len(ext)]
    if text == shown:
        return
    p.source = "manual"
    if p.role in ("main", "episode") and base:
        if text.casefold() == base.casefold():
            p.target_name, p.version_label = None, None
            return
        label = naming.split_version(text, base)
        if label:
            p.target_name, p.version_label = None, label
            return
    p.target_name = naming.sanitize_name(text) if text else None


def set_title(session: Session, path: str, text: str) -> None:
    """The movie row's title is the project title; other rows have their own."""
    p = session.proposals[path]
    text = text.strip()
    if not text:
        return
    if p.role == "main":
        movie = session.movie
        session.title_override = text if not movie or text != movie.title else None
        return
    p.title, p.source = text, "manual"


def set_description(session: Session, path: str, text: str) -> None:
    p = session.proposals[path]
    text = text.strip()
    if p.role == "main":
        movie = session.movie
        session.overview_override = None if movie and text == movie.overview else text
        return
    p.description = ""
    if text != transfer.file_description(p, session):
        p.description = text
    p.source = "manual"


def reset_row(session: Session, path: str) -> None:
    p = session.proposals[path]
    p.target_folder = p.target_name = None
    p.description = ""


def set_title_folder(session: Session, settings: Settings, text: str) -> None:
    text = text.strip()
    session.folder_override = None
    if text and text != transfer.new_folder_name(session, settings):
        session.folder_override = naming.sanitize_name(text)


def merge_edits(live: Session, before: Session, after: Session) -> int:
    """Copy onto live only the fields the user changed between before and after."""
    changed = 0
    for name in SESSION_FIELDS:
        if getattr(before, name) != getattr(after, name):
            setattr(live, name, getattr(after, name))
            changed += 1
    for path, new in after.proposals.items():
        old, target = before.proposals.get(path), live.proposals.get(path)
        if old is None or target is None:
            continue
        for name in FIELDS:
            if getattr(old, name) != getattr(new, name):
                setattr(target, name, getattr(new, name))
                changed += 1
    return changed
