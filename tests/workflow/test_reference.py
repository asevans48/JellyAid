"""Section 3e: TMDB descriptions for the AI; episodes and the movie itself picked by content."""
import threading
from pathlib import Path

from disc_extras_namer.core.models import (AiResult, Episode, MediaFile, Movie, ProbeInfo, Proposal,
                                           Session, TvSeason)
from disc_extras_namer.services import ai_text
from disc_extras_namer.workflow import pipeline, reference
from tests.fakes.files import FakeTitle
from tests.fakes.pipeline import deps_for, fake_session
from tools.fake_ai_server import FakeAi

PLOTS = ["Adama prepares the ship for decommissioning.", "The fleet jumps every 33 minutes.",
         "A water crisis hits the fleet.", "Starbuck is shot down on a moon.",
         "Apollo's raptor goes missing.", "Baltar sees a vision of Six.",
         "Tigh takes command.", "The election."]


def show(minutes=43, count=8):
    return Movie(kind="tv", tmdb_id=1972, title="Battlestar Galactica", year=2004,
                 overview="The survivors of humanity flee the Cylons.",
                 seasons=[TvSeason(number=1, episode_count=count, episodes=[
                     Episode(season=1, number=i, name=f"Episode Name {i}", runtime_minutes=minutes,
                             overview=PLOTS[i - 1]) for i in range(1, count + 1)])])


def reply(index, title, conf=0.92, reason="Transcript mentions the events in the summary"):
    return {"candidate_index": index, "title": title, "category": "other", "confidence": conf,
            "reason": reason}


def run(tmp_path, titles, movie, fake, kind="movie"):
    s, runner = fake_session(tmp_path / "rip", titles, movie=movie)
    s.kind, s.tv_seasons = kind, [1]
    res = pipeline.analyze(s, deps_for(tmp_path, runner, fake), threading.Event())
    return {Path(p).name: prop for p, prop in res.proposals.items()}, res, fake


# --- what the AI is shown ----------------------------------------------------------------

def test_episode_and_movie_candidates_carry_tmdb_descriptions():
    s = Session(kind="tv", tv_seasons=[1], movie=show())
    cands = reference.episode_candidates(s)
    assert [c.id for c in cands][:2] == ["ep-S01E01", "ep-S01E02"]
    lines = ai_text.candidate_lines(cands)
    assert lines[0] == ("1. S01E01 Episode Name 1 (about 43 min) [TMDB episode]: "
                        "Adama prepares the ship for decommissioning.")
    movie = Session(movie=Movie(title="Alien", year=1979, runtime_minutes=117,
                                overview="The crew of the Nostromo answers a distress call."))
    feature = reference.feature_candidate(movie)
    assert ai_text.candidate_lines([feature])[0].endswith("[the movie]: The crew of the Nostromo "
                                                          "answers a distress call.")
    text = ai_text.identify_text(ai_text.IdentifyContext(
        "Battlestar Galactica", 2004, 2580, kind="tv", overview="Humanity flees.", candidates=cands))
    assert text.startswith("TV show: Battlestar Galactica (2004)\nAbout it: Humanity flees.")
    assert reference.episode_candidates(Session(movie=show())) == []  # movie mode


def test_long_seasons_get_shorter_summaries():
    long = [ai_text.shorten("word " * 100, 60)]
    assert len(long[0]) <= 61 and long[0].endswith("…")
    s = Session(kind="tv", tv_seasons=[1], movie=show(count=8))
    for e in s.movie.seasons[0].episodes:
        e.overview = "x " * 400
    lines = ai_text.candidate_lines(reference.episode_candidates(s))
    assert sum(len(x) for x in lines) < ai_text.REFERENCE_CAP + 1000


# --- reconciling AI and disc order ---------------------------------------------------------

def prior(ep, conf=0.95, reason="Runtime and disc order match E01"):
    return Proposal(path="f.mkv", role="episode", season=1, episode=ep, title="T", confidence=conf,
                    source="runtime", approved=conf >= 0.8, reason=reason)


