from pathlib import PureWindowsPath

from disc_extras_namer.core.config import Settings
from disc_extras_namer.core.models import MediaFile, Movie, Proposal, Session
from disc_extras_namer.workflow import transfer
from tests.fakes.files import write


def session(movie=None):
    files = [MediaFile(path=f"C:/rip/t0{i}.mkv", size=10, mtime=0) for i in range(3)]
    props = {
        "C:/rip/t00.mkv": Proposal(path="C:/rip/t00.mkv", role="main", approved=True),
        "C:/rip/t01.mkv": Proposal(path="C:/rip/t01.mkv", role="extra", category="trailers",
                                   title="Trailer", approved=True),
        "C:/rip/t02.mkv": Proposal(path="C:/rip/t02.mkv", role="extra", category="trailers",
                                   title="Teaser", approved=False),
    }
    return Session(movie=movie or Movie(tmdb_id=348, title="Alien", year=1979,
                                        poster_path="/p.jpg", backdrop_path="/b.jpg",
                                        logo_path="/l.png"),
                   files=files, proposals=props)


def test_artwork_from_cache_respects_settings(tmp_path):
    poster, backdrop = write(tmp_path / "p.jpg"), write(tmp_path / "b.jpg")
    cache = {"/p.jpg": poster, "/b.jpg": backdrop}
    lookup = lambda path, size: cache.get(path) if size == "original" else None  # noqa: E731
    s = session()
    assert transfer.artwork_sources(s, Settings(), lookup) == {"poster.jpg": str(poster)}
    both = Settings(save_backdrop=True, save_logo=True)
    assert set(transfer.artwork_sources(s, both, lookup)) == {"poster.jpg", "backdrop.jpg"}
    assert transfer.artwork_sources(s, Settings(save_artwork=False), lookup) == {}


def test_plan_counts_unapproved_and_blocks_on_versions():
    s = session()
    plan = transfer.build(s, Settings(), "D:\\Movies", pathcls=PureWindowsPath)
    assert plan.movie_dir == r"D:\Movies\Alien (1979) [tmdbid-348]"
    assert plan.unapproved == 1 and plan.errors == []
    s.proposals["C:/rip/t01.mkv"].role = "main"
    plan = transfer.build(s, Settings(), "D:\\Movies", pathcls=PureWindowsPath)
    assert any("version label" in e for e in plan.errors)


def test_manual_title_paths_without_tmdb():
    s = session(Movie(title="Home Movie: Summer", year=2024))
    plan = transfer.build(s, Settings(), "D:\\Movies", pathcls=PureWindowsPath)
    assert plan.items[0].destination == r"D:\Movies\Home Movie - Summer (2024)\Home Movie - Summer (2024).mkv"


def test_no_main_blocks():
    s = session()
    s.proposals["C:/rip/t00.mkv"].approved = False
    assert "No main feature is approved." in transfer.build(s, Settings(), "D:\\M",
                                                             pathcls=PureWindowsPath).errors


def test_tv_plan_reuses_the_existing_show_and_season_folders(tmp_path):
    from disc_extras_namer.core.models import Proposal
    root = tmp_path / "TV Shows"
    (root / "BattleStar Galactica (2003) [tmdbid-71365]" / "Season 1").mkdir(parents=True)
    s = Session(kind="tv", tv_seasons=[1], movie=Movie(kind="tv", tmdb_id=71365,
                                                       title="Battlestar Galactica", year=2003),
                files=[MediaFile(path="a.mkv", size=1, mtime=0)],
                proposals={"a.mkv": Proposal(path="a.mkv", role="episode", season=1, episode=1,
                                             title="Night", approved=True)})
    plan = transfer.build(s, Settings(), str(root))
    assert plan.errors == []
    assert plan.items[0].destination == str(
        root / "BattleStar Galactica (2003) [tmdbid-71365]" / "Season 1" /
        "Battlestar Galactica (2003) - S01E01 - Night.mkv")
    s.proposals["a.mkv"].episode = None
    assert "no season or episode number" in transfer.build(s, Settings(), str(root)).errors[0]
    s.proposals["a.mkv"].approved = False
    assert transfer.build(s, Settings(), str(root)).errors == ["No episode or extra is approved."]


def test_movie_plan_reuses_existing_folder_name(tmp_path):
    (tmp_path / "alien (1979)").mkdir()
    plan = transfer.build(session(), Settings(), str(tmp_path))
    assert plan.movie_dir == str(tmp_path / "alien (1979)")


