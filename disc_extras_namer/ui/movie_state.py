"""AppContext (shared services) and MovieState (one movie's session plus live job status)."""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from disc_extras_namer.core import config, naming, session as session_io
from disc_extras_namer.core.models import Movie, ProjectEntry, Session
from disc_extras_namer.core.project import Registry, summarize_status
from disc_extras_namer.services import ai, tmdb
from disc_extras_namer.discs.disc import DriveLocks
from disc_extras_namer.utils.proc import DEFAULT_RUNNER
from disc_extras_namer.workflow import disc_read, transfer

log = logging.getLogger(__name__)


class AppContext(QObject):
    """Settings, registry and service clients shared by every movie."""

    settings_changed = Signal()
    status_message = Signal(str)

    def __init__(self, registry: Registry, settings: config.Settings, runner=DEFAULT_RUNNER) -> None:
        super().__init__()
        self.registry = registry
        self.settings = settings
        self.runner = runner
        self.ai_disabled_for_session = False
        self._tmdb: tuple[tuple, tmdb.TmdbClient] | None = None
        self._ai: tuple[tuple, ai.AiClient] | None = None
        self.jobs = None  # set by main window (workflow.jobs.JobQueue)
        self.ai_transport = None  # tests inject httpx transports here
        self.tmdb_transport = None
        self.disc_readers: dict = {}  # name -> DiscReader; filled by refresh_disc_readers
        self.drive_locks = DriveLocks()
        self.drive_provider = None  # tests inject a fake optical-drive list here

    def refresh_disc_readers(self, find=None, caps=None) -> dict:
        kwargs = {"find": find} if find else {}
        self.disc_readers = disc_read.available_readers(self.settings, self.runner, caps=caps,
                                                        **kwargs)
        return self.disc_readers

    def save_settings(self, settings: config.Settings) -> None:
        self.settings = settings
        config.save_settings(settings)
        self._tmdb = self._ai = None
        self.ai_disabled_for_session = False
        self.settings_changed.emit()

    def tmdb(self) -> tmdb.TmdbClient | None:
        token = config.get_secret(config.TMDB_TOKEN)
        if not token:
            return None
        key = (token, self.settings.tmdb_language, self.settings.tmdb_region)
        if self._tmdb is None or self._tmdb[0] != key:
            self._tmdb = (key, tmdb.TmdbClient(token, self.settings.tmdb_language,
                                               self.settings.tmdb_region,
                                               transport=self.tmdb_transport))
        return self._tmdb[1]

    def ai(self) -> ai.AiClient | None:
        s = self.settings
        if not s.ai_enabled or self.ai_disabled_for_session:
            return None
        api_key = config.get_secret(config.AI_KEY)
        key = (s.ai_base_url, api_key, s.vision_model, s.transcribe_model, s.max_tokens,
               s.send_enable_thinking)
        if self._ai is None or self._ai[0] != key:
            self._ai = (key, ai.AiClient(s.ai_base_url, api_key, s.vision_model,
                                         s.transcribe_model, s.max_tokens, s.send_enable_thinking,
                                         transport=self.ai_transport))
        return self._ai[1]

    def prompt(self) -> tuple[int, str]:
        return config.load_prompt()


