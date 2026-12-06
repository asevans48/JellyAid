"""Phase 8 UI: Read disc with a fake reader and fake drives (pytest -m ui)."""
import threading
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from disc_extras_namer.discs.disc import DiscInfo, DiscTitle, Drive
from tests.fakes.runner import FakeRunner
from tests.ui.conftest import settle
from tests.ui.test_analyze_review import wait_for
from tests.ui.test_app import build_window

pytestmark = pytest.mark.ui


class FakeReader:
    name = "makemkv"

    def __init__(self, gate: threading.Event | None = None):
        self.gate = gate
        self.reads = []

    def scan(self, drive, cancel):
        return DiscInfo(drive=drive.letter, reader=self.name, disc_type="dvd",
                        volume_label=drive.volume_label, disc_name="Alien Disc 2", titles=[
                            DiscTitle(id=0, name="A", duration=2537, size_bytes=1000, segment_map="1"),
                            DiscTitle(id=1, name="B", duration=185, size_bytes=500, segment_map="2"),
                            DiscTitle(id=2, name="C", duration=12, size_bytes=10, segment_map="3")])

    def read(self, drive, ids, folder, on_progress, on_log, cancel):
        self.reads.append((drive.letter, ids))
        out = []
        for n, tid in enumerate(ids, start=1):
            path = Path(folder) / f"title_t{tid:02d}.mkv"
            path.write_bytes(b"partial")
            on_progress(n, len(ids), f"Title {tid}")
            on_log(f"Saving title {tid}")
            while self.gate is not None and not self.gate.wait(0.01):
                if cancel.is_set():
                    path.unlink()
                    raise RuntimeError("cancelled")
            out.append(str(path))
        return out


DRIVES = [Drive("E:", "Slim drive 1", "ALIEN_DISC_2", True), Drive("F:", "Slim drive 2", "JAWS", True)]


@pytest.fixture(autouse=True)
def no_popups(monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)


def window(qapp, tmp_path, reader):
    w = build_window(qapp, FakeRunner())
    w.ctx.disc_readers = {"makemkv": reader}
    w.ctx.drive_provider = lambda: list(DRIVES)
    w.workspace.source.set_disc_available(True)
    for name in ("ALIEN", "JAWS"):
        (tmp_path / name).mkdir()
    a = w.add_movie_folder(str(tmp_path / "ALIEN"), str(tmp_path / "lib"))
    b = w.add_movie_folder(str(tmp_path / "JAWS"), str(tmp_path / "lib"))
    settle(qapp)
    return w, a, b


def scan(qapp, dialog):
    dialog.scan()
    wait_for(qapp, lambda: dialog.info is not None)


def test_scan_then_read_into_staging(qapp, tmp_path):
    reader = FakeReader()
    w, alien, _ = window(qapp, tmp_path, reader)
    w.sidebar.select(alien)
    assert not w.workspace.source.read_btn.isHidden()
    dialog = w.read_disc()
    assert dialog.drive_combo.currentIndex() == 0
    scan(qapp, dialog)
    assert dialog.selected_ids() == [0, 1]  # the 12 s title is unticked
    assert "Shorter" in dialog.table.item(2, 7).text()
    dialog.table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
    dialog.read()
    wait_for(qapp, lambda: alien.session.disc is not None)
    assert reader.reads == [("E:", [0])]
    assert (tmp_path / "ALIEN" / "title_t00.mkv").exists()
    assert alien.session.drive == "E:" and alien.session.disc.titles[0]["output_file"] == "title_t00.mkv"
    assert w.ctx.drive_locks.owner("E:") is None and alien.job_status is None
    dialog.close()


def test_drive_in_use_is_greyed_for_other_movie_and_cancel_keeps_finished(qapp, tmp_path):
    gate = threading.Event()
    reader = FakeReader(gate)
    w, alien, jaws = window(qapp, tmp_path, reader)
    w.sidebar.select(alien)
    d1 = w.read_disc()
    scan(qapp, d1)
    job = d1.read()
    wait_for(qapp, lambda: w.ctx.drive_locks.owner("E:") == alien.id)
    w.sidebar.select(jaws)
    d2 = w.read_disc()
    item = d2.drive_combo.model().item(0)
    assert not item.isEnabled() and "in use by" in item.text()
    assert d2.drive_combo.currentIndex() == 1  # the free drive F:
    d1.cancel_read()
    wait_for(qapp, lambda: job.state == "cancelled" and alien.job_status is None)
    assert list((tmp_path / "ALIEN").glob("*.mkv")) == []
    assert w.ctx.drive_locks.owner("E:") is None
    assert any("cancelled" in a.message for a in alien.session.activity)
    d1.close()
    d2.close()
