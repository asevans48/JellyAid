"""TMDB client: search, details, images, with a 30-day URL-keyed cache and polite limits."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode

import httpx

from disc_extras_namer.core.models import Candidate, Episode, Movie, TmdbVideo, TvSeason
from disc_extras_namer.utils import atomic, paths
from disc_extras_namer.utils.text import normalise

log = logging.getLogger(__name__)

API = "https://api.themoviedb.org/3"
IMAGES = "https://image.tmdb.org/t/p/"
MAX_AGE = 30 * 24 * 3600
NOTICE = "This product uses the TMDB API but is not endorsed or certified by TMDB."
VIDEO_CATEGORIES = {
    "Trailer": "trailers", "Teaser": "trailers", "Featurette": "featurettes",
    "Behind the Scenes": "behind the scenes", "Clip": "clips", "Bloopers": "other",
}


class TmdbError(RuntimeError):
    pass


class TmdbAuthError(TmdbError):
    pass


class TmdbUnavailable(TmdbError):
    pass


@dataclass
class SearchResult:
    id: int
    title: str
    year: int | None
    overview: str
    poster_path: str | None


def _year(date: str | None) -> int | None:
    try:
        return int((date or "")[:4])
    except ValueError:
        return None


class TmdbClient:
    def __init__(self, token: str, language: str = "en-US", region: str = "US",
                 transport: httpx.BaseTransport | None = None, cache_dir: Path | None = None,
                 now: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
                 max_age: float = MAX_AGE) -> None:
        if not token:
            raise TmdbAuthError("No TMDB token is set. Add one in Settings > TMDB, or type the title "
                                "by hand.")
        self.language, self.region = language, region
        self.cache = cache_dir or paths.cache_dir("tmdb")
        self.now, self.sleep, self.max_age = now, sleep, max_age
        self._sem = threading.BoundedSemaphore(4)
        self._http = httpx.Client(
            transport=transport, timeout=httpx.Timeout(20.0),
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
        self.requests = 0

    def close(self) -> None:
        self._http.close()

    # --- HTTP and cache -----------------------------------------------------

    def _fetch(self, url: str) -> httpx.Response:
        for attempt in range(4):
            with self._sem:
                self.requests += 1
                try:
                    resp = self._http.get(url)
                except httpx.HTTPError as exc:
                    raise TmdbUnavailable(f"TMDB is unreachable ({type(exc).__name__}). Check the internet "
                                          "connection, or type the title by hand.") from exc
            if resp.status_code == 429 and attempt < 3:
                wait = _retry_after(resp.headers.get("Retry-After"))
                log.info("TMDB rate limit; waiting %.1f s", wait)
                self.sleep(wait)
                continue
            if resp.status_code in (401, 403):
                raise TmdbAuthError("TMDB rejected the token (unauthorized). Check it in Settings > "
                                    "TMDB.")
            if resp.status_code == 404:
                raise TmdbError("TMDB has no such item.")
            if resp.status_code >= 400:
                raise TmdbUnavailable(f"TMDB returned HTTP {resp.status_code}. Try again in a minute, "
                                      "or type the title by hand.")
            return resp
        raise TmdbUnavailable("TMDB kept rate-limiting the request. Try again in a minute.")

    def _cache_file(self, url: str, kind: str, ext: str = ".json") -> Path:
        key = hashlib.sha256(url.encode()).hexdigest()
        return self.cache / kind / f"{key}{ext}"

    def _fresh(self, path: Path) -> bool:
        return path.exists() and self.now() - path.stat().st_mtime < self.max_age

    def get_json(self, path: str, params: dict) -> dict:
        query = urlencode(sorted((k, v) for k, v in params.items() if v is not None))
        url = f"{API}{path}?{query}" if query else f"{API}{path}"
        cached = self._cache_file(url, "json")
        if self._fresh(cached):
            return json.loads(cached.read_text(encoding="utf-8"))
        try:
            data = self._fetch(url).json()
        except TmdbUnavailable:
            if cached.exists():
                log.info("TMDB unreachable; serving a stale cache entry for %s", path)
                return json.loads(cached.read_text(encoding="utf-8"))
            raise
        atomic.write_json(cached, data)
        os.utime(cached, (self.now(), self.now()))
        return data

    # --- API ----------------------------------------------------------------

    def search(self, query: str, year: int | None = None) -> list[SearchResult]:
        params = {"query": query, "language": self.language, "include_adult": "false",
                  "region": self.region}
        data = self.get_json("/search/movie", {**params, "year": year})
        if year and not data.get("results"):
            data = self.get_json("/search/movie", params)
        return [SearchResult(id=r["id"], title=r.get("title") or r.get("original_title") or "",
                             year=_year(r.get("release_date")), overview=r.get("overview") or "",
                             poster_path=r.get("poster_path"))
                for r in data.get("results") or []]

    def details(self, tmdb_id: int) -> Movie:
        d = self.get_json(f"/movie/{tmdb_id}", {
            "append_to_response": "images,videos,release_dates",
            "include_image_language": "en,null", "language": self.language})
        videos = [TmdbVideo(name=v.get("name", ""), type=v.get("type", ""))
                  for v in (d.get("videos") or {}).get("results") or [] if v.get("name")]
        return Movie(tmdb_id=d["id"], title=d.get("title") or "", original_title=d.get("original_title"),
                     year=_year(d.get("release_date")), runtime_minutes=d.get("runtime") or None,
                     overview=d.get("overview") or "", poster_path=d.get("poster_path"),
                     backdrop_path=d.get("backdrop_path"), logo_path=best_logo(d), videos=videos)

    # --- TV (section 3d) -------------------------------------------------------

    def search_tv(self, query: str, year: int | None = None) -> list[SearchResult]:
        params = {"query": query, "language": self.language, "include_adult": "false"}
        data = self.get_json("/search/tv", {**params, "first_air_date_year": year})
        if year and not data.get("results"):
            data = self.get_json("/search/tv", params)
        return [SearchResult(id=r["id"], title=r.get("name") or r.get("original_name") or "",
                             year=_year(r.get("first_air_date")), overview=r.get("overview") or "",
                             poster_path=r.get("poster_path"))
                for r in data.get("results") or []]

    def tv_details(self, tmdb_id: int, seasons: list[int] | None = None) -> Movie:
        """The show, with episode lists for the given seasons (all seasons when None)."""
        d = self.get_json(f"/tv/{tmdb_id}", {"append_to_response": "images,videos",
                                              "include_image_language": "en,null",
                                              "language": self.language})
        videos = [TmdbVideo(name=v.get("name", ""), type=v.get("type", ""))
                  for v in (d.get("videos") or {}).get("results") or [] if v.get("name")]
        run_times = [r for r in d.get("episode_run_time") or [] if r]
        out = []
        for s in d.get("seasons") or []:
            number = s.get("season_number")
            if number is None:
                continue
            season = TvSeason(number=number, name=s.get("name") or f"Season {number}",
                              episode_count=s.get("episode_count") or 0,
                              air_date=s.get("air_date") or "")
            if seasons is None or number in seasons:
                season.episodes = self.season(tmdb_id, number, run_times[0] if run_times else None)
            out.append(season)
        return Movie(kind="tv", tmdb_id=d["id"], title=d.get("name") or "",
                     original_title=d.get("original_name"), year=_year(d.get("first_air_date")),
                     runtime_minutes=run_times[0] if run_times else None,
                     overview=d.get("overview") or "", poster_path=d.get("poster_path"),
                     backdrop_path=d.get("backdrop_path"), logo_path=best_logo(d), videos=videos,
                     seasons=out)

    def season(self, tmdb_id: int, number: int, default_runtime: int | None = None) -> list[Episode]:
        try:
            d = self.get_json(f"/tv/{tmdb_id}/season/{number}", {"language": self.language})
        except TmdbError as exc:
            if isinstance(exc, (TmdbAuthError, TmdbUnavailable)):
                raise
            return []  # 404: TMDB lists the season but has no episode data
        return [Episode(season=number, number=e["episode_number"], name=e.get("name") or "",
                        runtime_minutes=e.get("runtime") or default_runtime,
                        overview=e.get("overview") or "", air_date=e.get("air_date") or "")
                for e in d.get("episodes") or [] if e.get("episode_number") is not None]

    def image(self, file_path: str, size: str = "w342") -> Path:
        url = f"{IMAGES}{size}{file_path}"
        cached = self._cache_file(url, "img", Path(file_path).suffix or ".jpg")
        if self._fresh(cached):
            return cached
        try:
            resp = self._fetch(url)
        except TmdbUnavailable:
            if cached.exists():
                return cached
            raise
        cached.parent.mkdir(parents=True, exist_ok=True)
        tmp = cached.with_suffix(cached.suffix + ".part")
        tmp.write_bytes(resp.content)
        os.replace(tmp, cached)
        return cached

    def cached_image(self, file_path: str, size: str) -> Path | None:
        return cached_image(file_path, size, self.cache)

    def test_connection(self) -> str:
        try:
            self._fetch(f"{API}/configuration")
            return "OK"
        except TmdbAuthError:
            return "Unauthorized: check the API Read Access Token"
        except TmdbError as exc:
            return f"Unreachable: {exc}"


def cached_image(file_path: str, size: str, cache_dir: Path | None = None) -> Path | None:
    """A previously downloaded image, without needing a token or the network."""
    url = f"{IMAGES}{size}{file_path}"
    key = hashlib.sha256(url.encode()).hexdigest()
    path = (cache_dir or paths.cache_dir("tmdb")) / "img" / f"{key}{Path(file_path).suffix or '.jpg'}"
    return path if path.exists() else None


def _retry_after(value: str | None) -> float:
    try:
        return min(30.0, max(0.5, float(value)))
    except (TypeError, ValueError):
        return 2.0


def best_logo(details: dict) -> str | None:
    logos = [lg for lg in (details.get("images") or {}).get("logos") or []
             if str(lg.get("file_path", "")).lower().endswith(".png")
             and lg.get("iso_639_1") in ("en", None)]
    if not logos:
        return None
    return max(logos, key=lambda lg: lg.get("vote_average") or 0)["file_path"]


def extra_candidates(movie: Movie) -> list[Candidate]:
    out = []
    for v in movie.videos:
        if v.type in VIDEO_CATEGORIES:
            out.append(Candidate(id=f"tmdb-{normalise(v.name).replace(' ', '-')}-{len(out)}",
                                 title=v.name, source="tmdb", category_hint=VIDEO_CATEGORIES[v.type]))
    return out


_URL = re.compile(r"(?:themoviedb\.org/|^\s*)(movie|tv)[/:](\d+)", re.IGNORECASE)


def parse_tmdb_url(text: str) -> tuple[str, int] | None:
    """'https://www.themoviedb.org/tv/71365-battlestar-galactica' -> ('tv', 71365).

    Also takes 'themoviedb.org/movie/348', 'tv/71365' and 'movie:348'. None when not a TMDB link.
    """
    m = _URL.search(text or "")
    if not m:
        return None
    return ("tv" if m.group(1).lower() == "tv" else "movie"), int(m.group(2))


def special_candidates(show: Movie) -> list[Candidate]:
    """Season 0 episodes as extra candidates (decision 51): matched ones go to Season 00."""
    out = []
    for e in show.episodes([0]):
        out.append(Candidate(id=f"special-{e.number}", title=e.name or f"Special {e.number}",
                             runtime_seconds=e.runtime_minutes * 60 if e.runtime_minutes else None,
                             precision="min", source="special", season=0, episode=e.number))
    return out


def exact_match(results: list[SearchResult], hint: str) -> SearchResult | None:
    """The only result whose title equals the cleaned hint, for pre-selection only."""
    hits = [r for r in results if normalise(r.title) == normalise(hint)]
    return hits[0] if len(hits) == 1 else None