class MovieState(QObject):
    """One project movie. Background jobs update this object, never widgets (decision 21)."""

    changed = Signal(str)  # area: files, movie, candidates, proposals, job, title, all

    def __init__(self, ctx: AppContext, entry: ProjectEntry, session: Session) -> None:
        super().__init__()
        self.ctx, self.entry, self.session = ctx, entry, session
        self.job_status: str | None = None
        self.job_progress: tuple[int, int] = (0, 0)
        self.file_status: dict[str, str] = {}
        self.analyze_warning: str | None = None
        self.disposed = False
        self.session_fallback = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self.save_now)
        if not session.destination_root:
            session.destination_root = entry.destination_root

    @property
    def id(self) -> str:
        return self.entry.id

    @property
    def staging(self) -> Path:
        return Path(self.entry.staging_folder)

    def destination_root(self) -> str:
        return self.session.destination_root or self.ctx.settings.library_root

    def touch(self, area: str = "all") -> None:
        self.changed.emit(area)
        if not self.disposed:
            self._timer.start()

    def dispose(self) -> None:
        """Stop all saving: the movie left the project (its folder may be gone)."""
        self.disposed = True
        self._timer.stop()

    def save_now(self) -> None:
        self._timer.stop()
        if self.disposed:
            return
        try:
            _path, self.session_fallback = session_io.save_session(self.session, self.staging)
        except OSError as exc:
            log.error("Could not save the session for %s: %s", self.entry.staging_folder, exc)
            self.ctx.status_message.emit(f"Could not save the session: {exc}")
            return
        if self.session_fallback:
            self.ctx.status_message.emit(
                "The staging folder is read-only; the session is saved under app data instead.")
        if self.ctx.registry.get(self.id):
            self.ctx.registry.update(self.id, display_title=self.display_title(),
                                     year=self.session.effective_year(),
                                     status=self.status(), poster_file=self.entry.poster_file)

    def status(self) -> str:
        return summarize_status(self.session, self.job_status)

    def display_title(self) -> str:
        return self.session.effective_title() or self.staging.name

    def folder_name(self) -> str:
        """The library folder; an existing one for this title is reused as it is (decision 46)."""
        if self.session.effective_title():
            return transfer.folder_name(self.session, self.ctx.settings, self.destination_root())
        return naming.movie_folder_name(self.staging.name, None, None, False)

    def set_job(self, status: str | None, done: int = 0, total: int = 0) -> None:
        self.job_status, self.job_progress = status, (done, total)
        self.changed.emit("job")
        if self.ctx.registry.get(self.id):
            self.ctx.registry.update(self.id, status=self.status())

    def set_movie(self, movie: Movie | None) -> None:
        """Changing the movie clears everything derived from it (spec, TMDB step 4)."""
        old = self.session.movie
        same = bool(old and movie and old.tmdb_id and old.tmdb_id == movie.tmdb_id
                    and old.kind == movie.kind)  # movie and TV ids are separate number spaces
        self.session.movie = movie
        if not same:
            self.session.title_override = None
            self.session.year_override = None
            self.session.candidates = [c for c in self.session.candidates if c.source != "tmdb"]
            if self.session.proposals:
                self.session.proposals = {}
                self.session.log("movie", "Movie changed; proposals cleared, run Analyze again")
            self.entry.poster_file = None
        if movie:
            label = f"{movie.title} ({movie.year})" if movie.year else movie.title
            self.session.log("movie", f"Movie set to {label}" +
                             (f" [tmdbid-{movie.tmdb_id}]" if movie.tmdb_id else " (manual)"))
        self.touch("all")

    def set_kind(self, kind: str) -> None:
        """Movie or TV show (section 3d). Switching clears the title and moves the destination
        to the other library folder when it was the default one."""
        s, settings = self.session, self.ctx.settings
        if s.kind == kind:
            return
        roots = {"movie": settings.library_root, "tv": settings.tv_library_root}
        if roots[kind] and (not s.destination_root or s.destination_root == roots[s.kind]):
            s.destination_root = roots[kind]
            self.entry.destination_root = roots[kind]
            if self.ctx.registry.get(self.id):
                self.ctx.registry.update(self.id, destination_root=roots[kind])
        s.kind = kind
        if s.movie and s.movie.kind != kind:
            self.set_movie(None)
        if kind == "tv":
            guess = naming.guess_season(s.disc.disc_name if s.disc else "",
                                        s.disc.volume_label if s.disc else "", self.staging.name)
            s.tv_seasons, s.tv_seasons_source = [guess or 1], "name"
        s.log("movie", "Switched to TV show" if kind == "tv" else "Switched to movie")
        self.touch("movie")

    def set_tv_seasons(self, seasons: list[int], source: str = "user") -> None:
        """The user's choice (decision 63): Analyze's AI guess no longer replaces it."""
        if sorted(seasons) == sorted(self.session.tv_seasons) and \
                self.session.tv_seasons_source == source:
            return
        self.session.tv_seasons = sorted(seasons)
        self.session.tv_seasons_source = source
        self.session.log("movie", "Seasons on this disc: " +
                         ", ".join(str(n) for n in self.session.tv_seasons))
        self.touch("movie")

    def set_project(self, title: str, year: int | None, overview: str,
                    seasons: list[int] | None = None) -> None:
        """The project card's Edit dialog (decision 64)."""
        s = self.session
        if s.movie is None:
            self.set_movie(Movie(kind=s.kind, title=title, year=year))
        elif (title, year) != (s.effective_title(), s.effective_year()):
            self.set_title_override(title, year)
        movie_text = s.movie.overview if s.movie else ""
        new = None if overview == movie_text else overview
        if new != s.overview_override:
            s.overview_override = new
            s.log("title", "Description edited" if new is not None else
                  "Description reset to TMDB's")
        if seasons and s.kind == "tv" and sorted(seasons) != sorted(s.tv_seasons):
            self.set_tv_seasons(seasons)
        self.touch("movie")

    def set_title_override(self, title: str | None, year: int | None) -> None:
        """Decision 24: only paths are recomputed."""
        movie = self.session.movie
        self.session.title_override = title if title and (not movie or title != movie.title) else None
        self.session.year_override = year if (not movie or year != movie.year) else None
        self.session.log("title", f"Title set to {self.display_title()}")
        self.touch("title")
