import os
import stat

import pytest

from disc_extras_namer.core import session
from disc_extras_namer.core.models import Movie, Session


def test_save_and_load_in_staging(tmp_path):
    s = Session(movie=Movie(title="Alien", year=1979), extras_text="Trailer (2:00)")
    path, fallback = session.save_session(s, tmp_path)
    assert path == tmp_path / "disc-extras-session.json" and not fallback
    assert session.has_session(tmp_path)
    assert session.load_session(tmp_path).extras_text == "Trailer (2:00)"


def test_missing_session_is_none(tmp_path):
    assert session.load_session(tmp_path) is None and not session.has_session(tmp_path)


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs POSIX permissions")
def test_fallback_when_staging_not_writable(tmp_path, isolated_app):
    ro = tmp_path / "ro"
    ro.mkdir()
    ro.chmod(stat.S_IREAD | stat.S_IEXEC)
    try:
        path, fallback = session.save_session(Session(extras_text="x"), ro)
        assert fallback and path.is_relative_to(isolated_app)
        assert session.load_session(ro).extras_text == "x"
    finally:
        ro.chmod(stat.S_IRWXU)
