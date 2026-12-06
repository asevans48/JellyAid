import threading

import pytest

from disc_extras_namer.discs.disc import (DiscInfo, DiscTitle, Drive, DriveBusy, DriveLocks,
                                          analyze_titles, disc_unchanged, expand_segments,
                                          list_drives, volume_label)


def test_drive_lock_lifecycle():
    locks = DriveLocks()
    locks.acquire("e:", "m1", "Alien (1979)")
    locks.acquire("E:", "m1")  # same owner may re-enter
    with pytest.raises(DriveBusy, match="Alien \\(1979\\)"):
        locks.acquire("E:", "m2", "Jaws")
    locks.acquire("F:", "m2", "Jaws")  # second drive is independent
    assert locks.owner_name("E:") == "Alien (1979)"
    locks.release("E:", "m2")  # not the owner: ignored
    assert locks.owner("E:") == "m1"
    locks.release("E:", "m1")
    assert locks.owner("E:") is None and locks.owner_name("E:") is None
    locks.acquire("E:", "m2", "Jaws")


def test_drive_lock_is_exclusive_across_threads():
    locks, wins = DriveLocks(), []

    def grab(owner):
        try:
            locks.acquire("E:", owner)
            wins.append(owner)
        except DriveBusy:
            pass

    threads = [threading.Thread(target=grab, args=(f"m{i}",)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(wins) == 1


def provider(label, loaded=True):
    return lambda: [Drive("E:", volume_label=label, loaded=loaded), Drive("F:", loaded=False)]


def test_disc_changed_check():
    drive = Drive("e:")
    assert disc_unchanged(drive, "ALIEN", provider("ALIEN"))
    assert not disc_unchanged(drive, "ALIEN", provider("JAWS"))
    assert not disc_unchanged(drive, "ALIEN", provider("ALIEN", loaded=False))
    assert volume_label(Drive("F:"), provider("X")) is None
    assert volume_label(Drive("Z:"), provider("X")) is None


def test_list_drives_without_provider_is_safe():
    assert isinstance(list_drives(), list)


def test_expand_segments():
    assert expand_segments("1,2,5-7") == [1, 2, 5, 6, 7]
    assert expand_segments(" 3 , x, 9-") == [3]
    assert expand_segments("") == []


def title(tid, dur, segs="", size=0):
    return DiscTitle(id=tid, duration=dur, segment_map=segs, size_bytes=size)


def test_analysis_with_segment_maps():
    info = DiscInfo(drive="E:", reader="makemkv", disc_type="dvd", titles=[
        title(0, 600, "1"), title(1, 300, "2,3"), title(2, 900, "1-3"),
        title(3, 300, "2,3"), title(4, 10, "9")])
    out = {t.id: t.skip_reason for t in analyze_titles(info, 30).titles}
    assert out[0] is None and out[1] is None
    assert out[2] == "Play all: joins titles 0, 1"
    assert out[3] == "Duplicate of title 1"
    assert out[4].startswith("Shorter than")


def test_analysis_without_segment_maps_uses_size_and_duration():
    info = DiscInfo(drive="E:", reader="builtin", titles=[
        title(1, 600, size=100), title(2, 600.3, size=100), title(3, 600, size=200)])
    out = {t.id: t.skip_reason for t in analyze_titles(info, 30).titles}
    assert out == {1: None, 2: "Duplicate of title 1", 3: None}


def test_bluray_obfuscation_flagged_only_on_bluray():
    titles = [title(i, 7260 + i, str(i)) for i in range(3)] + [title(9, 600, "9")]
    blu = analyze_titles(DiscInfo(drive="E:", reader="x", disc_type="bluray", titles=titles), 30)
    assert [t.obfuscated for t in blu.titles] == [True, True, True, False]
    dvd = analyze_titles(DiscInfo(drive="E:", reader="x", disc_type="dvd",
                                  titles=[t.model_copy() for t in titles]), 30)
    assert not any(t.obfuscated for t in dvd.titles)
