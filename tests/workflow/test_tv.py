"""Section 3d end to end on fakes: the Battlestar Galactica miniseries DVD."""
import threading
from pathlib import Path

from disc_extras_namer.core.config import Settings
from disc_extras_namer.utils.proc import RunResult
from disc_extras_namer.workflow import pipeline, transfer, tv
from tests.fakes.files import FakeTitle
from tests.fakes.pipeline import deps_for, fake_session
from tests.fakes.runner import Canned
from tests.fakes.tv import bsg

DISC = [FakeTitle("title_t00.mkv", 185 * 60 + 40, size=9000, chapters=186),
        FakeTitle("title_t01.mkv", 19 * 60 + 50, size=300),
        FakeTitle("title_t02.mkv", 7 * 60, size=100)]


def analyze(tmp_path, titles=DISC):
    s, runner = fake_session(tmp_path / "rip", titles, movie=bsg())
    s.kind, s.tv_seasons = "tv", [1]
    res = pipeline.analyze(s, deps_for(tmp_path, runner), threading.Event())
    s.files, s.proposals = res.files, res.proposals
    return s, res, runner


def by_name(props):
    return {Path(p).name: prop for p, prop in props.items()}


def test_whole_miniseries_special_and_unknown_extra(tmp_path):
    s, res, _ = analyze(tmp_path)
    assert not res.tv_season
    rows = by_name(res.proposals)
    mini = rows["title_t00.mkv"]
    assert (mini.role, mini.season, mini.episode, mini.episode_end) == ("episode", 1, 1, 2)
    assert mini.title == "Part One & Part Two" and mini.status == "needs_review"
    assert mini.split_chapters == [96]  # chapters every 60 s; Part 2 starts near 95 min
    assert "split before chapter 96" in mini.reason
    special = rows["title_t01.mkv"]
    assert (special.role, special.season, special.episode, special.title) == \
        ("episode", 0, 1, "The Lowdown")
    assert rows["title_t02.mkv"].role == "extra" and rows["title_t02.mkv"].status == "needs_review"


def test_split_then_apply_gives_the_users_layout(tmp_path):
    s, res, runner = analyze(tmp_path)
    mini = next(p for p, prop in s.proposals.items() if prop.episode_end)

    def pieces(args):
        src = Path(args[-1])
        for i in (1, 2):
            (src.parent / f".{src.stem}.splitting-{i:03d}.mkv").write_bytes(b"piece")
        return RunResult(0, "", "")

    runner.on("mkvmerge *", Canned(action=pieces))
    rows = tv.run_split(s, mini, [96], "mkvmerge", runner, tv.episode_titles(s.movie))
    from disc_extras_namer.core.models import MediaFile
    tv.merge_split(s, rows, [MediaFile(path=p, size=5, mtime=0) for p in rows if p != mini])
    assert s.proposals[mini].role == "skip" and "Split into 2" in s.proposals[mini].reason
    pieces_rows = sorted((p for p in rows.values() if p.split_from), key=lambda p: p.episode)
    assert [(p.episode, p.title) for p in pieces_rows] == [(1, "Part One"), (2, "Part Two")]
    # the user types their own names, as on their shelf
    pieces_rows[0].title, pieces_rows[1].title = "Night", "Night 2"
    for p in pieces_rows:
        p.approved = True
    s.proposals[next(p for p in s.proposals if p.endswith("title_t02.mkv"))].approved = False
    root = tmp_path / "TV Shows"
    (root / "BattleStar Galactica (2003) [tmdbid-71365]").mkdir(parents=True)
    plan = transfer.build(s, Settings(), str(root))
    assert plan.errors == []
    rel = sorted(str(Path(i.destination).relative_to(root)) for i in plan.items)
    show = "BattleStar Galactica (2003) [tmdbid-71365]"
    assert rel == [
        f"{show}/Season 00/Battlestar Galactica (2003) - S00E01 - The Lowdown.mkv",
        f"{show}/Season 00/Battlestar Galactica (2003) - S00E01 - The Lowdown.nfo",
        f"{show}/Season 01/Battlestar Galactica (2003) - S01E01 - Night.mkv",
        f"{show}/Season 01/Battlestar Galactica (2003) - S01E01 - Night.nfo",
        f"{show}/Season 01/Battlestar Galactica (2003) - S01E02 - Night 2.mkv",
        f"{show}/Season 01/Battlestar Galactica (2003) - S01E02 - Night 2.nfo",
        f"{show}/tvshow.nfo"]
    night = next(i for i in plan.items if i.destination.endswith("Night.nfo"))
    assert "<title>Night</title>" in night.content and "<episode>1</episode>" in night.content
    no_nfo = transfer.build(s, Settings(write_nfo=False), str(root))
    assert not any(i.kind == "metadata" for i in no_nfo.items)


