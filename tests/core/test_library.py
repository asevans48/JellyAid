import threading
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace

from disc_extras_namer.core import library
from disc_extras_namer.core.models import MediaFile, Proposal
from tests.fakes.files import FakeTitle, make_fake_rip, snapshot, write

FOLDER = "Alien (1979) [tmdbid-348]"


def props():
    return [
        Proposal(path="C:/rip/t00.mkv", role="main", approved=True),
        Proposal(path="C:/rip/t01.mkv", role="extra", category="behind the scenes",
                 title="The Beast Within - Making Alien", approved=True),
        Proposal(path="C:/rip/t02.mkv", role="extra", category="trailers",
                 title="Theatrical Trailer", approved=True),
        Proposal(path="C:/rip/t03.mkv", role="extra", category="trailers", title="Teaser",
                 approved=False),
        Proposal(path="C:/rip/t04.mkv", role="skip", approved=True),
    ]


def files_for(proposals, size=10):
    return {p.path: MediaFile(path=p.path, size=size, mtime=0) for p in proposals}


def test_windows_paths_with_tmdb_id():
    p = props()
    items = library.build_plan(folder_name=FOLDER, library_root="D:\\Movies", proposals=p,
                               files=files_for(p), pathcls=PureWindowsPath)
    dests = [i.destination for i in items]
    assert dests == [
        r"D:\Movies\Alien (1979) [tmdbid-348]\Alien (1979) [tmdbid-348].mkv",
        r"D:\Movies\Alien (1979) [tmdbid-348]\behind the scenes\The Beast Within - Making Alien.mkv",
        r"D:\Movies\Alien (1979) [tmdbid-348]\trailers\Theatrical Trailer.mkv",
    ]
    assert all(i.state == "new" for i in items)


def test_windows_paths_without_tmdb_id_and_manual_movie():
    p = props()[:1]
    items = library.build_plan(folder_name="Alien (1979)", library_root="D:\\Movies", proposals=p,
                               files=files_for(p), pathcls=PureWindowsPath)
    assert items[0].destination == r"D:\Movies\Alien (1979)\Alien (1979).mkv"


def test_versions_and_artwork_and_extension_kept():
    p = [Proposal(path="r/a.m2ts", role="main", version_label="Theatrical Cut", approved=True),
         Proposal(path="r/b.mkv", role="main", version_label="Director's Cut", approved=True)]
    items = library.build_plan(folder_name="Alien (1979)", library_root="/lib", proposals=p,
                               files=files_for(p), artwork={"poster.jpg": "/cache/x.jpg"})
    names = [Path(i.destination).name for i in items]
    assert names == ["Alien (1979) - Theatrical Cut.m2ts", "Alien (1979) - Director's Cut.mkv",
                     "poster.jpg"]


def test_duplicate_version_labels_conflict():
    p = [Proposal(path="r/a.mkv", role="main", version_label="Widescreen", approved=True),
         Proposal(path="r/b.mkv", role="main", version_label="widescreen", approved=True)]
    items = library.build_plan(folder_name="A", library_root="/lib", proposals=p, files=files_for(p))
    assert items[1].state == "conflict"
    check = library.check_plan(items, "/lib", disk_usage=lambda _p: SimpleNamespace(free=10**12))
    assert any("same destination" in e for e in check.errors)


def test_existing_same_size_is_already_present_and_different_size_renamed():
    p = props()[1:3]
    existing = {"behind the scenes/the beast within - making alien.mkv": 10,
                "trailers/theatrical trailer.mkv": 999}
    items = library.build_plan(folder_name=FOLDER, library_root="/lib", proposals=p,
                               files=files_for(p), existing=existing)
    assert items[0].state == "already_present"
    assert items[1].state == "renamed"
    assert items[1].destination.endswith("Theatrical Trailer (2).mkv")


def test_check_plan_blocks_on_space():
    items = library.build_plan(folder_name="A", library_root="/lib", proposals=props()[:1],
                               files=files_for(props()[:1], size=500))
    check = library.check_plan(items, "/", disk_usage=lambda _p: SimpleNamespace(free=100))
    assert "Not enough free space" in check.errors[0] and check.new_bytes == 500


