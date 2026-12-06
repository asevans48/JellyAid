import pytest

from disc_extras_namer.core.extras_parser import parse_extras, parse_line


@pytest.mark.parametrize("line,title,seconds,precision", [
    ("The Beast Within: Making Alien (1:12:44)", "The Beast Within: Making Alien", 4364, "s"),
    ("Deleted scenes (7:05)", "Deleted scenes", 425, "s"),
    ("Trailer - 2 min", "Trailer", 120, "min"),
    ("Featurette [12:30]", "Featurette", 750, "s"),
    ("- Bloopers (3:10)", "Bloopers", 190, "s"),
    ("• Storyboards [2:00]", "Storyboards", 120, "s"),
    ("* Teaser Trailer (1:05)", "Teaser Trailer", 65, "s"),
    ("1. Audio Commentary", "Audio Commentary", None, "s"),
    ("2) Interview with Ridley Scott (12 mins)", "Interview with Ridley Scott", 720, "min"),
    ("3. Documentary (1h 12m)", "Documentary", 4320, "min"),
    ("Making Of - 7:05", "Making Of", 425, "s"),
    ("Making Of (12m 30s)", "Making Of", 750, "s"),
    ("'Quoted Title' (4:00)", "Quoted Title", 240, "s"),
    ("Photo Gallery", "Photo Gallery", None, "s"),
    ("Alien 3 Teaser (1:00)", "Alien 3 Teaser", 60, "s"),
])
def test_parse_line(line, title, seconds, precision):
    c = parse_line(line)
    assert c is not None
    assert c.title == title
    assert c.runtime_seconds == seconds
    assert c.precision == precision
    assert c.source == "pasted"


@pytest.mark.parametrize("line", ["", "   ", "Disc 2:", "Special Features:", "- "])
def test_blank_and_headings_dropped(line):
    assert parse_line(line) is None


def test_parse_block_keeps_order_and_unique_ids():
    text = """Special Features:
    - The Beast Within: Making Alien (1:12:44)
    - Deleted scenes (7:05)

    - Trailer - 2 min
    - Photo Gallery
    """
    out = parse_extras(text)
    assert [c.title for c in out] == ["The Beast Within: Making Alien", "Deleted scenes",
                                      "Trailer", "Photo Gallery"]
    assert len({c.id for c in out}) == 4


def test_part_numbers_left_as_written():
    out = parse_extras("Making the Score Part 1 (10:00)\nMaking the Score Part 2 (11:00)")
    assert [c.title for c in out] == ["Making the Score Part 1", "Making the Score Part 2"]
