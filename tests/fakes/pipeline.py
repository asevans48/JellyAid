"""Helpers to run the Analyze pipeline on fakes."""
from __future__ import annotations

from pathlib import Path

from disc_extras_namer.core.extras_parser import parse_extras
from disc_extras_namer.core.models import Movie, Session
from disc_extras_namer.services import ai
from disc_extras_namer.workflow.pipeline import PipelineDeps
from tests.fakes.files import FakeTitle, ffprobe_json, make_fake_rip
from tests.fakes.runner import FakeRunner


def fake_session(folder: Path, titles: list[FakeTitle], extras: str = "", probed: bool = False,
                 movie: Movie | None = None) -> tuple[Session, FakeRunner]:
    files = make_fake_rip(folder, titles)
    runner = FakeRunner()
    for t in titles:
        runner.on_probe(t.name, ffprobe_json(t))
    if not probed:
        for f in files:
            f.probe = None
    session = Session(movie=movie or Movie(tmdb_id=348, title="Alien", year=1979, runtime_minutes=117),
                      files=files, extras_text=extras, candidates=parse_extras(extras))
    return session, runner


def deps_for(tmp: Path, runner, fake_ai=None, **kw) -> PipelineDeps:
    client = None
    if fake_ai is not None:
        client = ai.AiClient("http://ai.local/v1", "key", transport=fake_ai.transport(),
                             sleep=lambda s: None, backoff=())
    return PipelineDeps(runner=runner, ai=client, prompt=(2, "SYSTEM"), cache_dir=tmp / "ai-cache",
                        thumbs_dir=tmp / "thumbs", temp_dir=tmp / "work", **kw)
