import pytest

from disc_extras_namer.core import matching as m
from disc_extras_namer.core.models import Candidate, Proposal

TOL = m.Tolerance(3.0, 2.0)


def c(title, rt, precision="s", source="pasted", cid=None):
    return Candidate(id=cid or title, title=title, runtime_seconds=rt, precision=precision,
                     source=source)


@pytest.mark.parametrize("raw,clean", [
    ("ALIEN_DISC1", "Alien"),
    ("The.Matrix.BD.WS", "The Matrix"),
    ("BladeRunner_SPECIAL_EDITION_D1", "Blade Runner"),
    ("TheThing UHD", "The Thing"),
    ("Jaws DVD", "Jaws"),
    ("STAR_WARS_DISC_2", "Star Wars"),
])
def test_clean_hint(raw, clean):
    assert m.clean_hint(raw) == clean


def test_split_year_and_common_prefix():
    assert m.split_year("Alien 1979") == ("Alien", 1979)
    assert m.split_year("2001") == ("2001", None)
    assert m.common_prefix(["Alien_t00.mkv", "Alien_t01.mkv", "Alien_t12.mkv"]) == "Alien"


def test_tolerance_is_larger_of_seconds_or_percent():
    assert TOL.for_runtime(60) == 3.0
    assert TOL.for_runtime(4364) == pytest.approx(87.28)


def test_unique_match_and_no_match():
    cands = [c("Making Of", 425), c("Trailer", 130)]
    matches, needs = m.match_runtimes({"a": 426.5, "b": 999}, cands, TOL)
    assert matches["a"].candidate_id == "Making Of" and matches["a"].confidence == 0.95
    assert needs == ["b"]


def test_tie_is_needs_ai():
    cands = [c("A", 300), c("B", 302)]
    matches, needs = m.match_runtimes({"x": 301}, cands, TOL)
    assert matches == {} and needs == ["x"]


def test_fixed_point_resolves_tie_after_unique_claim():
    # file y only fits A; file x fits A and B. After y claims A, x is unique to B.
    cands = [c("A", 300), c("B", 305)]
    matches, needs = m.match_runtimes({"x": 302.5, "y": 297.5}, cands, TOL)
    assert matches["y"].candidate_id == "A"
    assert matches["x"].candidate_id == "B"
    assert needs == []


def test_minute_precision_window_and_confidence():
    cands = [c("Trailer", 120, "min")]
    matches, _ = m.match_runtimes({"t": 150}, cands, TOL)
    assert matches["t"].confidence == 0.85
    _, needs = m.match_runtimes({"t": 185}, cands, TOL)
    assert needs == ["t"]
    matches, _ = m.match_runtimes({"t": 88}, cands, TOL)  # 120-30-3 = 87
    assert "t" in matches


def test_tmdb_and_runtime_less_candidates_never_match():
    cands = [c("Teaser", 60, source="tmdb"), c("Gallery", None)]
    matches, needs = m.match_runtimes({"x": 60}, cands, TOL)
    assert matches == {} and needs == ["x"]


def test_find_junk_and_duplicates():
    assert m.find_junk({"a": 5, "b": 40}, 30) == {"a": "Shorter than the minimum length (30 s)"}
    dupes = m.find_duplicates([("t02.mkv", 100.2, 500), ("t01.mkv", 100.0, 500), ("t03.mkv", 100, 501)])
    assert dupes == {"t02.mkv": "Duplicate of t01.mkv"}


def test_tv_season_positive_and_negative():
    eps = [22 * 60, 22.5 * 60, 21.8 * 60, 23 * 60]
    assert m.looks_like_tv_season(eps)
    assert m.looks_like_tv_season(eps + [3 * 60])  # short extras do not matter
    assert not m.looks_like_tv_season(eps + [117 * 60])  # a feature is present
    assert not m.looks_like_tv_season(eps[:3])
    assert not m.looks_like_tv_season([20 * 60, 30 * 60, 45 * 60, 60 * 60])


def test_pick_main_feature_warns_on_runtime_mismatch():
    path, warn = m.pick_main_feature({"a": 142 * 60, "b": 600}, 117)
    assert path == "a" and "TMDB says 117 min, longest title is 142 min" in warn
    _, warn = m.pick_main_feature({"a": 118 * 60}, 117)
    assert warn is None


def test_resolve_conflicts_by_confidence_then_diff():
    p1 = Proposal(path="f1", candidate_id="A", confidence=0.95, title="Making Of",
                  category="featurettes", approved=True)
    p2 = Proposal(path="f2", candidate_id="A", confidence=0.95, title="Making Of",
                  category="featurettes", approved=True)
    p3 = Proposal(path="f3", candidate_id="A", confidence=0.7, title="Other", approved=True,
                  category="other")
    flagged = m.resolve_conflicts([p1, p2, p3], diffs={"f1": 4.0, "f2": 1.0})
    assert p2.candidate_id == "A" and p2.series_order == 0 and p2.approved
    assert set(flagged) == {"f1", "f3"}
    for loser in (p1, p3):
        assert loser.status == "needs_review" and not loser.approved
        assert loser.title == "Making Of" and loser.category == "featurettes"
        assert loser.candidate_id is None
    assert p1.series_order == 1 and p3.series_order == 2


@pytest.mark.parametrize("title,category", [
    ("Theatrical Trailer", "trailers"), ("TV Spots", "trailers"),
    ("Deleted Scenes", "deleted scenes"), ("Extended Scene: Ash", "deleted scenes"),
    ("Interview with Ridley Scott", "interviews"),
    ("The Beast Within: Making Alien", "behind the scenes"),
    ("Featurette", "featurettes"), ("A Documentary", "featurettes"),
    ("Photo Gallery", "other"), ("Storyboards", "other"), ("Gag Reel", "other"),
    ("Commentary Clips", "clips"), ("Something Else", "extras"),
])
def test_guess_category(title, category):
    assert m.guess_category(title) == category


def test_guess_category_prefers_hint():
    assert m.guess_category("Making Of", "featurettes") == "featurettes"
