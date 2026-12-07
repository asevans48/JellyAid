"""Destination plan, checks, copy/move and undo. Apply never deletes user files."""
from __future__ import annotations

import os
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import Callable

from disc_extras_namer.core import naming
from disc_extras_namer.core.folders import clean_rel_folder, real_case, same_episode
from disc_extras_namer.core.models import (
    PROCESSED_DIR, MediaFile, PlanItem, Proposal, now_iso,
)
from disc_extras_namer.utils import atomic
from disc_extras_namer.utils.paths import long_path
from disc_extras_namer.utils.text import natural_key

CHUNK = 4 * 1024 * 1024
ProgressFn = Callable[[int, int, str], None]


def scan_existing(folder: Path) -> dict[str, int]:
    """Files already in a movie folder: relative path (casefolded, '/') -> size."""
    out: dict[str, int] = {}
    if not folder.is_dir():
        return out
    for root, _dirs, files in os.walk(folder):
        for name in files:
            full = Path(root) / name
            rel = full.relative_to(folder).as_posix().casefold()
            try:
                out[rel] = full.stat().st_size
            except OSError:
                pass
    return out


def build_plan(
    *, folder_name: str, library_root: str, proposals: list[Proposal],
    files: dict[str, MediaFile], artwork: dict[str, str] | None = None,
    existing: dict[str, int] | None = None, pathcls: type[PurePath] = Path,
    show_prefix: str | None = None, season_dirs: dict[int, str] | None = None,
) -> list[PlanItem]:
    """Every file Apply would write, with its state. Only approved rows are included.

    show_prefix (TV only) is the start of episode names, e.g. 'Battlestar Galactica (2003)'.
    """
    existing = existing or {}
    movie_dir = pathcls(library_root) / folder_name
    planned: set[str] = set()
    items: list[PlanItem] = []

    def add(rel_dir: str, stem: str, ext: str, size: int, kind: str, source: str,
            proposal_path: str | None, exact_name: bool = False,
            clash: str | None = None) -> None:
        state, note, name = "new", "", f"{stem}{ext}"
        n = 1
        while True:
            name = f"{stem}{ext}" if n == 1 else f"{stem} ({n}){ext}"
            rel = f"{rel_dir}/{name}" if rel_dir else name
            key = rel.casefold()
            if key not in existing:
                if n > 1:
                    state, note = "renamed", "A different file with this name is already there"
                break
            if exact_name or existing[key] == size:
                state, note = "already_present", "Already in the library"
                break
            n += 1
        rel = f"{rel_dir}/{name}" if rel_dir else name
        if state != "already_present" and rel.casefold() in planned:
            state, note = "conflict", "Two rows resolve to the same file"
        elif state != "already_present" and clash:
            state, note = "conflict", clash
        planned.add(rel.casefold())
        dest = movie_dir / rel_dir / name if rel_dir else movie_dir / name
        items.append(PlanItem(source=source, destination=str(dest), kind=kind, size=size,
                              state=state, note=note, proposal_path=proposal_path))

    def target(p: Proposal, rel_dir: str, stem: str) -> tuple[str, str]:
        """The mapping window's overrides (section 3f) win over the computed place."""
        if p.target_folder is not None:
            rel_dir = clean_rel_folder(p.target_folder)
        if p.target_name and p.target_name.strip():
            stem = naming.sanitize_name(p.target_name)
        return rel_dir, stem

    chosen = [p for p in proposals if p.approved and p.role in ("main", "extra")]
    mains = sorted((p for p in chosen if p.role == "main"), key=lambda p: natural_key(p.path))
    for p in mains:
        f = files.get(p.path)
        rel_dir, stem = target(p, "", p.applied_name or naming.main_file_stem(folder_name,
                                                                                 p.version_label))
        add(rel_dir, stem, _ext(p.path), f.size if f else 0, "main", p.path, p.path)

    seasons = dict(season_dirs or {})
    episodes = [p for p in proposals if p.approved and p.role == "episode"
                and p.season is not None and p.episode is not None]
    for p in sorted(episodes, key=lambda p: (p.season, p.episode, natural_key(p.path))):
        f = files.get(p.path)
        size = f.size if f else 0
        sdir = seasons.get(p.season) or naming.season_folder_name(p.season)
        code = naming.episode_code(p.season, p.episode, p.episode_end)
        stem = p.applied_name or naming.episode_stem(show_prefix or folder_name, p.season,
                                                     p.episode, p.title, p.episode_end,
                                                     p.version_label)
        edited = p.target_folder is not None or bool(p.target_name)
        sdir, stem = target(p, sdir, stem)
        clash = None
        others = same_episode(existing, sdir, code) if not (p.applied_name or edited) else []
        others = [(rel, sz) for rel, sz in others
                  if rel != f"{sdir}/{stem}{_ext(p.path)}".casefold()]
        same = next((rel for rel, sz in others if sz == size), None)
        if same:
            items.append(PlanItem(source=p.path, destination=str(movie_dir / real_case(movie_dir, same)),
                                  kind="episode",
                                  size=size, state="already_present", note="Already in the library",
                                  proposal_path=p.path))
            continue
        if others and not p.version_label:
            clash = (f"{code} is already in the library as “{others[0][0].split('/')[-1]}”. Give "
                     "this file a version label, or exclude it.")
        add(sdir, stem, _ext(p.path), size, "episode", p.path, p.path, clash=clash)

    extras = [p for p in chosen if p.role == "extra" and p.category]
    rows = [naming.ExtraRow(
        key=p.path, category=p.category, title=p.title or "Untitled",
        order=(p.series_order if p.series_order is not None else 10**6,
               (files[p.path].makemkv_title if p.path in files and
                files[p.path].makemkv_title is not None else 10**6)),
        applied_name=p.applied_name) for p in extras]
    names = naming.assign_extra_names(rows)
    for p in sorted(extras, key=lambda p: (p.season or 0, p.category, natural_key(names[p.path]))):
        f = files.get(p.path)
        rel_dir = p.category
        if show_prefix is not None and p.season is not None:  # a season's extra (decision 62)
            rel_dir = f"{seasons.get(p.season) or naming.season_folder_name(p.season)}/{p.category}"
        rel_dir, stem = target(p, rel_dir, names[p.path])
        add(rel_dir, stem, _ext(p.path), f.size if f else 0, "extra", p.path, p.path)

    for name, src in (artwork or {}).items():
        stem, ext = os.path.splitext(name)
        size = _size(src)
        add("", stem, ext, size, "artwork", src, None, exact_name=True)
    return items


