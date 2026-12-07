import pytest

from disc_extras_namer.core import naming as n


@pytest.mark.parametrize("raw,clean", [
    ("The Beast Within: Making Alien", "The Beast Within - Making Alien"),
    ('What? <A> "B" / C \\ D | E * F', "What A B C D E F"),
    ("  lots   of   space  ", "lots of space"),
    ("Trailing dots...", "Trailing dots"),
    ("CON", "CON_"),
    ("nul", "nul_"),
    ("COM1.extra", "COM1_.extra"),
    ("Console", "Console"),
    ("", "Untitled"),
    ("tab\tand\nnewline", "tab and newline"),
])
def test_sanitize(raw, clean):
    assert n.sanitize_name(raw) == clean


def test_sanitize_caps_length():
    out = n.sanitize_name("x" * 149 + ". tail" + "y" * 50)
    assert len(out) <= 150 and not out.endswith((".", " "))


def test_movie_folder_name_with_and_without_id():
    assert n.movie_folder_name("Alien", 1979, 348, True) == "Alien (1979) [tmdbid-348]"
    assert n.movie_folder_name("Alien", 1979, 348, False) == "Alien (1979)"
    assert n.movie_folder_name("Alien", None, None, True) == "Alien"
    assert n.movie_folder_name("Star Wars: Episode IV", 1977, None, True) == "Star Wars - Episode IV (1977)"


def test_version_labels():
    assert n.main_file_stem("Alien (1979)", "Director's Cut") == "Alien (1979) - Director's Cut"
    assert n.main_file_stem("Alien (1979)", None) == "Alien (1979)"
    assert n.clean_version_label("Extended - Cut") == "Extended Cut"
    assert n.clean_version_label("Re-Cut: 2003") == "Re Cut 2003"


def test_validate_versions_one_two_duplicate():
    assert n.validate_versions([None]) == []
    assert n.validate_versions(["Theatrical Cut"]) == []
    assert n.validate_versions(["Theatrical Cut", "Director's Cut"]) == []
    assert "needs a version label" in n.validate_versions(["Theatrical Cut", None])[0]
    assert "share the label" in n.validate_versions(["Widescreen", "widescreen"])[0]


def test_suggest_version_label():
    assert n.suggest_version_label(4 / 3) == "Fullscreen"
    assert n.suggest_version_label(16 / 9) == "Widescreen"
    assert n.suggest_version_label(16 / 9, longer_by_seconds=600) == "Extended Cut"
    assert n.suggest_version_label(None) is None


def row(key, title, cat="behind the scenes", order=(), applied=None):
    return n.ExtraRow(key=key, category=cat, title=title, order=order, applied_name=applied)


def test_three_same_titled_extras_are_numbered_in_disc_order():
    rows = [row("t03.mkv", "Making Of A Scene"), row("t01.mkv", "making of a scene"),
            row("t02.mkv", "Making Of A Scene")]
    assert n.assign_extra_names(rows) == {
        "t01.mkv": "Making Of A Scene", "t02.mkv": "Making Of A Scene 2",
        "t03.mkv": "Making Of A Scene 3"}


def test_series_split_across_categories_numbered_separately():
    rows = [row("a", "Scene Study"), row("b", "Scene Study", "deleted scenes"),
            row("c", "Scene Study", "deleted scenes")]
    out = n.assign_extra_names(rows)
    assert out == {"a": "Scene Study", "b": "Scene Study", "c": "Scene Study 2"}


def test_renumbering_after_exclude():
    rows = [row("t1", "Clip"), row("t2", "Clip"), row("t3", "Clip")]
    rows.pop(1)  # excluded rows are simply not passed in
    assert n.assign_extra_names(rows) == {"t1": "Clip", "t3": "Clip 2"}


def test_applied_names_stay_fixed_and_new_rows_continue():
    rows = [row("t1", "Clip", applied="Clip"), row("t2", "Clip", applied="Clip 2"),
            row("t3", "Clip", applied="Clip 3"), row("t0", "Clip")]
    out = n.assign_extra_names(rows)
    assert out["t1"] == "Clip" and out["t2"] == "Clip 2" and out["t3"] == "Clip 3"
    assert out["t0"] == "Clip 4"


def test_explicit_order_beats_file_order():
    rows = [row("t1", "Clip", order=(1,)), row("t2", "Clip", order=(0,))]
    assert n.assign_extra_names(rows) == {"t2": "Clip", "t1": "Clip 2"}


def test_dedupe():
    assert n.dedupe("Trailer", ".mkv", set()) == "Trailer.mkv"
    assert n.dedupe("Trailer", ".mkv", {"trailer.mkv", "trailer (2).mkv"}) == "Trailer (3).mkv"


def test_tv_names_follow_the_users_layout():
    from disc_extras_namer.core import naming
    prefix = naming.show_prefix("Battlestar Galactica", 2003)
    assert naming.episode_stem(prefix, 1, 1, "Night") == "Battlestar Galactica (2003) - S01E01 - Night"
    assert naming.episode_stem(prefix, 1, 1, "Both", 2) == \
        "Battlestar Galactica (2003) - S01E01-E02 - Both"
    assert naming.episode_stem(prefix, 0, 5, "Epilogue", label="Widescreen") == \
        "Battlestar Galactica (2003) - S00E05 - Epilogue - Widescreen"
    assert naming.episode_stem(prefix, 2, 3, "") == "Battlestar Galactica (2003) - S02E03"
    assert naming.season_folder_name(1) == "Season 01" and naming.season_folder_name(0) == "Season 00"


def test_part_markers_are_rewritten_safely():
    from disc_extras_namer.core import naming
    out = naming.safe_episode_titles(["Part 1", "Part 2", "The Beginning Part 1",
                                      "The Beginning, Part 2", "Pt.3", "Disc B", "Script 2", "Night"])
    assert [t for t, _ in out] == ["Part One", "Part Two", "The Beginning", "The Beginning 2",
                                   "Part Three", "Part Four", "Script 2", "Night"]
    assert out[0][1] and out[6][1] is None and out[7][1] is None
    assert not naming.has_part_marker("Night 2") and naming.has_part_marker("cd1")


def test_guess_season():
    from disc_extras_namer.core import naming
    assert [naming.guess_season(x) for x in ["BSG_S2_D1", "Season 03 Disc 1", "ALIEN_DISC_2",
                                             "Series 3", "Battlestar", "ALIENS 2"]] == \
        [2, 3, None, 3, None, None]
    assert naming.guess_season("", "LOST_SEASON_4") == 4


def test_version_messages_name_the_episode():
    assert n.validate_versions([None, "Widescreen"], "S01E02")[0].startswith(
        "Each version of S01E02 needs a version label")


def test_split_version_reads_jellyfin_separators():
    base = "Alien (1979) [tmdbid-348]"
    assert n.split_version(f"{base} - Widescreen", base) == "Widescreen"
    assert n.split_version(f"{base}_Fullscreen", base) == "Fullscreen"
    assert n.split_version(f"{base}.Director's Cut", base) == "Director's Cut"
    assert n.split_version(f"{base} [Extended Cut]", base) == "Extended Cut"
    assert n.split_version(f"alien (1979) [TMDBID-348] - 4K", base) == "4K"
    assert n.split_version(base, base) is None
    assert n.split_version(f"{base}Widescreen", base) is None
    assert n.split_version("Other - Widescreen", base) is None
