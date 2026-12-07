"""Runtime matching, junk/duplicate/TV detection, conflicts and hint cleaning."""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass
from typing import Iterable

from disc_extras_namer.core.models import Candidate, Proposal
from disc_extras_namer.utils.text import natural_key

# --- hint cleaning ---------------------------------------------------------

_PHRASES = re.compile(
    r"\b(?:special|collector'?s|limited|anniversary|ultimate)\s+edition\b|\bblu[\s-]?ray\b",
    re.IGNORECASE)
_DROP = re.compile(
    r"^(?:disc\d*|disk\d*|d\d+|cd\d*|bd\d*|dvd\d*|ws|fs|uhd|4k|hd|hdr|bluray|bd50|bd25|"
    r"dvd9|dvd5|pal|ntsc|r\d|region\d|rip|remux|title\d*|t\d\d)$",
    re.IGNORECASE)
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_YEAR = re.compile(r"\b(19[0-9]{2}|20[0-9]{2})\b")


def clean_hint(text: str) -> str:
    """Turn a disc name, folder name or file prefix into a TMDB search query."""
    text = re.sub(r"[_.]+", " ", text)
    text = _PHRASES.sub(" ", text)
    text = re.sub(r"\b(?:disc|disk|cd|dvd|bd)\s*\d+\b", " ", text, flags=re.IGNORECASE)
    text = _CAMEL.sub(" ", text)
    text = re.sub(r"[\[\](){}]", " ", text)
    words = [w for w in text.split() if not _DROP.match(w)]
    text = " ".join(words).strip(" -")
    if text.isupper():
        text = text.title()
    return text


def split_year(text: str) -> tuple[str, int | None]:
    """'Alien 1979' -> ('Alien', 1979). Only a trailing year is taken."""
    m = re.search(r"\s*\(?(19\d{2}|20\d{2})\)?\s*$", text)
    if m and m.start() > 0:
        return text[: m.start()].strip(), int(m.group(1))
    return text, None


def common_prefix(names: Iterable[str]) -> str:
    names = list(names)
    if not names:
        return ""
    first, last = min(names), max(names)
    i = 0
    while i < min(len(first), len(last)) and first[i] == last[i]:
        i += 1
    return re.sub(r"[\s_\-.]*(?:t|title)?\d*$", "", first[:i], flags=re.IGNORECASE)


# --- runtime matching ------------------------------------------------------

@dataclass(frozen=True)
class Tolerance:
    seconds: float = 3.0
    percent: float = 2.0

    def for_runtime(self, runtime: float) -> float:
        return max(self.seconds, runtime * self.percent / 100.0)


@dataclass
class RuntimeMatch:
    candidate_id: str
    confidence: float
    diff: float


def window(candidate: Candidate, tol: Tolerance) -> tuple[float, float] | None:
    rt = candidate.runtime_seconds
    if rt is None or candidate.source in ("tmdb", "episode", "feature"):  # see decisions 49, 57
        return None
    t = tol.for_runtime(rt)
    if candidate.precision == "min":
        return rt - 30 - t, rt + 59 + t
    return rt - t, rt + t


def match_runtimes(
    durations: dict[str, float], candidates: list[Candidate], tol: Tolerance
) -> tuple[dict[str, RuntimeMatch], list[str]]:
    """Fixed-point runtime matching (decisions 1-3).

    Returns (matches by path, paths still needing AI).
    """
    windows = {c.id: w for c in candidates if (w := window(c, tol)) is not None}
    by_id = {c.id: c for c in candidates}
    remaining_files = sorted(durations, key=natural_key)
    remaining = set(windows)
    matches: dict[str, RuntimeMatch] = {}
    changed = True
    while changed:
        changed = False
        claimed: set[str] = set()
        for path in list(remaining_files):
            d = durations[path]
            hits = [cid for cid in remaining if windows[cid][0] <= d <= windows[cid][1]]
            if len(hits) == 1:
                cid = hits[0]
                c = by_id[cid]
                conf = 0.85 if c.precision == "min" else 0.95
                matches[path] = RuntimeMatch(cid, conf, abs(d - (c.runtime_seconds or 0)))
                claimed.add(cid)
                remaining_files.remove(path)
                changed = True
        remaining -= claimed
    return matches, remaining_files


# --- classification --------------------------------------------------------

