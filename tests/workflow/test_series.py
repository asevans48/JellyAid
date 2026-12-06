import threading

from tests.fakes.files import FakeTitle
from tests.fakes.pipeline import deps_for, fake_session
from tools.fake_ai_server import FakeAi
from disc_extras_namer.workflow import pipeline

TITLES = [FakeTitle("t00.mkv", 7000, size=9000), FakeTitle("t01.mkv", 300, size=10),
          FakeTitle("t02.mkv", 320, size=11), FakeTitle("t03.mkv", 340, size=12)]


def replies(fake):
    fake.rules = [
        ("runtime 5:00", {"candidate_index": None, "title": "Making Of the Chase Scene",
                          "category": "behind the scenes", "confidence": 0.6, "reason": "crew"}),
        ("runtime 5:20", {"candidate_index": None, "title": "Making of a Scene: The Chase",
                          "category": "behind the scenes", "confidence": 0.6, "reason": "crew"}),
        ("runtime 5:40", {"candidate_index": None, "title": "Interview", "category": "interviews",
                          "confidence": 0.6, "reason": "talking head"})]


def test_series_grouped_with_shared_title_and_cached(tmp_path):
    fake = FakeAi(series_reply={"groups": [{"file_ids": ["f1", "f2"], "base_title": "Making Of A Scene"},
                                           {"file_ids": ["f1", "f3"], "base_title": "Mixed"}]})
    replies(fake)
    s, runner = fake_session(tmp_path / "rip", TITLES, "")
    deps = deps_for(tmp_path, runner, fake)
    res = pipeline.analyze(s, deps, threading.Event())
    by = {k.split("/")[-1]: p for k, p in res.proposals.items()}
    assert by["t01.mkv"].title == by["t02.mkv"].title == "Making Of A Scene"
    assert "part of a series" in by["t01.mkv"].reason
    assert by["t03.mkv"].title == "Interview"  # different category: not grouped
    calls = fake.count
    pipeline.analyze(s, deps, threading.Event())
    assert fake.count == calls  # identify and series results both cached


def test_series_failure_is_skipped(tmp_path):
    fake = FakeAi(series_reply={"bad": "shape"})
    replies(fake)
    s, runner = fake_session(tmp_path / "rip", TITLES, "")
    res = pipeline.analyze(s, deps_for(tmp_path, runner, fake), threading.Event())
    titles = sorted(p.title for p in res.proposals.values() if p.role == "extra")
    assert titles == ["Interview", "Making Of the Chase Scene", "Making of a Scene: The Chase"]