def _ext(path: str) -> str:
    return os.path.splitext(path)[1].lower() or ".mkv"


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


@dataclass
class PlanCheck:
    errors: list[str]
    new_bytes: int
    free_bytes: int | None


def check_plan(items: list[PlanItem], library_root: str, extra_errors: list[str] | None = None,
               disk_usage: Callable = shutil.disk_usage) -> PlanCheck:
    errors = list(extra_errors or [])
    new_bytes = sum(i.size for i in items if i.state in ("new", "renamed"))
    if any(i.state == "conflict" for i in items):
        errors.append("Two rows resolve to the same destination file. Rename one of them.")
    if not library_root:
        errors.append("No library folder is set.")
    free = None
    probe = Path(library_root) if library_root else None
    while probe is not None and not probe.exists() and probe.parent != probe:
        probe = probe.parent
    if probe is not None and probe.exists():
        try:
            free = disk_usage(str(probe)).free
        except OSError:
            free = None
    if free is not None and new_bytes > free:
        errors.append("Not enough free space on the library drive.")
    return PlanCheck(errors, new_bytes, free)


@dataclass
class ApplyReport:
    written: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    applied_names: dict[str, str] = field(default_factory=dict)
    cancelled: bool = False


def apply_plan(items: list[PlanItem], *, mode: str, staging_folder: str, undo_path: Path,
               run_id: str, on_progress: ProgressFn | None = None,
               cancel: threading.Event | None = None) -> ApplyReport:
    """Copy (or copy-verify-move-to-_processed) every new item. Never overwrites."""
    cancel = cancel or threading.Event()
    log = {"run_id": run_id, "time": now_iso(), "mode": mode, "written": [],
           "created_dirs": [], "moved": [], "undone": False}
    atomic.write_json(undo_path, log)
    report = ApplyReport()
    todo = [i for i in items if i.state in ("new", "renamed")]
    total, done = sum(i.size for i in todo), 0
    for item in items:
        if item.state not in ("new", "renamed"):
            report.skipped.append(item.destination)
            if item.state == "already_present" and item.proposal_path:
                report.applied_names[item.proposal_path] = Path(item.destination).stem
    for item in todo:
        if cancel.is_set():
            report.cancelled = True
            break
        dest = Path(item.destination)
        try:
            _make_dirs(dest.parent, log)
            if item.content is not None:
                done = _write_new(dest, item.content, done, total, on_progress)
            else:
                done = _copy(item.source, dest, done, total, on_progress, cancel)
            log["written"].append({"path": str(dest), "size": item.size,
                                   "proposal": item.proposal_path})
            if item.proposal_path:
                report.applied_names[item.proposal_path] = dest.stem
            report.written.append(str(dest))
            if mode == "move" and item.kind not in ("artwork", "metadata"):
                moved_to = _move_to_processed(item.source, staging_folder)
                log["moved"].append({"from": item.source, "to": moved_to})
        except _Cancelled:
            report.cancelled = True
            break
        except OSError as exc:
            report.failed.append((str(dest), str(exc)))
        finally:
            atomic.write_json(undo_path, log)
    return report


