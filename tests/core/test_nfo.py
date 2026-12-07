import xml.etree.ElementTree as ET

from disc_extras_namer.core import nfo
from disc_extras_namer.core.models import PlanItem


def test_movie_nfo_escapes_and_carries_the_tmdb_id():
    text = nfo.movie_nfo(nfo.Info("Alien & Co <1979>", "In space, no one…", 1979, 348))
    root = ET.fromstring(text.split("?>", 1)[1])
    assert root.tag == "movie"
    assert root.findtext("title") == "Alien & Co <1979>"
    assert root.findtext("plot") == "In space, no one…"
    assert root.findtext("year") == "1979"
    assert root.find("uniqueid").attrib == {"type": "tmdb", "default": "true"}
    assert root.findtext("uniqueid") == "348"


def test_tvshow_and_episode_nfo():
    show = ET.fromstring(nfo.tvshow_nfo(nfo.Info("BSG", "Cylons", 2003, 71365)).split("?>", 1)[1])
    assert show.tag == "tvshow" and show.findtext("tmdbid") == "71365"
    ep = ET.fromstring(nfo.episode_nfo(nfo.Info("Night 1", "Part one", season=1, episode=1,
                                                aired="2003-12-08")).split("?>", 1)[1])
    assert ep.tag == "episodedetails"
    assert [ep.findtext(t) for t in ("title", "season", "episode", "plot", "aired")] == \
        ["Night 1", "1", "1", "Part one", "2003-12-08"]


def test_empty_fields_are_left_out():
    root = ET.fromstring(nfo.movie_nfo(nfo.Info("X")).split("?>", 1)[1])
    assert [c.tag for c in root] == ["title"]


def item(dest, kind="main", state="new", path="r/a.mkv"):
    return PlanItem(source=path, destination=dest, kind=kind, size=1, state=state,
                    proposal_path=path)


def test_plan_items_beside_files_and_existing_ones_kept():
    items = [item("/lib/Show/Season 01/Show - S01E01.mkv", "episode"),
             item("/lib/Show/Season 01/Show - S01E02.mkv", "episode", path="r/b.mkv"),
             item("/lib/Show/featurettes/x.mkv", "extra", path="r/c.mkv"),
             item("/lib/Show/Season 01/Show - S01E03.mkv", "episode", "conflict", "r/d.mkv")]
    texts = {"r/a.mkv": "A", "r/b.mkv": "B", "r/c.mkv": "C", "r/d.mkv": "D"}
    existing = {"season 01/show - s01e02.nfo": 5}
    out = nfo.plan_items(items, "/lib/Show", existing, texts, ("tvshow.nfo", "SHOW"))
    got = {i.destination: (i.state, i.content) for i in out}
    assert got == {
        "/lib/Show/tvshow.nfo": ("new", "SHOW"),
        "/lib/Show/Season 01/Show - S01E01.nfo": ("new", "A"),
        "/lib/Show/Season 01/Show - S01E02.nfo": ("already_present", "B"),
    }
    assert all(i.kind == "metadata" and i.size == len(i.content) for i in out)


def test_plan_items_skip_a_planned_destination():
    items = [item("/lib/M/M.mkv"), PlanItem(source="x", destination="/lib/M/M.nfo",
                                            kind="artwork", size=1)]
    assert nfo.plan_items(items, "/lib/M", {}, {"r/a.mkv": "A"}) == []
