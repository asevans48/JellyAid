"""A built-in player for checking files: play, seek, audio tracks, and stepping through files.

Opened from Source and Review. Uses Qt Multimedia (its ffmpeg backend decodes MKV, MPEG-2 and
H.264). Playback stops and the file is released when the window closes, so a split or an Apply
on Windows never finds the file locked.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaMetaData, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QSlider, QToolButton, QVBoxLayout,
)

from disc_extras_namer.utils.text import format_duration

SKIP_MS = 10_000


class PlayerDialog(QDialog):
    """Plays files[index]; Previous/Next step through the list. labels: path -> proposed name."""

    def __init__(self, files: list[str], index: int = 0, labels: dict[str, str] | None = None,
                 parent=None) -> None:
        super().__init__(parent)
        self.files, self.labels = list(files), dict(labels or {})
        self.index = -1
        self.setWindowTitle("Player")
        self.resize(960, 640)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)

        self.video = QVideoWidget()
        self.video.setMinimumSize(480, 270)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(0.8)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.player.durationChanged.connect(self._duration_changed)
        self.player.positionChanged.connect(self._position_changed)
        self.player.playbackStateChanged.connect(self._state_changed)
        self.player.errorOccurred.connect(self._error)
        self.player.tracksChanged.connect(self._fill_tracks)

        self.title = QLabel()
        self.title.setWordWrap(True)
        self.title.setStyleSheet("font-weight:600")
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color:#b00")
        self.error.setVisible(False)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.sliderMoved.connect(self.player.setPosition)
        self.time = QLabel("0:00 / 0:00")

        self.prev_btn = self._button("⏮ Previous file", self.previous, "Page Up")
        self.back_btn = self._button("−10 s", lambda: self.skip(-SKIP_MS), "Left arrow")
        self.play_btn = self._button("Play", self.toggle, "Space")
        self.fwd_btn = self._button("+10 s", lambda: self.skip(SKIP_MS), "Right arrow")
        self.next_btn = self._button("Next file ⏭", self.next, "Page Down")
        self.mute = QToolButton()
        self.mute.setText("Mute")
        self.mute.setCheckable(True)
        self.mute.toggled.connect(self.audio.setMuted)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(80)
        self.volume.setMaximumWidth(110)
        self.volume.valueChanged.connect(lambda v: self.audio.setVolume(v / 100))
        self.tracks = QComboBox()
        self.tracks.setToolTip("Audio track (commentaries are often a second track)")
        self.tracks.activated.connect(lambda i: self.player.setActiveAudioTrack(i))
        external = self._button("Open in system player", self.open_external, "")

        seek = QHBoxLayout()
        seek.addWidget(self.slider, 1)
        seek.addWidget(self.time)
        controls = QHBoxLayout()
        for w in (self.prev_btn, self.back_btn, self.play_btn, self.fwd_btn, self.next_btn):
            controls.addWidget(w)
        controls.addStretch(1)
        controls.addWidget(QLabel("Audio"))
        controls.addWidget(self.tracks)
        controls.addWidget(self.mute)
        controls.addWidget(self.volume)
        controls.addWidget(external)
        layout = QVBoxLayout(self)
        layout.addWidget(self.title)
        layout.addWidget(self.video, 1)
        layout.addWidget(self.error)
        layout.addLayout(seek)
        layout.addLayout(controls)

        for key, slot in ((Qt.Key.Key_Space, self.toggle), (Qt.Key.Key_Left, lambda: self.skip(-SKIP_MS)),
                          (Qt.Key.Key_Right, lambda: self.skip(SKIP_MS)),
                          (Qt.Key.Key_PageUp, self.previous), (Qt.Key.Key_PageDown, self.next)):
            QShortcut(QKeySequence(key), self, activated=slot)
        self.load(index)

    def _button(self, text: str, slot, key: str) -> QPushButton:
        b = QPushButton(text)
        b.clicked.connect(slot)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # keep Space/arrows for the shortcuts
        if key:
            b.setToolTip(f"Shortcut: {key}")
        return b

    # --- files -------------------------------------------------------------------
    @property
    def path(self) -> str | None:
        return self.files[self.index] if 0 <= self.index < len(self.files) else None

    def load(self, index: int, autoplay: bool = True) -> None:
        if not self.files:
            return
        self.index = max(0, min(index, len(self.files) - 1))
        path = self.path
        self.error.setVisible(False)
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(path))
        name = Path(path).name
        label = self.labels.get(path)
        self.title.setText(f"{self.index + 1} of {len(self.files)}:  {name}" +
                           (f"   →   {label}" if label else ""))
        self.setWindowTitle(f"Player: {name}")
        self.prev_btn.setEnabled(self.index > 0)
        self.next_btn.setEnabled(self.index < len(self.files) - 1)
        if autoplay:
            self.player.play()

    def set_files(self, files: list[str], index: int, labels: dict[str, str] | None = None) -> None:
        """Reuse an open player for another list (Source and Review share one window)."""
        self.files, self.labels = list(files), dict(labels or {})
        self.load(index)

    def previous(self) -> None:
        if self.index > 0:
            self.load(self.index - 1)

    def next(self) -> None:
        if self.index < len(self.files) - 1:
            self.load(self.index + 1)

    # --- playback ------------------------------------------------------------------
    def toggle(self) -> None:
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def skip(self, ms: int) -> None:
        duration = self.player.duration()
        target = max(0, self.player.position() + ms)
        self.player.setPosition(min(target, duration) if duration else target)

    def open_external(self) -> None:
        if self.path:
            self.player.pause()
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.path))

    def _duration_changed(self, ms: int) -> None:
        self.slider.setRange(0, ms)
        self._position_changed(self.player.position())

    def _position_changed(self, ms: int) -> None:
        if not self.slider.isSliderDown():
            self.slider.setValue(ms)
        self.time.setText(f"{format_duration(ms / 1000)} / "
                          f"{format_duration(self.player.duration() / 1000)}")

    def _state_changed(self, state) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_btn.setText("Pause" if playing else "Play")

    def _fill_tracks(self) -> None:
        self.tracks.clear()
        for i, meta in enumerate(self.player.audioTracks()):
            lang = meta.stringValue(QMediaMetaData.Key.Language)
            title = meta.stringValue(QMediaMetaData.Key.Title)
            text = " · ".join(x for x in (f"Track {i + 1}", lang, title) if x)
            self.tracks.addItem(text)
        active = self.player.activeAudioTrack()
        if 0 <= active < self.tracks.count():
            self.tracks.setCurrentIndex(active)
        self.tracks.setEnabled(self.tracks.count() > 1)

    def _error(self, _error, text: str) -> None:
        self.error.setText(f"This file cannot be played here ({text or 'unsupported format'}). "
                           "Use “Open in system player”.")
        self.error.setVisible(True)

    def release(self) -> None:
        """Stop and let go of the file (Windows keeps open files locked)."""
        self.player.stop()
        self.player.setSource(QUrl())

    def done(self, result) -> None:
        self.release()
        super().done(result)

    def closeEvent(self, event) -> None:
        self.release()
        super().closeEvent(event)

    def hideEvent(self, event) -> None:
        self.release()
        super().hideEvent(event)


def show_player(owner, files: list[str], index: int, labels: dict[str, str] | None = None) -> PlayerDialog:
    """One player window per main window; reused and raised on later calls."""
    window = owner.window()
    player = getattr(window, "_player", None)
    if player is None or not player.isVisible():
        player = PlayerDialog(files, index, labels, window)
        window._player = player
        player.show()
    else:
        player.set_files(files, index, labels)
    player.raise_()
    player.activateWindow()
    return player


def release_player(owner) -> None:
    """Before Apply or a split: make sure the player is not holding a staging file open."""
    window = owner.window() if owner is not None else None
    player = getattr(window, "_player", None) if window is not None else None
    if player is not None:
        player.release()
