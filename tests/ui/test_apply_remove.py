"""Phase 7 UI: Apply through the page, Undo, Remove-from-project answers (pytest -m ui)."""
import time

import pytest
from PySide6.QtWidgets import QMessageBox

from disc_extras_namer.core import session as session_io
from disc_extras_namer.core.models import Movie
from disc_extras_namer.ui.dialogs.remove_movie import RemoveMovieDialog
from disc_extras_namer.ui.pages.analyze import start_analyze
from tests.fakes.files import FakeTitle, snapshot, write
from tests.ui.conftest import settle
from tests.ui.test_analyze_review import wait_for
from tests.ui.test_app import build_window, make_rip, runner_for

pytestmark = pytest.mark.ui

TITLES = [FakeTitle("t00.mkv", 117 * 60, size=5000), FakeTitle("t01.mkv", 425, size=300),
          FakeTitle("t02.mkv", 125, size=200)]


@pytest.fixture(autouse=True)
def no_popups(monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)


def ready_movie(qapp, tmp_path, name="ALIEN"):
    make_rip(tmp_path / name, TITLES)
    w = build_window(qapp, runner_for(TITLES))
    w.ctx.settings.ai_enabled = False
    lib = tmp_path / "lib"
    write(lib / "Other (2000)" / "Other (2000).mkv", b"other movie")
    state = w.add_movie_folder(str(tmp_path / name), str(lib))
    settle(qapp)
    state.set_movie(Movie(title="Alien", year=1979))
    state.session.extras_text = "Making Of (7:05)\nTrailer (2:05)"
    w.workspace.bind(state)
    w.workspace.go(2)
    w.workspace.extras.parse()
    start_analyze(state)
    wait_for(qapp, lambda: state.job_status is None and state.session.proposals)
    return w, state, lib


def test_apply_page_writes_library_then_undo(qapp, tmp_path):
    w, state, lib = ready_movie(qapp, tmp_path)
    w.workspace.go(5)
    page = w.workspace.apply
    assert page.apply_btn.isEnabled(), page.errors.text()
    page.apply()
    wait_for(qapp, lambda: state.job_status is None and state.session.runs)
    movie = lib / "Alien (1979)"
    assert sorted(k for k in snapshot(movie) if not k.endswith("/")) == [
        "Alien (1979).mkv", "Alien (1979).nfo", "behind the scenes/Making Of.mkv",
        "trailers/Trailer.mkv"]
    assert state.status() == "Done"
    page.refresh()
    assert not page.apply_btn.isEnabled()  # everything is already there
    page.undo()
    assert not movie.exists() and "Other (2000)/Other (2000).mkv" in snapshot(lib)
    assert state.status() == "Ready to apply"


@pytest.mark.parametrize("delete_files,remove_folder", [(False, False), (True, False),
                                                         (True, True), (False, True)])
def test_remove_from_project_answers(qapp, tmp_path, delete_files, remove_folder):
    w, state, lib = ready_movie(qapp, tmp_path)
    folder = state.staging
    lib_before = snapshot(lib)
    stage_before = snapshot(folder)
    dialog = RemoveMovieDialog(state, w)
    assert not dialog.delete_yes.isChecked() and not dialog.folder_yes.isChecked()  # default No
    dialog.delete_yes.setChecked(delete_files)
    dialog.folder_yes.setChecked(remove_folder)
    dialog.accept()
    w.forget(state)
    time.sleep(0.7)  # longer than the save debounce
    settle(qapp)
    assert snapshot(lib) == lib_before
    assert w.ctx.registry.get(state.id) is None and state not in w.states
    if (delete_files, remove_folder) == (False, False):
        assert set(snapshot(folder)) == set(stage_before)  # nothing deleted
        assert session_io.has_session(folder)
    elif (delete_files, remove_folder) == (True, False):
        assert folder.is_dir() and list(folder.iterdir()) == []
    elif (delete_files, remove_folder) == (True, True):
        assert not folder.exists()
    else:
        assert set(snapshot(folder)) == set(stage_before)  # not empty: kept, No respected
        assert "chose not to delete" in dialog.result_message


def test_cancel_keeps_movie(qapp, tmp_path):
    w, state, _lib = ready_movie(qapp, tmp_path)
    before = snapshot(state.staging)
    dialog = RemoveMovieDialog(state, w)
    dialog.delete_yes.setChecked(True)
    dialog.reject()
    assert state in w.states and w.ctx.registry.get(state.id)
    assert snapshot(state.staging) == before


def test_unapplied_warning_shown(qapp, tmp_path):
    w, state, _lib = ready_movie(qapp, tmp_path)
    from disc_extras_namer.ui.dialogs.remove_movie import unapplied_count
    assert unapplied_count(state) == 3
