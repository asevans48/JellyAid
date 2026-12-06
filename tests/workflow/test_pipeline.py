import threading

import pytest

from disc_extras_namer.core.models import Candidate, DiscScan
from disc_extras_namer.workflow import pipeline
from tests.fakes.files import FakeTitle
from tests.fakes.pipeline import deps_for, fake_session
from tools.fake_ai_server import FakeAi

TITLES = [FakeTitle("t00.mkv", 117 * 60, size=9000), FakeTitle("t01.mkv", 425.5, size=300),
          FakeTitle("t02.mkv", 61, size=200), FakeTitle("t03.mkv", 5, size=50),
          FakeTitle("t04.mkv", 425.5, size=300), FakeTitle("t05.mkv", 1000, size=400)]
LIST = "The Beast Within: Making Alien (7:05)\nTheatrical Trailer (1:01)"


def run(tmp_path, titles=TITLES, extras=LIST, fake=None, **kw):
    s, runner = fake_session(tmp_path / "rip", titles, extras)
    deps = deps_for(tmp_path, runner, fake, **kw)
    return s, pipeline.analyze(s, deps, threading.Event()), runner, deps


def test_classification_runtime_and_manual_without_ai(tmp_path):
    s, res, runner, _ = run(tmp_path)
    by = {p.split("/")[-1]: prop for p, prop in res.proposals.items()}
    assert by["t00.mkv"].role == "main" and by["t00.mkv"].approved
    assert by["t01.mkv"].source == "runtime" and by["t01.mkv"].title.startswith("The Beast Within")
    assert by["t01.mkv"].category == "behind the scenes" and by["t01.mkv"].approved
    assert by["t02.mkv"].category == "trailers"
    assert by["t03.mkv"].role == "skip" and "minimum length" in by["t03.mkv"].reason
    assert by["t04.mkv"].role == "skip" and "Duplicate of t01.mkv" in by["t04.mkv"].reason
    assert by["t05.mkv"].source == "manual" and not by["t05.mkv"].approved
    assert len(runner.commands("ffprobe")) == 6
    assert all(f.thumbs for f in res.files)  # three thumbnails each


def test_ai_identifies_and_caches(tmp_path):
    fake = FakeAi(rules=[("runtime 16:40", {"candidate_index": None, "title": "Storyboards",
                                            "category": "other", "confidence": 0.85,
                                            "reason": "title card"})])
    s, res, _runner, deps = run(tmp_path, fake=fake)
    t05 = next(p for k, p in res.proposals.items() if k.endswith("t05.mkv"))
    assert (t05.title, t05.source, t05.approved) == ("Storyboards", "ai", True)
    assert res.ai_calls == 1 and fake.count == 3  # two transcription clips + one chat
    again = pipeline.analyze(s, deps, threading.Event())
    assert fake.count == 3 and again.ai_calls == 0


def test_cache_key_changes_with_candidates_movie_and_model(tmp_path):
    s, _runner = fake_session(tmp_path / "r", TITLES[:1], LIST, probed=True)
    f = s.files[0]
    base = pipeline.ai_cache_key(f, s, 2, "vision")
    assert pipeline.ai_cache_key(f, s, 3, "vision") != base
    assert pipeline.ai_cache_key(f, s, 2, "vision2") != base
    s2 = s.model_copy(deep=True)
    s2.candidates.append(Candidate(title="New"))
    assert pipeline.ai_cache_key(f, s2, 2, "vision") != base
    s3 = s.model_copy(deep=True)
    s3.movie.tmdb_id = 999
    assert pipeline.ai_cache_key(f, s3, 2, "vision") != base


def test_media_mode_continue_without_ai(tmp_path):
    asked = []
    fake = FakeAi(not_media_mode=True)
    _s, res, _r, _d = run(tmp_path, fake=fake, ask_media_mode=lambda e: asked.append(e) or "continue")
    assert len(asked) == 1
    t05 = next(p for k, p in res.proposals.items() if k.endswith("t05.mkv"))
    assert t05.source == "manual" and "media mode" in t05.reason


