"""Decision 63: the AI guesses the seasons on a TV disc; the user's choice always wins."""
import json
import threading
from pathlib import Path

from disc_extras_namer.core.models import DiscScan, Episode, Movie, Session, TvSeason
from disc_extras_namer.services import ai_text
from disc_extras_namer.workflow import pipeline, seasons
from tests.fakes.files import FakeTitle
from tests.fakes.pipeline import deps_for, fake_session
from tools.fake_ai_server import FakeAi


def show(loaded=(1,)):
    return Movie(kind="tv", tmdb_id=1972, title="Battlestar Galactica", year=2004,
                 runtime_minutes=43, seasons=[
                     TvSeason(number=n, name=f"Season {n}", episode_count=4,
                              air_date=f"{2003 + n}-10-01",
                              episodes=[Episode(season=n, number=i, name=f"S{n} Ep {i}",
                                                runtime_minutes=43) for i in range(1, 5)]
                              if n in loaded else [])
                     for n in (1, 2, 3)])


DISC = [FakeTitle(f"t0{i}.mkv", 43 * 60 + i, size=900 + i) for i in range(4)]


def session(tmp_path, source="name"):
    s, runner = fake_session(tmp_path / "BSG_S2_D1", DISC, movie=show())
    s.kind, s.tv_seasons, s.tv_seasons_source = "tv", [1], source
    s.disc = DiscScan(drive="D:", volume_label="BSG_S2_D1", disc_name="Battlestar Galactica S2")
    return s, runner


def season_requests(fake):
    return [json.loads(r["body"]) for r in fake.requests
            if b"disc_seasons" in r["body"]]


def test_info_shows_names_runtimes_and_seasons(tmp_path):
    s, _ = session(tmp_path)
    info = seasons.season_info(s, {f.path: 43 * 60.0 for f in s.files})
    assert info["volume_label"] == "BSG_S2_D1" and info["folder"] == "BSG_S2_D1"
    assert info["name_rule_guess"] == 2
    assert info["seasons"][1] == {"number": 2, "name": "Season 2", "episodes": 4,
                                  "first_aired": "2005"}
    assert [f["minutes"] for f in info["files"]] == [43.0] * 4


def test_ai_guess_is_used_and_missing_episodes_are_fetched(tmp_path):
    s, runner = session(tmp_path)
    fake = FakeAi(seasons_reply={"seasons": [2, 0, 9], "reason": "Disc name says S2"})
    fetched = []

    def fetch(n):
        fetched.append(n)
        return [Episode(season=n, number=i, name=f"S{n} Ep {i}", runtime_minutes=43)
                for i in range(1, 5)]

    res = pipeline.analyze(s, deps_for(tmp_path, runner, fake, fetch_season=fetch),
                           threading.Event())
    assert res.seasons.seasons == [2] and fetched == [2]  # 0 and 9 are not seasons to use
    assert ("analyze", "AI guessed season 2: Disc name says S2") in res.log
    eps = sorted((p.season, p.episode) for p in res.proposals.values() if p.role == "episode")
    assert eps == [(2, 1), (2, 2), (2, 3), (2, 4)]
    assert len(season_requests(fake)) == 1
    assert s.tv_seasons == [1]  # analyze works on a copy; the UI merges the result

    target = Session(kind="tv", movie=show(), tv_seasons=[1])
    assert seasons.apply_choice(target, res.seasons)
    assert target.tv_seasons == [2] and target.tv_seasons_source == "ai"
    assert len(target.movie.seasons[1].episodes) == 4


def test_the_answer_is_cached(tmp_path):
    s, runner = session(tmp_path)
    fake = FakeAi(seasons_reply={"seasons": [2], "reason": "S2"})
    deps = deps_for(tmp_path, runner, fake)
    durations = {f.path: 2580.0 for f in s.files}
    first = seasons.guess(s, durations, deps.ai, deps.cache_dir, "vision")
    again = seasons.guess(s, durations, deps.ai, deps.cache_dir, "vision")
    assert (first.seasons, first.cached, again.seasons, again.cached) == ([2], False, [2], True)
    assert len(season_requests(fake)) == 1
    assert seasons.describe(again) == "AI guessed season 2: S2 (cached)"


def test_user_choice_is_never_replaced(tmp_path):
    s, runner = session(tmp_path, source="user")
    fake = FakeAi(seasons_reply={"seasons": [2], "reason": "S2"})
    res = pipeline.analyze(s, deps_for(tmp_path, runner, fake), threading.Event())
    assert res.seasons is None and season_requests(fake) == []
    assert not seasons.apply_choice(s, seasons.SeasonChoice([2]))
    assert s.tv_seasons == [1]


def test_no_usable_answer_keeps_the_name_guess(tmp_path):
    s, runner = session(tmp_path)
    fake = FakeAi(seasons_reply={"seasons": [7], "reason": "?"})
    deps = deps_for(tmp_path, runner, fake)
    assert seasons.guess(s, {s.files[0].path: 60.0}, deps.ai, deps.cache_dir, "vision") is None
    assert len(season_requests(fake)) == 2  # one retry after the invalid answer
    assert seasons.guess(s, {}, deps.ai, deps.cache_dir, "vision") is None
    assert seasons.guess(s, {"x": 1.0}, None, deps.cache_dir, "vision") is None


def test_parse_seasons():
    assert ai_text.parse_seasons('```json\n{"seasons": [3, 2, 2], "reason": "x"}\n```',
                                 {1, 2, 3}).seasons == [2, 3]
    try:
        ai_text.parse_seasons('{"seasons": [], "reason": ""}', {1})
    except ai_text.AiValidationError as exc:
        assert "at least one" in str(exc)
    else:
        raise AssertionError("expected a validation error")


def test_tv_extras_get_the_ais_season_and_movies_never(tmp_path):
    titles = [FakeTitle("t00.mkv", 43 * 60, size=900), FakeTitle("t09.mkv", 12 * 60, size=50)]
    reply = {"candidate_index": None, "title": "Season Two Look", "category": "featurettes",
             "confidence": 0.9, "reason": "Title card", "season": 2}
    s, runner = fake_session(tmp_path / "rip", titles, movie=show(loaded=(1, 2)))
    s.kind, s.tv_seasons, s.tv_seasons_source = "tv", [2], "user"
    res = pipeline.analyze(s, deps_for(tmp_path, runner, FakeAi(rules=[("runtime 12:00", reply)])),
                           threading.Event())
    extra = next(p for p in res.proposals.values() if Path(p.path).name == "t09.mkv")
    assert (extra.role, extra.season) == ("extra", 2)

    # a movie: the reply's season is ignored
    s2, runner2 = fake_session(tmp_path / "rip2", titles[1:])
    res2 = pipeline.analyze(s2, deps_for(tmp_path / "m", runner2,
                                         FakeAi(rules=[("runtime 12:00", reply)])),
                            threading.Event())
    assert all(p.season is None for p in res2.proposals.values())
