import pytest

from disc_extras_namer.core.project import ProjectError, Registry


def test_round_trip(tmp_path, isolated_app):
    reg = Registry().load()
    e = reg.add(str(tmp_path / "alien"), "D:/Movies", "Alien")
    reg.update(e.id, status="Needs review (2 left)", year=1979)
    again = Registry().load()
    assert [x.display_title for x in again.entries] == ["Alien"]
    assert again.get(e.id).status == "Needs review (2 left)"
    assert again.get(e.id).year == 1979


def test_overlap_refused(tmp_path):
    reg = Registry(tmp_path / "p.json").load()
    reg.add(str(tmp_path / "rips" / "alien"), "", "Alien")
    for bad, words in [(tmp_path / "rips" / "alien", "already in the project"),
                       (tmp_path / "rips" / "alien" / "sub", "inside the staging folder"),
                       (tmp_path / "rips", "contains the staging folder")]:
        with pytest.raises(ProjectError, match=words):
            reg.add(str(bad), "")
    reg.add(str(tmp_path / "rips" / "aliens"), "")  # a sibling with a shared prefix is fine
    assert len(reg.entries) == 2


def test_remove(tmp_path):
    reg = Registry(tmp_path / "p.json").load()
    e = reg.add(str(tmp_path / "a"), "")
    assert reg.remove(e.id).id == e.id
    assert Registry(tmp_path / "p.json").load().entries == []
