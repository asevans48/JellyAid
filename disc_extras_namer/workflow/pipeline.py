"""Analyze for one movie (spec step 4, decisions 3-5, 11, 41-42). Qt-free.

Works on a copy of the session and returns an AnalyzeResult; the caller merges it on the UI
thread. Proposals the user edited (source "manual") and applied ones are kept as they are.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from disc_extras_namer.core import matching
from disc_extras_namer.core.models import AiResult, MediaFile, Proposal, Session
from disc_extras_namer.services import ai as ai_mod
from disc_extras_namer.services import ai_text, media
from disc_extras_namer.utils import atomic
from disc_extras_namer.utils.text import format_duration, natural_key
from disc_extras_namer.workflow import reference, seasons, series, tv

log = logging.getLogger(__name__)
GREEN = 0.8


class Cancelled(Exception):
    pass


@dataclass
class PipelineDeps:
    runner: object
    ai: ai_mod.AiClient | None
    prompt: tuple[int, str]
    cache_dir: Path
    thumbs_dir: Path
    temp_dir: Path
    tolerance: matching.Tolerance = field(default_factory=matching.Tolerance)
    min_seconds: float = 30
    vision_model: str = "vision"
    ask_media_mode: Callable[[Exception], str] = lambda exc: "continue"
    on_status: Callable[[str, str], None] = lambda path, text: None
    on_progress: Callable[[int, int, str], None] = lambda done, total, text: None
    scene_budget: float = media.SCENE_BUDGET
    fetch_season: seasons.FetchSeason | None = None  # TMDB episode list of one season


@dataclass
class AnalyzeResult:
    files: list[MediaFile]
    proposals: dict[str, Proposal]
    log: list[tuple[str, str]] = field(default_factory=list)
    warning: str | None = None
    tv_season: bool = False
    ai_calls: int = 0
    features: list[str] = field(default_factory=list)  # feature-length titles for the AI to check
    seasons: seasons.SeasonChoice | None = None  # the AI's season guess (decision 63)


def fingerprint(f: MediaFile) -> str:
    return hashlib.sha256(f"{f.path}|{f.size}|{f.mtime}".encode()).hexdigest()[:16]


def ai_cache_key(f: MediaFile, session: Session, prompt_version: int, model: str) -> str:
    """Decision 5: file, prompt version, model, movie and the numbered candidate list."""
    movie = session.movie
    movie_key = movie.tmdb_id if movie and movie.tmdb_id else [session.effective_title(),
                                                                session.effective_year()]
    cands = [[c.title, c.runtime_seconds, c.precision, c.source, c.overview]
             for c in session.candidates]
    about = [session.effective_overview(), session.tv_seasons if session.kind == "tv" else None]
    raw = json.dumps([f.path, f.size, f.mtime, prompt_version, model, movie_key, cands, about])
    return hashlib.sha256(raw.encode()).hexdigest()


def analyze(session: Session, deps: PipelineDeps, cancel: threading.Event) -> AnalyzeResult:
    s = session.model_copy(deep=True)
    result = AnalyzeResult(files=s.files, proposals={})
    _probe_all(s.files, deps, cancel)
    durations = {f.path: f.probe.duration for f in s.files if f.probe and f.probe.duration}
    if s.kind != "tv" and matching.looks_like_tv_season(durations.values()):
        result.tv_season = True
        result.log.append(("analyze", "Stopped: this disc looks like a TV season. On the Title "
                                      "step choose TV show, then analyze again"))
        return result
    if s.kind == "tv" and deps.ai is not None and s.tv_seasons_source != "user":
        choice = seasons.guess(s, durations, deps.ai, deps.cache_dir, deps.vision_model,
                               deps.fetch_season, cancel)
        if choice is not None:
            seasons.apply_choice(s, choice)
            result.seasons = choice
            result.log.append(("analyze", seasons.describe(choice)))
    s.candidates = s.candidates + tv.specials(s) + reference.episode_candidates(s)
    keep = {p: prop for p, prop in s.proposals.items()
            if (prop.source == "manual" or prop.applied_name) and p in {f.path for f in s.files}}
    props: dict[str, Proposal] = dict(keep)
    for f in s.files:
        if f.path not in durations and f.path not in props:
            props[f.path] = Proposal(path=f.path, role="skip", source="rule", status="needs_review",
                                     reason="Could not read this file (probe failed)")
    free = {p: d for p, d in durations.items() if p not in keep}
    _classify(s, free, props, result, deps)
    candidates = [c for c in s.candidates if c.id not in {p.candidate_id for p in keep.values()}]
    extras = {p: d for p, d in free.items() if p not in props}
    matches, needs_ai = matching.match_runtimes(extras, candidates, deps.tolerance)
    # decision 56: with AI on, single episodes placed by runtime and order are checked too
    priors = {p: prop for p, prop in props.items()
              if deps.ai is not None and p not in keep and prop.role == "episode"
              and prop.source == "runtime" and prop.season and prop.episode_end is None}
    needs_ai = sorted(set(needs_ai) | set(priors), key=natural_key)
    by_id = {c.id: c for c in s.candidates}
    for path, m in matches.items():
        c = by_id[m.candidate_id]
        if c.source == "special":
            props[path] = tv.special_proposal(
                path, c, m.confidence, "runtime", f"Runtime {format_duration(durations[path])} "
                f"matches TMDB special S00E{c.episode:02d} “{c.title}”")
            deps.on_status(path, "Special (Season 00)")
            continue
        props[path] = Proposal(
            path=path, role="extra", category=matching.guess_category(c.title, c.category_hint),
            title=c.title, confidence=m.confidence, source="runtime", candidate_id=c.id,
            approved=m.confidence >= GREEN,
            reason=f"Runtime {format_duration(durations[path])} matches “{c.title}” "
                   f"({format_duration(c.runtime_seconds)})")
        deps.on_status(path, "Matched by runtime")
    result.log.append(("analyze", f"{len(matches)} extras matched by runtime; "
                                  f"{len(needs_ai)} need AI or manual naming"))
    _identify_all(s, needs_ai, durations, props, result, deps, cancel)
    for path, prior in priors.items():
        props[path] = reference.reconcile_episode(prior, props[path])
    if reference.resolve_episode_claims(props):
        result.log.append(("analyze", "Some files matched the same episode: flagged for review"))
    files = {f.path: f for f in s.files}
    if result.features:
        line = reference.finish_features(props, result.features, files, s.effective_title())
        if line:
            result.log.append(("analyze", line))
    elif s.kind != "tv":
        reference.other_versions(free, props, reference.feature_paths(
            free, s.movie.runtime_minutes if s.movie else None))
    _thumbnails(s.files, deps, cancel)
    diffs = {p: m.diff for p, m in matches.items()}
    flagged = matching.resolve_conflicts(list(props.values()), diffs)
    if flagged:
        result.log.append(("analyze", f"{len(flagged)} files claimed an extra already taken; "
                                      "numbered after it and flagged for review"))
    series.consolidate(s, props, deps, result, cancel)
    result.proposals = props
    return result


def _probe_all(files: list[MediaFile], deps: PipelineDeps, cancel: threading.Event) -> None:
    todo = [f for f in files if f.probe is None]

    def one(f: MediaFile) -> None:
        if cancel.is_set():
            return
        deps.on_status(f.path, "Probing…")
        try:
            f.probe = media.probe(f.path, deps.runner)
        except Exception as exc:
            deps.on_status(f.path, f"Probe failed: {exc}")

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(one, todo))
    if cancel.is_set():
        raise Cancelled()


def _classify(s: Session, free: dict[str, float], props: dict[str, Proposal],
              result: AnalyzeResult, deps: PipelineDeps) -> None:
    movie = s.movie
    title = s.effective_title()
    if s.kind != "tv" and not any(p.role == "main" for p in props.values()):
        main, warning = matching.pick_main_feature(free, movie.runtime_minutes if movie else None)
        result.warning = warning
        features = reference.feature_paths(free, movie.runtime_minutes if movie else None)
        if deps.ai is not None and (len(features) >= 2 or (warning and main)):
            # decision 57: let the AI tell the movie (and its versions) from long extras
            result.features = features or [main]
            s.candidates = s.candidates + [reference.feature_candidate(s)]
            main = None
        if main:
            obfuscated = bool(s.disc and any(t.get("obfuscated") for t in s.disc.titles))
            props[main] = Proposal(
                path=main, role="main", title=title,
                confidence=0.6 if obfuscated else 0.7 if warning else 0.95,
                source="rule", approved=not obfuscated and not warning,
                status="needs_review" if (obfuscated or warning) else "ok",
                reason=("Several near-identical long titles (playlist obfuscation): pick the real "
                        "main feature" if obfuscated else
                        f"Longest title ({format_duration(free[main])})") +
                       (f". {warning}" if warning else ""))
            deps.on_status(main, "Main feature")
    files = {f.path: f for f in s.files}
    junk = matching.find_junk({p: d for p, d in free.items() if p not in props}, deps.min_seconds)
    dupes = matching.find_duplicates([(p, d, files[p].size) for p, d in free.items()
                                      if p not in props and p not in junk])
    disc_flags = _disc_skips(s)
    for path, reason in {**dupes, **junk, **disc_flags}.items():
        if path in props or path not in free:
            continue
        props[path] = Proposal(path=path, role="skip", source="rule", reason=reason, status="ok")
        deps.on_status(path, "Proposed: exclude")
    if junk or dupes or disc_flags:
        result.log.append(("analyze", f"Proposed excluding {len(junk)} short, {len(dupes)} "
                                      f"duplicate and {len(disc_flags)} play-all/duplicate titles"))
    if s.kind == "tv":
        result.log.append(("analyze", tv.assign_episodes(s, free, props, deps.on_status)))


def _disc_skips(s: Session) -> dict[str, str]:
    """Skip reasons recorded by the disc scan analysis, mapped onto ripped files by name."""
    if not s.disc:
        return {}
    by_name = {Path(f.path).name.lower(): f.path for f in s.files}
    out = {}
    for t in s.disc.titles:
        path = by_name.get(str(t.get("output_file") or "").lower())
        if path and t.get("skip_reason"):
            out[path] = t["skip_reason"]
    return out


def _identify_all(s, needs_ai, durations, props, result, deps, cancel) -> None:
    ai = deps.ai
    version, prompt = deps.prompt
    files = {f.path: f for f in s.files}
    for i, path in enumerate(sorted(needs_ai, key=natural_key), start=1):
        if cancel.is_set():
            raise Cancelled()
        deps.on_progress(i, len(needs_ai), Path(path).name)
        f = files[path]
        if ai is None:
            props[path] = _manual(path, "No runtime match and AI is off: name it by hand")
            deps.on_status(path, "Needs manual naming")
            continue
        key = ai_cache_key(f, s, version, deps.vision_model)
        cache_file = deps.cache_dir / f"{key}.json"
        cached = atomic.read_json(cache_file)
        if cached:
            props[path] = _from_ai(path, AiResult.model_validate(cached), s)
            deps.on_status(path, "AI result (cached)")
            continue
        while True:
            try:
                res = _identify_one(f, durations[path], s, prompt, deps, cancel)
                atomic.write_json(cache_file, res.model_dump())
                props[path] = _from_ai(path, res, s)
                result.ai_calls += 1
                deps.on_status(path, "Identified by AI")
                break
            except ai_mod.MediaModeError as exc:
                if cancel.is_set():
                    raise Cancelled()
                if deps.ask_media_mode(exc) == "retry":
                    continue
                ai = deps.ai = None
                result.log.append(("analyze", "Continuing without AI; remaining files need "
                                              "manual naming"))
                props[path] = _manual(path, "AI server not in media mode: name it by hand")
                break
            except ai_mod.AiError as exc:
                if cancel.is_set() or str(exc) == "Cancelled":
                    raise Cancelled()
                props[path] = _manual(path, f"AI failed: {exc}", status="ai_failed")
                deps.on_status(path, "AI failed")
                break


def _identify_one(f: MediaFile, duration: float, s: Session, prompt: str, deps: PipelineDeps,
                  cancel: threading.Event) -> AiResult:
    work = deps.temp_dir / fingerprint(f)
    deps.on_status(f.path, "Extracting frames…")
    frames = media.extract_frames(f.path, duration, work / "frames", runner=deps.runner,
                                  budget=deps.scene_budget, cancel=cancel)
    if frames and not f.thumbs:
        f.thumbs = media.save_thumbs(frames, deps.thumbs_dir / fingerprint(f))
    probe = f.probe
    transcript = []
    clips = media.extract_audio_clips(f.path, duration, bool(probe and probe.audio_count),
                                      work / "audio", deps.runner)
    for clip in clips:
        deps.on_status(f.path, "Transcribing…")
        transcript.append(deps.ai.transcribe(clip, cancel))
    if cancel.is_set():
        raise Cancelled()
    deps.on_status(f.path, "Asking the vision model…")
    ctx = ai_text.IdentifyContext(
        movie_title=s.effective_title(), year=s.effective_year(), runtime_seconds=duration,
        chapter_count=probe.chapter_count if probe else 0,
        audio_languages=probe.audio_languages if probe else [],
        transcript=ai_text.cap_transcript(transcript), candidates=s.candidates, kind=s.kind,
        overview=s.effective_overview(), seasons=[n for n in s.tv_seasons if n != 0])
    return deps.ai.identify(frames, ctx, prompt, cancel)


def _from_ai(path: str, res: AiResult, s: Session) -> Proposal:
    cand = s.candidates[res.candidate_index - 1] if res.candidate_index else None
    if cand is not None and cand.source == "episode":
        return reference.episode_from_ai(path, res, cand, tv.episode_titles(s.movie))
    if cand is not None and cand.source == "feature":
        return reference.feature_from_ai(path, res, s)
    if cand is not None and cand.source == "special":
        return tv.special_proposal(path, cand, res.confidence, "ai",
                                   f"{res.reason} (TMDB special S00E{cand.episode:02d})")
    known = {x.number for x in s.movie.seasons} if s.movie and s.movie.seasons else set(s.tv_seasons)
    season = res.season if s.kind == "tv" and res.season in known and res.season != 0 else None
    return Proposal(path=path, role="extra", category=res.category, title=res.title, season=season,
                    confidence=res.confidence, source="ai", reason=res.reason,
                    candidate_id=cand.id if cand else None, approved=res.confidence >= GREEN,
                    status="ok" if res.confidence >= GREEN else "needs_review")


def _manual(path: str, reason: str, status: str = "needs_review") -> Proposal:
    return Proposal(path=path, role="extra", category="extras", title=Path(path).stem,
                    source="manual", reason=reason, status=status, approved=False)


def _thumbnails(files: list[MediaFile], deps: PipelineDeps, cancel: threading.Event) -> None:
    """Decision 11: three evenly spaced thumbnails for files that did not go to the AI."""
    for f in files:
        if cancel.is_set():
            raise Cancelled()
        if f.thumbs and all(Path(t).exists() for t in f.thumbs):
            continue
        if not f.probe or not f.probe.duration:
            continue
        dest = deps.thumbs_dir / fingerprint(f)
        existing = sorted(dest.glob("*.jpg")) if dest.is_dir() else []
        if existing:
            f.thumbs = [str(p) for p in existing]
            continue
        frames = media.extract_frames(f.path, f.probe.duration, dest, count=3, runner=deps.runner,
                                      use_scenes=False, cancel=cancel)
        f.thumbs = [str(p) for p in frames]
