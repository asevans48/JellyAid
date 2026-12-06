import threading
from pathlib import Path

import pytest

from disc_extras_namer.discs import makemkv
from disc_extras_namer.discs.disc import DiscError, Drive, analyze_titles
from disc_extras_namer.utils.proc import RunResult
from tests.fakes.runner import Canned, FakeRunner

FIX = Path(__file__).parents[1] / "fixtures" / "makemkv"


def fixture(name):
    return (FIX / name).read_text()


def test_find_makemkv_order():
    x86 = makemkv.DEFAULT_PATHS[0]
    assert makemkv.find_makemkv("C:/mine.exe", lambda p: True, lambda n: "/bin/m") == x86
    assert makemkv.find_makemkv("C:/mine.exe", lambda p: p != x86, lambda n: "/bin/m") == "/bin/m"
    assert makemkv.find_makemkv("C:/mine.exe", lambda p: p == "C:/mine.exe",
                                lambda n: None) == "C:/mine.exe"
    assert makemkv.find_makemkv("", lambda p: False, lambda n: None) is None


def test_parse_dvd_info():
    info = makemkv.parse_info(fixture("info_dvd.txt"), "E:")
    assert info.disc_type == "dvd" and info.volume_label == "ALIEN_DISC_2"
    assert info.disc_name == "Alien Special Edition Disc 2"
    t0 = info.titles[0]
    assert (t0.duration, t0.chapters, t0.size_bytes) == (2537, 12, 2040109465)
    assert t0.audio_languages == ["eng", "fra"] and t0.output_file == "title_t00.mkv"
    assert [t.id for t in info.titles] == [0, 1, 2]


def test_parse_bluray_info_and_analysis():
    info = analyze_titles(makemkv.parse_info(fixture("info_bluray.txt")), 30)
    assert info.disc_type == "bluray"
    by_id = {t.id: t for t in info.titles}
    assert all(by_id[i].obfuscated for i in (0, 1, 2))
    assert by_id[5].skip_reason == "Play all: joins titles 3, 4"
    assert by_id[6].skip_reason == "Duplicate of title 4"
    assert by_id[3].skip_reason is None


def test_garbage_lines_are_ignored():
    info = makemkv.parse_info('noise\nTINFO:x,9,0,"1:00"\nTINFO:0,9,0,"0:01:00"\nCINFO:"bad')
    assert [t.duration for t in info.titles] == [60]


def test_parse_drives():
    drives = makemkv.parse_drives(fixture("drives.txt"))
    assert [(d.letter, d.makemkv_index, d.loaded) for d in drives] == [("E:", 0, True),
                                                                      ("F:", 1, False)]
    assert drives[0].volume_label == "ALIEN_DISC_2"


def test_scan_uses_minlength_and_index():
    runner = FakeRunner().on("makemkvcon64 *info disc:0*",
                             lines=fixture("info_dvd.txt").splitlines())
    reader = makemkv.MakeMkvReader("makemkvcon64", runner, min_seconds=45)
    info = reader.scan(Drive("E:", makemkv_index=0), threading.Event())
    assert len(info.titles) == 3
    assert "--minlength=45" in runner.calls[0]


def test_scan_looks_up_index_and_reports_empty_disc():
    runner = (FakeRunner()
              .on("makemkvcon64 *disc:9999*", stdout=fixture("drives.txt"))
              .on("makemkvcon64 *info disc:1*", lines=['MSG:5010,0,0,"Failed to open disc","x"']))
    reader = makemkv.MakeMkvReader("makemkvcon64", runner)
    with pytest.raises(DiscError, match="Failed to open disc"):
        reader.scan(Drive("f:"), threading.Event())
    with pytest.raises(DiscError, match="does not see"):
        reader.scan(Drive("Z:"), threading.Event())


def mkv_action(folder, name):
    def act(args):
        (Path(folder) / name).write_bytes(b"mkv")
        return None
    return act


def test_read_titles_in_order_with_progress(tmp_path):
    runner = FakeRunner()
    runner.on("makemkvcon64 *mkv disc:0 3 *",
              Canned(lines=['PRGV:10,500,1000', 'MSG:1,0,0,"Saving","x"'],
                     action=mkv_action(tmp_path, "title_t03.mkv")))
    runner.on("makemkvcon64 *mkv disc:0 5 *", Canned(action=mkv_action(tmp_path, "title_t05.mkv")))
    progress, logs = [], []
    reader = makemkv.MakeMkvReader("makemkvcon64", runner)
    # the action writes before lines stream; FakeRunner returns None so lines still stream
    out = reader.read(Drive("E:", makemkv_index=0), [3, 5], str(tmp_path),
                      lambda a, b, t: progress.append((a, b, t)), logs.append, threading.Event())
    assert [Path(p).name for p in out] == ["title_t03.mkv", "title_t05.mkv"]
    assert progress == [(500, 1000, "Title 3 (1 of 2)")] and logs == ["Saving"]
    assert all("--minlength=30" in c for c in runner.calls)


def test_cancel_removes_only_title_in_progress(tmp_path):
    (tmp_path / "earlier.mkv").write_bytes(b"keep")
    cancel = threading.Event()

    def partial(args):
        (tmp_path / "title_t04.mkv").write_bytes(b"half")
        cancel.set()
        return RunResult(-9, "", "", cancelled=True)

    runner = FakeRunner()
    runner.on("makemkvcon64 *mkv disc:0 3 *", Canned(action=mkv_action(tmp_path, "title_t03.mkv")))
    runner.on("makemkvcon64 *mkv disc:0 4 *", Canned(action=partial))
    reader = makemkv.MakeMkvReader("makemkvcon64", runner)
    with pytest.raises(DiscError, match="cancelled"):
        reader.read(Drive("E:", makemkv_index=0), [3, 4], str(tmp_path), lambda *a: None,
                    lambda m: None, cancel)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["earlier.mkv", "title_t03.mkv"]


def test_failed_title_raises(tmp_path):
    runner = FakeRunner().on("makemkvcon64 *mkv*", returncode=1)
    reader = makemkv.MakeMkvReader("makemkvcon64", runner)
    with pytest.raises(DiscError, match="could not read title 2"):
        reader.read(Drive("E:", makemkv_index=0), [2], str(tmp_path), lambda *a: None,
                    lambda m: None, threading.Event())
