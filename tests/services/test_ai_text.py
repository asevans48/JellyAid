import pytest

from disc_extras_namer.core.models import Candidate
from disc_extras_namer.services import ai_text


def test_transcript_cap():
    out = ai_text.cap_transcript(["a" * 3000, "  ", "b" * 3000])
    assert len(out) == 4000 and out.startswith("a")


def test_candidate_lines_minute_precision():
    lines = ai_text.candidate_lines([Candidate(title="Trailer", runtime_seconds=120, precision="min")])
    assert lines == ["1. Trailer (about 2 min)"]


def test_identify_text_without_transcript_or_candidates():
    text = ai_text.identify_text(ai_text.IdentifyContext("Alien", None, 65, 0, []))
    assert "Movie: Alien\n" in text and "(no speech transcript)" in text
    assert "audio languages: none" in text and "(no candidate list)" in text


def test_parse_series_rejects_bad_shape():
    with pytest.raises(ai_text.AiValidationError):
        ai_text.parse_series('{"groups": [{"file_ids": "a"}]}', {"a"})


def test_parse_series_drops_unknown_reused_and_single():
    text = ('{"groups": [{"file_ids": ["a", "b"], "base_title": "Scene Study"},'
            ' {"file_ids": ["b", "c"], "base_title": "Other"}]}')
    groups = ai_text.parse_series(text, {"a", "b", "c"})
    assert [(g.file_ids, g.base_title) for g in groups] == [(["a", "b"], "Scene Study")]
