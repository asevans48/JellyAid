"""Built-in player (pytest -m ui). Offscreen Qt cannot decode, so this checks wiring, not pixels."""
import pytest

from disc_extras_namer.ui.dialogs.player import PlayerDialog, show_player
from tests.fakes.files import FakeTitle
from tests.ui.conftest import settle
from tests.ui.test_app import build_window, make_rip, runner_for

pytestmark = pytest.mark.ui
TITLES = [FakeTitle("t00.mkv", 600), FakeTitle("t01.mkv", 120), FakeTitle("t02.mkv", 60)]


def test_steps_through_files_and_releases_on_close(qapp, tmp_path):
    files = [str(tmp_path / t.name) for t in TITLES]
    p = PlayerDialog(files, 1, {files[1]: "trailers/Trailer.mkv"})
    assert p.path == files[1] and "2 of 3" in p.title.text() and "trailers/Trailer.mkv" in p.title.text()
    p.next()
    assert p.path == files[2] and not p.next_btn.isEnabled()
    p.next()
    assert p.path == files[2]
    p.load(0, autoplay=False)
    assert not p.prev_btn.isEnabled() and p.player.source().toLocalFile() == files[0]
    p.close()
    assert p.player.source().isEmpty()


def test_unplayable_file_offers_the_system_player(qapp, tmp_path):
    p = PlayerDialog([str(tmp_path / "x.mkv")])
    p._error(None, "codec missing")
    assert p.error.isVisibleTo(p) and "system player" in p.error.text()
    p.load(0, autoplay=False)
    assert not p.error.isVisibleTo(p)
    p.close()


def test_source_and_review_share_one_player(qapp, tmp_path):
    make_rip(tmp_path / "rip", TITLES)
    w = build_window(qapp, runner_for(TITLES))
    state = w.add_movie_folder(str(tmp_path / "rip"), str(tmp_path / "lib"))
    settle(qapp)
    first = w.workspace.source.play(2)
    assert first.path.endswith("t02.mkv") and len(first.files) == 3
    w.workspace.bind(state)
    second = show_player(w.workspace.review, [first.files[0]], 0, {first.files[0]: "Alien.mkv"})
    assert second is first and second.files == [first.files[0]]
    first.close()
    third = w.workspace.source.play()
    assert third is not first and third.path.endswith("t00.mkv")
    third.close()


def test_apply_and_split_release_the_player(qapp, tmp_path):
    from disc_extras_namer.ui.dialogs.player import release_player
    make_rip(tmp_path / "rip", TITLES)
    w = build_window(qapp, runner_for(TITLES))
    w.add_movie_folder(str(tmp_path / "rip"), str(tmp_path / "lib"))
    settle(qapp)
    p = w.workspace.source.play(0)
    assert not p.player.source().isEmpty()
    release_player(w.workspace.apply)
    assert p.player.source().isEmpty()
    release_player(None)  # no window: nothing to do
    p.close()
