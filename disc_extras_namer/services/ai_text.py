"""Prompt text, JSON cleanup and series-grouping validation for ai.py (no HTTP here)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, ValidationError

from disc_extras_namer.core.models import Candidate
from disc_extras_namer.utils.text import format_duration

TRANSCRIPT_CAP = 4000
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


def cap_transcript(parts: list[str]) -> str:
    return " ".join(p.strip() for p in parts if p and p.strip())[:TRANSCRIPT_CAP]


def candidate_lines(candidates: list[Candidate]) -> list[str]:
    lines = []
    for i, c in enumerate(candidates, start=1):
        rt = format_duration(c.runtime_seconds) if c.runtime_seconds else "runtime unknown"
        if c.precision == "min" and c.runtime_seconds:
            rt = f"about {int(c.runtime_seconds // 60)} min"
        src = {"tmdb": " [from TMDB]", "special": " [TMDB special]"}.get(c.source, "")
        lines.append(f"{i}. {c.title} ({rt}){src}")
    return lines


def identify_text(ctx: IdentifyContext) -> str:
    movie = f"{ctx.movie_title} ({ctx.year})" if ctx.year else ctx.movie_title
    langs = ", ".join(ctx.audio_languages) if ctx.audio_languages else "none"
    transcript = ctx.transcript.strip() or "(no speech transcript)"
    cands = candidate_lines(ctx.candidates) or ["(no candidate list)"]
    return "\n".join([
        f"Movie: {movie}",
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
