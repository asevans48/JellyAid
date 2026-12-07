"""Windows-safe names, Jellyfin folder and file names, versions and series numbering."""
from __future__ import annotations

import re
from dataclasses import dataclass

from disc_extras_namer.utils.text import natural_key

MAX_NAME = 150
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10))}
VERSION_PRESETS = ("Widescreen", "Fullscreen", "Theatrical Cut", "Extended Cut",
                   "Director's Cut", "Unrated")
_BAD = re.compile(r'[<>"/\\|?*\x00-\x1f]')


def sanitize_name(name: str, max_len: int = MAX_NAME) -> str:
    text = " ".join(name.replace(":", " -").split())
    text = _BAD.sub("", text)
    text = " ".join(text.split())
    text = text.rstrip(" .").lstrip(" ")
    if len(text) > max_len:
        text = text[:max_len].rstrip(" .")
    if not text:
        text = "Untitled"
    stem = text.split(".", 1)[0].strip().upper()
    if stem in RESERVED:
        text = text[: len(stem)] + "_" + text[len(stem):]
    return text


def name_key(name: str) -> str:
    """Comparison key for 'same title' and collision checks: sanitized, case-insensitive."""
    return sanitize_name(name).casefold()


def movie_folder_name(title: str, year: int | None, tmdb_id: int | None, add_id: bool) -> str:
    name = sanitize_name(title or "Untitled")
    if year:
        name = f"{name} ({year})"
    if add_id and tmdb_id:
        name = f"{name} [tmdbid-{tmdb_id}]"
    return sanitize_name(name)


# --- versions of the main feature (decision 26) -----------------------------

def clean_version_label(label: str | None) -> str:
    if not label:
        return ""
    text = sanitize_name(label).replace("-", " ").replace("–", " ")
    return " ".join(text.split())


def main_file_stem(folder_name: str, label: str | None) -> str:
    clean = clean_version_label(label)
    return f"{folder_name} - {clean}" if clean else folder_name


def validate_versions(labels: list[str | None], what: str = "the main feature") -> list[str]:
    """Errors that block Apply. labels has one entry per file of one movie or one episode."""
    if len(labels) < 2:
        return []
    errors: list[str] = []
    cleaned = [clean_version_label(x) for x in labels]
    if any(not c for c in cleaned):
        errors.append(f"Each version of {what} needs a version label "
                      "(for example Theatrical Cut or Widescreen).")
    seen: set[str] = set()
    for c in cleaned:
        if c and c.casefold() in seen:
            errors.append(f'Two versions of {what} share the label "{c}". Labels must be unique.')
        seen.add(c.casefold())
    return errors


def split_version(name: str, base: str) -> str | None:
    """'<base> - Widescreen' -> 'Widescreen' (any of Jellyfin's separators); None otherwise."""
    if not base or not name.casefold().startswith(base.casefold()):
        return None
    rest = name[len(base):]
    m = re.match(r"^\s*(?:[-._]\s*(.+?)|\[(.+?)\])\s*$", rest)
    label = clean_version_label((m.group(1) or m.group(2)) if m else "")
    return label or None


def suggest_version_label(aspect: float | None, longer_by_seconds: float = 0.0) -> str | None:
    if longer_by_seconds > 120:
        return "Extended Cut"
    if aspect is None:
        return None
    return "Fullscreen" if aspect < 1.5 else "Widescreen"


# --- extras series numbering (decisions 39-40) -------------------------------

@dataclass
class ExtraRow:
    key: str  # proposal path
    category: str
    title: str
    order: tuple = ()
    applied_name: str | None = None  # stem recorded after apply; never renumbered


def numbered(base: str, n: int) -> str:
    return base if n == 1 else f"{base} {n}"


def assign_extra_names(rows: list[ExtraRow]) -> dict[str, str]:
    """Return final file stems by key. Same category + same title => Title, Title 2, Title 3."""
    groups: dict[tuple[str, str], list[ExtraRow]] = {}
    for row in rows:
        groups.setdefault((row.category, name_key(row.title)), []).append(row)
    out: dict[str, str] = {}
    for rows_in in groups.values():
        base = sanitize_name(rows_in[0].title)
        used: set[int] = set()
        for row in rows_in:
            if row.applied_name:
                out[row.key] = row.applied_name
                used.add(_number_of(row.applied_name, base))
        pending = sorted((r for r in rows_in if not r.applied_name),
                         key=lambda r: (r.order, natural_key(r.key)))
        n = max(used) + 1 if used else 1
        for row in pending:
            while n in used:
                n += 1
            out[row.key] = numbered(base, n)
            used.add(n)
            n += 1
    return out


def _number_of(stem: str, base: str) -> int:
    if stem.casefold() == base.casefold():
        return 1
    m = re.match(re.escape(base) + r" (\d+)$", stem, re.IGNORECASE)
    return int(m.group(1)) if m else 1


def dedupe(stem: str, ext: str, taken: set[str]) -> str:
    """Add ' (2)', ' (3)' until stem+ext is not in taken (casefolded names)."""
    candidate = f"{stem}{ext}"
    n = 2
    while candidate.casefold() in taken:
        candidate = f"{stem} ({n}){ext}"
        n += 1
    return candidate


