"""The 2003 Battlestar Galactica miniseries as TMDB has it (section 3d), for TV tests."""
from __future__ import annotations

from disc_extras_namer.core.models import Episode, Movie, TvSeason

SPECIALS = [("The Lowdown", 20), ("Deleted Scenes", 21), ("Sketches And Art", 4),
            ("From Miniseries To Series", 9)]


def bsg() -> Movie:
    return Movie(kind="tv", tmdb_id=71365, title="Battlestar Galactica", year=2003, seasons=[
        TvSeason(number=0, name="Specials", episode_count=len(SPECIALS), episodes=[
            Episode(season=0, number=i, name=n, runtime_minutes=m)
            for i, (n, m) in enumerate(SPECIALS, start=1)]),
        TvSeason(number=1, name="Miniseries", episode_count=2, episodes=[
            Episode(season=1, number=1, name="Part 1", runtime_minutes=95),
            Episode(season=1, number=2, name="Part 2", runtime_minutes=90)])])