def _setup(tmp_path, mode="copy"):
    rip = tmp_path / "rip"
    lib = tmp_path / "lib"
    decoy = tmp_path / "decoy"
    write(decoy / "keep.mkv", b"decoy")
    write(lib / "Other Movie (2000)" / "Other Movie (2000).mkv", b"other")
    mfs = make_fake_rip(rip, [FakeTitle("t00.mkv", 7000, size=3000), FakeTitle("t01.mkv", 400, size=200),
                              FakeTitle("t02.mkv", 120, size=100), FakeTitle("t03.mkv", 125, size=100)])
    files = {f.path: f for f in mfs}
    p = [Proposal(path=mfs[0].path, role="main", approved=True),
         Proposal(path=mfs[1].path, role="extra", category="featurettes", title="Making Of: Alien",
                  approved=True),
         Proposal(path=mfs[2].path, role="extra", category="trailers", title="Trailer", approved=True),
         Proposal(path=mfs[3].path, role="extra", category="trailers", title="Trailer", approved=True)]
    poster = write(tmp_path / "cache" / "poster-original.jpg", b"JPEGDATA")
    return rip, lib, decoy, files, p, poster


def _plan(lib, files, p, poster):
    folder = lib / FOLDER
    return library.build_plan(folder_name=FOLDER, library_root=str(lib), proposals=p, files=files,
                              artwork={"poster.jpg": str(poster)},
                              existing=library.scan_existing(folder))


def test_apply_twice_then_undo_restores_start(tmp_path):
    rip, lib, decoy, files, p, poster = _setup(tmp_path)
    before_lib, before_decoy, before_rip = snapshot(lib), snapshot(decoy), snapshot(rip)
    items = _plan(lib, files, p, poster)
    report = library.apply_plan(items, mode="copy", staging_folder=str(rip),
                                undo_path=tmp_path / "u1.json", run_id="r1")
    assert len(report.written) == 5 and not report.failed
    movie = lib / FOLDER
    assert sorted(snapshot(movie)) == sorted([
        f"{FOLDER}.mkv", "featurettes/", "featurettes/Making Of - Alien.mkv", "poster.jpg",
        "trailers/", "trailers/Trailer.mkv", "trailers/Trailer 2.mkv"])
    assert (movie / "poster.jpg").read_bytes() == b"JPEGDATA"
    assert snapshot(rip) == before_rip  # copy never touches sources

    for prop in p:
        prop.applied_name = report.applied_names.get(prop.path)
    second = library.apply_plan(_plan(lib, files, p, poster), mode="copy", staging_folder=str(rip),
                                undo_path=tmp_path / "u2.json", run_id="r2")
    assert second.written == [] and len(second.skipped) == 5

    undo = library.undo_run(tmp_path / "u1.json")
    assert len(undo.removed) == 5 and not undo.errors
    assert snapshot(lib) == before_lib
    assert snapshot(decoy) == before_decoy
    assert library.undo_run(tmp_path / "u1.json").errors  # cannot undo twice


def test_move_goes_to_processed_and_undo_restores(tmp_path):
    rip, lib, decoy, files, p, poster = _setup(tmp_path)
    before_rip, before_decoy = snapshot(rip), snapshot(decoy)
    items = _plan(lib, files, p, poster)
    library.apply_plan(items, mode="move", staging_folder=str(rip), undo_path=tmp_path / "u.json",
                       run_id="r")
    assert sorted(x.name for x in (rip / "_processed").iterdir()) == [
        "t00.mkv", "t01.mkv", "t02.mkv", "t03.mkv"]
    assert not (rip / "t00.mkv").exists()
    assert (tmp_path / "cache" / "poster-original.jpg").exists()  # artwork never moved
    library.undo_run(tmp_path / "u.json")
    after = snapshot(rip)
    after.pop("_processed/", None)
    assert after == before_rip and snapshot(decoy) == before_decoy


