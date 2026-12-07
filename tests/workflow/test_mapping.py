"""Section 3f: the mapping window's rows, edits and warnings (no Qt here)."""
from pathlib import PurePosixPath

from disc_extras_namer.core.config import Settings
from disc_extras_namer.core.models import Episode, MediaFile, Movie, Proposal, Session, TvSeason
from disc_extras_namer.workflow import mapping, transfer


def tv_session():
    show = Movie(kind="tv", tmdb_id=71365, title="Battlestar Galactica", year=2003,
                 overview="Humanity flees.", seasons=[TvSeason(number=1, episodes=[
                     Episode(season=1, number=1, name="Night 1", overview="The attack.")])])
    props = {
        "r/a.mkv": Proposal(path="r/a.mkv", role="episode", season=1, episode=1, title="Night 1",
                            approved=True, source="runtime"),
        "r/b.mkv": Proposal(path="r/b.mkv", role="extra", category="featurettes",
                            title="The Look", approved=True, source="ai"),
    }
    files = [MediaFile(path=p, size=10, mtime=0) for p in props]
    return Session(kind="tv", movie=show, proposals=props, files=files, tv_seasons=[1])


def plan(s, settings=None):
    return transfer.build(s, settings or Settings(), "/tv", pathcls=PurePosixPath)


def by_key(s, settings=None):
    return {r.key: r for r in mapping.rows(s, plan(s, settings))}


def test_rows_show_place_title_and_tmdb_description():
    rows = by_key(tv_session())
    ep, extra = rows["r/a.mkv"], rows["r/b.mkv"]
    assert (ep.kind, ep.folder, ep.name, ep.ext) == (
        "episode", "Season 01", "Battlestar Galactica (2003) - S01E01 - Night 1", ".mkv")
    assert (ep.title, ep.description, ep.warnings) == ("Night 1", "The attack.", [])
    assert (extra.folder, extra.name, extra.description) == ("featurettes", "The Look", "")
    nfo = [r for r in rows.values() if r.kind == "metadata"]
    assert {r.name for r in nfo} == {"tvshow", "Battlestar Galactica (2003) - S01E01 - Night 1"}
    assert not any(r.editable for r in nfo) and ep.editable


def test_typing_a_season_or_extras_folder_sets_season_and_category():
    s = tv_session()
    mapping.set_folder(s, "r/b.mkv", "Season 01\\Interviews")
    b = s.proposals["r/b.mkv"]
    assert (b.season, b.category, b.target_folder, b.source) == (1, "interviews", None, "manual")
    assert by_key(s)["r/b.mkv"].folder == "Season 01/interviews"
    mapping.set_folder(s, "r/b.mkv", "trailers")
    assert (b.season, b.category) == (None, "trailers")
    mapping.set_folder(s, "r/b.mkv", "Odd Stuff")
    row = by_key(s)["r/b.mkv"]
    assert row.folder == "Odd Stuff" and row.edited
    assert row.warnings == ["Not an extras folder Jellyfin knows (featurettes, trailers, …)."]
    mapping.set_folder(s, "r/a.mkv", "Season 2")
    assert s.proposals["r/a.mkv"].season == 2  # the file is renamed to S02E01 too
    assert "S02E01" in by_key(s)["r/a.mkv"].name


def test_names_titles_and_warnings():
    s = tv_session()
    shown = by_key(s)["r/a.mkv"].name
    mapping.set_name(s, "r/a.mkv", shown, shown)
    assert s.proposals["r/a.mkv"].target_name is None  # unchanged text is not an override
    mapping.set_name(s, "r/a.mkv", "BSG Night Part 1.mkv", shown)
    row = by_key(s)["r/a.mkv"]
    assert row.name == "BSG Night Part 1" and row.edited
    assert len(row.warnings) == 2  # no SxxEyy code, and a part marker
    mapping.set_name(s, "r/a.mkv", "", row.name)
    assert s.proposals["r/a.mkv"].target_name is None
    mapping.set_title(s, "r/a.mkv", "The Night")
    assert by_key(s)["r/a.mkv"].name.endswith("S01E01 - The Night")
    mapping.reset_row(s, "r/b.mkv")