def find_junk(durations: dict[str, float], min_seconds: float) -> dict[str, str]:
    return {p: f"Shorter than the minimum length ({int(min_seconds)} s)"
            for p, d in durations.items() if d < min_seconds}


def find_duplicates(files: list[tuple[str, float, int]]) -> dict[str, str]:
    """Same duration (within 0.5 s) and same byte size: keep the first in disc order."""
    out: dict[str, str] = {}
    kept: list[tuple[str, float, int]] = []
    for path, dur, size in sorted(files, key=lambda f: natural_key(f[0])):
        twin = next((k for k in kept if k[2] == size and abs(k[1] - dur) <= 0.5), None)
        if twin:
            out[path] = f"Duplicate of {_name(twin[0])}"
        else:
            kept.append((path, dur, size))
    return out


def looks_like_tv_season(durations: Iterable[float]) -> bool:
    """Decision 13."""
    values = list(durations)
    episodes = [d for d in values if 18 * 60 <= d <= 65 * 60]
    if len(episodes) < 4:
        return False
    median = statistics.median(episodes)
    close = [d for d in episodes if abs(d - median) <= 0.10 * median]
    if len(close) < 4:
        return False
    return not any(d > 1.5 * median for d in values)


def pick_main_feature(
    durations: dict[str, float], tmdb_runtime_minutes: int | None
) -> tuple[str | None, str | None]:
    """Longest file, plus a warning when TMDB disagrees by more than 5 minutes."""
    if not durations:
        return None, None
    path = max(durations, key=lambda p: (durations[p], natural_key(p)))
    warning = None
    if tmdb_runtime_minutes:
        longest_min = durations[path] / 60.0
        if abs(longest_min - tmdb_runtime_minutes) > 5:
            warning = (f"TMDB says {tmdb_runtime_minutes} min, longest title is "
                       f"{round(longest_min)} min; this may be an extended cut or the wrong movie")
    return path, warning


def resolve_conflicts(proposals: list[Proposal], diffs: dict[str, float] | None = None) -> list[str]:
    """Decisions 4 and 42. Returns the paths flagged for review."""
    diffs = diffs or {}
    claims: dict[str, list[Proposal]] = {}
    for p in proposals:
        if p.role == "extra" and p.candidate_id:
            claims.setdefault(p.candidate_id, []).append(p)
    flagged: list[str] = []
    for group in claims.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda p: (-p.confidence, diffs.get(p.path, float("inf")),
                                  natural_key(p.path)))
        winner = group[0]
        winner.series_order = 0
        for order, loser in enumerate(group[1:], start=1):
            loser.title = winner.title
            loser.category = winner.category
            loser.candidate_id = None
            loser.status = "needs_review"
            loser.approved = False
            loser.series_order = order
            loser.reason = (loser.reason + "; " if loser.reason else "") + \
                f"also claimed by {_name(winner.path)}, numbered after it"
            flagged.append(loser.path)
    return flagged


def _name(path: str) -> str:
    return re.split(r"[\\/]", path)[-1]


_CATEGORY_WORDS: list[tuple[str, str]] = [
    (r"\b(?:trailers?|teasers?|tv spots?|promos?)\b", "trailers"),
    (r"\b(?:deleted|extended|alternate|alternative|cut) scenes?\b|\bouttakes?\b", "deleted scenes"),
    (r"\binterviews?\b|\bin conversation\b|\bq ?& ?a\b", "interviews"),
    (r"\bbehind the scenes\b|\bmaking[ -]of\b|\bmaking\b|\bon set\b|\bproduction\b|\brehearsals?\b",
     "behind the scenes"),
    (r"\bfeaturettes?\b|\bdocumentar(?:y|ies)\b|\bretrospective\b", "featurettes"),
    (r"\bshort films?\b|\bshorts?\b", "shorts"),
    (r"\bscenes?\b", "scenes"),
    (r"\bclips?\b", "clips"),
    (r"\bgaller(?:y|ies)\b|\bstoryboards?\b|\bmenus?\b|\bstills\b|\bbloopers?\b|\bgag reel\b",
     "other"),
]


def guess_category(title: str, hint: str | None = None) -> str:
    """Category for a runtime-matched candidate: TMDB hint first, then keywords, else extras."""
    if hint:
        return hint
    low = title.lower()
    for pattern, category in _CATEGORY_WORDS:
        if re.search(pattern, low):
            return category
    return "extras"