def test_already_split_files_and_movie_mode_hint(tmp_path):
    titles = [FakeTitle("night1.mkv", 95 * 60, size=5000), FakeTitle("night2.mkv", 90 * 60 + 20, size=5000)]
    _, res, _ = analyze(tmp_path, titles)
    rows = by_name(res.proposals)
    assert [(rows[n].episode, rows[n].approved) for n in ("night1.mkv", "night2.mkv")] == \
        [(1, False), (2, False)]  # TMDB's "Part 1"/"Part 2" were renamed: review first
    assert "Jellyfin" in rows["night1.mkv"].reason


def test_split_pieces_need_matching_counts():
    from disc_extras_namer.core.models import Proposal
    p = Proposal(path="x", role="episode", season=1, episode=3, episode_end=5)
    assert tv.split_pieces(p, [4, 9]) == [(1, 3), (1, 4), (1, 5)]
    assert tv.split_pieces(p, [4]) == []
    assert tv.split_pieces(Proposal(path="x"), [4]) == []


def test_specials_only_in_tv_mode(tmp_path):
    s, _ = fake_session(tmp_path / "rip", DISC[:1], movie=bsg())
    assert tv.specials(s) == []
    s.kind = "tv"
    assert [c.title for c in tv.specials(s)][:2] == ["The Lowdown", "Deleted Scenes"]


def test_ai_can_pick_a_tmdb_special(tmp_path):
    from tools.fake_ai_server import FakeAi
    titles = [DISC[0], FakeTitle("title_t01.mkv", 20 * 60 + 12, size=300)]
    s, runner = fake_session(tmp_path / "rip", titles, movie=bsg())
    s.kind, s.tv_seasons = "tv", [1]
    fake = FakeAi()
    # candidates: 1 The Lowdown [TMDB special], 2 Deleted Scenes, ...
    fake.rules.append(("[TMDB special]", {"candidate_index": 2, "title": "Deleted Scenes",
                                          "category": "deleted scenes", "confidence": 0.9,
                                          "reason": "Scenes cut from the miniseries"}))
    res = pipeline.analyze(s, deps_for(tmp_path, runner, fake), threading.Event())
    row = by_name(res.proposals)["title_t01.mkv"]
    assert (row.role, row.season, row.episode, row.title, row.approved) == \
        ("episode", 0, 2, "Deleted Scenes", True)
    assert "S00E02" in row.reason


def test_two_copies_of_an_episode_get_suggested_labels():
    from disc_extras_namer.core.models import MediaFile, ProbeInfo, Proposal, Session
    files = [MediaFile(path="w.mkv", size=1, mtime=0,
                       probe=ProbeInfo(duration=2580, width=720, height=480, sar="32:27")),
             MediaFile(path="f.mkv", size=1, mtime=0,
                       probe=ProbeInfo(duration=2580, width=720, height=480, sar="8:9")),
             MediaFile(path="x.mkv", size=1, mtime=0,
                       probe=ProbeInfo(duration=2700, width=720, height=480, sar="32:27"))]
    props = {f.path: Proposal(path=f.path, role="episode", season=1, episode=1) for f in files}
    props["x.mkv"].episode = 2
    s = Session(kind="tv", files=files, proposals=props)
    assert tv.suggest_episode_versions(s) == 2
    assert (props["w.mkv"].version_label, props["f.mkv"].version_label,
            props["x.mkv"].version_label) == ("Widescreen", "Fullscreen", None)
    assert tv.suggest_episode_versions(s) == 0  # labels the user has are kept