def test_never_overwrites_file_that_appears(tmp_path):
    rip, lib, _decoy, files, p, poster = _setup(tmp_path)
    items = _plan(lib, files, p[:1], poster)
    write(Path(items[0].destination), b"someone else's file")
    report = library.apply_plan(items, mode="copy", staging_folder=str(rip),
                                undo_path=tmp_path / "u.json", run_id="r")
    assert report.failed and Path(items[0].destination).read_bytes() == b"someone else's file"


def test_cancel_leaves_no_partial(tmp_path, monkeypatch):
    rip, lib, decoy, files, p, poster = _setup(tmp_path)
    monkeypatch.setattr(library, "CHUNK", 64)
    cancel = threading.Event()

    def progress(done, total, name):
        if done >= 128:
            cancel.set()

    report = library.apply_plan(_plan(lib, files, p, poster), mode="copy", staging_folder=str(rip),
                                undo_path=tmp_path / "u.json", run_id="r",
                                on_progress=progress, cancel=cancel)
    assert report.cancelled
    leftovers = [k for k in snapshot(lib) if k.endswith(".partial")]
    assert leftovers == []
    assert not (lib / FOLDER / f"{FOLDER}.mkv").exists()


def test_undo_keeps_files_changed_since(tmp_path):
    rip, lib, _decoy, files, p, poster = _setup(tmp_path)
    items = _plan(lib, files, p[:1], poster)
    library.apply_plan(items, mode="copy", staging_folder=str(rip), undo_path=tmp_path / "u.json",
                       run_id="r")
    target = Path(items[0].destination)
    target.write_bytes(b"edited by user")
    report = library.undo_run(tmp_path / "u.json")
    assert report.kept == [str(target)] and target.exists()


def _ep(path, season, ep, title, end=None, label=None):
    from disc_extras_namer.core.models import Proposal
    return Proposal(path=path, role="episode", season=season, episode=ep, episode_end=end,
                    title=title, approved=True, version_label=label)


def test_episodes_go_to_season_folders_with_the_show_prefix():
    from pathlib import PureWindowsPath
    from disc_extras_namer.core.models import MediaFile, Proposal
    props = [_ep("a.mkv", 1, 1, "Night"), _ep("b.mkv", 1, 2, "Night 2"),
             _ep("c.mkv", 0, 1, "The Lowdown"),
             Proposal(path="d.mkv", role="extra", category="featurettes", title="Look",
                      approved=True)]
    files = {p.path: MediaFile(path=p.path, size=10, mtime=0) for p in props}
    items = library.build_plan(
        folder_name="BattleStar Galactica (2003) [tmdbid-71365]", library_root="T:\\TV Shows",
        proposals=props, files=files, pathcls=PureWindowsPath,
        show_prefix="Battlestar Galactica (2003)", season_dirs={1: "Season 1"})
    dest = [i.destination.split("TV Shows\\")[1] for i in items]
    assert dest == [
        r"BattleStar Galactica (2003) [tmdbid-71365]\Season 00\Battlestar Galactica (2003) - S00E01 - The Lowdown.mkv",
        r"BattleStar Galactica (2003) [tmdbid-71365]\Season 1\Battlestar Galactica (2003) - S01E01 - Night.mkv",
        r"BattleStar Galactica (2003) [tmdbid-71365]\Season 1\Battlestar Galactica (2003) - S01E02 - Night 2.mkv",
        r"BattleStar Galactica (2003) [tmdbid-71365]\featurettes\Look.mkv"]
    assert [i.kind for i in items[:3]] == ["episode"] * 3


def test_episode_already_in_library_under_another_title():
    from disc_extras_namer.core.models import MediaFile
    files = {p: MediaFile(path=p, size=10, mtime=0) for p in ("a.mkv", "b.mkv", "c.mkv")}
    existing = {"season 01/bsg (2003) - s01e01 - part 1.mkv": 10,
                "season 01/bsg (2003) - s01e02 - part 2.mkv": 99}
    items = library.build_plan(
        folder_name="BSG", library_root="/tv", files=files, existing=existing,
        proposals=[_ep("a.mkv", 1, 1, "Night"), _ep("b.mkv", 1, 2, "Night 2"),
                   _ep("c.mkv", 1, 2, "Night 2", label="Widescreen")],
        show_prefix="BSG (2003)", season_dirs={1: "Season 01"})
    by_src = {i.source: i for i in items}
    assert by_src["a.mkv"].state == "already_present"
    assert by_src["b.mkv"].state == "conflict" and "version label" in by_src["b.mkv"].note
    assert by_src["c.mkv"].state == "new"
    assert by_src["c.mkv"].destination.endswith("BSG (2003) - S01E02 - Night 2 - Widescreen.mkv")


