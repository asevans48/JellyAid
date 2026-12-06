from disc_extras_namer.core.episodes import align, split_points
from disc_extras_namer.core.models import Episode

BSG = [Episode(season=1, number=1, name="Part 1", runtime_minutes=95),
       Episode(season=1, number=2, name="Part 2", runtime_minutes=90)]


def season(n, count, minutes=43, start=1):
    return [Episode(season=n, number=i, runtime_minutes=minutes) for i in range(start, start + count)]


def test_one_long_title_holds_both_parts_and_short_extra_stays_unmatched():
    out = align([("mini.mkv", 185 * 60 + 30), ("lowdown.mkv", 20 * 60)], BSG)
    assert [(m.path, m.first, m.last) for m in out] == [("mini.mkv", 1, 2)]
    assert out[0].confidence >= 0.8


def test_already_split_files_match_in_order():
    out = align([("a.mkv", 95 * 60), ("b.mkv", 88 * 60)], BSG)
    assert [(m.path, m.first, m.last) for m in out] == [("a.mkv", 1, 1), ("b.mkv", 2, 2)]


def test_disc_two_with_distinct_runtimes_starts_mid_season():
    eps = [Episode(season=1, number=i, runtime_minutes=m)
           for i, m in enumerate([60, 44, 41, 47, 39, 52], start=1)]
    out = align([("t1", 47 * 60), ("t2", 39 * 60), ("t3", 52 * 60)], eps)
    assert [m.first for m in out] == [4, 5, 6] and all(m.confidence >= 0.8 for m in out)


def test_equal_runtimes_are_flagged_ambiguous_and_start_at_the_first_episode():
    out = align([(f"t{i}", 43 * 60) for i in range(4)], season(2, 8))
    assert [m.first for m in out] == [1, 2, 3, 4]
    assert all(m.confidence == 0.5 and "check the numbering" in m.reason for m in out)


def test_spans_never_cross_seasons_and_missing_runtimes_are_ignored():
    eps = season(1, 1, 45) + season(2, 1, 45) + [Episode(season=2, number=2)]
    assert [(m.season, m.first, m.last) for m in align([("x", 90 * 60)], eps)] == []
    assert align([], BSG) == [] and align([("x", 60)], []) == []


def test_split_points_pick_the_nearest_chapter():
    starts = [0, 600, 3000, 5700, 6000, 9000]
    assert split_points(starts, 185 * 60, [95 * 60, 90 * 60]) == [4]
    assert split_points([0, 1000, 2000, 3000], 3000, [1000, 1000, 1000]) == [2, 3]
    assert split_points([0], 100, [50, 50]) == []
    assert split_points(starts, 100, [100]) == []