def ai_pick(ep, conf=0.9):
    return Proposal(path="f.mkv", role="episode", season=1, episode=ep, title="T", confidence=conf,
                    source="ai", reason="AI: plot fits")


def test_reconcile_rules():
    agree = reference.reconcile_episode(prior(1, 0.5, "x. Several episode runs fit equally well: "
                                                      "check the numbering"), ai_pick(1))
    assert agree.approved and agree.confidence >= 0.9 and "check the numbering" not in agree.reason
    ai_wins = reference.reconcile_episode(prior(1, 0.5), ai_pick(5))
    assert ai_wins.episode == 5 and not ai_wins.approved and "Disc order suggested S01E01" in ai_wins.reason
    order_wins = reference.reconcile_episode(prior(1, 0.95), ai_pick(5))
    assert order_wins.episode == 1 and not order_wins.approved and "suggested S01E05" in order_wins.reason
    extra = Proposal(path="f.mkv", role="extra", title="Recap", confidence=0.85, source="ai")
    assert "not an episode" in reference.reconcile_episode(prior(1), extra).reason
    manual = Proposal(path="f.mkv", role="extra", title="f", source="manual")
    assert reference.reconcile_episode(prior(1), manual) == prior(1)
    renamed = reference.reconcile_episode(prior(1, reason="“Part 1” would make Jellyfin…"), ai_pick(1))
    assert not renamed.approved


def test_two_rows_on_one_episode():
    a, b = ai_pick(3, 0.95), ai_pick(3, 0.7)
    a.path, b.path = "a.mkv", "b.mkv"
    assert reference.resolve_episode_claims({"a": a, "b": b}) == 1
    assert a.status != "needs_review"
    assert b.status == "needs_review" and "a.mkv also matches S01E03" in b.reason


# --- the movie itself and its versions -----------------------------------------------------

def test_version_labels_and_cut_names():
    from disc_extras_namer.core import naming
    assert naming.suggest_version_labels([("a", 7020, 1.78), ("b", 8280, 1.78)]) == \
        {"a": "Theatrical Cut", "b": "Extended Cut"}
    assert naming.suggest_version_labels([("a", 7020, 1.78), ("b", 7025, 1.33)]) == \
        {"a": "Widescreen", "b": "Fullscreen"}
    assert naming.suggest_version_labels([("a", 7020, None)]) == {"a": None}
    assert naming.cut_from_text("Alien Director's Cut") == "Director's Cut"
    assert naming.cut_from_text("Alien") is None


def test_feature_paths():
    assert reference.feature_paths({"a": 7000, "b": 5700, "c": 600}, 117) == ["a", "b"]
    assert reference.feature_paths({"a": 3500, "b": 3700}, None) == ["b"]


ALIEN = Movie(tmdb_id=348, title="Alien", year=1979, runtime_minutes=117,
              overview="The crew of the Nostromo answers a distress call.")
CUTS = [FakeTitle("t00.mkv", 117 * 60, size=9000), FakeTitle("t01.mkv", 138 * 60, size=9500),
        FakeTitle("t02.mkv", 95 * 60, size=4000), FakeTitle("t03.mkv", 425, size=300)]


def test_ai_finds_both_cuts_and_the_long_documentary(tmp_path):
    fake = FakeAi(rules=[
        ("runtime 1:57:00", reply(1, "Alien", reason="Nostromo crew answers the distress call")),
        ("runtime 2:18:00", reply(1, "Alien Director's Cut", reason="Director's Cut title card")),
        ("runtime 1:35:00", reply(None, "The Beast Within", conf=0.85, reason="Documentary"))])
    rows, res, fake = run(tmp_path, CUTS, ALIEN, fake)
    sent = " ".join(str(r["body"]) for r in fake.requests if r["path"].endswith("chat/completions"))
    assert "[the movie]: The crew of the Nostromo answers a distress call." in sent
    assert "About it: The crew of the Nostromo" in sent
    mains = {n: p for n, p in rows.items() if p.role == "main"}
    assert set(mains) == {"t00.mkv", "t01.mkv"}
    assert mains["t01.mkv"].version_label == "Director's Cut"
    assert mains["t00.mkv"].version_label == "Theatrical Cut"
    assert all(p.status == "needs_review" for p in mains.values())
    assert rows["t02.mkv"].role == "extra" and rows["t02.mkv"].title == "The Beast Within"
    assert ("analyze", "2 versions of the movie found") in res.log


