"""Shared pydantic models used by every layer."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

CATEGORIES: tuple[str, ...] = (
    "behind the scenes", "deleted scenes", "interviews", "scenes", "samples", "shorts",
    "featurettes", "clips", "other", "extras", "trailers",
)
Category = Literal[CATEGORIES]  # type: ignore[valid-type]

VIDEO_EXTENSIONS = (".mkv", ".m2ts", ".vob")
SESSION_FILE_NAME = "disc-extras-session.json"
PROCESSED_DIR = "_processed"

Role = Literal["main", "extra", "episode", "skip"]
Source = Literal["runtime", "ai", "tmdb", "manual", "rule"]
Status = Literal["ok", "needs_ai", "needs_review", "ai_failed"]


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Candidate(BaseModel):
    id: str = Field(default_factory=new_id)
    title: str
    runtime_seconds: float | None = None
    precision: Literal["s", "min"] = "s"
    source: Literal["pasted", "tmdb", "special", "episode", "feature"] = "pasted"
    category_hint: str | None = None
    season: int | None = None  # TMDB specials (source "special") are Season 0 episodes
    episode: int | None = None
    overview: str = ""  # TMDB description, shown to the AI for episodes and the movie itself


class ProbeInfo(BaseModel):
    duration: float | None = None
    width: int | None = None
    height: int | None = None
    sar: str | None = None
    video_codec: str | None = None
    audio_count: int = 0
    audio_languages: list[str] = []
    subtitle_count: int = 0
    chapter_count: int = 0
    chapter_starts: list[float] = []

    @property
    def display_aspect(self) -> float | None:
        if not self.width or not self.height:
            return None
        num, den = 1.0, 1.0
        if self.sar and ":" in self.sar:
            a, b = self.sar.split(":", 1)
            try:
                num, den = float(a), float(b)
            except ValueError:
                pass
            if num <= 0 or den <= 0:
                num, den = 1.0, 1.0
        return self.width * num / den / self.height


class MediaFile(BaseModel):
    path: str
    size: int
    mtime: float
    probe: ProbeInfo | None = None
    makemkv_title: int | None = None
    thumbs: list[str] = []


class Proposal(BaseModel):
    path: str
    role: Role = "extra"
    category: Category | None = None  # type: ignore[valid-type]
    title: str = ""
    confidence: float = 0.0
    source: Source = "manual"
    reason: str = ""
    candidate_id: str | None = None
    status: Status = "ok"
    approved: bool = False
    version_label: str | None = None
    series_order: int | None = None
    applied_name: str | None = None
    season: int | None = None  # episodes (section 3d)
    episode: int | None = None
    episode_end: int | None = None  # last episode when one file holds several
    split_chapters: list[int] = []  # proposed split: 1-based chapter numbers that start a piece
    split_from: str | None = None  # this file was cut from another one
    # mapping window (section 3f); for a TV extra, season puts it under that season's folder
    target_folder: str | None = None  # folder relative to the title folder, "" = the title folder
    target_name: str | None = None  # file name without extension
    description: str = ""  # edited description; empty means TMDB's


class TmdbVideo(BaseModel):
    name: str
    type: str


class Episode(BaseModel):
    season: int
    number: int
    name: str = ""
    runtime_minutes: int | None = None
    overview: str = ""
    air_date: str = ""


class TvSeason(BaseModel):
    number: int
    name: str = ""
    episode_count: int = 0
    air_date: str = ""
    episodes: list[Episode] = []


class Movie(BaseModel):
    """A movie, or with kind "tv" a show (section 3d)."""
    kind: Literal["movie", "tv"] = "movie"
    tmdb_id: int | None = None
    title: str
    original_title: str | None = None
    year: int | None = None
    runtime_minutes: int | None = None
    overview: str = ""
    poster_path: str | None = None
    backdrop_path: str | None = None
    logo_path: str | None = None
    videos: list[TmdbVideo] = []
    seasons: list[TvSeason] = []

    @property
    def tmdb_url(self) -> str | None:
        if not self.tmdb_id:
            return None
        return f"https://www.themoviedb.org/{'tv' if self.kind == 'tv' else 'movie'}/{self.tmdb_id}"

    def episode(self, season: int, number: int) -> Episode | None:
        return next((e for s in self.seasons if s.number == season for e in s.episodes
                     if e.number == number), None)

    def episodes(self, seasons: list[int]) -> list[Episode]:
        return [e for s in self.seasons if s.number in seasons for e in s.episodes]


class AiResult(BaseModel):
    candidate_index: int | None
    title: str = Field(min_length=1, max_length=120)
    category: Category  # type: ignore[valid-type]
    confidence: float
    reason: str = Field(max_length=200)
    season: int | None = None  # TV: the season an extra belongs to; None = the whole show


class PlanItem(BaseModel):
    source: str
    destination: str
    kind: Literal["main", "extra", "episode", "artwork", "metadata"]
    size: int
    state: Literal["new", "already_present", "renamed", "conflict"] = "new"
    note: str = ""
    proposal_path: str | None = None
    content: str | None = None  # metadata (.nfo): text written instead of copying source


class ActivityEntry(BaseModel):
    time: str = Field(default_factory=now_iso)
    kind: str
    message: str


class RunRecord(BaseModel):
    id: str = Field(default_factory=new_id)
    time: str = Field(default_factory=now_iso)
    kind: Literal["apply", "undo"]
    mode: Literal["copy", "move"] = "copy"
    files: int = 0
    undo_log: str | None = None
    undone: bool = False


class DiscScan(BaseModel):
    """What a disc scan recorded on the movie (decision 34)."""
    drive: str
    volume_label: str = ""
    disc_name: str = ""
    reader: str = ""
    titles: list[dict] = []


class Session(BaseModel):
    schema_version: int = 1
    movie: Movie | None = None
    title_override: str | None = None
    year_override: int | None = None
    destination_root: str = ""
    extras_text: str = ""
    candidates: list[Candidate] = []
    files: list[MediaFile] = []
    proposals: dict[str, Proposal] = {}
    activity: list[ActivityEntry] = []
    runs: list[RunRecord] = []
    disc: DiscScan | None = None
    drive: str | None = None
    step: int = 0
    kind: Literal["movie", "tv"] = "movie"
    tv_seasons: list[int] = [1]
    tv_seasons_source: Literal["name", "ai", "user"] = "name"  # who chose tv_seasons
    overview_override: str | None = None
    folder_override: str | None = None  # title folder name typed in the mapping window

    def effective_overview(self) -> str:
        if self.overview_override is not None:
            return self.overview_override
        return self.movie.overview if self.movie else ""

    def effective_title(self) -> str:
        if self.title_override:
            return self.title_override
        return self.movie.title if self.movie else ""

    def effective_year(self) -> int | None:
        if self.year_override is not None:
            return self.year_override
        return self.movie.year if self.movie else None

    def log(self, kind: str, message: str) -> None:
        self.activity.append(ActivityEntry(kind=kind, message=message))


class ProjectEntry(BaseModel):
    id: str = Field(default_factory=new_id)
    staging_folder: str
    destination_root: str = ""
    display_title: str = ""
    year: int | None = None
    poster_file: str | None = None
    status: str = "New"
    last_activity: str = Field(default_factory=now_iso)