# --- TV shows (section 3d) ---------------------------------------------------

PART_MARKER = re.compile(r"(?<![A-Za-z0-9])(?:cd|dvd|part|pt|dis[ck])[ _.-]*(?:[0-9]+|[a-d])"
                         r"(?![A-Za-z0-9])", re.IGNORECASE)
_WORDS = ("Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen "
          "Fifteen Sixteen Seventeen Eighteen Nineteen Twenty").split()


def show_prefix(title: str, year: int | None) -> str:
    """'Battlestar Galactica (2003)': the start of every episode file name."""
    return movie_folder_name(title, year, None, False)


def season_folder_name(season: int) -> str:
    return f"Season {season:02d}"


def episode_code(season: int, episode: int, episode_end: int | None = None) -> str:
    code = f"S{season:02d}E{episode:02d}"
    if episode_end and episode_end > episode:
        code += f"-E{episode_end:02d}"
    return code


def episode_stem(prefix: str, season: int, episode: int, title: str,
                 episode_end: int | None = None, label: str | None = None) -> str:
    stem = f"{prefix} - {episode_code(season, episode, episode_end)}"
    if title.strip():
        stem += f" - {sanitize_name(title)}"
    clean = clean_version_label(label)
    return f"{stem} - {clean}" if clean else stem


def has_part_marker(title: str) -> bool:
    return bool(PART_MARKER.search(title or ""))


def safe_episode_titles(titles: list[str]) -> list[tuple[str, str | None]]:
    """Rewrite titles Jellyfin could read as pieces of one video (decision 48).

    Returns (title, reason) per input, in order; reason is None when the title was fine.
    Titles that shared a base once the marker is dropped are numbered as in section 3c.
    """
    bases = [" ".join(PART_MARKER.sub(" ", t).split()).strip(" -_.,:") if has_part_marker(t)
             else None for t in titles]
    out: list[tuple[str, str | None]] = []
    seen: dict[str, int] = {}
    for title, base in zip(titles, bases):
        if base is None:
            out.append((title, None))
            continue
        key = base.casefold()
        seen[key] = seen.get(key, 0) + 1
        n = seen[key]
        if base:
            new = numbered(base, n)
        else:
            new = f"Part {_WORDS[n]}" if n < len(_WORDS) else f"Episode {n}"
        out.append((new, f"“{title}” would make Jellyfin treat it as part of a split file; "
                         f"renamed to “{new}”. Change it if you prefer another name."))
    return out


_SEASON_HINT = re.compile(r"(?<![A-Za-z0-9])(?:season|series|s)[ _.-]*0*([0-9]{1,2})(?![0-9])",
                          re.IGNORECASE)


def guess_season(*texts: str) -> int | None:
    """'BSG_S2_D1', 'Season 2 Disc 1', 'Series 3' -> the season number."""
    for text in texts:
        m = _SEASON_HINT.search(text or "")
        if m:
            return int(m.group(1))
    return None


_CODE = re.compile(r"^\s*s?\s*0*(\d{1,3})\s*[ex]\s*0*(\d{1,4})(?:\s*-\s*(?:e)?\s*0*(\d{1,4}))?\s*$",
                   re.IGNORECASE)


def parse_episode_code(text: str) -> tuple[int, int, int | None] | None:
    """'S01E02', 's1e2', '1x02', 'S01E01-E02' -> (season, episode, last episode or None)."""
    m = _CODE.match(text or "")
    if not m:
        return None
    season, ep = int(m.group(1)), int(m.group(2))
    end = int(m.group(3)) if m.group(3) else None
    if end is not None and end <= ep:
        end = None if end == ep else -1
    if end == -1 or ep == 0 and season != 0:
        return None
    return season, ep, end


_CUT_WORDS = (("director", "Director's Cut"), ("extended", "Extended Cut"), ("unrated", "Unrated"),
              ("theatrical", "Theatrical Cut"), ("full screen", "Fullscreen"),
              ("fullscreen", "Fullscreen"), ("widescreen", "Widescreen"))


def cut_from_text(text: str) -> str | None:
    """'Alien Director's Cut' -> "Director's Cut"; None when no known cut is named."""
    low = (text or "").casefold()
    return next((label for word, label in _CUT_WORDS if word in low), None)


def suggest_version_labels(items: list[tuple[str, float, float | None]]) -> dict[str, str | None]:
    """Labels for several versions of the movie (decision 58): (key, duration, aspect) each.

    The shortest is the Theatrical Cut when another is over 2 minutes longer, and the longer ones
    Extended Cut; equal lengths with different picture shapes are Widescreen and Fullscreen.
    """
    if len(items) < 2:
        return {k: None for k, _d, _a in items}
    shortest = min(d for _k, d, _a in items)
    out: dict[str, str | None] = {}
    if max(d for _k, d, _a in items) - shortest > 120:
        for key, d, _a in items:
            out[key] = "Extended Cut" if d - shortest > 120 else "Theatrical Cut"
        return out
    for key, _d, aspect in items:
        out[key] = None if aspect is None else ("Fullscreen" if aspect < 1.5 else "Widescreen")
    return out
