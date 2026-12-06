"""Episodes on a disc: align files with TMDB episodes, and propose split points (decisions 49-50).

Pure functions; no I/O.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from disc_extras_namer.core.models import Episode

TOLERANCE = 0.10  # TMDB runtimes are whole minutes and often rounded
MAX_SPAN = 4  # one file may hold up to this many consecutive episodes
GAP_COST = 0.3  # an episode skipped between two matched files (missing from the disc)
AMBIGUOUS = 0.02  # another start episode this close in cost makes the alignment uncertain


@dataclass
class EpisodeMatch:
    path: str
    season: int
    first: int
    last: int
    error: float  # relative runtime error
    confidence: float
    reason: str


def _runtime(e: Episode) -> float | None:
    return e.runtime_minutes * 60.0 if e.runtime_minutes else None


def align(files: list[tuple[str, float]], episodes: list[Episode],
          tolerance: float = TOLERANCE) -> list[EpisodeMatch]:
    """Match files (in disc order) to episodes (in airing order).

    Each file takes one to MAX_SPAN consecutive episodes of one season whose summed runtime is
    within tolerance, or stays unmatched (an extra). Episodes before the first and after the last
    match are free to skip; gaps in between cost GAP_COST each.
    """
    eps = [e for e in episodes if _runtime(e)]
    if not files or not eps:
        return []
    n, m = len(files), len(eps)

    def span_cost(i: int, j: int, k: int) -> float | None:
        group = eps[j:j + k]
        if len(group) < k or len({e.season for e in group}) > 1:
            return None
        total = sum(_runtime(e) for e in group)
        err = abs(files[i][1] - total) / total
        return err if err <= tolerance else None

    @lru_cache(maxsize=None)
    def best(i: int, j: int, started: bool) -> tuple[float, tuple]:
        """Cost and choices for files[i:] with eps[j:] still available."""
        if i == n:
            return 0.0, ()
        options: list[tuple[float, tuple]] = []
        for k in range(1, MAX_SPAN + 1):  # listed first: on a tie, matching here wins
            err = span_cost(i, j, k) if j < m else None
            if err is None:
                continue
            cost, rest = best(i + 1, j + k, True)
            options.append((cost + err + 0.01 * (k - 1), ((j, k, err),) + rest))
        if j < m:  # skip episode j (free before the first match)
            cost, rest = best(i, j + 1, started)
            options.append((cost + (GAP_COST if started else 0.0), rest))
        # file i is not an episode: a heavy cost, so matching wins whenever it can
        cost, rest = best(i + 1, j, started)
        options.append((cost + 1.0, (None,) + rest))
        return min(options, key=lambda o: o[0])

    cost, choices = best(0, 0, False)
    picks = [c for c in choices if c is not None]
    if not picks:
        return []
    ambiguous = _ambiguous(best, cost, picks[0][0], m)
    best.cache_clear()
    out = []
    file_iter = iter(range(n))
    for choice in choices:
        i = next(file_iter)
        if choice is None:
            continue
        j, k, err = choice
        group = eps[j:j + k]
        conf = 0.5 if ambiguous else round(max(0.5, 0.95 - err), 2)
        names = ", ".join(f"E{e.number:02d}" for e in group)
        reason = (f"Runtime and disc order match {names} "
                  f"({err * 100:.0f}% off TMDB's {sum(_runtime(e) for e in group) / 60:.0f} min)")
        if ambiguous:
            reason += ". Several episode runs fit equally well: check the numbering"
        out.append(EpisodeMatch(files[i][0], group[0].season, group[0].number, group[-1].number,
                                err, conf, reason))
    return out


def _ambiguous(best, cost: float, first_j: int, m: int) -> bool:
    """True when starting from a later episode matches as many files at (almost) the same cost.

    A second disc of a season with equal-length episodes fits E01-E04 as well as E05-E08.
    """
    matched = sum(1 for c in best(0, 0, False)[1] if c is not None)
    for j in range(first_j + 1, m):
        alt_cost, alt = best(0, j, False)
        if sum(1 for c in alt if c is not None) == matched and \
                abs(alt_cost - cost) <= AMBIGUOUS * matched:
            return True
    return False


def split_points(chapter_starts: list[float], duration: float, runtimes: list[float]) -> list[int]:
    """1-based chapter numbers where pieces 2..k start, nearest each episode boundary.

    TMDB runtimes are scaled to the file's real length first. Empty when it cannot be done.
    """
    if len(runtimes) < 2 or len(chapter_starts) < len(runtimes) or not duration:
        return []
    scale = duration / sum(runtimes)
    out: list[int] = []
    elapsed, prev = 0.0, 0
    for rt in runtimes[:-1]:
        elapsed += rt * scale
        choices = [i for i in range(prev + 1, len(chapter_starts)) if chapter_starts[i] > 0]
        if not choices:
            return []
        idx = min(choices, key=lambda i: abs(chapter_starts[i] - elapsed))
        out.append(idx + 1)
        prev = idx
    return out
