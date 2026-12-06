import os

import pytest

from disc_extras_namer.core import staging
from tests.fakes.files import snapshot, write


@pytest.fixture
def tree(tmp_path):
    stage = tmp_path / "rips" / "alien"
    write(stage / "t00.mkv", b"a" * 100)
    write(stage / "t01.mkv", b"b" * 50)
    write(stage / "_processed" / "t02.mkv", b"c" * 10)
    write(stage / "disc-extras-session.json", "{}")
    decoy = tmp_path / "rips" / "alien-decoy"
    write(decoy / "keep.mkv", b"keep")
    lib = tmp_path / "lib"
    write(lib / "Alien (1979)" / "Alien (1979).mkv", b"lib")
    home = tmp_path / "home"
    home.mkdir()
    return stage, decoy, lib, home


def _protected(decoy, lib):
    return snapshot(decoy), snapshot(lib)


def test_inventory(tree):
    inv = staging.inventory(tree[0])
    assert (inv.files, inv.bytes) == (4, 162)


def test_no_no_deletes_nothing(tree):
    stage, decoy, lib, home = tree
    before = snapshot(stage), *_protected(decoy, lib)
    r = staging.cleanup(stage, False, False, lib, home)
    assert (snapshot(stage), *_protected(decoy, lib)) == before
    assert r.deleted_files == 0 and not r.folder_removed


def test_yes_no_empties_but_keeps_folder(tree):
    stage, decoy, lib, home = tree
    prot = _protected(decoy, lib)
    r = staging.cleanup(stage, True, False, lib, home)
    assert stage.is_dir() and list(stage.iterdir()) == []
    assert r.deleted_files == 4 and not r.folder_removed
    assert _protected(decoy, lib) == prot


def test_yes_yes_removes_folder(tree):
    stage, decoy, lib, home = tree
    prot = _protected(decoy, lib)
    r = staging.cleanup(stage, True, True, lib, home)
    assert not stage.exists() and r.folder_removed
    assert _protected(decoy, lib) == prot


def test_no_yes_keeps_non_empty_folder(tree):
    stage, decoy, lib, home = tree
    before = snapshot(stage), *_protected(decoy, lib)
    r = staging.cleanup(stage, False, True, lib, home)
    assert (snapshot(stage), *_protected(decoy, lib)) == before
    assert not r.folder_removed and "chose not to delete" in r.message


def test_no_yes_removes_empty_folder(tmp_path):
    stage = tmp_path / "empty"
    stage.mkdir()
    r = staging.cleanup(stage, False, True, tmp_path / "lib", tmp_path / "home")
    assert r.folder_removed and not stage.exists()


@pytest.mark.parametrize("case", ["root", "home", "dest", "inside_dest", "contains_dest", "missing"])
def test_safety_refusals_delete_nothing(tree, tmp_path, case):
    stage, decoy, lib, home = tree
    target, dest, home_arg = {
        "root": (tmp_path.anchor, lib, home),
        "home": (home, lib, home),
        "dest": (lib, lib, home),
        "inside_dest": (lib / "Alien (1979)", lib, home),
        "contains_dest": (tmp_path, lib, home),
        "missing": (tmp_path / "nope", lib, home),
    }[case]
    ok, reason = staging.is_safe_to_clean(target, dest, home_arg)
    assert not ok and reason
    if case == "root":
        return  # never actually call cleanup on the real root
    before = snapshot(tmp_path)
    r = staging.cleanup(target, True, True, dest, home_arg)
    assert r.refused and snapshot(tmp_path) == before


def test_symlinked_staging_folder_refused(tree, tmp_path):
    stage, decoy, lib, home = tree
    link = tmp_path / "link"
    os.symlink(decoy, link)
    before = snapshot(decoy)
    r = staging.cleanup(link, True, True, lib, home)
    assert r.refused and snapshot(decoy) == before


def test_links_inside_are_removed_not_followed(tree, tmp_path):
    stage, decoy, lib, home = tree
    os.symlink(decoy, stage / "link-to-decoy")
    before = snapshot(decoy)
    staging.cleanup(stage, True, True, lib, home)
    assert snapshot(decoy) == before and not stage.exists()


def test_list_videos_skips_processed_and_non_video(tmp_path):
    write(tmp_path / "t10.mkv")
    write(tmp_path / "t2.MKV")
    write(tmp_path / "VIDEO_TS" / "VTS_01_1.VOB")
    write(tmp_path / "_processed" / "t01.mkv")
    write(tmp_path / "notes.txt")
    names = [os.path.relpath(p, tmp_path) for p, _s, _m in staging.list_videos(tmp_path)]
    assert names == ["t2.MKV", "t10.mkv", os.path.join("VIDEO_TS", "VTS_01_1.VOB")]


def test_growth_tracker_waits_for_quiet_period():
    g = staging.GrowthTracker(quiet=5)
    assert not g.observe("a", 100, now=0)
    assert not g.observe("a", 200, now=3)  # still growing
    assert not g.observe("a", 200, now=7)
    assert g.observe("a", 200, now=8.5)
    g.forget("a")
    assert not g.observe("a", 200, now=9)


def test_growth_tracker_old_file_is_stable_at_once():
    g = staging.GrowthTracker(quiet=5)
    assert g.observe("old", 100, now=0, age=60)
    assert not g.observe("new", 100, now=0, age=1)
    assert not g.observe("old", 200, now=1, age=0)  # it started growing again