class _Cancelled(Exception):
    pass


def _make_dirs(folder: Path, log: dict) -> None:
    missing: list[Path] = []
    probe = folder
    while not probe.exists():
        missing.append(probe)
        probe = probe.parent
    for d in reversed(missing):
        os.mkdir(long_path(d))
        log["created_dirs"].append(str(d))


def _copy(src: str, dest: Path, done: int, total: int, on_progress, cancel) -> int:
    if dest.exists():
        raise FileExistsError(f"{dest} already exists; not overwriting")
    partial = dest.with_name(dest.name + ".partial")
    expected = os.path.getsize(long_path(src))
    try:
        with open(long_path(src), "rb") as fin, open(long_path(partial), "xb") as fout:
            while chunk := fin.read(CHUNK):
                if cancel.is_set():
                    raise _Cancelled()
                fout.write(chunk)
                done += len(chunk)
                if on_progress:
                    on_progress(done, total, dest.name)
        if os.path.getsize(long_path(partial)) != expected:
            raise OSError(f"Size check failed for {dest.name}")
        if dest.exists():
            raise FileExistsError(f"{dest} appeared during copy; not overwriting")
        os.rename(long_path(partial), long_path(dest))
    except BaseException:
        try:
            os.unlink(long_path(partial))
        except OSError:
            pass
        raise
    return done


def _write_new(dest: Path, text: str, done: int, total: int, on_progress) -> int:
    data = text.encode("utf-8")
    with open(long_path(dest), "xb") as fh:  # "x": never over a file that is there
        fh.write(data)
    done += len(data)
    if on_progress:
        on_progress(done, total, dest.name)
    return done


def _move_to_processed(source: str, staging_folder: str) -> str:
    src = Path(source)
    root = Path(staging_folder)
    try:
        rel = src.relative_to(root)
    except ValueError:
        rel = Path(src.name)
    target_dir = root / PROCESSED_DIR / rel.parent
    target_dir.mkdir(parents=True, exist_ok=True)
    taken = {p.name.casefold() for p in target_dir.iterdir()}
    target = target_dir / naming.dedupe(src.stem, src.suffix, taken)
    os.rename(long_path(src), long_path(target))
    return str(target)


@dataclass
class UndoReport:
    removed: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    restored: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    proposals: list[str] = field(default_factory=list)  # rows whose library copy was removed


def undo_run(undo_path: Path) -> UndoReport:
    """Remove only files this run wrote whose size still matches; restore moved sources."""
    log = atomic.read_json(undo_path)
    report = UndoReport()
    if not log or log.get("undone"):
        report.errors.append("This run has already been undone or has no undo log.")
        return report
    for entry in reversed(log["written"]):
        path = Path(entry["path"])
        try:
            if not path.exists():
                continue
            if path.stat().st_size != entry["size"]:
                report.kept.append(str(path))
                continue
            os.unlink(long_path(path))
            report.removed.append(str(path))
            if entry.get("proposal"):
                report.proposals.append(entry["proposal"])
        except OSError as exc:
            report.errors.append(f"{path}: {exc}")
    for entry in reversed(log["moved"]):
        src, moved = Path(entry["from"]), Path(entry["to"])
        try:
            if moved.exists() and not src.exists():
                src.parent.mkdir(parents=True, exist_ok=True)
                os.rename(long_path(moved), long_path(src))
                report.restored.append(str(src))
        except OSError as exc:
            report.errors.append(f"{src}: {exc}")
    for d in sorted(log["created_dirs"], key=len, reverse=True):
        try:
            os.rmdir(long_path(d))
        except OSError:
            pass
    log["undone"] = True
    atomic.write_json(undo_path, log)
    return report
