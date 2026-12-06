"""Offscreen UI smoke tests (pytest -m ui)."""
import os
import time

import pytest

from disc_extras_namer.core import config
from disc_extras_namer.core.project import Registry
from disc_extras_namer.ui.main_window import MainWindow
from disc_extras_namer.ui.movie_state import AppContext
from disc_extras_namer.workflow.jobs import JobQueue
from tests.fakes.files import FakeTitle, ffprobe_json, make_fake_rip
from tests.fakes.runner import FakeRunner
from tests.ui.conftest import settle

pytestmark = pytest.mark.ui

ALIEN = [FakeTitle("t00.mkv", 117 * 60, size=5000), FakeTitle("t01.mkv", 425, size=300),
         FakeTitle("t02.mkv", 125, size=200)]
JAWS = [FakeTitle("title_00.mkv", 124 * 60, size=5000), FakeTitle("title_01.mkv", 60, size=100)]


def make_rip(folder, titles):
    make_fake_rip(folder, titles)
    old = time.time() - 60
    for t in titles:
        os.utime(folder / t.name, (old, old))


def runner_for(*title_lists):
    r = FakeRunner()
    for titles in title_lists:
        for t in titles:
            r.on_probe(t.name, ffprobe_json(t))
    return r


def build_window(qapp, runner):
    ctx = AppContext(Registry().load(), config.load_settings(), runner=runner)
    ctx.jobs = JobQueue()
    return MainWindow(ctx)


def test_empty_project_prompts_to_add(qapp):
    w = build_window(qapp, FakeRunner())
    assert w.workspace.empty.isVisibleTo(w) or not w.states
    assert w.workspace.state is None


def test_two_movies_switch_and_survive_restart(qapp, tmp_path):
    make_rip(tmp_path / "ALIEN_DISC1", ALIEN)
    make_rip(tmp_path / "JAWS", JAWS)
    runner = runner_for(ALIEN, JAWS)
    w = build_window(qapp, runner)
    alien = w.add_movie_folder(str(tmp_path / "ALIEN_DISC1"), str(tmp_path / "lib"))
    settle(qapp)
    assert [f.probe.duration for f in alien.session.files] == [117 * 60, 425, 125]
    # Movie step: manual title (no TMDB token set), hint was cleaned from the folder name
    w.workspace.go(1)
    assert w.workspace.movie.manual_title.text() == "Alien"
    w.workspace.movie.manual_year.setValue(1979)
    w.workspace.movie.use_manual()
    assert alien.folder_name() == "Alien (1979)"
    # Extras step: paste and parse
    w.workspace.go(2)
    w.workspace.extras.paste.setPlainText("Making Of (7:05)\nTrailer - 2 min")
    w.workspace.extras.parse()
    assert [c.title for c in alien.session.candidates] == ["Making Of", "Trailer"]
    # switch to a second movie part-way
    jaws = w.add_movie_folder(str(tmp_path / "JAWS"), str(tmp_path / "lib"))
    settle(qapp)
    assert w.workspace.state is jaws and w.workspace.stack.currentIndex() == 0
    w.workspace.go(1)
    w.workspace.movie.manual_title.setText("Jaws")
    w.workspace.movie.use_manual()
    w.sidebar.select(alien)
    assert w.workspace.state is alien and w.workspace.stack.currentIndex() == 2
    assert w.workspace.extras.paste.toPlainText() == "Making Of (7:05)\nTrailer - 2 min"
    for s in w.states:
        s.save_now()
    # restart
    w2 = build_window(qapp, runner)
    titles = sorted(s.display_title() for s in w2.states)
    assert titles == ["Alien", "Jaws"]
    again = next(s for s in w2.states if s.display_title() == "Alien")
    assert [c.title for c in again.session.candidates] == ["Making Of", "Trailer"]
    assert again.session.step == 2


def test_tv_looking_disc_hints_and_switches_to_tv(qapp, tmp_path):
    eps = [FakeTitle(f"e{i}.mkv", (22 + i * 0.3) * 60) for i in range(5)]
    make_rip(tmp_path / "SHOW_S2_D1", eps)
    w = build_window(qapp, runner_for(eps))
    w.ctx.settings.library_root, w.ctx.settings.tv_library_root = str(tmp_path / "M"), str(tmp_path / "T")
    state = w.add_movie_folder(str(tmp_path / "SHOW_S2_D1"), str(tmp_path / "M"))
    settle(qapp)
    assert "TV show or miniseries" in w.workspace.source.warning.text()
    w.workspace.go(1)
    assert w.workspace.stack.currentIndex() == 1  # a hint, not a block
    page = w.workspace.movie
    page.tv_radio.setChecked(True)
    assert state.session.kind == "tv" and state.session.tv_seasons == [2]
    assert state.session.destination_root == str(tmp_path / "T")
    assert page.seasons_box.isVisibleTo(page) and page.checked_seasons() == [2]
    w.workspace.source.rescan()
    assert "TV" not in w.workspace.source.warning.text()
    page.movie_radio.setChecked(True)
    assert state.session.destination_root == str(tmp_path / "M")


def test_still_copying_file_not_probed(qapp, tmp_path):
    folder = tmp_path / "rip"
    make_fake_rip(folder, [FakeTitle("t00.mkv", 100)])  # fresh mtime: may still be growing
    runner = runner_for([FakeTitle("t00.mkv", 100)])
    w = build_window(qapp, runner)
    state = w.add_movie_folder(str(folder), "")
    settle(qapp)
    assert state.file_status[str(folder / "t00.mkv")] == "Still copying…"
    assert runner.commands("ffprobe") == []


def test_title_override_recomputes_folder(qapp, tmp_path):
    make_rip(tmp_path / "rip", ALIEN)
    w = build_window(qapp, runner_for(ALIEN))
    state = w.add_movie_folder(str(tmp_path / "rip"), "")
    settle(qapp)
    from disc_extras_namer.core.models import Movie
    state.set_movie(Movie(tmdb_id=348, title="Alien", year=1979))
    assert state.folder_name() == "Alien (1979) [tmdbid-348]"
    state.set_title_override("Alien Director's Cut", 2003)
    assert state.folder_name() == "Alien Director's Cut (2003) [tmdbid-348]"
    state.set_title_override(None, None)
    assert state.folder_name() == "Alien (1979) [tmdbid-348]"