def test_no_title_recognised_falls_back_to_the_longest(tmp_path):
    rows, res, _ = run(tmp_path, CUTS, ALIEN, FakeAi())
    main = [n for n, p in rows.items() if p.role == "main"]
    assert main == ["t01.mkv"] and rows["t01.mkv"].status == "needs_review"


def test_one_feature_needs_no_ai_check(tmp_path):
    rows, res, fake = run(tmp_path, [CUTS[0], CUTS[3]], ALIEN, FakeAi())
    assert rows["t00.mkv"].role == "main" and rows["t00.mkv"].source == "rule"
    assert res.features == []


def test_without_ai_other_long_titles_are_flagged_as_possible_versions(tmp_path):
    s, runner = fake_session(tmp_path / "rip", CUTS, movie=ALIEN)
    res = pipeline.analyze(s, deps_for(tmp_path, runner), threading.Event())
    rows = {Path(p).name: prop for p, prop in res.proposals.items()}
    assert rows["t00.mkv"].role == "main" or rows["t01.mkv"].role == "main"
    other = rows["t00.mkv"] if rows["t01.mkv"].role == "main" else rows["t01.mkv"]
    assert "another version of the movie" in other.reason


# --- episodes by content ---------------------------------------------------------------------

DISC2 = [FakeTitle(f"t0{i}.mkv", 43 * 60 + i, size=3000 + i) for i in range(1, 5)]


def test_ai_places_disc_two_episodes_that_runtimes_cannot(tmp_path):
    fake = FakeAi(rules=[(f"runtime 43:0{i}", reply(4 + i, f"Episode Name {4 + i}"))
                         for i in range(1, 5)])
    rows, res, fake = run(tmp_path, DISC2, show(), fake, kind="tv")
    assert [rows[f"t0{i}.mkv"].episode for i in range(1, 5)] == [5, 6, 7, 8]
    assert all(rows[f"t0{i}.mkv"].status == "needs_review" for i in range(1, 5))
    assert "Disc order suggested S01E01" in rows["t01.mkv"].reason


def test_ai_agreeing_with_disc_order_approves(tmp_path):
    fake = FakeAi(rules=[(f"runtime 43:0{i}", reply(i, f"Episode Name {i}")) for i in range(1, 5)])
    rows, _, _ = run(tmp_path, DISC2, show(), fake, kind="tv")
    assert [(rows[f"t0{i}.mkv"].episode, rows[f"t0{i}.mkv"].approved) for i in range(1, 5)] == \
        [(1, True), (2, True), (3, True), (4, True)]
    assert "The AI agrees" in rows["t01.mkv"].reason


def test_ai_failure_keeps_the_disc_order(tmp_path):
    rows, _, _ = run(tmp_path, DISC2, show(), FakeAi(not_media_mode=True), kind="tv")
    assert [rows[f"t0{i}.mkv"].episode for i in range(1, 5)] == [1, 2, 3, 4]


def test_finish_features_helper_without_probe():
    props = {"a": Proposal(path="a", role="extra", title="x")}
    files = {"a": MediaFile(path="a", size=1, mtime=0, probe=ProbeInfo(duration=10.0))}
    assert "longest" in reference.finish_features(props, ["a"], files, "Alien")
    assert props["a"].role == "main" and not props["a"].approved
    assert reference.finish_features({}, [], {}, "Alien") == ""
