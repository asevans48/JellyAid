"""TV shows in Analyze and Review: episode rows, safe titles, specials and splits (section 3d).

Qt-free. The pipeline calls assign_episodes; the Review page calls run_split.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Callable

from disc_extras_namer.core import episodes, naming
from disc_extras_namer.core.models import Candidate, MediaFile, Movie, Proposal, Session
from disc_extras_namer.services import mkvmerge, tmdb
from disc_extras_namer.utils.text import format_duration, natural_key

log = logging.getLogger(__name__)
GREEN = 0.8


def episode_titles(show: Movie | None) -> dict[tuple[int, int], tuple[str, str | None]]:
    """(season, episode) -> (safe title, reason when rewritten), numbered per season."""
    out: dict[tuple[int, int], tuple[str, str | None]] = {}
    for season in (show.seasons if show else []):
        eps = sorted(season.episodes, key=lambda e: e.number)
        for e, safe in zip(eps, naming.safe_episode_titles([e.name for e in eps])):
            out[(e.season, e.number)] = safe
    return out


def disc_order(f: MediaFile) -> tuple:
    return (f.makemkv_title if f.makemkv_title is not None else 10**6, natural_key(f.path))


def specials(s: Session) -> list[Candidate]:
    """TMDB Season 0 episodes, offered as extra candidates (decision 51)."""
    if s.kind != "tv" or not s.movie:
        return []
    return tmdb.special_candidates(s.movie)


def assign_episodes(s: Session, free: dict[str, float], props: dict[str, Proposal],
                    on_status: Callable[[str, str], None]) -> str:
    """Make episode rows for files that line up with the chosen seasons. Returns a log line."""
    show = s.movie
    eps = show.episodes([n for n in s.tv_seasons if n != 0]) if show else []
    if not eps:
        return "No TMDB episode list for the chosen seasons: set episode numbers in Review"
    files = {f.path: f for f in s.files}
    todo = sorted((files[p] for p in free if p not in props), key=disc_order)
    matches = episodes.align([(f.path, free[f.path]) for f in todo], eps)
    titles = episode_titles(show)
    by_key = {(e.season, e.number): e for e in eps}
    for m in matches:
        props[m.path] = episode_proposal(m, titles, by_key, files[m.path])
        on_status(m.path, "Episode " + naming.episode_code(m.season, m.first,
                                                           m.last if m.last > m.first else None))
    return f"{len(matches)} files matched to episodes by runtime and disc order"


def episode_proposal(m: episodes.EpisodeMatch, titles, by_key, f: MediaFile) -> Proposal:
    numbers = list(range(m.first, m.last + 1))
    names = [titles.get((m.season, n), (by_key[(m.season, n)].name, None)) for n in numbers]
    title = " & ".join(t for t, _ in names) if len(names) > 1 else names[0][0]
    reasons = [m.reason] + [r for _, r in names if r]
    prop = Proposal(path=m.path, role="episode", title=title, season=m.season, episode=m.first,
                    episode_end=m.last if m.last > m.first else None, confidence=m.confidence,
                    source="runtime")
    review = m.confidence < GREEN or any(r for _, r in names)
    if len(numbers) > 1:
        review = True
        runtimes = [(by_key[(m.season, n)].runtime_minutes or 0) * 60.0 for n in numbers]
        starts = f.probe.chapter_starts if f.probe else []
        cut = episodes.split_points(starts, f.probe.duration if f.probe else 0, runtimes)
        if cut:
            prop.split_chapters = cut
            where = ", ".join(f"chapter {c} ({format_duration(starts[c - 1])})" for c in cut)
            reasons.append(f"Holds {len(numbers)} episodes: split before {where}, or keep it as "
                           "one file")
        else:
            reasons.append(f"Holds {len(numbers)} episodes and has too few chapters to split; it "
                           "will be named as one file")
    prop.reason = ". ".join(reasons)
    prop.status = "needs_review" if review else "ok"
    prop.approved = not review
    return prop


def special_proposal(path: str, c: Candidate, confidence: float, source: str, reason: str) -> Proposal:
    title, why = naming.safe_episode_titles([c.title])[0]
    review = confidence < GREEN or bool(why)
    return Proposal(path=path, role="episode", season=0, episode=c.episode, title=title,
                    candidate_id=c.id, confidence=confidence, source=source,
                    reason=". ".join(x for x in (reason, why) if x),
                    approved=not review, status="needs_review" if review else "ok")


# --- splitting (decision 50) ---------------------------------------------------------

def split_pieces(prop: Proposal, chapters: list[int]) -> list[tuple[int, int]]:
    """(season, episode) for each piece, when the split matches the episode count."""
    if prop.season is None or prop.episode is None:
        return []
    last = prop.episode_end or prop.episode
    if len(chapters) + 1 != last - prop.episode + 1:
        return []
    return [(prop.season, n) for n in range(prop.episode, last + 1)]


def run_split(s: Session, path: str, chapters: list[int], exe: str, runner,
              titles: dict[tuple[int, int], tuple[str, str | None]],
              on_progress=None, cancel: threading.Event | None = None) -> dict[str, Proposal]:
    """Split one file; returns the new rows (pieces, and the original marked as split)."""
    prop = s.proposals[path]
    pieces = mkvmerge.split(exe, path, chapters, runner, on_progress, cancel)
    numbers = split_pieces(prop, chapters)
    out: dict[str, Proposal] = {}
    for i, piece in enumerate(pieces):
        if numbers:
            season, ep = numbers[i]
            title, why = titles.get((season, ep), (f"Episode {ep}", None))
            out[piece] = Proposal(path=piece, role="episode", season=season, episode=ep,
                                  title=title, source="manual", confidence=1.0, split_from=path,
                                  approved=not why, status="needs_review" if why else "ok",
                                  reason=f"Piece {i + 1} of {Path(path).name}" +
                                         (f". {why}" if why else ""))
        else:
            out[piece] = Proposal(path=piece, role="episode", season=prop.season, title="",
                                  source="manual", split_from=path, status="needs_review",
                                  reason=f"Piece {i + 1} of {Path(path).name}: set the episode")
    out[path] = prop.model_copy(update={
        "role": "skip", "approved": False, "source": "manual", "status": "ok", "split_chapters": [],
        "reason": f"Split into {len(pieces)} files; the original stays in staging"})
    return out


def merge_split(s: Session, rows: dict[str, Proposal], files: list[MediaFile]) -> None:
    """Add the pieces to the session (UI thread)."""
    known = {f.path for f in s.files}
    s.files.extend(f for f in files if f.path not in known)
    s.proposals.update(rows)
    pieces = [p for p in rows if rows[p].split_from]
    if pieces:
        s.log("split", f"Split {Path(rows[pieces[0]].split_from).name} into {len(pieces)} files")


def suggest_episode_versions(s: Session) -> int:
    """Decision 65: when two rows have the same episode code, suggest labels for the unlabelled
    ones from aspect ratio and length (Widescreen, Fullscreen, Extended Cut). Returns how many."""
    files = {f.path: f for f in s.files}
    groups: dict[str, list[Proposal]] = {}
    for p in s.proposals.values():
        if p.role == "episode" and p.season is not None and p.episode is not None:
            groups.setdefault(naming.episode_code(p.season, p.episode, p.episode_end), []).append(p)
    count = 0
    for group in groups.values():
        if len(group) < 2:
            continue
        probes = {p.path: files[p.path].probe if p.path in files else None for p in group}
        durations = {k: (v.duration or 0) if v else 0 for k, v in probes.items()}
        shortest = min(durations.values())
        taken = {naming.clean_version_label(p.version_label).casefold() for p in group
                 if p.version_label}
        for p in group:
            if p.version_label:
                continue
            probe = probes[p.path]
            label = naming.suggest_version_label(probe.display_aspect if probe else None,
                                                 durations[p.path] - shortest)
            if label and label.casefold() not in taken:
                p.version_label = label
                taken.add(label.casefold())
                count += 1
    return count
