"""Prompt text, JSON cleanup and series-grouping validation for ai.py (no HTTP here)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, ValidationError

from disc_extras_namer.core.models import Candidate
from disc_extras_namer.utils.text import format_duration

TRANSCRIPT_CAP = 4000
OVERVIEW_CAP = 200  # per episode; shortened further for long seasons
REFERENCE_CAP = 6000  # all episode overviews together
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)

SERIES_PROMPT = """You tidy the names of bonus features ripped from one movie disc.

You receive a JSON list of extras that were each identified separately: id, proposed title,
category, runtime in seconds and the reason given. Some are parts of one series, for example
several "making of a scene" pieces, and came back with similar but not identical titles.

Group the extras that clearly belong to the same series. For each group give the ids and one
shared base title, 2 to 6 words in Title Case, without a number or "Part"; numbering is added
later. Only group extras in the same category. Leave out anything that is not part of a series.
Do not include the movie title unless it is part of the feature's own name.

Respond with JSON only: {"groups": [{"file_ids": ["..."], "base_title": "..."}]}"""


SEASON_PROMPT = """You work out which seasons of a TV show one disc holds.

You receive JSON: the show; the disc's name and volume label and the folder it was ripped into,
any of which may be empty or unhelpful; the ripped files with their runtimes in minutes; the
show's seasons with their episode counts, typical episode runtime and first air year; and the
season a simple name rule guessed, if any.

Evidence, strongest first: a season named in the disc name, label or folder ("S2", "Season Two",
"Series 3", "Disc 2 of Season 1"); the number of episode-length files compared with each season's
episode count; a complete-series or collection disc name.

Answer with the season numbers (never 0) the episode files belong to, usually just one. A disc
of only bonus material belongs to the season its name gives, or to season 1 when nothing says.
reason: at most 20 words naming the evidence.

