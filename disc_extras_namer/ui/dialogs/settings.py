"""Settings dialog. API keys go to the credential store, never to config.json."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from disc_extras_namer.core import config
from disc_extras_namer.services import ai, tmdb
from disc_extras_namer.ui.workers import run_in_background


def _path_row(edit: QLineEdit, folder: bool = True) -> QWidget:
    w = QWidget()
    row = QHBoxLayout(w)
    row.setContentsMargins(0, 0, 0, 0)
    row.addWidget(edit, 1)
    browse = QPushButton("Browse…")

    def pick():
        path = (QFileDialog.getExistingDirectory(w, "Choose folder", edit.text()) if folder
                else QFileDialog.getOpenFileName(w, "Choose file", edit.text())[0])
        if path:
            edit.setText(path)

    browse.clicked.connect(pick)
    row.addWidget(browse)
    return w


class SettingsDialog(QDialog):
    def __init__(self, settings: config.Settings, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(620)
        s = settings
        tabs = QTabWidget()
        # --- AI
        self.ai_enabled = QCheckBox("Use the AI server for extras that runtime matching cannot name")
        self.ai_enabled.setChecked(s.ai_enabled)
        self.ai_url = QLineEdit(s.ai_base_url)
        self.ai_key = QLineEdit(config.get_secret(config.AI_KEY) or "")
        self.ai_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.vision = QLineEdit(s.vision_model)
        self.transcribe = QLineEdit(s.transcribe_model)
        self.max_tokens = QSpinBox()
        self.max_tokens.setRange(100, 8000)
        self.max_tokens.setValue(s.max_tokens)
        self.thinking = QCheckBox("Send enable_thinking=false")
        self.thinking.setChecked(s.send_enable_thinking)
        self.chat_result, self.tr_result = QLabel(), QLabel()
        ai_tab = QWidget()
        f = QFormLayout(ai_tab)
        f.addRow(self.ai_enabled)
        f.addRow("AI base URL", self.ai_url)
        f.addRow("AI API key", self.ai_key)
        f.addRow("Vision model name", self.vision)
        f.addRow("Transcription model name", self.transcribe)
        f.addRow("Max tokens", self.max_tokens)
        f.addRow(self.thinking)
        f.addRow(self._test_button("Test AI chat", self._test_chat), self.chat_result)
        f.addRow(self._test_button("Test AI transcription", self._test_tr), self.tr_result)
        tabs.addTab(ai_tab, "AI server")
        # --- TMDB
        self.tmdb_token = QLineEdit(config.get_secret(config.TMDB_TOKEN) or "")
        self.tmdb_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.language = QLineEdit(s.tmdb_language)
        self.region = QLineEdit(s.tmdb_region)
        self.tmdb_result = QLabel()
        tmdb_tab = QWidget()
        f = QFormLayout(tmdb_tab)
        f.addRow("API Read Access Token (v4)", self.tmdb_token)
        f.addRow("Language", self.language)
        f.addRow("Region", self.region)
        f.addRow(self._test_button("Test TMDB", self._test_tmdb), self.tmdb_result)
        f.addRow(QLabel(tmdb.NOTICE))
        tabs.addTab(tmdb_tab, "TMDB")
        # --- Library
        self.library = QLineEdit(s.library_root)
        self.tv_library = QLineEdit(s.tv_library_root)
        self.tv_library.setPlaceholderText("e.g. T:\\TV Shows (used when a disc is a TV show)")
        self.mode = QComboBox()
        self.mode.addItems(["Copy", "Move (copy, verify, then move the original to _processed)"])
        self.mode.setCurrentIndex(0 if s.transfer_mode == "copy" else 1)
        self.tol_s = QDoubleSpinBox()
        self.tol_s.setRange(0, 600)
        self.tol_s.setValue(s.tolerance_seconds)
        self.tol_s.setSuffix(" s")
        self.tol_p = QDoubleSpinBox()
        self.tol_p.setRange(0, 50)
        self.tol_p.setValue(s.tolerance_percent)
        self.tol_p.setSuffix(" %")
        self.artwork = QCheckBox("Save the poster into the movie folder")
        self.artwork.setChecked(s.save_artwork)
        self.backdrop = QCheckBox("Also save the backdrop")
        self.backdrop.setChecked(s.save_backdrop)
        self.logo = QCheckBox("Also save the logo")
        self.logo.setChecked(s.save_logo)
        self.add_id = QCheckBox("Add the TMDB id to new movie and show folder names ([tmdbid-348])")
        self.add_id.setChecked(s.add_tmdb_id)
        self.nfo = QCheckBox("Write .nfo files with titles and descriptions (Jellyfin reads them)")
        self.nfo.setChecked(s.write_nfo)
        lib_tab = QWidget()
        f = QFormLayout(lib_tab)
        f.addRow("Jellyfin Movies library", _path_row(self.library))
        f.addRow("Jellyfin TV Shows library", _path_row(self.tv_library))
        f.addRow("Copy or move", self.mode)
        tol = QHBoxLayout()
        tol.addWidget(QLabel("within"))
        tol.addWidget(self.tol_s)
        tol.addWidget(QLabel("or"))
        tol.addWidget(self.tol_p)
        tol.addWidget(QLabel("whichever is larger"))
        f.addRow("Runtime match tolerance", tol)
        f.addRow(self.artwork)
        f.addRow(self.backdrop)
        f.addRow(self.logo)
        f.addRow(self.add_id)
        f.addRow(self.nfo)
        tabs.addTab(lib_tab, "Library")
        # --- Discs
        self.makemkv = QLineEdit(s.makemkv_path)
        self.makemkv.setPlaceholderText("Auto-detected when empty")
        self.min_len = QSpinBox()
        self.min_len.setRange(0, 3600)
        self.min_len.setValue(s.min_title_seconds)
        self.min_len.setSuffix(" s")
        self.reader = QComboBox()
        self.readers = ["auto", "makemkv", "builtin", "ask"]
        self.reader.addItems(["Automatic (MakeMKV if installed, otherwise built-in)", "MakeMKV",
                              "Built-in (unprotected discs only)", "Ask each time"])
        self.reader.setCurrentIndex(self.readers.index(s.disc_reader))
        self.mkvmerge = QLineEdit(s.mkvmerge_path)
        self.mkvmerge.setPlaceholderText("Auto-detected when empty (MKVToolNix, for splitting episodes)")
        disc_tab = QWidget()
        f = QFormLayout(disc_tab)
        f.addRow("makemkvcon64 path", _path_row(self.makemkv, folder=False))
        f.addRow("mkvmerge path", _path_row(self.mkvmerge, folder=False))
        f.addRow("Minimum title length", self.min_len)
        f.addRow("Disc reader", self.reader)
        tabs.addTab(disc_tab, "Discs")
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(box)
        self._base = settings

    def _test_button(self, text, slot) -> QPushButton:
        b = QPushButton(text)
        b.clicked.connect(slot)
        return b

    def result_settings(self) -> config.Settings:
        return self._base.model_copy(update=dict(
            ai_enabled=self.ai_enabled.isChecked(), ai_base_url=self.ai_url.text().strip(),
            vision_model=self.vision.text().strip() or "vision",
            transcribe_model=self.transcribe.text().strip() or "transcribe",
            max_tokens=self.max_tokens.value(), send_enable_thinking=self.thinking.isChecked(),
            tmdb_language=self.language.text().strip() or "en-US",
            tmdb_region=self.region.text().strip() or "US",
            library_root=self.library.text().strip(),
            tv_library_root=self.tv_library.text().strip(),
            mkvmerge_path=self.mkvmerge.text().strip(),
            transfer_mode="copy" if self.mode.currentIndex() == 0 else "move",
            tolerance_seconds=self.tol_s.value(), tolerance_percent=self.tol_p.value(),
            save_artwork=self.artwork.isChecked(), save_backdrop=self.backdrop.isChecked(),
            save_logo=self.logo.isChecked(), add_tmdb_id=self.add_id.isChecked(),
            write_nfo=self.nfo.isChecked(),
            makemkv_path=self.makemkv.text().strip(), min_title_seconds=self.min_len.value(),
            disc_reader=self.readers[self.reader.currentIndex()]))

    def save_secrets(self) -> None:
        config.set_secret(config.AI_KEY, self.ai_key.text().strip())
        config.set_secret(config.TMDB_TOKEN, self.tmdb_token.text().strip())

    def _ai_client(self) -> ai.AiClient:
        return ai.AiClient(self.ai_url.text().strip(), self.ai_key.text().strip() or None,
                           self.vision.text().strip(), self.transcribe.text().strip(),
                           timeout=30.0)

    def _run_test(self, label: QLabel, fn) -> None:
        label.setText("Testing…")
        run_in_background(lambda _c: fn(), lambda text: label.setText(text),
                          lambda exc: label.setText(f"Failed: {exc}"))

    def _test_chat(self) -> None:
        client = self._ai_client()
        self._run_test(self.chat_result, client.test_chat)

    def _test_tr(self) -> None:
        client = self._ai_client()
        self._run_test(self.tr_result, client.test_transcription)

    def _test_tmdb(self) -> None:
        token = self.tmdb_token.text().strip()
        if not token:
            self.tmdb_result.setText("Enter a token first.")
            return
        client = tmdb.TmdbClient(token, self.language.text().strip(), self.region.text().strip())
        self._run_test(self.tmdb_result, client.test_connection)
