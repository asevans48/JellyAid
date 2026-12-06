"""Phase 6 UI: Analyze through the job queue, Review edits (pytest -m ui)."""
import time

import pytest
from PySide6.QtCore import Qt

from disc_extras_namer.core.models import Movie
from disc_extras_namer.ui.models.review_table import C_APPROVE, C_ROLE, C_TITLE, C_VERSION
from disc_extras_namer.ui.pages.analyze import start_analyze
from tests.fakes.files import FakeTitle
from tests.fakes.runner import Canned
from tests.ui.conftest import settle
from tests.ui.test_app import build_window, make_rip, runner_for
from tools.fake_ai_server import FakeAi

pytestmark = pytest.mark.ui

ALIEN = [FakeTitle("t00.mkv", 117 * 60, size=5000), FakeTitle("t01.mkv", 425, size=300),
         FakeTitle("t02.mkv", 125, size=200), FakeTitle("t03.mkv", 700, size=250)]
JAWS = [FakeTitle("j00.mkv", 124 * 60, size=5000), FakeTitle("j01.mkv", 60, size=100)]


def wait_for(qapp, cond, timeout=10.0):
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "timed out"
        settle(qapp, 1)
        time.sleep(0.02)


def setup(qapp, tmp_path, fake=None):
    make_rip(tmp_path / "ALIEN", ALIEN)
    make_rip(tmp_path / "JAWS", JAWS)
    runner = runner_for(ALIEN, JAWS)
    w = build_window(qapp, runner)
    w.ctx.ai_transport = (fake or FakeAi()).transport()
    alien = w.add_movie_folder(str(tmp_path / "ALIEN"), str(tmp_path / "lib"))
    jaws = w.add_movie_folder(str(tmp_path / "JAWS"), str(tmp_path / "lib"))
    settle(qapp)
    alien.set_movie(Movie(title="Alien", year=1979))
    jaws.set_movie(Movie(title="Jaws", year=1975))
    w.workspace.bind(alien)
    w.workspace.extras.paste.setPlainText("Making Of (7:05)\nTrailer (2:05)")
    w.workspace.extras.parse()
    return w, runner, alien, jaws


def test_second_analyze_is_queued_then_runs(qapp, tmp_path):
    fake = FakeAi()
    w, runner, alien, jaws = setup(qapp, tmp_path, fake)
    for f in alien.session.files + jaws.session.files:
        f.probe = None  # force probing so the first job is slow
    runner.rules.insert(0, ("ffprobe *t00.mkv", Canned(action=lambda a: time.sleep(0.5))))
    runner.rules.insert(1, ("ffprobe *t00.mkv", Canned()))
    start_analyze(alien)
    start_analyze(jaws)
    settle(qapp, 2)
    assert jaws.job_status == "Queued"
    assert jaws.status() == "Queued"
    wait_for(qapp, lambda: alien.job_status is None and jaws.job_status is None)
    assert alien.session.proposals and jaws.session.proposals
    assert any(e.message.startswith("Analyze finished") for e in jaws.session.activity)


def test_acceptance_1_through_ui_zero_ai_requests(qapp, tmp_path):
    fake = FakeAi()
    w, _r, alien, _j = setup(qapp, tmp_path, fake)
    start_analyze(alien)
    wait_for(qapp, lambda: alien.job_status is None and alien.session.proposals)
    t03 = next(p for k, p in alien.session.proposals.items() if k.endswith("t03.mkv"))
    assert t03.source == "ai"  # only the unlisted file went to the AI
    assert fake.count == 3  # two clips + one chat, all for t03; none for runtime matches
    fake.requests.clear()
    start_analyze(alien)
    wait_for(qapp, lambda: alien.job_status is None)
    assert fake.count == 0  # cached


def test_review_edits_exclude_versions_and_save(qapp, tmp_path):
    w, _r, alien, _j = setup(qapp, tmp_path)
    start_analyze(alien)
    wait_for(qapp, lambda: alien.job_status is None and alien.session.proposals)
    w.workspace.go(4)
    page = w.workspace.review
    m = page.model
    row = next(i for i, p in enumerate(m.rows) if p.endswith("t03.mkv"))
    assert m.setData(m.index(row, C_TITLE), "Storyboard Gallery")
    assert alien.session.proposals[m.rows[row]].source == "manual"
    m.setData(m.index(row, C_APPROVE), Qt.CheckState.Checked.value, Qt.ItemDataRole.CheckStateRole)
    assert alien.session.proposals[m.rows[row]].approved
    row1 = next(i for i, p in enumerate(m.rows) if p.endswith("t01.mkv"))
    m.setData(m.index(row1, C_ROLE), "Main feature")
    labels = sorted(p.version_label for p in alien.session.proposals.values() if p.role == "main")
    assert labels == ["Extended Cut", "Widescreen"]
    m.setData(m.index(row1, C_ROLE), "Excluded")
    assert alien.session.proposals[m.rows[row1]].role == "skip"
    page.approve_green()
    alien.save_now()
    from disc_extras_namer.core.session import load_session
    saved = load_session(alien.staging)
    assert saved.proposals[m.rows[row]].title == "Storyboard Gallery"
    assert saved.proposals[m.rows[row1]].role == "skip"
    assert m.index(row1, C_VERSION).data() == ""
