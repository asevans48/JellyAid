from pathlib import Path

from disc_extras_namer.core import folders


def mk(root: Path, *names):
    for n in names:
        (root / n).mkdir(parents=True)


def test_existing_folder_found_by_tmdb_tag_keeps_its_exact_name(tmp_path):
    mk(tmp_path, "BattleStar Galactica (2003) [tmdbid-71365]", "Battlestar Galactica (2004) [tmdbid-1972]")
    assert folders.find_existing_folder(str(tmp_path), "Battlestar Galactica", 2003, 71365) == \
        "BattleStar Galactica (2003) [tmdbid-71365]"
    assert folders.find_existing_folder(str(tmp_path), "Battlestar Galactica", 2004, 1972) == \
        "Battlestar Galactica (2004) [tmdbid-1972]"


def test_existing_folder_found_by_name_and_year(tmp_path):
    mk(tmp_path, "alien (1979)", "Aliens (1986) [tmdbid-679]")
    assert folders.find_existing_folder(str(tmp_path), "Alien", 1979, 348) == "alien (1979)"
    # same name with another title's TMDB tag is not reused
    assert folders.find_existing_folder(str(tmp_path), "Aliens", 1986, 999) is None
    assert folders.find_existing_folder(str(tmp_path), "Alien", 1980, None) is None
    assert folders.find_existing_folder(str(tmp_path / "missing"), "Alien", 1979, 348) is None
    assert folders.find_existing_folder("", "Alien", 1979, 348) is None


def test_season_folders(tmp_path):
    mk(tmp_path, "Season 1", "Season 02", "Specials", "featurettes")
    (tmp_path / "Season 3.txt").write_text("")
    assert folders.season_folders(tmp_path) == {1: "Season 1", 2: "Season 02", 0: "Specials"}
    assert folders.season_folders(tmp_path / "nope") == {}


def test_same_episode_and_real_case(tmp_path):
    existing = {"season 01/show - s01e01 - night.mkv": 5, "season 01/show - s01e010 - x.mkv": 1,
                "season 01/extras/s01e01 bts.mkv": 2, "season 01/show - s01e01-e02 - both.mkv": 9}
    found = folders.same_episode(existing, "Season 01", "S01E01")
    assert sorted(found) == [("season 01/show - s01e01 - night.mkv", 5),
                             ("season 01/show - s01e01-e02 - both.mkv", 9)]
    mk(tmp_path, "Season 01")
    (tmp_path / "Season 01" / "Show - S01E01 - Night.mkv").write_text("")
    assert folders.real_case(tmp_path, "season 01/show - s01e01 - night.mkv") == \
        "Season 01/Show - S01E01 - Night.mkv"
