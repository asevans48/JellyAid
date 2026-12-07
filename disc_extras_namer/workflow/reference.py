"""TMDB reference for the AI: episodes and the movie itself as candidates (section 3e).

The AI picks from one numbered list; picks of an episode or of the movie become episode or
main-feature rows here, reconciled with what runtime and disc order found. Qt-free.
"""
from __future__ import annotations

from pathlib import Path

from disc_extras_namer.core import naming
from disc_extras_namer.core.models import AiResult, Candidate, MediaFile, Proposal, Session

GREEN = 0.8
FEATURE_SHARE = 0.8  # a title this share of TMDB's runtime (or an hour) is feature length
_RENAMED = "would make Jellyfin"


def episode_candidates(s: Session) -> list[Candidate]:
    """The chosen seasons' episodes, with TMDB's descriptions (decision 56)."""
    if s.kind != "tv" or not s.movie:
        return []
    out = []
    for e in s.movie.episodes([n for n in s.tv_seasons if n != 0]):
        out.append(Candidate(id=f"ep-S{e.season:02d}E{e.number:02d}",
                             title=e.name or f"Episode {e.number}",
                             runtime_seconds=e.runtime_minutes * 60 if e.runtime_minutes else None,
                             precision="min", source="episode", season=e.season, episode=e.number,
                             overview=e.overview))
    return out


def feature_candidate(s: Session) -> Candidate:
    movie = s.movie
    rt = movie.runtime_minutes * 60 if movie and movie.runtime_minutes else None
    return Candidate(id="feature", title=s.effective_title() or "The movie", runtime_seconds=rt,
                     precision="min", source="feature", overview=movie.overview if movie else "")


def feature_paths(durations: dict[str, float], runtime_minutes: int | None) -> list[str]:
    floor = runtime_minutes * 60 * FEATURE_SHARE if runtime_minutes else 3600
    return sorted(p for p, d in durations.items() if d >= floor)


# --- turning AI picks into rows ---------------------------------------------------------

def episode_from_ai(path: str, res: AiResult, cand: Candidate, titles: dict) -> Proposal:
    title, why = titles.get((cand.season, cand.episode), (cand.title, None))
    review = res.confidence < GREEN or bool(why)
    reason = f"AI: {res.reason} (TMDB episode {naming.episode_code(cand.season, cand.episode)})"
    return Proposal(path=path, role="episode", season=cand.season, episode=cand.episode,
                    title=title, candidate_id=cand.id, confidence=res.confidence, source="ai",
                    reason=". ".join(x for x in (reason, why) if x), approved=not review,
                    status="needs_review" if review else "ok")


def feature_from_ai(path: str, res: AiResult, s: Session) -> Proposal:
    label = naming.cut_from_text(f"{res.title} {res.reason}")
    return Proposal(path=path, role="main", title=s.effective_title(), confidence=res.confidence,
                    source="ai", candidate_id="feature", version_label=label,
                    reason=f"AI: {res.reason}", approved=res.confidence >= GREEN,
                    status="ok" if res.confidence >= GREEN else "needs_review")


def reconcile_episode(prior: Proposal, ai: Proposal) -> Proposal:
    """Runtime-and-order match versus the AI's pick for one file (decision 56)."""
    if ai.source != "ai":  # AI off, failed or skipped: the order match stands
        return prior
    renamed = _RENAMED in prior.reason
    same = ai.role == "episode" and (ai.season, ai.episode) == (prior.season, prior.episode)
    if same:
        conf = min(0.98, max(prior.confidence, ai.confidence, 0.9))
        reason = prior.reason.replace(". Several episode runs fit equally well: check the numbering",
                                      "")
        return prior.model_copy(update={
            "confidence": conf, "approved": not renamed,
            "status": "needs_review" if renamed else "ok",
            "reason": f"{reason}. The AI agrees: {ai.reason.removeprefix('AI: ')}"})
    ambiguous = prior.confidence <= 0.5
    if ai.role == "episode" and ai.confidence >= GREEN and ambiguous:
        return ai.model_copy(update={
            "approved": False, "status": "needs_review",
            "reason": f"{ai.reason}. Disc order suggested "
                      f"{naming.episode_code(prior.season, prior.episode)}"})
    picked = (naming.episode_code(ai.season, ai.episode) if ai.role == "episode"
              else f"not an episode (“{ai.title}”)")
    return prior.model_copy(update={
        "approved": False, "status": "needs_review",
        "reason": f"{prior.reason}. The AI suggested {picked} ({ai.confidence:.2f}): check it"})


def resolve_episode_claims(props: dict[str, Proposal]) -> int:
    """Two rows on one episode: the more confident keeps it, the other is flagged."""
    claims: dict[tuple[int, int], list[Proposal]] = {}
    for p in props.values():
        if p.role == "episode" and p.season is not None and p.episode is not None \
                and p.source != "manual" and not p.applied_name and not p.version_label:
            claims.setdefault((p.season, p.episode), []).append(p)
    flagged = 0
    for (season, ep), rows in claims.items():
        if len(rows) < 2:
            continue
        rows.sort(key=lambda p: -p.confidence)
        for loser in rows[1:]:
            loser.approved, loser.status = False, "needs_review"
            loser.reason += (f". {Path(rows[0].path).name} also matches "
                             f"{naming.episode_code(season, ep)}: pick one, or give a version label")
            flagged += 1
    return flagged


def finish_features(props: dict[str, Proposal], features: list[str], files: dict[str, MediaFile],
                    title: str) -> str:
    """After the AI looked at the feature-length titles: settle main rows and version labels."""
    mains = [props[p] for p in features if p in props and props[p].role == "main"]
    if not mains and features:
        longest = max(features, key=lambda p: _duration(files.get(p)))
        old = props.get(longest)
        props[longest] = Proposal(
            path=longest, role="main", title=title, confidence=0.5, source="rule",
            approved=False, status="needs_review",
            reason="The AI did not recognise any title as the movie; the longest was picked"
                   + (f". AI: {old.reason}" if old and old.reason else ""))
        return "No title was recognised as the movie; using the longest, flagged for review"
    if len(mains) >= 2:
        suggested = naming.suggest_version_labels([
            (p.path, _duration(files.get(p.path)),
             files[p.path].probe.display_aspect if p.path in files and files[p.path].probe else None)
            for p in mains])
        for p in mains:
            p.version_label = p.version_label or suggested.get(p.path)
            p.approved, p.status = False, "needs_review"
            p.reason += ". One of several versions of the movie: check the version label"
        return f"{len(mains)} versions of the movie found"
    return "The AI confirmed the movie" if mains else ""


def other_versions(free: dict[str, float], props: dict[str, Proposal], features: list[str]) -> None:
    """Without AI: flag the other feature-length titles as possible versions (decision 58)."""
    for path in features:
        p = props.get(path)
        if p is not None and p.role == "extra" and p.source == "manual":
            p.reason = ("Feature length: could be another version of the movie. Set Use as to "
                        "Main feature with a version label, or name it as an extra")


def _duration(f: MediaFile | None) -> float:
    return (f.probe.duration or 0.0) if f and f.probe else 0.0
