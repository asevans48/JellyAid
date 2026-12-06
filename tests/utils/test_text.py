from disc_extras_namer.utils.text import format_duration, format_size, natural_key, normalise


def test_natural_sort():
    names = ["title_10.mkv", "title_2.mkv", "Title_1.mkv"]
    assert sorted(names, key=natural_key) == ["Title_1.mkv", "title_2.mkv", "title_10.mkv"]


def test_normalise():
    assert normalise("  Café:  The MAKING-of! ") == "cafe the making of"


def test_format_duration():
    assert format_duration(4364) == "1:12:44"
    assert format_duration(425) == "7:05"
    assert format_duration(None) == ""


def test_format_size():
    assert format_size(512) == "512 B"
    assert format_size(1536) == "1.5 KB"
    assert format_size(40 * 1024**3) == "40.0 GB"
