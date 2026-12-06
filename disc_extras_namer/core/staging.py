"""Staging-folder cleanup: the ONLY code path that deletes user files (decisions 27-28)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from disc_extras_namer.core.models import PROCESSED_DIR, VIDEO_EXTENSIONS
from disc_extras_namer.utils.paths import long_path
from disc_extras_namer.utils.text import natural_key


def list_videos(folder: str | Path) -> list[tuple[str, int, float]]:
    """Video files in the staging folder (path, size, mtime), skipping _processed."""
    out = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d != PROCESSED_DIR and not d.startswith(".")]
        for name in files:
            if name.lower().endswith(VIDEO_EXTENSIONS):
                full = os.path.join(root, name)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                out.append((full, st.st_size, st.st_mtime))
    return sorted(out, key=lambda f: natural_key(f[0]))


class GrowthTracker:
    """Decision 31: a file is 'still copying' until its size is unchanged for `quiet` seconds."""

    def __init__(self, quiet: float = 5.0) -> None:
        self.quiet = quiet
        self._seen: dict[str, tuple[int, float]] = {}

    def observe(self, path: str, size: int, now: float, age: float | None = None) -> bool:
        """Record a size reading; return True when the file is stable.

        age is seconds since the file was last modified; a file first seen already older
        than the quiet period counts as stable at once.
        """
        last = self._seen.get(path)
        if last is None and age is not None and age >= self.quiet:
            self._seen[path] = (size, now - self.quiet)
            return True
        if last is None or last[0] != size:
            self._seen[path] = (size, now)
            return False
        return now - last[1] >= self.quiet

    def forget(self, path: str) -> None:
        self._seen.pop(path, None)


@dataclass
class Inventory:
    files: int
    bytes: int


def inventory(folder: str | Path) -> Inventory:
    count = total = 0
    for root, _dirs, files in os.walk(folder):
        for name in files:
            count += 1
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return Inventory(count, total)


def _real(p: str | Path) -> str:
    return os.path.normcase(os.path.abspath(os.path.realpath(p)))


def _within(parent: str, child: str) -> bool:
    try:
        return os.path.commonpath([parent, child]) == parent
    except ValueError:
        return False


def is_safe_to_clean(folder: str | Path, destination: str | Path | None,
                     home: str | Path | None = None) -> tuple[bool, str]:
    """Refuse drive/share roots, the home folder, and anything overlapping the destination."""
    raw = Path(folder)
    if not raw.exists():
        return False, "The staging folder does not exist."
    if raw.is_symlink():
        return False, "The staging folder is a link; refusing to delete through it."
    real = _real(raw)
    if Path(real) == Path(Path(real).anchor) or Path(real).parent == Path(real):
        return False, "The staging folder is a drive or share root."
    if real == _real(home if home is not None else Path.home()):
        return False, "The staging folder is your home folder."
    if destination:
        dest = _real(destination)
        if real == dest:
            return False, "The staging folder is the library folder."
        if _within(dest, real):
            return False, "The staging folder is inside the library folder."
        if _within(real, dest):
            return False, "The library folder is inside the staging folder."
    return True, ""


@dataclass
class CleanupResult:
    deleted_files: int = 0
    folder_removed: bool = False
    failed: list[str] = field(default_factory=list)
    message: str = ""
    refused: bool = False


def cleanup(folder: str | Path, delete_files: bool, remove_folder: bool,
            destination: str | Path | None, home: str | Path | None = None) -> CleanupResult:
    """Implements the table in decision 27. A No is never overridden."""
    result = CleanupResult()
    if not delete_files and not remove_folder:
        result.message = "Nothing deleted."
        return result
    ok, reason = is_safe_to_clean(folder, destination, home)
    if not ok:
        result.refused, result.message = True, reason
        return result
    root = Path(folder)
    if delete_files:
        for child in list(root.iterdir()):
            _delete(child, result)
    if remove_folder:
        if any(root.iterdir()):
            if delete_files:
                result.message = "Some files could not be deleted, so the folder was kept."
            else:
                result.message = ("The folder still contains files and you chose not to delete "
                                  "them, so it was kept.")
        else:
            try:
                os.rmdir(long_path(root))
                result.folder_removed = True
            except OSError as exc:
                result.failed.append(f"{root}: {exc}")
    if not result.message:
        parts = []
        if delete_files:
            parts.append(f"Deleted {result.deleted_files} files.")
        if result.folder_removed:
            parts.append("Removed the staging folder.")
        if result.failed:
            parts.append(f"{len(result.failed)} items could not be deleted (in use?).")
        result.message = " ".join(parts)
    return result


def _delete(path: Path, result: CleanupResult) -> None:
    """Delete a file, link or folder tree. Links are removed, never followed."""
    if path.is_symlink() or not path.is_dir():
        _unlink(path, result)
        return
    for root, dirs, files in os.walk(path, topdown=False):
        for name in files:
            _unlink(Path(root) / name, result)
        for name in dirs:
            sub = Path(root) / name
            if sub.is_symlink():
                _unlink(sub, result)
            else:
                _rmdir(sub, result)
    _rmdir(path, result)


def _unlink(path: Path, result: CleanupResult) -> None:
    try:
        os.unlink(long_path(path))
        result.deleted_files += 1
    except OSError as exc:
        result.failed.append(f"{path}: {exc}")


def _rmdir(path: Path, result: CleanupResult) -> None:
    try:
        os.rmdir(long_path(path))
    except OSError as exc:
        if any(path.iterdir()):
            return  # a file inside failed and is already reported
        result.failed.append(f"{path}: {exc}")
