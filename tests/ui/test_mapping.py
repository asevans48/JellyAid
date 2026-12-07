"""Section 3f in the UI: project card, mapping window, writing from it (pytest -m ui)."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog, QMessageBox

from disc_extras_namer.core.models import Movie
from disc_extras_namer.ui.dialogs import mapping as mapping_dialog
from disc_extras_namer.ui.dialogs.mapping import (C_DESC, C_FOLDER, C_NAME, C_TITLE, C_VERSION,
                                                  MappingDialog)
from disc_extras_namer.ui.project_card import ProjectDialog, parse_seasons, season_summary
from tests.fakes.files import snapshot
from tests.fakes.tv import bsg
from tests.ui.test_analyze_review import wait_for
from tests.ui.test_apply_remove import ready_movie
from tests.ui.test_tv import show_ready

pytestmark = pytest.mark.ui


@pytest.fixture(autouse=True)
def no_popups(monkeypatch):
    for name in ("question", "information", "warning"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, **k: QMessageBox.StandardButton.Yes)


def test_project_card_shows_id_description_and_episode_counts(qapp, tmp_path):
    w, state, _, _ = show_ready(qapp, tmp_path)
    w.workspace.go(1)
    card = w.workspace.header
    assert card.title.text() == "Battlestar Galactica (2003)"
    assert card.tmdb_id.text() == "71365" and not card.copy_btn.isHidden()
    card.copy_id()
    assert QGuiApplication.clipboard().text() == "71365"
    assert card.counts.text() == ("1 season, 2 episodes on TMDB · This disc: Season 1 "
                                  "(2 episodes), guessed from the disc name")
    assert "already in the library: reused" in card.folder.text()
    assert card.description.text().startswith("No description")
    state.set_project("Battlestar Galactica", 2003, "Humanity flees the Cylons.", [1])
    assert card.description.text() == "Humanity flees the Cylons."
    assert state.session.overview_override == "Humanity flees the Cylons."
    assert state.session.tv_seasons_source == "name"  # seasons unchanged: not marked as the user's
    state.set_project("Battlestar Galactica", 2003, "Humanity flees the Cylons.", [1, 2])
    assert state.session.tv_seasons == [1, 2] and "chosen by you" in card.counts.text()


def test_project_dialog_values():
    dialog = ProjectDialog("Alien", 1979, "Space.", [1], "tv")
    dialog.title.setText("Alien Remastered")
    dialog.overview.setPlainText("  New text ")
    assert dialog.values() == ("Alien Remastered", 1979, "New text", None)  # seasons unchanged
    dialog.seasons.setText("2, 1, 0, x")
    assert dialog.values()[3] == [1, 2]
    assert ProjectDialog("A", None, "", None).values() == ("A", None, "", None)
    assert parse_seasons("Season 3 and 4") == [3, 4]


def test_season_summary_without_tmdb():
    from disc_extras_namer.core.models import Session
    s = Session(kind="tv", movie=Movie(kind="tv", title="Home Video"), tv_seasons=[2],
                tv_seasons_source="ai")
    assert season_summary(s) == "This disc: Season 2, chosen by the AI"
    s.movie = bsg()
    assert season_summary(s).startswith("1 season, 2 episodes on TMDB")


def test_mapping_edits_then_write(qapp, tmp_path, monkeypatch):
    w, state, lib = ready_movie(qapp, tmp_path)
    state.session.movie = Movie(tmdb_id=348, title="Alien", year=1979, overview="Space.")
    for p in state.session.proposals.values():
        p.approved = True
    w.workspace.go(5)
    dialog = MappingDialog(state)
    names = {r.key: r for r in dialog.rows}
    main = next(k for k, r in names.items() if r.kind == "main")
    trailer = next(k for k, r in names.items() if r.kind == "extra" and "Trailer" in r.name)
    assert dialog.folder.text() == "Alien (1979) [tmdbid-348]"
    dialog.edit(main, C_TITLE, "Alien Remastered")
    dialog.edit(main, C_DESC, "My description")
    dialog.edit(trailer, C_FOLDER, "Odd Folder")
    row = dialog.rows[dialog.row_index(trailer)]
    assert row.folder == "Odd Folder" and row.warnings
    name_cell = dialog.table.item(dialog.row_index(trailer), C_NAME)
    assert name_cell.background().color().name() == "#fff3cd"
    dialog.edit(trailer, C_FOLDER, "trailers")
    dialog.edit(trailer, C_NAME, "Original Trailer.mkv")
    assert dialog.folder.text() == "Alien Remastered (1979) [tmdbid-348]"
    assert state.session.title_override is None  # nothing reaches the session before OK
    dialog.folder.setText("Alien Collection")
    dialog._finish("apply")
    assert dialog.merge() > 0
    s = state.session
    assert (s.title_override, s.overview_override, s.folder_override) == (
        "Alien Remastered", "My description", "Alien Collection")
    assert s.proposals[trailer].target_name == "Original Trailer"

    def accept_and_write(self):
        self.action = "apply"
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(mapping_dialog.MappingDialog, "exec", accept_and_write)
    page = w.workspace.apply
    page.refresh()
    page.open_mapping()
    wait_for(qapp, lambda: state.job_status is None and state.session.runs)
    files = snapshot(lib / "Alien Collection")
    assert "trailers/Original Trailer.mkv" in files
    assert "Alien Collection.nfo" in files
    nfo = (lib / "Alien Collection" / "Alien Collection.nfo").read_text(encoding="utf-8")
    assert "<title>Alien Remastered</title>" in nfo and "<plot>My description</plot>" in nfo


def test_cancel_keeps_the_session(qapp, tmp_path):
    w, state, _ = ready_movie(qapp, tmp_path)
    before = state.session.model_dump()
    dialog = MappingDialog(state)
    key = next(r.key for r in dialog.rows if r.kind == "extra")
    dialog.edit(key, C_FOLDER, "Elsewhere")
    dialog.reject()
    assert state.session.model_dump() == before


def test_version_column_names_movie_versions(qapp, tmp_path):
    w, state, _ = ready_movie(qapp, tmp_path)
    state.session.movie = Movie(tmdb_id=348, title="Alien", year=1979)
    props = state.session.proposals
    second = next(p for p in props.values() if p.role == "extra")
    second.role, second.approved = "main", True
    dialog = MappingDialog(state)
    assert "Each version of the main feature needs a version label" in dialog.errors.text()
    assert not dialog.apply_btn.isEnabled()
    mains = [r.key for r in dialog.rows if r.kind == "main"]
    assert dialog.table.item(dialog.row_index(mains[0]), C_VERSION).flags() & \
        Qt.ItemFlag.ItemIsEditable
    dialog.edit(mains[0], C_VERSION, "Widescreen")
    base = dialog.rows[dialog.row_index(mains[1])].base
    dialog.edit(mains[1], C_NAME, base + " - Fullscreen")
    names = sorted(r.name for r in dialog.rows if r.kind == "main")
    assert names == ["Alien (1979) [tmdbid-348] - Fullscreen", "Alien (1979) [tmdbid-348] - Widescreen"]
    assert dialog.errors.text() == "" and dialog.apply_btn.isEnabled()
    dialog._finish("save")
    dialog.merge()
    assert sorted(props[k].version_label for k in mains) == ["Fullscreen", "Widescreen"]