def test_folder_comes_from_the_edited_title_unless_typed_or_already_there(tmp_path):
    s = session()
    s.title_override = "Alien: Director's Cut"
    assert transfer.folder_source(s, Settings(), "") == (
        "Alien - Director's Cut (1979) [tmdbid-348]", "new")
    (tmp_path / "Old Alien Folder [tmdbid-348]").mkdir()
    assert transfer.folder_source(s, Settings(), str(tmp_path)) == (
        "Old Alien Folder [tmdbid-348]", "existing")
    s.folder_override = "My Alien?"
    assert transfer.folder_source(s, Settings(), str(tmp_path)) == ("My Alien", "typed")
    assert transfer.folder_name(s, Settings(), str(tmp_path)) == "My Alien"


def test_descriptions_default_to_tmdb_and_edits_win():
    from disc_extras_namer.core.models import Episode, TvSeason
    s = session(Movie(tmdb_id=1, title="Show", kind="tv", overview="About the show",
                      seasons=[TvSeason(number=1, episodes=[Episode(season=1, number=2,
                                                                    overview="Ep two")])]))
    ep = Proposal(path="e.mkv", role="episode", season=1, episode=2)
    main = s.proposals["C:/rip/t00.mkv"]
    extra = s.proposals["C:/rip/t01.mkv"]
    assert [transfer.file_description(p, s) for p in (ep, main, extra)] == \
        ["Ep two", "About the show", ""]
    s.overview_override = "Mine"
    ep.description = "My episode"
    assert [transfer.file_description(p, s) for p in (ep, main)] == ["My episode", "Mine"]


def test_movie_nfo_uses_the_edited_title_and_description(tmp_path):
    s = session()
    s.title_override, s.overview_override = "Alien (Remastered)", "Edited plot"
    plan = transfer.build(s, Settings(), str(tmp_path))
    meta = [i for i in plan.items if i.kind == "metadata"]
    assert len(meta) == 1 and meta[0].destination.endswith(
        "Alien (Remastered) (1979) [tmdbid-348].nfo")
    assert "<title>Alien (Remastered)</title>" in meta[0].content
    assert "<plot>Edited plot</plot>" in meta[0].content


def test_movie_versions_use_the_folder_name_with_the_tmdb_id():
    s = session()
    s.proposals["C:/rip/t02.mkv"].role = "main"
    s.proposals["C:/rip/t02.mkv"].approved = True
    s.proposals["C:/rip/t00.mkv"].version_label = "Widescreen"
    s.proposals["C:/rip/t02.mkv"].version_label = "Fullscreen"
    plan = transfer.build(s, Settings(), "D:\\Movies", pathcls=PureWindowsPath)
    assert plan.errors == []
    mains = sorted(PureWindowsPath(i.destination).name for i in plan.items if i.kind == "main")
    assert mains == ["Alien (1979) [tmdbid-348] - Fullscreen.mkv",
                     "Alien (1979) [tmdbid-348] - Widescreen.mkv"]


def test_two_copies_of_one_episode_need_their_own_labels():
    from disc_extras_namer.core.models import Episode, TvSeason
    show = Movie(kind="tv", tmdb_id=1972, title="BSG", year=2004,
                 seasons=[TvSeason(number=1, episodes=[Episode(season=1, number=1, name="33")])])
    eps = {p: Proposal(path=p, role="episode", season=1, episode=1, title="33", approved=True)
           for p in ("a.mkv", "b.mkv")}
    s = Session(kind="tv", movie=show, proposals=eps,
                files=[MediaFile(path=p, size=1, mtime=0) for p in eps])
    plan = transfer.build(s, Settings(), "/tv")
    assert any("Each version of S01E01 needs a version label" in e for e in plan.errors)
    eps["a.mkv"].version_label, eps["b.mkv"].version_label = "Widescreen", "widescreen"
    assert any("share the label" in e for e in transfer.build(s, Settings(), "/tv").errors)
    eps["b.mkv"].version_label = "Fullscreen"
    plan = transfer.build(s, Settings(), "/tv")
    assert plan.errors == []
    names = sorted(i.destination.rsplit("/", 1)[1] for i in plan.items if i.kind == "episode")
    assert names == ["BSG (2004) - S01E01 - 33 - Fullscreen.mkv",
                     "BSG (2004) - S01E01 - 33 - Widescreen.mkv"]
