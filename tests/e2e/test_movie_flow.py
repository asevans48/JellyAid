"""Whole-movie runs on fakes: Analyze -> Review edits -> Apply -> Undo (pytest -m e2e)."""
import threading
from pathlib import Path

import pytest

from disc_extras_namer.core.config import Settings
from disc_extras_namer.core.models import Movie
from disc_extras_namer.workflow import pipeline, transfer
from tests.fakes.files import FakeTitle, snapshot, write
from tests.fakes.pipeline import deps_for, fake_session
from tools.fake_ai_server import FakeAi

pytestmark = pytest.mark.e2e

TITLES = [FakeTitle("t00.mkv", 117 * 60, size=9000), FakeTitle("t01.mkv", 4364, size=500),
          FakeTitle("t02.mkv", 425, size=300), FakeTitle("t03.mkv", 125, size=200),
          FakeTitle("t04.mkv", 62, size=100)]
LIST = """- The Beast Within: Making Alien (1:12:44)
- Deleted scenes (7:05)
- Theatrical Trailer (2:05)
- Teaser [1:02]"""


def analyze(tmp_path, fake, extras=LIST, movie=None):
    s, runner = fake_session(tmp_path / "rip", TITLES, extras, movie=movie)
    res = pipeline.analyze(s, deps_for(tmp_path, runner, fake), threading.Event())
    s.files, s.proposals = res.files, res.proposals
    return s


def test_acceptance_1_runtimes_need_no_ai(tmp_path):
    fake = FakeAi()
    s = analyze(tmp_path, fake)
    assert fake.count == 0
    extras = [p for p in s.proposals.values() if p.role == "extra"]
    assert len(extras) == 4 and all(p.source == "runtime" and p.approved for p in extras)
    assert {p.category for p in extras} == {"behind the scenes", "deleted scenes", "trailers"}


def test_acceptance_2_ai_down_manual_naming_then_apply(tmp_path):
    fake = FakeAi(down=True)
    s = analyze(tmp_path, fake, extras="")
    manual = [p for p in s.proposals.values() if p.role == "extra"]
    assert manual and all(p.source == "manual" and not p.approved for p in manual)
    for i, p in enumerate(manual):  # the user names each row in Review
        p.title, p.category, p.approved = f"Extra {i}", "extras", True
    plan = transfer.build(s, Settings(), str(tmp_path / "lib"))
    assert not plan.errors
    report, record = transfer.apply(s, plan, "m1", "copy", str(tmp_path / "rip"))
    assert len(report.written) == 6 and not report.failed  # 5 files and the movie's .nfo


def test_acceptance_3_manual_title_paths(tmp_path):
    s = analyze(tmp_path, FakeAi(), movie=Movie(title="Alien", year=1979))
    plan = transfer.build(s, Settings(), str(tmp_path / "lib"))
    assert Path(plan.movie_dir).name == "Alien (1979)"


def test_acceptance_4_poster_written_and_undo_removes(tmp_path):
    movie = Movie(tmdb_id=348, title="Alien", year=1979, runtime_minutes=117, poster_path="/p.jpg")
    s = analyze(tmp_path, FakeAi(), movie=movie)
    cached = write(tmp_path / "tmdb-cache" / "original-p.jpg", b"POSTER-BYTES")
    lookup = lambda path, size: cached if (path, size) == ("/p.jpg", "original") else None  # noqa
    plan = transfer.build(s, Settings(), str(tmp_path / "lib"), lookup)
    report, record = transfer.apply(s, plan, "m1", "copy", str(tmp_path / "rip"))
    transfer.merge_apply(s, report, record)
    poster = Path(plan.movie_dir) / "poster.jpg"
    assert poster.read_bytes() == cached.read_bytes()
    transfer.undo_last(s)
    assert not poster.exists() and not Path(plan.movie_dir).exists()
    assert all(p.applied_name is None for p in s.proposals.values())


def test_acceptance_5_apply_twice_no_overwrite_or_duplicate(tmp_path):
    s = analyze(tmp_path, FakeAi())
    lib = tmp_path / "lib"
    plan = transfer.build(s, Settings(), str(lib))
    report, record = transfer.apply(s, plan, "m1", "copy", str(tmp_path / "rip"))
    transfer.merge_apply(s, report, record)
    first = snapshot(lib)
    plan2 = transfer.build(s, Settings(), str(lib))
    assert all(i.state == "already_present" for i in plan2.items)
    report2, _ = transfer.apply(s, plan2, "m1", "copy", str(tmp_path / "rip"))
    assert report2.written == [] and snapshot(lib) == first


def test_two_labelled_versions_and_three_categories_layout(tmp_path):
    s = analyze(tmp_path, FakeAi())
    t01 = next(p for k, p in s.proposals.items() if k.endswith("t01.mkv"))
    t00 = next(p for k, p in s.proposals.items() if k.endswith("t00.mkv"))
    t01.role, t01.version_label = "main", "Extended Cut"
    t00.version_label = "Theatrical Cut"
    plan = transfer.build(s, Settings(), str(tmp_path / "lib"))
    transfer.apply(s, plan, "m1", "copy", str(tmp_path / "rip"))
    tree = sorted(k for k in snapshot(Path(plan.movie_dir)) if not k.endswith("/"))
    assert tree == ["Alien (1979) [tmdbid-348] - Extended Cut.mkv",
                    "Alien (1979) [tmdbid-348] - Extended Cut.nfo",
                    "Alien (1979) [tmdbid-348] - Theatrical Cut.mkv",
                    "Alien (1979) [tmdbid-348] - Theatrical Cut.nfo",
                    "deleted scenes/Deleted scenes.mkv",
                    "trailers/Teaser.mkv", "trailers/Theatrical Trailer.mkv"]


def test_move_end_to_end_and_undo_restores_staging(tmp_path):
    s = analyze(tmp_path, FakeAi())
    rip = tmp_path / "rip"
    before = snapshot(rip)
    plan = transfer.build(s, Settings(), str(tmp_path / "lib"))
    report, record = transfer.apply(s, plan, "m1", "move", str(rip))
    transfer.merge_apply(s, report, record)
    assert sorted(p.name for p in (rip / "_processed").iterdir()) == [
        "t00.mkv", "t01.mkv", "t02.mkv", "t03.mkv", "t04.mkv"]
    transfer.undo_last(s)
    after = snapshot(rip)
    after.pop("_processed/", None)
    after = {k: v for k, v in after.items() if not k.startswith("disc-extras")}
    assert after == before
