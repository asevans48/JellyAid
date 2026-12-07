"""Jellyfin .nfo metadata files: titles and descriptions the user edited (section 3f, decision 60).

Only text is built here; library.apply_plan writes it like any other new file, never over an
existing one.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from xml.sax.saxutils import escape

from disc_extras_namer.core.models import PlanItem

HEADER = '<?xml version="1.0" encoding="utf-8" standalone="yes"?>'
WRITE_STATES = ("new", "renamed", "already_present")  # a file already there may still lack one


@dataclass
class Info:
    title: str
    overview: str = ""
    year: int | None = None
    tmdb_id: int | None = None
    season: int | None = None
    episode: int | None = None
    episode_end: int | None = None
    aired: str = ""


def _tag(name: str, value) -> str:
    return f"  <{name}>{escape(str(value))}</{name}>"


def _document(root: str, lines: list[str]) -> str:
    return "\n".join([HEADER, f"<{root}>", *lines, f"</{root}>", ""])


def movie_nfo(info: Info) -> str:
    lines = [_tag("title", info.title)]
    if info.overview:
        lines.append(_tag("plot", info.overview))
    if info.year:
        lines.append(_tag("year", info.year))
    if info.tmdb_id:
        lines += [_tag("tmdbid", info.tmdb_id),
                  f'  <uniqueid type="tmdb" default="true">{info.tmdb_id}</uniqueid>']
    return _document("movie", lines)


def tvshow_nfo(info: Info) -> str:
    return movie_nfo(info).replace("<movie>", "<tvshow>").replace("</movie>", "</tvshow>")


def episode_nfo(info: Info) -> str:
    lines = [_tag("title", info.title)]
    if info.season is not None:
        lines.append(_tag("season", info.season))
    if info.episode is not None:
        lines.append(_tag("episode", info.episode))
    if info.overview:
        lines.append(_tag("plot", info.overview))
    if info.aired:
        lines.append(_tag("aired", info.aired))
    return _document("episodedetails", lines)


def plan_items(items: list[PlanItem], movie_dir: str, existing: dict[str, int],
               texts: dict[str, str], root_nfo: tuple[str, str] | None = None) -> list[PlanItem]:
    """An .nfo beside every main feature and episode in texts (keyed by proposal path), plus
    root_nfo (name, text), e.g. tvshow.nfo, in the title folder. Existing ones are kept."""
    out: list[PlanItem] = []
    taken = {i.destination.casefold() for i in items}

    def add(dest: str, text: str, path: str | None) -> None:
        if dest.casefold() in taken:
            return
        taken.add(dest.casefold())
        rel = dest[len(movie_dir):].lstrip("/\\").replace("\\", "/").casefold()
        there = rel in existing
        out.append(PlanItem(source="", destination=dest, kind="metadata",
                            size=len(text.encode("utf-8")), content=text, proposal_path=None,
                            state="already_present" if there else "new",
                            note="An .nfo is already there (kept)" if there else
                            ("Metadata for " + os.path.basename(path) if path else "Metadata")))

    if root_nfo:
        add(os.path.join(movie_dir, root_nfo[0]), root_nfo[1], None)
    for item in items:
        if item.kind not in ("main", "episode") or item.state not in WRITE_STATES:
            continue
        text = texts.get(item.proposal_path or "")
        if text is not None:
            add(os.path.splitext(item.destination)[0] + ".nfo", text, item.source)
    return out
