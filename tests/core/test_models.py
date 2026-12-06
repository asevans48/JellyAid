import pytest
from pydantic import ValidationError

from disc_extras_namer.core.models import (
    CATEGORIES, AiResult, Movie, ProbeInfo, Proposal, Session,
)


def test_categories_exact():
    assert CATEGORIES == ("behind the scenes", "deleted scenes", "interviews", "scenes", "samples",
                          "shorts", "featurettes", "clips", "other", "extras", "trailers")


def test_ai_result_rejects_unknown_category():
    with pytest.raises(ValidationError):
        AiResult(candidate_index=None, title="x", category="bloopers", confidence=0.5, reason="")


def test_display_aspect_uses_sar():
    assert ProbeInfo(width=720, height=480, sar="32:27").display_aspect == pytest.approx(16 / 9, 0.01)
    assert ProbeInfo(width=720, height=480, sar="8:9").display_aspect == pytest.approx(4 / 3, 0.01)
    assert ProbeInfo(width=1920, height=1080, sar="0:1").display_aspect == pytest.approx(16 / 9)


def test_session_round_trip_and_override():
    s = Session(movie=Movie(tmdb_id=348, title="Alien", year=1979))
    s.proposals["a"] = Proposal(path="a", role="extra", category="trailers", title="T")
    s.title_override = "Alien (Director's Cut)"
    s.log("apply", "Copied 3 files")
    again = Session.model_validate(s.model_dump(mode="json"))
    assert again.effective_title() == "Alien (Director's Cut)"
    assert again.effective_year() == 1979
    assert again.proposals["a"].category == "trailers"
    assert again.activity[0].message == "Copied 3 files"