def test_season_extras_go_under_the_season_folder_for_tv_only():
    props = [Proposal(path="a.mkv", role="extra", category="featurettes", title="Look",
                      approved=True, season=2),
             Proposal(path="b.mkv", role="extra", category="featurettes", title="Show Look",
                      approved=True)]
    files = files_for(props)
    tv = library.build_plan(folder_name="BSG", library_root="/tv", proposals=props, files=files,
                            show_prefix="BSG (2003)", season_dirs={2: "Season 2"})
    assert [i.destination for i in tv] == ["/tv/BSG/featurettes/Show Look.mkv",
                                           "/tv/BSG/Season 2/featurettes/Look.mkv"]
    movie = library.build_plan(folder_name="M", library_root="/m", proposals=props, files=files)
    assert all(i.destination.startswith("/m/M/featurettes/") for i in movie)


def test_mapping_overrides_win_and_are_made_safe():
    props = [Proposal(path="a.mkv", role="main", approved=True, target_name="My: Cut",
                      target_folder=""),
             Proposal(path="b.mkv", role="extra", category="trailers", title="T", approved=True,
                      target_folder="..\\Specials/../Bits", target_name="Teaser?"),
             _ep("c.mkv", 1, 1, "Night")]
    props[2].target_folder = "Season 01/Extended"
    existing = {"season 01/bsg (2003) - s01e01 - other.mkv": 10}
    items = library.build_plan(folder_name="BSG", library_root="/tv", proposals=props,
                               files=files_for(props), existing=existing,
                               show_prefix="BSG (2003)")
    by_src = {i.source: i for i in items}
    assert by_src["a.mkv"].destination == "/tv/BSG/My - Cut.mkv"
    assert by_src["b.mkv"].destination == "/tv/BSG/Specials/Bits/Teaser.mkv"
    c = by_src["c.mkv"]  # an edited episode is not compared with the season folder's files
    assert c.destination == "/tv/BSG/Season 01/Extended/BSG (2003) - S01E01 - Night.mkv"
    assert c.state == "new"


def test_metadata_items_are_written_and_undone_but_never_moved(tmp_path):
    rip = tmp_path / "rip"
    src = write(rip / "t00.mkv", b"MOVIE")
    lib = tmp_path / "lib"
    nfo_item = library.PlanItem(source="", destination=str(lib / "M" / "M.nfo"), kind="metadata",
                                size=4, content="<x/>")
    items = [library.PlanItem(source=str(src), destination=str(lib / "M" / "M.mkv"), kind="main",
                              size=5, proposal_path=str(src)), nfo_item]
    report = library.apply_plan(items, mode="move", staging_folder=str(rip),
                                undo_path=tmp_path / "u.json", run_id="r")
    assert not report.failed
    assert (lib / "M" / "M.nfo").read_text() == "<x/>"
    assert sorted(p.name for p in (rip / "_processed").iterdir()) == ["t00.mkv"]
    undo = library.undo_run(tmp_path / "u.json")
    assert len(undo.removed) == 2 and not (lib / "M").exists()


def test_metadata_never_overwrites(tmp_path):
    dest = write(tmp_path / "M" / "M.nfo", b"mine")
    item = library.PlanItem(source="", destination=str(dest), kind="metadata", size=4,
                            content="<x/>")
    report = library.apply_plan([item], mode="copy", staging_folder=str(tmp_path),
                                undo_path=tmp_path / "u.json", run_id="r")
    assert report.failed and dest.read_bytes() == b"mine"
