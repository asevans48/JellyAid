"""Apply and Undo for one movie: plan, artwork, run records (spec step 6, decisions 7-10, 29)."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import Callable

from disc_extras_namer.core import folders, library, naming, nfo
from disc_extras_namer.core.config import Settings
from disc_extras_namer.core.models import PlanItem, Proposal, RunRecord, Session, new_id
from disc_extras_namer.utils import paths

ImageLookup = Callable[[str, str], "Path | None"]  # (tmdb file path, size) -> cached local file


def artwork_sources(session: Session, settings: Settings, lookup: ImageLookup | None) -> dict[str, str]:
    """poster.jpg / backdrop.jpg / logo.png from the TMDB cache (decision 10)."""
    movie = session.movie
    if not movie or not settings.save_artwork or lookup is None:
        return {}
    wanted = [("poster.jpg", movie.poster_path, True), ("backdrop.jpg", movie.backdrop_path,
                                                         settings.save_backdrop),
              ("logo.png", movie.logo_path, settings.save_logo)]
    out = {}
    for name, tmdb_path, enabled in wanted:
        if enabled and tmdb_path:
            local = lookup(tmdb_path, "original")
            if local is not None and Path(local).exists():
                out[name] = str(local)
    return out


@dataclass
class Plan:
    items: list[PlanItem]
    movie_dir: str
    errors: list[str] = field(default_factory=list)
    unapproved: int = 0
    existing: dict[str, int] = field(default_factory=dict)


def new_folder_name(session: Session, settings: Settings) -> str:
    """`Title (Year) [tmdbid-N]` from the (possibly edited) title (decision 61)."""
    movie = session.movie
    return naming.movie_folder_name(session.effective_title() or "Untitled",
                                    session.effective_year(), movie.tmdb_id if movie else None,
                                    settings.add_tmdb_id)


def folder_source(session: Session, settings: Settings, library_root: str = "") -> tuple[str, str]:
    """(folder name, why): "typed" in the mapping window, "existing" in the library, or "new"."""
    if session.folder_override and session.folder_override.strip():
        return naming.sanitize_name(session.folder_override), "typed"
    movie = session.movie
    if library_root:
        found = folders.find_existing_folder(library_root, session.effective_title() or "Untitled",
                                             session.effective_year(),
                                             movie.tmdb_id if movie else None)
        if found:
            return found, "existing"
    return new_folder_name(session, settings), "new"


def folder_name(session: Session, settings: Settings, library_root: str = "") -> str:
    """The movie or show folder: an existing one in the library is reused as it is (decision 46)."""
    return folder_source(session, settings, library_root)[0]


def file_description(p: Proposal, session: Session) -> str:
    """The row's description: the user's, else TMDB's episode summary or the title's."""
    if p.description:
        return p.description
    movie = session.movie
    if p.role == "episode" and movie and p.season is not None and p.episode is not None:
        ep = movie.episode(p.season, p.episode)
        return ep.overview if ep else ""
    if p.role == "main":
        return session.effective_overview()
    return ""


def metadata_items(session: Session, settings: Settings, items: list[PlanItem], movie_dir: str,
                   existing: dict[str, int]) -> list[PlanItem]:
    """The .nfo files Apply writes (decision 60)."""
    if not settings.write_nfo:
        return []
    movie = session.movie
    title, year = session.effective_title() or "Untitled", session.effective_year()
    tmdb_id = movie.tmdb_id if movie else None
    texts: dict[str, str] = {}
    root = None
    for p in session.proposals.values():
        if not p.approved:
            continue
        if p.role == "main":
            texts[p.path] = nfo.movie_nfo(nfo.Info(title, file_description(p, session), year,
                                                   tmdb_id))
        elif p.role == "episode" and p.season is not None and p.episode is not None:
            ep = movie.episode(p.season, p.episode) if movie else None
            texts[p.path] = nfo.episode_nfo(nfo.Info(
                p.title or (ep.name if ep else "") or naming.episode_code(p.season, p.episode),
                file_description(p, session), season=p.season, episode=p.episode,
                aired=ep.air_date if ep else ""))
    if session.kind == "tv":
        root = ("tvshow.nfo", nfo.tvshow_nfo(nfo.Info(title, session.effective_overview(), year,
                                                      tmdb_id)))
    return nfo.plan_items(items, movie_dir, existing, texts, root)


def build(session: Session, settings: Settings, library_root: str,
          lookup: ImageLookup | None = None, pathcls: type[PurePath] = Path) -> Plan:
    name = folder_name(session, settings, library_root)
    movie_dir = pathcls(library_root) / name if library_root else pathcls(name)
    existing = library.scan_existing(Path(movie_dir)) if library_root else {}
    props = list(session.proposals.values())
    is_tv = session.kind == "tv"
    items = library.build_plan(
        folder_name=name, library_root=library_root, proposals=props,
        files={f.path: f for f in session.files},
        artwork=artwork_sources(session, settings, lookup), existing=existing, pathcls=pathcls,
        show_prefix=naming.show_prefix(session.effective_title() or "Untitled",
                                       session.effective_year()) if is_tv else None,
        season_dirs=folders.season_folders(Path(movie_dir)) if is_tv and library_root else None)
    items += metadata_items(session, settings, items, str(movie_dir), existing)
    mains = [p for p in props if p.approved and p.role == "main"]
    errors = naming.validate_versions([p.version_label for p in mains])
    if is_tv:
        eps = [p for p in props if p.approved and p.role == "episode"]
        if not eps and not any(p.approved and p.role == "extra" for p in props):
            errors.append("No episode or extra is approved.")
        unnumbered = [p for p in eps if p.season is None or p.episode is None]
        if unnumbered:
            errors.append(f"{len(unnumbered)} approved episodes have no season or episode number.")
        errors += episode_version_errors([p for p in eps if p not in unnumbered])
    elif not mains:
        errors.append("No main feature is approved.")
    missing = [p.path for p in props if p.approved and p.role == "extra" and not p.category]
    if missing:
        errors.append(f"{len(missing)} approved extras have no category.")
    unapproved = sum(1 for p in props if p.role != "skip" and not p.approved)
    return Plan(items, str(movie_dir), errors, unapproved, existing)


def episode_version_errors(eps: list[Proposal]) -> list[str]:
    """Two files of one episode are versions (decision 65): each needs its own label."""
    groups: dict[str, list[Proposal]] = {}
    for p in eps:
        groups.setdefault(naming.episode_code(p.season, p.episode, p.episode_end), []).append(p)
    errors = []
    for code, group in sorted(groups.items()):
        errors += naming.validate_versions([p.version_label for p in group], code)
    return errors


def apply(session: Session, plan: Plan, movie_id: str, mode: str, staging: str,
          on_progress: Callable[[int, int, str], None] | None = None,
          cancel: threading.Event | None = None) -> tuple[library.ApplyReport, RunRecord]:
    run_id = new_id()
    undo_path = paths.undo_dir(movie_id) / f"{run_id}.json"
    report = library.apply_plan(plan.items, mode=mode, staging_folder=staging, undo_path=undo_path,
                                run_id=run_id, on_progress=on_progress, cancel=cancel)
    record = RunRecord(id=run_id, kind="apply", mode=mode, files=len(report.written),
                       undo_log=str(undo_path))
    return report, record


def merge_apply(session: Session, report: library.ApplyReport, record: RunRecord) -> None:
    """Record applied names (decision 40) and the run; call on the UI thread."""
    for path, stem in report.applied_names.items():
        if path in session.proposals:
            session.proposals[path].applied_name = stem
    session.runs.append(record)
    msg = f"Applied ({record.mode}): {len(report.written)} files written"
    if report.skipped:
        msg += f", {len(report.skipped)} already there"
    if report.failed:
        msg += f", {len(report.failed)} failed"
    if report.cancelled:
        msg += " (cancelled)"
    session.log("apply", msg)


def last_undoable(session: Session) -> RunRecord | None:
    return next((r for r in reversed(session.runs) if r.kind == "apply" and not r.undone
                 and r.undo_log and Path(r.undo_log).exists()), None)


def undo_last(session: Session) -> library.UndoReport | None:
    record = last_undoable(session)
    if record is None:
        return None
    report = library.undo_run(Path(record.undo_log))
    record.undone = True
    for path in report.proposals:
        if path in session.proposals:
            session.proposals[path].applied_name = None
    session.runs.append(RunRecord(kind="undo", files=len(report.removed)))
    session.log("undo", f"Undid the apply run of {record.time[:16].replace('T', ' ')}: removed "
                        f"{len(report.removed)} files, restored {len(report.restored)} originals"
                        + (f", kept {len(report.kept)} changed since" if report.kept else ""))
    return report
