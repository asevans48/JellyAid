"""Section 3d in the UI: a TV show through Title, Review (split) and the Apply plan (pytest -m ui)."""
import threading
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from disc_extras_namer.utils.proc import RunResult
from disc_extras_namer.ui.dialogs.split import SplitDialog, start_split
from disc_extras_namer.ui.models.review_table import C_CAT, C_TITLE
from disc_extras_namer.ui.pages.analyze import start_analyze
from disc_extras_namer.workflow import transfer
from tests.fakes.files import FakeTitle
from tests.fakes.runner import Canned
from tests.fakes.tv import bsg
from tests.ui.conftest import settle
from tests.ui.test_analyze_review import wait_for
from tests.ui.test_app import build_window, make_rip, runner_for

pytestmark = pytest.mark.ui
DISC = [FakeTitle("title_t00.mkv", 185 * 60 + 40, size=9000, chapters=186),
        FakeTitle("title_t01.mkv", 19 * 60 + 50, size=300)]


@pytest.fixture(autouse=True)
def no_popups(monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(a[2]))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    return shown


def show_ready(qapp, tmp_path):
    make_rip(tmp_path / "BSG", DISC)
    runner = runner_for(DISC)
    w = build_window(qapp, runner)
    w.ctx.settings.ai_enabled = False
    w.ctx.settings.mkvmerge_path = str(tmp_path / "mkvmerge.exe")
    (tmp_path / "mkvmerge.exe").write_bytes(b"")
    root = tmp_path / "TV Shows"
    (root / "BattleStar Galactica (2003) [tmdbid-71365]").mkdir(parents=True)
    state = w.add_movie_folder(str(tmp_path / "BSG"), str(root))
    settle(qapp)
    w.workspace.go(1)
    w.workspace.movie.tv_radio.setChecked(True)
    state.set_movie(bsg())
    w.workspace.go(2)
    start_analyze(state)
    wait_for(qapp, lambda: state.job_status is None and state.session.proposals)
    return w, state, runner, root


def test_review_shows_episode_codes_and_takes_typed_ones(qapp, tmp_path):
    w, state, _, _ = show_ready(qapp, tmp_path)
    w.workspace.go(4)
    model = w.workspace.review.model
    rows = {Path(p).name: i for i, p in enumerate(model.rows)}
    mini = model.index(rows["title_t00.mkv"], C_CAT)
    assert model.data(mini) == "S01E01-E02"
    assert model.data(model.index(rows["title_t01.mkv"], C_CAT)) == "S00E01"
    assert not model.setData(mini, "nonsense")
    assert model.setData(mini, "s1e1")
    assert state.session.proposals[model.rows[rows["title_t00.mkv"]]].episode_end is None
    assert "Main feature" not in w.workspace.review._role_options()
    assert w.workspace.review.split_btn.isVisibleTo(w.workspace.review)


def test_split_from_review_then_apply_plan(qapp, tmp_path):
    w, state, runner, root = show_ready(qapp, tmp_path)
    path = next(p for p, prop in state.session.proposals.items() if prop.episode_end)
    dialog = SplitDialog(state, path)
    assert dialog.selected() == [96] and dialog.ok.isEnabled()

    def pieces(args):
        src = Path(args[-1])
        for i in (1, 2):
            (src.parent / f".{src.stem}.splitting-{i:03d}.mkv").write_bytes(b"piece")
        return RunResult(0, "", "")

    runner.on("mkvmerge*", Canned(action=pieces))
    job = start_split(state, path, chapters=dialog.selected())
    wait_for(qapp, lambda: job.state == "done" and state.job_status is None and
             any(p.split_from for p in state.session.proposals.values()))
    w.workspace.go(4)
    model = w.workspace.review.model
    for i, p in enumerate(model.rows):
        prop = state.session.proposals[p]
        if prop.split_from:
            model.setData(model.index(i, C_TITLE), "Night" if prop.episode == 1 else "Night 2")
            prop.approved = True
    plan = transfer.build(state.session, w.ctx.settings, str(root))
    names = sorted(Path(i.destination).relative_to(root).as_posix() for i in plan.items
                   if i.kind != "metadata")
    assert names == [
        "BattleStar Galactica (2003) [tmdbid-71365]/Season 00/Battlestar Galactica (2003) - S00E01 - The Lowdown.mkv",
        "BattleStar Galactica (2003) [tmdbid-71365]/Season 01/Battlestar Galactica (2003) - S01E01 - Night.mkv",
        "BattleStar Galactica (2003) [tmdbid-71365]/Season 01/Battlestar Galactica (2003) - S01E02 - Night 2.mkv"]
    assert state.folder_name() == "BattleStar Galactica (2003) [tmdbid-71365]"


