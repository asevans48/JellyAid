"""Which seasons a TV disc holds: the AI guesses, the user decides (section 3f, decision 63). Qt-free."""
from __future__ import annotations

import hashlib
import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from disc_extras_namer.core import naming
from disc_extras_namer.core.models import Episode, Session
from disc_extras_namer.services import ai_text
from disc_extras_namer.utils import atomic
from disc_extras_namer.utils.text import natural_key

log = logging.getLogger(__name__)
CACHE_VERSION = 1
FetchSeason = Callable[[int], list[Episode]]


@dataclass
class SeasonChoice:
    seasons: list[int]
    reason: str = ""
    episodes: dict[int, list[Episode]] = field(default_factory=dict)  # fetched from TMDB
    cached: bool = False


def season_info(s: Session, durations: dict[str, float]) -> dict:
    """What the AI is shown: names, file runtimes and the show's seasons."""
    movie = s.movie
    folder = Path(s.files[0].path).parent.name if s.files else ""
    files = [{"name": Path(p).name, "minutes": round(d / 60, 1)}
             for p, d in sorted(durations.items(), key=lambda kv: natural_key(kv[0]))]
    seasons = [{"number": x.number, "name": x.name, "episodes": x.episode_count,
                "first_aired": x.air_date[:4]}
               for x in (movie.seasons if movie else []) if x.number != 0]
    disc = s.disc
    return {
        "show": naming.show_prefix(s.effective_title() or "Untitled", s.effective_year()),
        "disc_name": disc.disc_name if disc else "", "volume_label": disc.volume_label if disc else "",
        "folder": folder, "episode_minutes": movie.runtime_minutes if movie else None,
        "files": files, "seasons": seasons,
        "name_rule_guess": naming.guess_season(disc.disc_name if disc else "",
                                               disc.volume_label if disc else "", folder),
    }


def cache_key(info: dict, model: str) -> str:
    raw = json.dumps([CACHE_VERSION, model, info], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def guess(s: Session, durations: dict[str, float], ai, cache_dir: Path, model: str,
          fetch_season: FetchSeason | None = None,
          cancel: threading.Event | None = None) -> SeasonChoice | None:
    """Ask the AI (cached) and load missing episode lists. None when it cannot say."""
    movie = s.movie
    valid = {x.number for x in (movie.seasons if movie else []) if x.number != 0}
    if ai is None or not valid or not durations:
        return None
    info = season_info(s, durations)
    cache_file = cache_dir / f"seasons-{cache_key(info, model)}.json"
    cached = atomic.read_json(cache_file)
    if cached and set(cached.get("seasons") or []) <= valid and cached.get("seasons"):
        choice = SeasonChoice(sorted(cached["seasons"]), cached.get("reason", ""), cached=True)
    else:
        try:
            answer = ai.guess_seasons(info, valid, cancel)
        except ai_text.AiError as exc:
            log.info("Season guess failed: %s", exc)
            return None
        atomic.write_json(cache_file, {"seasons": answer.seasons, "reason": answer.reason})
        choice = SeasonChoice(answer.seasons, answer.reason)
    for n in choice.seasons:
        season = next(x for x in movie.seasons if x.number == n)
        if season.episodes or fetch_season is None:
            continue
        try:
            choice.episodes[n] = fetch_season(n)
        except Exception as exc:  # TMDB down: episodes are numbered by hand in Review
            log.info("Could not load season %s from TMDB: %s", n, exc)
    return choice


def apply_choice(s: Session, choice: SeasonChoice) -> bool:
    """Use the guess unless the user chose the seasons. Returns True when s changed."""
    if s.tv_seasons_source == "user":
        return False
    if s.movie:
        for season in s.movie.seasons:
            if season.number in choice.episodes and not season.episodes:
                season.episodes = choice.episodes[season.number]
    changed = sorted(s.tv_seasons) != choice.seasons or s.tv_seasons_source != "ai"
    s.tv_seasons, s.tv_seasons_source = list(choice.seasons), "ai"
    return changed


def describe(choice: SeasonChoice) -> str:
    names = ", ".join(str(n) for n in choice.seasons)
    word = "season" if len(choice.seasons) == 1 else "seasons"
    return (f"AI guessed {word} {names}" + (f": {choice.reason}" if choice.reason else "")
            + (" (cached)" if choice.cached else ""))
