"""What is already in the library: show and movie folders, season folders, episodes (section 3d).

Read-only. The app reuses what it finds and never renames anything.
"""
from __future__ import annotations

import re
from pathlib import Path, PurePath

from disc_extras_namer.core import naming

_TMDB_TAG = re.compile(r"\s*\[tmdbid[-=](\d+)\]", re.IGNORECASE)
_SEASON_DIR = re.compile(r"^season[ _.-]*0*(\d+)$", re.IGNORECASE)


def find_existing_folder(root: str, title: str, year: int | None, tmdb_id: int | None) -> str | None:
    """A folder already in the library for this title (decision 46), by TMDB tag then by name.

    Returns its exact name so it is reused as it is; nothing is ever renamed.
    """
    base = Path(root) if root else None
    if base is None or not base.is_dir():
        return None
    try:
        dirs = [d.name for d in base.iterdir() if d.is_dir()]
    except OSError:
        return None
    if tmdb_id:
        for name in sorted(dirs):
            m = _TMDB_TAG.search(name)
            if m and int(m.group(1)) == tmdb_id:
                return name
    want = naming.name_key(naming.movie_folder_name(title, year, None, False))
    for name in sorted(dirs):
        tag = _TMDB_TAG.search(name)
        if tag and tmdb_id and int(tag.group(1)) != tmdb_id:
            continue  # same name, different title on TMDB
        if naming.name_key(_TMDB_TAG.sub("", name)) == want:
            return name
    return None


def season_folders(show_dir: Path) -> dict[int, str]:
    """Existing season folders by number: 'Season 1' and 'Season 01' both count; 'Specials' is 0."""
    out: dict[int, str] = {}
    if not show_dir.is_dir():
        return out
    for d in sorted(show_dir.iterdir()):
        if not d.is_dir():
            continue
        m = _SEASON_DIR.match(d.name)
        if m:
            out.setdefault(int(m.group(1)), d.name)
        elif d.name.casefold() == "specials":
            out.setdefault(0, d.name)
    return out


def same_episode(existing: dict[str, int], season_dir: str, code: str) -> list[tuple[str, int]]:
    """Files in the season folder carrying this SxxEyy code (any title)."""
    prefix = season_dir.casefold() + "/"
    pattern = re.compile(rf"(?<![a-z0-9]){re.escape(code.casefold())}(?![0-9])")
    return [(rel, size) for rel, size in existing.items()
            if rel.startswith(prefix) and "/" not in rel[len(prefix):]
            and pattern.search(rel[len(prefix):])]


def real_case(base: PurePath, rel: str) -> str:
    """scan_existing keys are casefolded; find the name as it is on disk when we can."""
    parts, here = [], Path(base)
    for part in rel.split("/"):
        try:
            match = next((c.name for c in here.iterdir() if c.name.casefold() == part), part)
        except OSError:
            match = part
        parts.append(match)
        here = here / match
    return "/".join(parts)


def clean_rel_folder(text: str | None) -> str:
    """A folder typed by the user, relative to the title folder: safe parts joined with '/'."""
    from disc_extras_namer.core.naming import sanitize_name
    parts = [p.strip() for p in (text or "").replace("\\", "/").split("/")]
    return "/".join(sanitize_name(p) for p in parts if p and p not in (".", ".."))
