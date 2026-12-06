"""Read disc: pick a drive, scan it, tick titles, copy them into this movie's staging folder.

Reads go through the job queue on a per-drive slot (`read:E:`) and hold the drive lock, so two
movies can read from two drives at once but never share one (decisions 32-38).
"""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout,
)

from disc_extras_namer.discs.disc import DiscError, Drive, list_drives
from disc_extras_namer.utils.text import format_duration, format_size
from disc_extras_namer.workflow import disc_read
from disc_extras_namer.workflow.jobs import Job, JobError
from disc_extras_namer.ui.workers import on_ui, run_in_background

log = logging.getLogger(__name__)
COLUMNS = ["Read", "Title", "Name", "Length", "Chapters", "Size", "Audio", "Note"]


class ReadDiscDialog(QDialog):
    def __init__(self, state, parent=None) -> None:
        super().__init__(parent)
        self.state, self.ctx = state, state.ctx
        self.info = None
        self.drives: list[Drive] = []
        self.job: Job | None = None
        self._scan_worker = None
        self._open = True
        self.setWindowTitle(f"Read disc for {state.display_title()}")
        self.resize(860, 560)

        self.drive_combo = QComboBox()
        refresh = QPushButton("Refresh drives")
        refresh.clicked.connect(self.refresh_drives)
        self.reader_combo = QComboBox()
        names = list(self.ctx.disc_readers)
        for name in names:
            self.reader_combo.addItem(disc_read.READER_LABELS.get(name, name), name)
        best = disc_read.preferred(self.ctx.disc_readers, self.ctx.settings.disc_reader)
        if best in names:
            self.reader_combo.setCurrentIndex(names.index(best))
        self.scan_btn = QPushButton("Scan disc")
        self.scan_btn.clicked.connect(self.scan)
        drive_row = QHBoxLayout()
        drive_row.addWidget(self.drive_combo, 1)
        drive_row.addWidget(refresh)
        form = QFormLayout()
        form.addRow("Drive", drive_row)
        form.addRow("Reader", self.reader_combo)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(len(COLUMNS) - 1, QHeaderView.ResizeMode.Stretch)
        self.status = QLabel("Choose a drive and scan the disc.")
        self.status.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(110)

        self.read_btn = QPushButton("Read selected titles")
        self.read_btn.setEnabled(False)
        self.read_btn.clicked.connect(self.read)
        self.cancel_btn = QPushButton("Cancel read")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel_read)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.read_btn)
        bottom.addWidget(self.cancel_btn)
        bottom.addStretch(1)
        bottom.addWidget(buttons)

        top = QHBoxLayout()
        top.addLayout(form, 1)
        top.addWidget(self.scan_btn, 0, Qt.AlignmentFlag.AlignBottom)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.status)
        layout.addWidget(self.progress)
        layout.addWidget(self.log_box)
        layout.addLayout(bottom)
        self.refresh_drives()

    # --- drives -------------------------------------------------------------------
    def _busy_with(self, letter: str) -> str | None:
        """Who else holds this drive (a scan or a read for another movie), if anyone."""
        owner = self.ctx.drive_locks.owner(letter)
        if owner and owner != self.state.id:
            return self.ctx.drive_locks.owner_name(letter)
        slot_owner = self.ctx.jobs.slot_owner(f"read:{letter.upper()}") if self.ctx.jobs else None
        if slot_owner and slot_owner != self.state.id:
            return next((s.display_title() for s in getattr(self.parent(), "states", [])
                         if s.id == slot_owner), "another movie")
        return None

    def refresh_drives(self) -> None:
        self.drives = list_drives(self.ctx.drive_provider)
        self.drive_combo.clear()
        model = self.drive_combo.model()
        first_free = None
        for i, d in enumerate(self.drives):
            label = d.volume_label if d.loaded else "no disc"
            text = f"{d.letter}  {label}" + (f"  ({d.device_name})" if d.device_name else "")
            busy = self._busy_with(d.letter)
            if busy:
                text += f"  (in use by {busy})"
            self.drive_combo.addItem(text)
            if busy or not d.loaded:
                model.item(i).setEnabled(False)
            elif first_free is None:
                first_free = i
        if first_free is not None:
            self.drive_combo.setCurrentIndex(first_free)
        can = first_free is not None and bool(self.ctx.disc_readers)
        self.scan_btn.setEnabled(can)
        if not self.drives:
            self.status.setText("No DVD or Blu-ray drive found.")
        elif first_free is None:
            self.status.setText("No drive with a disc is free. Insert a disc, then Refresh drives.")

    def current_drive(self) -> Drive | None:
        i = self.drive_combo.currentIndex()
        return self.drives[i] if 0 <= i < len(self.drives) else None

    def current_reader(self):
        return self.ctx.disc_readers.get(self.reader_combo.currentData())

    # --- scan ---------------------------------------------------------------------
    def scan(self) -> None:
        drive, reader = self.current_drive(), self.current_reader()
        if drive is None or reader is None:
            return
        locks, owner, name = self.ctx.drive_locks, self.state.id, self.state.display_title()
        min_seconds = self.ctx.settings.min_title_seconds

        def work(wctx):
            locks.acquire(drive.letter, owner, name)
            try:
                return disc_read.scan(reader, drive, min_seconds, wctx.cancel)
            finally:
                locks.release(drive.letter, owner)

        self.scan_btn.setEnabled(False)
        self.read_btn.setEnabled(False)
        self.status.setText(f"Scanning {drive.letter}… this can take a minute.")
        self._scan_worker = run_in_background(work, on_result=self._scanned, on_error=self._scan_failed)

    def _scanned(self, info) -> None:
        if not self._open:
            return
        self.info = info
        self.scan_btn.setEnabled(True)
        self.fill_table()
        kept = disc_read.default_selection(info)
        note = ""
        if any(t.obfuscated for t in info.titles):
            note = (" Several feature-length playlists look alike (playlist obfuscation); the "
                    "real feature cannot be told apart here, so read them all or check online.")
        self.status.setText(f"{info.disc_name or info.volume_label or 'Disc'}: {len(info.titles)} "
                            f"title(s), {len(kept)} selected.{note}")
        self.read_btn.setEnabled(bool(info.titles) and self.job is None)

    def _scan_failed(self, exc) -> None:
        if not self._open:
            return
        self.scan_btn.setEnabled(True)
        self.status.setText(f"Scan failed: {exc}")

    def fill_table(self) -> None:
        titles = self.info.titles if self.info else []
        self.table.setRowCount(len(titles))
        for row, t in enumerate(titles):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            check.setCheckState(Qt.CheckState.Unchecked if t.skip_reason else Qt.CheckState.Checked)
            check.setData(Qt.ItemDataRole.UserRole, t.id)
            note = t.skip_reason or ("Possible decoy playlist" if t.obfuscated else "")
            size = t.size_text or (format_size(t.size_bytes) if t.size_bytes else "")
            values = [str(t.id), t.name, format_duration(t.duration), str(t.chapters or ""), size,
                      ", ".join(t.audio_languages), note]
            self.table.setItem(row, 0, check)
            for col, value in enumerate(values, start=1):
                item = QTableWidgetItem(value)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.table.setItem(row, col, item)

    def selected_ids(self) -> list[int]:
        out = []
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(int(item.data(Qt.ItemDataRole.UserRole)))
        return out

    # --- read ---------------------------------------------------------------------
    def read(self) -> Job | None:
        drive, reader, info = self.current_drive(), self.current_reader(), self.info
        ids = self.selected_ids()
        if not (drive and reader and info):
            return None
        if not ids:
            QMessageBox.information(self, "Read disc", "Tick at least one title to read.")
            return None
        folder = str(self.state.staging)
        problem = disc_read.space_problem(folder, info, ids)
        if problem:
            QMessageBox.warning(self, "Read disc", problem)
            return None
        existing = disc_read.existing_videos(folder)
        if existing:
            answer = QMessageBox.question(
                self, "Read disc",
                f"The staging folder already has {len(existing)} video file(s). Read the disc "
                "into it anyway? Existing files are never overwritten.")
            if answer != QMessageBox.StandardButton.Yes:
                return None
        req = disc_read.ReadRequest(reader, drive, info, ids, folder, self.state.id,
                                    self.state.display_title())
        return self._submit(req)

    def _submit(self, req) -> Job | None:
        state, ctx, dialog = self.state, self.ctx, self
        provider = ctx.drive_provider

        def progress(done, total, label):
            def apply():
                state.set_job(f"Reading disc: {label}", done, total)
                if dialog._open:
                    dialog.progress.setRange(0, max(total, 1))
                    dialog.progress.setValue(min(done, total))
                    dialog.progress.setFormat(f"{label}  %p%")
            on_ui(apply)

        def add_log(text):
            on_ui(lambda: dialog._open and dialog.log_box.appendPlainText(text))

        def run(cancel):
            return disc_read.read(req, ctx.drive_locks, cancel, progress, add_log, provider)

        def on_state(job, st):
            if st == "queued":
                on_ui(lambda: state.set_job("Waiting for the drive"))
            elif st == "running":
                on_ui(lambda: state.set_job("Reading disc…"))
            elif st == "cancelled":
                on_ui(self._cancelled)

        def on_done(job, written):
            on_ui(lambda: self._finished(req, written))

        def on_error(job, exc):
            on_ui(lambda: self._failed(exc))

        job = Job("read", state.id, run, slot=f"read:{req.drive.letter.upper()}",
                  on_state=on_state, on_done=on_done, on_error=on_error)
        try:
            self.job = ctx.jobs.submit(job)
        except JobError as exc:
            QMessageBox.information(self, "Read disc", str(exc))
            return None
        self.read_btn.setEnabled(False)
        self.scan_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.status.setText(f"Reading {len(req.title_ids)} title(s). You can close this window; "
                            "the read carries on and the sidebar shows its progress.")
        state.session.log("read", f"Reading {len(req.title_ids)} title(s) from {req.drive.letter} "
                                  f"with {disc_read.READER_LABELS.get(req.reader.name, req.reader.name)}")
        return self.job

    def _finished(self, req, written) -> None:
        state = self.state
        record = disc_read.record_outputs(disc_read.scan_record(req.info), req.title_ids, written)
        state.session.disc = record
        state.session.drive = req.drive.letter
        state.session.log("read", f"Read {len(written)} title(s) from {req.drive.letter} into staging")
        state.set_job(None)
        state.touch("files")
        self.job = None
        if self._open:
            self.progress.setVisible(False)
            self.cancel_btn.setEnabled(False)
            self.scan_btn.setEnabled(True)
            self.status.setText(f"Done: {len(written)} file(s) copied into the staging folder.")

    def _failed(self, exc) -> None:
        state = self.state
        message = str(exc) if isinstance(exc, DiscError) else f"The read failed: {exc}"
        state.session.log("read", message)
        state.set_job(None)
        state.touch("files")
        self.job = None
        if self._open:
            self.progress.setVisible(False)
            self.cancel_btn.setEnabled(False)
            self.scan_btn.setEnabled(True)
            self.read_btn.setEnabled(self.info is not None)
            self.status.setText(message)
        else:
            self.ctx.status_message.emit(f"{state.display_title()}: {message}")

    def _cancelled(self) -> None:
        self.state.session.log("read", "Read cancelled; the title in progress was removed")
        self.state.set_job(None)
        self.state.touch("files")
        self.job = None
        if self._open:
            self.progress.setVisible(False)
            self.cancel_btn.setEnabled(False)
            self.scan_btn.setEnabled(True)
            self.read_btn.setEnabled(self.info is not None)
            self.status.setText("Read cancelled. Titles already finished were kept.")

    def cancel_read(self) -> None:
        if self.job is not None:
            self.ctx.jobs.cancel(self.job)

    def done(self, result) -> None:  # closing never stops a running read
        self._open = False
        if self._scan_worker is not None:
            self._scan_worker.cancel()
        super().done(result)
