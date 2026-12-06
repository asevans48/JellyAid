from pathlib import Path

from disc_extras_namer.utils import paths


def test_app_dir_uses_den_home(isolated_app):
    assert paths.app_dir() == Path(isolated_app)
    assert paths.config_file().parent == Path(isolated_app)


def test_subdirs_are_created(isolated_app):
    assert paths.cache_dir("tmdb").is_dir()
    assert paths.logs_dir().is_dir()
    assert paths.undo_dir("abc").is_dir()
    assert paths.undo_dir("abc").is_relative_to(isolated_app)


def test_long_path_windows_local_and_unc():
    assert paths.long_path(r"D:\Movies\A.mkv", windows=True) == r"\\?\D:\Movies\A.mkv"
    assert paths.long_path(r"\\nas\media\A.mkv", windows=True) == r"\\?\UNC\nas\media\A.mkv"
    assert paths.long_path(r"\\?\D:\x", windows=True) == r"\\?\D:\x"


def test_long_path_unchanged_elsewhere():
    assert paths.long_path("/tmp/a.mkv", windows=False) == "/tmp/a.mkv"