def test_media_mode_retry_then_works(tmp_path):
    fake = FakeAi(not_media_mode=True)

    def ask(_exc):
        fake.not_media_mode = False
        return "retry"

    _s, res, _r, _d = run(tmp_path, fake=fake, ask_media_mode=ask)
    t05 = next(p for k, p in res.proposals.items() if k.endswith("t05.mkv"))
    assert t05.source == "ai"


def test_ai_failure_marks_row(tmp_path):
    fake = FakeAi(rules=[("Movie", {"nonsense": 1})])
    _s, res, _r, _d = run(tmp_path, fake=fake)
    t05 = next(p for k, p in res.proposals.items() if k.endswith("t05.mkv"))
    assert t05.status == "ai_failed" and not t05.approved


def test_conflicting_claims_numbered_after_winner(tmp_path):
    titles = [FakeTitle("t00.mkv", 7000, size=9000), FakeTitle("t01.mkv", 100, size=10),
              FakeTitle("t02.mkv", 101, size=11)]
    _s, res, _r, _d = run(tmp_path, titles, "Scene Study (1:40)\nScene Study B (1:41)")
    # t01 fits both, t02 fits both: a tie, so both need AI or manual naming
    assert all(p.source == "manual" for k, p in res.proposals.items() if not k.endswith("t00.mkv"))
    fake = FakeAi(rules=[("runtime 1:40", {"candidate_index": 1, "title": "Scene Study",
                                           "category": "behind the scenes", "confidence": 0.9,
                                           "reason": "card"}),
                         ("runtime 1:41", {"candidate_index": 1, "title": "Scene Study",
                                           "category": "behind the scenes", "confidence": 0.7,
                                           "reason": "frames"})])
    _s, res, _r, _d = run(tmp_path / "b", titles, "Scene Study (1:40)\nScene Study B (1:41)", fake)
    t1 = next(p for k, p in res.proposals.items() if k.endswith("t01.mkv"))
    t2 = next(p for k, p in res.proposals.items() if k.endswith("t02.mkv"))
    assert t1.series_order == 0 and t1.candidate_id
    assert t2.status == "needs_review" and t2.title == "Scene Study" and t2.series_order == 1


def test_tv_season_stops(tmp_path):
    eps = [FakeTitle(f"e{i}.mkv", 1320 + i * 10) for i in range(5)]
    _s, res, _r, _d = run(tmp_path, eps, "")
    assert res.tv_season and res.proposals == {}


def test_manual_edits_survive_reanalysis(tmp_path):
    s, res, _r, deps = run(tmp_path)
    t05 = next(k for k in res.proposals if k.endswith("t05.mkv"))
    s.proposals = res.proposals
    s.proposals[t05].title, s.proposals[t05].source = "My Name", "manual"
    s.proposals[t05].approved = True
    again = pipeline.analyze(s, deps, threading.Event())
    assert again.proposals[t05].title == "My Name"


def test_disc_scan_skips_and_obfuscation(tmp_path):
    s, runner = fake_session(tmp_path / "rip", TITLES[:3], LIST)
    s.disc = DiscScan(drive="E:", titles=[
        {"output_file": "t02.mkv", "skip_reason": "Play all: titles 1 and 2 joined"},
        {"output_file": "t00.mkv", "obfuscated": True}])
    res = pipeline.analyze(s, deps_for(tmp_path, runner), threading.Event())
    by = {k.split("/")[-1]: p for k, p in res.proposals.items()}
    assert by["t02.mkv"].role == "skip" and "Play all" in by["t02.mkv"].reason
    assert by["t00.mkv"].role == "main" and not by["t00.mkv"].approved


def test_runtime_warning(tmp_path):
    titles = [FakeTitle("t00.mkv", 142 * 60, size=9000)]
    _s, res, _r, _d = run(tmp_path, titles, "")
    assert "TMDB says 117 min, longest title is 142 min" in res.warning


def test_cancel(tmp_path):
    s, runner = fake_session(tmp_path / "rip", TITLES, LIST)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(pipeline.Cancelled):
        pipeline.analyze(s, deps_for(tmp_path, runner), cancel)