def test_split_without_mkvtoolnix_explains(qapp, tmp_path, no_popups, monkeypatch):
    w, state, _, _ = show_ready(qapp, tmp_path)
    w.ctx.settings.mkvmerge_path = ""
    monkeypatch.setattr("shutil.which", lambda name: None)
    path = next(p for p, prop in state.session.proposals.items() if prop.episode_end)
    assert start_split(state, path, chapters=[96]) is None
    assert "MKVToolNix" in no_popups[-1]


def test_season_list_follows_the_show_and_ticks_update_the_session(qapp, tmp_path):
    w, state, _, _ = show_ready(qapp, tmp_path)
    page = w.workspace.movie
    w.workspace.go(1)
    assert page.seasons.item(0).text() == "Season 1: Miniseries (2 episodes)"
    from PySide6.QtCore import Qt
    show = state.session.movie
    show.seasons.append(show.seasons[1].model_copy(update={"number": 2, "name": "Season 2"}))
    state.touch("movie")
    assert page.seasons.count() == 2
    page.seasons.item(1).setCheckState(Qt.CheckState.Checked)
    assert state.session.tv_seasons == [1, 2] and page.seasons.count() == 2
    assert state.session.tv_seasons_source == "user"  # Analyze's AI guess no longer replaces it


def test_tmdb_link_description_and_episode_tooltips(qapp, tmp_path, monkeypatch):
    from disc_extras_namer.ui.models.review_table import C_TITLE
    w, state, _, _ = show_ready(qapp, tmp_path)
    show = state.session.movie
    show.overview = "A miniseries about the end of the Twelve Colonies."
    show.seasons[1].episodes[0].overview = "The Cylons attack."
    show.seasons[1].episodes[0].air_date = "2003-12-08"
    state.touch("movie")
    page = w.workspace.movie
    w.workspace.go(1)
    assert page.about.text() == "About: A miniseries about the end of the Twelve Colonies."
    card = w.workspace.header
    assert "themoviedb.org/tv/71365" in card.link.text()
    assert card.kind.text().startswith("TV show") and card.tmdb_id.text() == "71365"
    w.workspace.go(4)
    model = w.workspace.review.model
    row = next(i for i, p in enumerate(model.rows) if state.session.proposals[p].episode == 1
               and state.session.proposals[p].season == 1)
    tip = model.data(model.index(row, C_TITLE), 3)  # ToolTipRole
    assert "S01E01 Part 1 (2003-12-08)" in tip and "The Cylons attack." in tip
    # a pasted link switches the kind and loads that exact title
    loaded = []
    monkeypatch.setattr(page, "load_tmdb", lambda tmdb_id: loaded.append(tmdb_id))
    monkeypatch.setattr(state.ctx, "tmdb", lambda: object())
    page.link.setText("https://www.themoviedb.org/movie/348-alien")
    page.use_link()
    assert state.session.kind == "movie" and loaded == [348] and page.movie_radio.isChecked()
    page.link.setText("https://www.imdb.com/title/tt0078748/")
    page.use_link()
    assert "not a TMDB link" in page.info.text() and loaded == [348]