def test_descriptions_and_the_movie_row_edit_the_project():
    s = tv_session()
    mapping.set_description(s, "r/a.mkv", "The attack.")
    assert s.proposals["r/a.mkv"].description == ""  # same as TMDB's: nothing stored
    mapping.set_description(s, "r/a.mkv", "My words")
    assert by_key(s)["r/a.mkv"].description == "My words"
    nfo = next(i for i in plan(s).items if i.destination.endswith("Night 1.nfo"))
    assert "<plot>My words</plot>" in nfo.content

    m = Session(movie=Movie(tmdb_id=348, title="Alien", year=1979, overview="Space."),
                proposals={"t.mkv": Proposal(path="t.mkv", role="main", approved=True)},
                files=[MediaFile(path="t.mkv", size=1, mtime=0)])
    mapping.set_title(m, "t.mkv", "Alien Remastered")
    mapping.set_description(m, "t.mkv", "Edited")
    assert (m.title_override, m.overview_override) == ("Alien Remastered", "Edited")
    row = by_key(m)["t.mkv"]
    assert row.folder == "" and row.name == "Alien Remastered (1979) [tmdbid-348]"
    mapping.set_folder(m, "t.mkv", "Movies/Extra")
    assert "directly in the title folder" in by_key(m)["t.mkv"].warnings[0]
    mapping.set_description(m, "t.mkv", "Space.")
    assert m.overview_override is None


def test_title_folder_and_merge_back_only_what_changed():
    live = tv_session()
    before = live.model_copy(deep=True)
    after = live.model_copy(deep=True)
    mapping.set_title_folder(after, Settings(), transfer.new_folder_name(after, Settings()))
    assert after.folder_override is None
    mapping.set_title_folder(after, Settings(), "BSG Mini")
    mapping.set_folder(after, "r/b.mkv", "Season 01/featurettes")
    live.proposals["r/a.mkv"].title = "Changed by Analyze meanwhile"
    assert mapping.merge_edits(live, before, after) == 3  # season, source, folder_override
    assert live.folder_override == "BSG Mini" and live.proposals["r/b.mkv"].season == 1
    assert live.proposals["r/a.mkv"].title == "Changed by Analyze meanwhile"
    assert plan(live).movie_dir == "/tv/BSG Mini"


def test_versions_from_the_version_cell_or_a_typed_name():
    s = tv_session()
    row = by_key(s)["r/a.mkv"]
    assert row.base == "Battlestar Galactica (2003) - S01E01 - Night 1" and row.version == ""
    mapping.set_version(s, "r/a.mkv", "Wide-screen")
    row = by_key(s)["r/a.mkv"]
    assert row.version == "Wide screen" and row.name.endswith("Night 1 - Wide screen")
    mapping.set_name(s, "r/a.mkv", row.base + " - Fullscreen.mkv", row.name, row.base)
    p = s.proposals["r/a.mkv"]
    assert (p.version_label, p.target_name) == ("Fullscreen", None)
    mapping.set_name(s, "r/a.mkv", row.base, by_key(s)["r/a.mkv"].name, row.base)
    assert p.version_label is None and p.target_name is None
    mapping.set_version(s, "r/b.mkv", "Widescreen")  # extras have no versions
    assert s.proposals["r/b.mkv"].version_label is None

    m = Session(movie=Movie(tmdb_id=348, title="Alien", year=1979),
                proposals={"t.mkv": Proposal(path="t.mkv", role="main", approved=True)},
                files=[MediaFile(path="t.mkv", size=1, mtime=0)])
    row = by_key(m)["t.mkv"]
    assert row.base == "Alien (1979) [tmdbid-348]"
    mapping.set_name(m, "t.mkv", "Alien (1979) [tmdbid-348] - Fullscreen", row.name, row.base)
    assert by_key(m)["t.mkv"].name == "Alien (1979) [tmdbid-348] - Fullscreen"
    assert m.proposals["t.mkv"].target_name is None
