"""Mapping window (decision 59): every file Apply would write, editable before anything is written.

Edits go to a copy of the session; the Apply page merges what changed (workflow.mapping).
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from disc_extras_namer.core import library
from disc_extras_namer.core.naming import VERSION_PRESETS
from disc_extras_namer.ui.models.delegates import ComboDelegate
from disc_extras_namer.workflow import mapping, transfer

COLUMNS = ["File", "Type", "Folder", "File name", "Version", "Title", "Description", "State"]
C_FILE, C_TYPE, C_FOLDER, C_NAME, C_VERSION, C_TITLE, C_DESC, C_STATE = range(len(COLUMNS))
KEY_ROLE = Qt.ItemDataRole.UserRole + 1
WARN = QColor("#fff3cd")
STATE_TEXT = {"new": "new", "already_present": "already there", "renamed": "renamed",
              "conflict": "CONFLICT"}
WHY_TEXT = {"existing": "Already in the library: new files are added to it.",
            "typed": "Typed by you.", "new": "Built from the title, year and TMDB id."}


class MappingDialog(QDialog):
    def __init__(self, state, lookup=None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Mapping: check and edit before writing")
        self.resize(1200, 620)
        self.state, self.lookup = state, lookup
        self.settings, self.root = state.ctx.settings, state.destination_root()
        self.before = state.session.model_copy(deep=True)
        self.work = state.session.model_copy(deep=True)
        self.action: str | None = None
        self.plan: transfer.Plan | None = None
        self.rows: list[mapping.MapRow] = []
        self.folder = QLineEdit()
        self.folder.editingFinished.connect(self._folder_edited)
        self.folder_why = QLabel()
        self.folder_why.setStyleSheet("color:#666")
        form = QFormLayout()
        form.addRow("Library", QLabel(self.root or "(not set: Settings > Library)"))
        form.addRow("Title folder", self.folder)
        form.addRow("", self.folder_why)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked |
                                   QAbstractItemView.EditTrigger.EditKeyPressed |
                                   QAbstractItemView.EditTrigger.AnyKeyPressed)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        head.setSectionResizeMode(C_DESC, QHeaderView.ResizeMode.Stretch)
        for col, width in ((C_FILE, 140), (C_TYPE, 70), (C_FOLDER, 170), (C_NAME, 330),
                           (C_VERSION, 120), (C_TITLE, 160), (C_STATE, 100)):
            self.table.setColumnWidth(col, width)
        self.table.setItemDelegateForColumn(C_VERSION, ComboDelegate(
            lambda: ["", *VERSION_PRESETS], editable=True, parent=self.table))
        self.table.itemChanged.connect(self._edited)
        hint = QLabel("Double-click Folder, File name, Version, Title or Description to change it. "
                      "A Season or extras folder (e.g. “Season 02/featurettes”) sets the season "
                      "and type; any other folder is used as typed. Version names a movie or "
                      "episode “… - Widescreen”; each copy of one movie or episode needs its own. "
                      "Clear a file name to go back to the automatic one. Yellow cells have a "
                      "warning: hover to read it.")
        hint.setWordWrap(True)
        self.errors = QLabel()
        self.errors.setWordWrap(True)
        self.errors.setStyleSheet("color:#b00;font-weight:600")
        self.reset_btn = QPushButton("Reset row")
        self.reset_btn.clicked.connect(self.reset_selected)
        self.save_btn = QPushButton("Save without writing")
        self.save_btn.clicked.connect(lambda: self._finish("save"))
        self.apply_btn = QPushButton("Write to library")
        self.apply_btn.setDefault(True)
        self.apply_btn.clicked.connect(lambda: self._finish("apply"))
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(self.reset_btn)
        buttons.addStretch()
        for b in (cancel, self.save_btn, self.apply_btn):
            buttons.addWidget(b)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.errors)
        layout.addLayout(buttons)
        self.rebuild()

    # --- data --------------------------------------------------------------------------
    def rebuild(self) -> None:
        self.plan = transfer.build(self.work, self.settings, self.root, self.lookup)
        check = library.check_plan(self.plan.items, self.root, self.plan.errors)
        self.rows = mapping.rows(self.work, self.plan)
        name, why = transfer.folder_source(self.work, self.settings, self.root)
        self.folder.setText(name)
        self.folder.setPlaceholderText(transfer.new_folder_name(self.work, self.settings))
        self.folder_why.setText(WHY_TEXT[why])
        self.errors.setText("\n".join(check.errors))
        todo = any(i.state in ("new", "renamed") for i in self.plan.items)
        self.apply_btn.setEnabled(not check.errors and todo)
        self._fill()

    def _fill(self) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.rows))
        for r, row in enumerate(self.rows):
            values = [row.source_name, mapping.KIND_TEXT.get(row.kind, row.kind),
                      row.folder or "(title folder)", row.name + row.ext, row.version, row.title,
                      row.description, STATE_TEXT.get(row.state, row.state)]
            for c, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setData(KEY_ROLE, row.key)
                flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                if self._editable(row, c):
                    flags |= Qt.ItemFlag.ItemIsEditable
                item.setFlags(flags)
                if c in (C_DESC, C_NAME, C_FOLDER):
                    item.setToolTip(text)
                if c == C_STATE and row.note:
                    item.setToolTip(row.note)
                if not row.editable:
                    item.setForeground(Qt.GlobalColor.gray)
                if c == C_STATE and row.state == "conflict":
                    item.setForeground(Qt.GlobalColor.red)
                if c in (C_FOLDER, C_NAME) and row.warnings:
                    item.setBackground(WARN)
                    item.setToolTip("\n".join(row.warnings))
                if c == C_NAME and row.edited:
                    item.setText(text + "  ✎")
                self.table.setItem(r, c, item)
        self.table.blockSignals(False)

    @staticmethod
    def _editable(row: mapping.MapRow, col: int) -> bool:
        if not row.editable:
            return False
        if col in (C_FOLDER, C_NAME, C_TITLE):
            return True
        if col == C_VERSION:
            return row.kind in ("main", "episode")
        return col == C_DESC and row.kind in ("main", "episode")

    # --- edits ---------------------------------------------------------------------------
    def row_index(self, key: str, kind: str | None = None) -> int:
        return next(i for i, r in enumerate(self.rows) if r.key == key and
                    (kind is None or r.kind == kind))

    def edit(self, key: str, col: int, text: str) -> None:
        """One cell edit (also used by tests): apply it to the working copy and rebuild."""
        row = next((r for r in self.rows if r.key == key and r.editable), None)
        if row is None:
            return
        if col == C_FOLDER:
            mapping.set_folder(self.work, key, "" if text == "(title folder)" else text)
        elif col == C_NAME:
            mapping.set_name(self.work, key, text.replace("✎", "").strip(), row.name, row.base)
        elif col == C_VERSION:
            mapping.set_version(self.work, key, text)
        elif col == C_TITLE:
            mapping.set_title(self.work, key, text)
        elif col == C_DESC:
            mapping.set_description(self.work, key, text)
        self.rebuild()

    def _edited(self, item: QTableWidgetItem) -> None:
        key, col, text = item.data(KEY_ROLE), item.column(), item.text()
        if key is not None:  # rebuild after the cell editor has closed
            QTimer.singleShot(0, lambda: self.edit(key, col, text))

    def _folder_edited(self) -> None:
        if self.folder.text() != transfer.folder_name(self.work, self.settings, self.root):
            mapping.set_title_folder(self.work, self.settings, self.folder.text())
            self.rebuild()

    def reset_selected(self) -> None:
        keys = {self.table.item(i.row(), 0).data(KEY_ROLE)
                for i in self.table.selectionModel().selectedRows()}
        for key in keys:
            if key in self.work.proposals:
                mapping.reset_row(self.work, key)
        self.rebuild()

    def _finish(self, action: str) -> None:
        self._folder_edited()
        self.action = action
        self.accept()

    def merge(self) -> int:
        """Copy the user's edits onto the live session (call after the dialog is accepted)."""
        return mapping.merge_edits(self.state.session, self.before, self.work)


def open_mapping(state, lookup=None, parent=None) -> str | None:
    """Show the window; returns "apply", "save" or None (cancelled)."""
    dialog = MappingDialog(state, lookup, parent)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    if dialog.merge():
        state.session.log("apply", "Mapping edited before writing")
        state.touch("all")
    return dialog.action
