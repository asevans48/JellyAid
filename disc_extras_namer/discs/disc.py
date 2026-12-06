"""Optical drives, per-drive locks, the DiscReader interface and scan analysis (decisions 32-38)."""
from __future__ import annotations

import logging
import sys
import threading
from dataclasses import dataclass
from typing import Callable, Protocol

from pydantic import BaseModel

log = logging.getLogger(__name__)

PROTECTED_MESSAGE = ("This disc is copy-protected and the built-in reader cannot read it. Use the "
                     "MakeMKV reader, or rip it yourself into the staging folder.")


class DiscError(RuntimeError):
    pass


class DiscProtected(DiscError):
    def __init__(self) -> None:
        super().__init__(PROTECTED_MESSAGE)


class DriveBusy(DiscError):
    pass


class DiscTitle(BaseModel):
    id: int
    name: str = ""
    duration: float = 0.0
    chapters: int = 0
    size_bytes: int = 0
    size_text: str = ""
    source_file: str = ""
    segment_map: str = ""
    output_file: str = ""
    audio_languages: list[str] = []
    skip_reason: str | None = None
    obfuscated: bool = False

    @property
    def segments(self) -> list[int]:
        return expand_segments(self.segment_map)


class DiscInfo(BaseModel):
    drive: str
    reader: str
    disc_type: str = "unknown"  # dvd | bluray | unknown
    disc_name: str = ""
    volume_label: str = ""
    titles: list[DiscTitle] = []


@dataclass
class Drive:
    letter: str  # "E:" on Windows
    device_name: str = ""
    volume_label: str = ""
    loaded: bool = False
    makemkv_index: int | None = None


class DiscReader(Protocol):
    name: str

    def scan(self, drive: Drive, cancel: threading.Event) -> DiscInfo: ...

    def read(self, drive: Drive, title_ids: list[int], folder: str,
             on_progress: Callable[[int, int, str], None], on_log: Callable[[str], None],
             cancel: threading.Event) -> list[str]: ...


# --- drives -------------------------------------------------------------------

def _windows_drives() -> list[Drive]:  # pragma: no cover - exercised on Windows only
    import ctypes
    k32 = ctypes.windll.kernel32
    mask = k32.GetLogicalDrives()
    out = []
    for i in range(26):
        if not mask & (1 << i):
            continue
        letter = f"{chr(65 + i)}:"
        if k32.GetDriveTypeW(f"{letter}\\") != 5:  # DRIVE_CDROM
            continue
        label = ctypes.create_unicode_buffer(261)
        fs = ctypes.create_unicode_buffer(261)
        loaded = bool(k32.GetVolumeInformationW(f"{letter}\\", label, 261, None, None, None, fs, 261))
        out.append(Drive(letter=letter, volume_label=label.value if loaded else "", loaded=loaded))
    return out


def list_drives(provider: Callable[[], list[Drive]] | None = None) -> list[Drive]:
    if provider is not None:
        return provider()
    if sys.platform == "win32":
        try:
            return _windows_drives()
        except Exception as exc:
            log.warning("Could not list optical drives: %s", exc)
    return []


def volume_label(drive: Drive, provider: Callable[[], list[Drive]] | None = None) -> str | None:
    """The label of the disc now in this drive, or None when empty or unknown."""
    for d in list_drives(provider):
        if d.letter.upper() == drive.letter.upper():
            return d.volume_label if d.loaded else None
    return None


def disc_unchanged(drive: Drive, scanned_label: str,
                   provider: Callable[[], list[Drive]] | None = None) -> bool:
    """Decision 34: re-check the label before reading."""
    now = volume_label(drive, provider)
    return now is not None and now == scanned_label


class DriveLocks:
    """One scan or read per drive; held by a movie until its job ends (decision 33)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._owners: dict[str, str] = {}
        self._names: dict[str, str] = {}

    def acquire(self, drive: str, owner: str, owner_name: str = "") -> None:
        key = drive.upper()
        with self._lock:
            held = self._owners.get(key)
            if held is not None and held != owner:
                raise DriveBusy(f"Drive {drive} is in use by {self._names.get(held, held)}.")
            self._owners[key] = owner
            if owner_name or owner not in self._names:
                self._names[owner] = owner_name or owner

    def release(self, drive: str, owner: str) -> None:
        with self._lock:
            if self._owners.get(drive.upper()) == owner:
                del self._owners[drive.upper()]

    def owner(self, drive: str) -> str | None:
        with self._lock:
            return self._owners.get(drive.upper())

    def owner_name(self, drive: str) -> str | None:
        owner = self.owner(drive)
        return self._names.get(owner, owner) if owner else None


# --- scan analysis (decision 37) -------------------------------------------------

def expand_segments(text: str) -> list[int]:
    """'1,2,5-7' -> [1, 2, 5, 6, 7]."""
    out: list[int] = []
    for part in (text or "").replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            if a.isdigit() and b.isdigit():
                out.extend(range(int(a), int(b) + 1))
        elif part.isdigit():
            out.append(int(part))
    return out


def analyze_titles(info: DiscInfo, min_seconds: float) -> DiscInfo:
    """Mark short titles, duplicates, play-all compilations and playlist obfuscation."""
    titles = sorted(info.titles, key=lambda t: t.id)
    for t in titles:
        t.skip_reason, t.obfuscated = None, False
    kept: list[DiscTitle] = []
    for t in titles:
        if t.duration < min_seconds:
            t.skip_reason = f"Shorter than the minimum length ({int(min_seconds)} s)"
            continue
        twin = next((k for k in kept if (t.segments and t.segments == k.segments) or
                     (t.size_bytes and t.size_bytes == k.size_bytes and
                      abs(t.duration - k.duration) <= 0.5)), None)
        if twin:
            t.skip_reason = f"Duplicate of title {twin.id}"
        else:
            kept.append(t)
    for t in kept:
        others = [k for k in kept if k is not t and k.segments and len(k.segments) < len(t.segments)]
        parts = _concatenation(t.segments, others)
        if parts:
            t.skip_reason = "Play all: joins titles " + ", ".join(str(p.id) for p in parts)
    if info.disc_type == "bluray":
        long = [t for t in kept if t.duration > 3600 and not t.skip_reason]
        if len(long) >= 3:
            top = max(t.duration for t in long)
            close = [t for t in long if top - t.duration <= top * 0.01]
            if len(close) >= 3:
                for t in close:
                    t.obfuscated = True
    info.titles = titles
    return info


def _concatenation(target: list[int], pieces: list[DiscTitle]) -> list[DiscTitle] | None:
    """Two or more pieces whose segment lists, in order, make up exactly the target."""
    if not target or len(pieces) < 2:
        return None

    def search(pos: int, used: list[DiscTitle]) -> list[DiscTitle] | None:
        if pos == len(target):
            return used if len(used) >= 2 else None
        for p in pieces:
            seg = p.segments
            if p not in used and target[pos:pos + len(seg)] == seg:
                found = search(pos + len(seg), used + [p])
                if found:
                    return found
        return None

    return search(0, [])
