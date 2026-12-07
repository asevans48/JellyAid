import json
from pathlib import Path

import httpx
import pytest

from disc_extras_namer.services import tmdb
from tests.fakes.media import TINY_JPEG

FIX = Path(__file__).parents[1] / "fixtures" / "tmdb"


def load(name):
    return json.loads((FIX / name).read_text())


class Server:
    """MockTransport handler with a request log and scripted responses."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.script: list[httpx.Response] = []
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("down", request=request)
        if self.script:
            return self.script.pop(0)
        url = request.url
        if url.host == "image.tmdb.org":
            return httpx.Response(200, content=TINY_JPEG)
        if url.path == "/3/search/movie":
            if url.params.get("year") == "1900":
                return httpx.Response(200, json={"results": []})
            return httpx.Response(200, json=load("search_alien.json"))
        if url.path == "/3/movie/348":
            return httpx.Response(200, json=load("details_348.json"))
        tv = {"/3/search/tv": "search_tv_bsg.json", "/3/tv/71365": "tv_71365.json",
              "/3/tv/71365/season/1": "tv_71365_season_1.json",
              "/3/tv/71365/season/0": "tv_71365_season_0.json"}
        if url.path in tv:
            return httpx.Response(200, json=load(tv[url.path]))
        if url.path == "/3/configuration":
            return httpx.Response(200, json={})
        return httpx.Response(404, json={})


@pytest.fixture
def server():
    return Server()


@pytest.fixture
def clock():
    return {"t": 1_000_000.0}


def client(server, tmp_path, clock, sleeps=None):
    return tmdb.TmdbClient("tok-123456", transport=httpx.MockTransport(server), cache_dir=tmp_path,
                           now=lambda: clock["t"],
                           sleep=(sleeps.append if sleeps is not None else lambda s: None))


def test_search_sends_bearer_and_params(server, tmp_path, clock):
    results = client(server, tmp_path, clock).search("Alien", 1979)
    req = server.requests[0]
    assert req.headers["Authorization"] == "Bearer tok-123456"
    assert req.url.params["query"] == "Alien" and req.url.params["year"] == "1979"
    assert req.url.params["include_adult"] == "false" and req.url.params["language"] == "en-US"
    assert [(r.id, r.year) for r in results] == [(348, 1979), (8077, 1992), (999001, None)]


def test_year_fallback(server, tmp_path, clock):
    results = client(server, tmp_path, clock).search("Alien", 1900)
    assert len(server.requests) == 2 and "year" not in server.requests[1].url.params
    assert results[0].title == "Alien"


def test_second_call_makes_no_requests(server, tmp_path, clock):
    c = client(server, tmp_path, clock)
    c.search("Alien")
    c.details(348)
    c.image("/vfrQk5IPloGg1v9Rzbh2Eg3VGyM.jpg", "w342")
    before = len(server.requests)
    again = client(server, tmp_path, clock)  # a new session
    again.search("Alien")
    again.details(348)
    again.image("/vfrQk5IPloGg1v9Rzbh2Eg3VGyM.jpg", "w342")
    assert len(server.requests) == before == 3


def test_cache_expires_after_30_days_but_stale_served_when_down(server, tmp_path, clock):
    c = client(server, tmp_path, clock)
    c.search("Alien")
    clock["t"] += 31 * 24 * 3600
    c.search("Alien")
    assert len(server.requests) == 2  # refetched
    clock["t"] += 31 * 24 * 3600
    server.down = True
    assert c.search("Alien")[0].id == 348  # stale entry served


def test_unreachable_without_cache_raises(server, tmp_path, clock):
    server.down = True
    with pytest.raises(tmdb.TmdbUnavailable):
        client(server, tmp_path, clock).search("Alien")


def test_429_honours_retry_after(server, tmp_path, clock):
    sleeps = []
    server.script = [httpx.Response(429, headers={"Retry-After": "3"})]
    results = client(server, tmp_path, clock, sleeps).search("Alien")
    assert sleeps == [3.0] and results


def test_401_mapped(server, tmp_path, clock):
    server.script = [httpx.Response(401, json={})]
    with pytest.raises(tmdb.TmdbAuthError):
        client(server, tmp_path, clock).search("Alien")
    server.script = [httpx.Response(401, json={})]
    assert client(server, tmp_path, clock).test_connection().startswith("Unauthorized")
    assert client(server, tmp_path, clock).test_connection() == "OK"


def test_details_reduced_to_movie(server, tmp_path, clock):
    m = client(server, tmp_path, clock).details(348)
    assert (m.tmdb_id, m.title, m.year, m.runtime_minutes) == (348, "Alien", 1979, 117)
    assert m.poster_path == "/vfrQk5IPloGg1v9Rzbh2Eg3VGyM.jpg"
    assert m.logo_path == "/logo_en_best.png"  # best-voted English PNG
    params = server.requests[0].url.params
    assert params["append_to_response"] == "images,videos,release_dates"
    assert params["include_image_language"] == "en,null"


def test_extra_candidates_filtered_with_hints(server, tmp_path, clock):
    m = client(server, tmp_path, clock).details(348)
    cands = tmdb.extra_candidates(m)
    assert [(c.title, c.category_hint) for c in cands] == [
        ("Theatrical Trailer", "trailers"), ("Teaser", "trailers"),
        ("The Beast Within", "featurettes"), ("On Set With Ridley", "behind the scenes"),
        ("Chestburster", "clips"), ("Gag Reel", "other")]
    assert all(c.source == "tmdb" and c.runtime_seconds is None for c in cands)


def test_image_sizes_cached_separately(server, tmp_path, clock):
    c = client(server, tmp_path, clock)
    small = c.image("/p.jpg", "w342")
    original = c.image("/p.jpg", "original")
    assert small != original and original.read_bytes() == TINY_JPEG
    assert server.requests[1].url.path == "/t/p/original/p.jpg"
    assert c.cached_image("/p.jpg", "original") == original


def test_exact_match_preselect():
    r = [tmdb.SearchResult(1, "Alien", 1979, "", None), tmdb.SearchResult(2, "Alien³", 1992, "", None)]
    assert tmdb.exact_match(r, "alien").id == 1
    assert tmdb.exact_match(r, "Aliens") is None
    dup = r + [tmdb.SearchResult(3, "Alien", 2030, "", None)]
    assert tmdb.exact_match(dup, "Alien") is None


def test_no_token():
    with pytest.raises(tmdb.TmdbAuthError):
        tmdb.TmdbClient("")


def test_tv_search_details_seasons_and_specials(server, tmp_path, clock):
    c = client(server, tmp_path, clock)
    results = c.search_tv("Battlestar Galactica", 2003)
    assert [(r.id, r.year) for r in results] == [(71365, 2003), (1972, 2004)]
    assert server.requests[0].url.params["first_air_date_year"] == "2003"
    show = c.tv_details(71365, seasons=[0, 1])
    assert show.kind == "tv" and show.title == "Battlestar Galactica" and show.year == 2003
    assert [(e.number, e.name, e.runtime_minutes) for e in show.episodes([1])] == [
        (1, "Part 1", 95), (2, "Part 2", 90)]
    specials = tmdb.special_candidates(show)
    assert specials[0].title == "The Lowdown" and specials[0].runtime_seconds == 1200
    assert specials[0].source == "special" and (specials[0].season, specials[0].episode) == (0, 1)
    assert specials[9].runtime_seconds is None  # no runtime on TMDB


def test_tv_details_only_fetches_requested_seasons(server, tmp_path, clock):
    c = client(server, tmp_path, clock)
    show = c.tv_details(71365, seasons=[1])
    assert [s.number for s in show.seasons] == [0, 1]
    assert show.seasons[0].episodes == [] and show.seasons[0].episode_count == 12
    assert not any("/season/0" in str(r.url) for r in server.requests)


def test_missing_season_is_empty(server, tmp_path, clock):
    assert client(server, tmp_path, clock).season(71365, 7) == []


def test_episode_descriptions_and_air_dates(server, tmp_path, clock):
    show = client(server, tmp_path, clock).tv_details(71365, seasons=[1])
    first = show.episode(1, 1)
    assert first.overview.endswith("part one.") and first.air_date == "2003-12-08"
    assert show.episode(1, 9) is None
    assert show.tmdb_url == "https://www.themoviedb.org/tv/71365"


def test_parse_tmdb_links():
    p = tmdb.parse_tmdb_url
    assert p("https://www.themoviedb.org/tv/71365-battlestar-galactica?language=en-US") == ("tv", 71365)
    assert p("https://www.themoviedb.org/tv/71365/season/1") == ("tv", 71365)
    assert p("themoviedb.org/movie/348-alien") == ("movie", 348)
    assert p("tv/71365") == ("tv", 71365) and p(" movie:348") == ("movie", 348)
    assert p("https://www.imdb.com/title/tt0078748/") is None and p("Alien 1979") is None
    from disc_extras_namer.core.models import Movie
    assert Movie(title="Alien", tmdb_id=348).tmdb_url == "https://www.themoviedb.org/movie/348"
    assert Movie(title="Alien").tmdb_url is None