Respond with JSON only: {"seasons": [1], "reason": "..."}"""


class AiError(RuntimeError):
    pass


class AiValidationError(AiError):
    pass


@dataclass
class IdentifyContext:
    movie_title: str
    year: int | None
    runtime_seconds: float | None
    chapter_count: int = 0
    audio_languages: list[str] = field(default_factory=list)
    transcript: str = ""
    candidates: list[Candidate] = field(default_factory=list)
    kind: str = "movie"  # or "tv"
    overview: str = ""  # TMDB description of the movie or show
    seasons: list[int] = field(default_factory=list)  # TV: the seasons on this disc


def cap_transcript(parts: list[str]) -> str:
    return " ".join(p.strip() for p in parts if p and p.strip())[:TRANSCRIPT_CAP]


def shorten(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut.rstrip(",.;:") + "…"


def candidate_lines(candidates: list[Candidate]) -> list[str]:
    """Numbered list for the AI. Episodes and the movie itself carry their TMDB description."""
    described = [c for c in candidates if c.overview and c.source in ("episode", "special", "feature")]
    cap = OVERVIEW_CAP if not described else max(60, min(OVERVIEW_CAP, REFERENCE_CAP // len(described)))
    lines = []
    for i, c in enumerate(candidates, start=1):
        rt = format_duration(c.runtime_seconds) if c.runtime_seconds else "runtime unknown"
        if c.precision == "min" and c.runtime_seconds:
            rt = f"about {int(c.runtime_seconds // 60)} min"
        src = {"tmdb": " [from TMDB]", "special": " [TMDB special]", "episode": " [TMDB episode]",
               "feature": " [the movie]"}.get(c.source, "")
        code = ""
        if c.source in ("episode", "special") and c.season is not None and c.episode is not None:
            code = f"S{c.season:02d}E{c.episode:02d} "
        line = f"{i}. {code}{c.title} ({rt}){src}"
        if c.overview and c.source in ("episode", "special", "feature"):
            line += f": {shorten(c.overview, cap if c.source != 'feature' else 400)}"
        lines.append(line)
    return lines


def identify_text(ctx: IdentifyContext) -> str:
    movie = f"{ctx.movie_title} ({ctx.year})" if ctx.year else ctx.movie_title
    heading = "TV show" if ctx.kind == "tv" else "Movie"
    about = [f"About it: {shorten(ctx.overview, 500)}"] if ctx.overview else []
    if ctx.kind == "tv" and ctx.seasons:
        about.append("Seasons on this disc: " + ", ".join(str(n) for n in ctx.seasons))
    langs = ", ".join(ctx.audio_languages) if ctx.audio_languages else "none"
    transcript = ctx.transcript.strip() or "(no speech transcript)"
    cands = candidate_lines(ctx.candidates) or ["(no candidate list)"]
    return "\n".join([
        f"{heading}: {movie}", *about,
        f"This file: runtime {format_duration(ctx.runtime_seconds)}, "
        f"{ctx.chapter_count} chapters, audio languages: {langs}",
        "Transcript:", transcript[:TRANSCRIPT_CAP], "",
        "Candidates:", *cands,
    ])


def load_json_object(text: str):
    """Parse a JSON object from model output: strips code fences and stray text around it."""
    raw = (text or "").strip()
    fence = _FENCE.search(raw)
    if fence:
        raw = fence.group(1).strip()
    try:
        data = json.loads(raw)
    except ValueError:
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end <= start:
            raise _validation("The reply is not JSON.")
        try:
            data = json.loads(raw[start:end + 1])
        except ValueError as exc:
            raise _validation(f"The reply is not valid JSON ({exc.msg}).")
    if not isinstance(data, dict):
        raise _validation("The reply must be a JSON object.")
    return data


def short_errors(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(x) for x in e['loc']) or 'reply'}: {e['msg']}"
                     for e in exc.errors()[:5])


def _validation(msg: str) -> Exception:
    return AiValidationError(msg)


class _Group(BaseModel):
    file_ids: list[str]
    base_title: str = Field(min_length=1, max_length=120)


class _Groups(BaseModel):
    groups: list[_Group]


@dataclass
class SeriesGroup:
    file_ids: list[str]
    base_title: str


def series_schema() -> dict:
    return {
        "type": "object",
        "properties": {"groups": {"type": "array", "items": {
            "type": "object",
            "properties": {"file_ids": {"type": "array", "items": {"type": "string"}},
                           "base_title": {"type": "string", "minLength": 1, "maxLength": 120}},
            "required": ["file_ids", "base_title"], "additionalProperties": False}}},
        "required": ["groups"], "additionalProperties": False,
    }


def parse_series(text: str, known_ids: set[str]) -> list[SeriesGroup]:
    data = load_json_object(text)
    try:
        parsed = _Groups.model_validate(data)
    except ValidationError as exc:
        raise _validation(short_errors(exc))
    out, used = [], set()
    for g in parsed.groups:
        ids = [i for i in dict.fromkeys(str(x) for x in g.file_ids) if i in known_ids and i not in used]
        title = re.sub(r"\s+(?:part\s*)?\d+$", "", g.base_title.strip(), flags=re.IGNORECASE)
        if len(ids) >= 2 and title:
            out.append(SeriesGroup(ids, title))
            used.update(ids)
    return out


@dataclass
class SeasonGuess:
    seasons: list[int]
    reason: str = ""


class _Seasons(BaseModel):
    seasons: list[int]
    reason: str = ""


def season_schema() -> dict:
    return {
        "type": "object",
        "properties": {"seasons": {"type": "array", "items": {"type": "integer"}},
                       "reason": {"type": "string", "maxLength": 200}},
        "required": ["seasons", "reason"], "additionalProperties": False,
    }


def parse_seasons(text: str, valid: set[int]) -> SeasonGuess:
    """Only seasons the show has; an answer with none of them is a validation error (retried)."""
    try:
        parsed = _Seasons.model_validate(load_json_object(text))
    except ValidationError as exc:
        raise _validation(short_errors(exc))
    seasons = sorted({n for n in parsed.seasons if n in valid and n != 0})
    if not seasons:
        raise _validation(f"seasons must list at least one of {sorted(valid)}.")
    return SeasonGuess(seasons, parsed.reason.strip()[:200])
