"""Step 2, Title: a movie or a TV show (section 3d), from TMDB (never auto-accepted) or by hand."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QRadioButton, QSpinBox, QVBoxLayout, QWidget,
)

from disc_extras_namer.core import matching
from disc_extras_namer.core.models import Movie
from disc_extras_namer.services import tmdb
from disc_extras_namer.ui.workers import run_in_background

ID_ROLE = Qt.ItemDataRole.UserRole + 1


def movie_hint(state) -> str:
    """Disc name, then rip folder name, then the common prefix of the file names."""
    s = state.session
    names = [Path(f.path).stem for f in s.files]
    for raw in ((s.disc.disc_name if s.disc else ""), state.staging.name,
                matching.common_prefix(names)):
        cleaned = matching.clean_hint(raw or "")
        if cleaned:
            return cleaned
    return ""


def runtime_warning(state) -> str:
    movie = state.session.movie
    if state.session.kind == "tv":
        return ""
    durations = {f.path: f.probe.duration for f in state.session.files if f.probe and f.probe.duration}
    _path, warning = matching.pick_main_feature(durations, movie.runtime_minutes if movie else None)
    return warning or ""


class MoviePage(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = None
        self._searched_for = None
        self.movie_radio = QRadioButton("Movie")
        self.tv_radio = QRadioButton("TV show or miniseries")
        self.kind_group = QButtonGroup(self)
        self.kind_group.addButton(self.movie_radio)
        self.kind_group.addButton(self.tv_radio)
        self.movie_radio.setChecked(True)
        self.tv_radio.toggled.connect(self._kind_toggled)
        kind_row = QHBoxLayout()
        kind_row.addWidget(QLabel("This disc is a"))
        kind_row.addWidget(self.movie_radio)
        kind_row.addWidget(self.tv_radio)
        kind_row.addStretch(1)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Movie title")
        self.query.returnPressed.connect(self.search)
        self.year = _year_box()
        search = QPushButton("Search TMDB")
        search.clicked.connect(self.search)
        row = QHBoxLayout()
        row.addWidget(self.query, 1)
        row.addWidget(QLabel("Year"))
        row.addWidget(self.year)
        row.addWidget(search)
        self.link = QLineEdit()
        self.link.setPlaceholderText("…or paste a TMDB link, e.g. https://www.themoviedb.org/tv/71365")
        self.link.returnPressed.connect(self.use_link)
        link_btn = QPushButton("Use link")
        link_btn.clicked.connect(self.use_link)
        link_row = QHBoxLayout()
        link_row.addWidget(self.link, 1)
        link_row.addWidget(link_btn)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.about = QLabel()
        self.about.setWordWrap(True)
        self.about.setStyleSheet("color:#444")
        self.about.setVisible(False)
        self.results = QListWidget()
        self.results.setIconSize(QSize(46, 69))
        self.results.setWordWrap(True)
        self.results.itemDoubleClicked.connect(lambda _i: self.use_selected())
        self.seasons_box = QGroupBox("Seasons on this disc (tick every season it holds)")
        self.seasons = QListWidget()
        self.seasons.setMaximumHeight(120)
        self.seasons.itemChanged.connect(self._seasons_changed)
        QVBoxLayout(self.seasons_box).addWidget(self.seasons)
        self.seasons_box.setVisible(False)
        self.use_btn = QPushButton("Use this movie")
        self.use_btn.clicked.connect(self.use_selected)
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        self.warning.setStyleSheet("color:#a60")
        manual = QGroupBox("Or enter the title by hand (no TMDB match, or TMDB unreachable)")
        self.manual_title = QLineEdit()
        self.manual_year = _year_box()
        use_manual = QPushButton("Use this title")
        use_manual.clicked.connect(self.use_manual)
        mrow = QHBoxLayout(manual)
        mrow.addWidget(self.manual_title, 1)
        mrow.addWidget(QLabel("Year"))
        mrow.addWidget(self.manual_year)
        mrow.addWidget(use_manual)
        layout = QVBoxLayout(self)
        layout.addLayout(kind_row)
        layout.addLayout(row)
        layout.addLayout(link_row)
        layout.addWidget(self.info)
        layout.addWidget(self.about)
        layout.addWidget(self.results, 1)
        layout.addWidget(self.use_btn)
        layout.addWidget(self.seasons_box)
        layout.addWidget(self.warning)
        layout.addWidget(manual)

    def bind(self, state) -> None:
        self.state = state
        self.results.clear()
        self.warning.setText("")
        self.link.clear()
        if state is None:
            self.about.setVisible(False)
            return
        self._show_kind(state.session.kind)
        movie = state.session.movie
        self._fill_seasons()
        self._show_about()
        if movie:
            self.query.setText(movie.title)
            self.year.setValue(movie.year or 0)
            self.info.setText(f"Current movie: {state.display_title()}. Search again to change it.")
            self.warning.setText(runtime_warning(state))
            return
        hint, year = matching.split_year(movie_hint(state))
        self.query.setText(hint)
        self.manual_title.setText(hint)
        self.year.setValue(year or 0)
        self.manual_year.setValue(year or 0)
        if state.ctx.tmdb() is None:
            self.info.setText("No TMDB token is set (Settings). Enter the title by hand below.")
        elif hint and self._searched_for != (state.id, hint):
            self._searched_for = (state.id, hint)
            self.search()

    def search(self) -> None:
        state = self.state
        client = state.ctx.tmdb() if state else None
        query = self.query.text().strip()
        if client is None or not query:
            self.info.setText("No TMDB token is set (Settings). Enter the title by hand below."
                              if client is None else "Type a title to search.")
            return
        year = self.year.value() or None
        self.info.setText(f"Searching TMDB for “{query}”…")
        self.results.clear()
        tv = state.session.kind == "tv"

        def done(results):
            if self.state is not state:
                return
            self._show_results(client, results, query)

        def failed(exc):
            if self.state is state:
                self.info.setText(f"TMDB search failed: {exc} Enter the title by hand below.")

        run_in_background(lambda _c: (client.search_tv if tv else client.search)(query, year),
                          done, failed)

    def _show_results(self, client, results, query) -> None:
        self.results.clear()
        if not results:
            self.info.setText("No results. Try a different title or enter it by hand below.")
            return
        self.info.setText(f"Pick the {self._noun()} this disc belongs to, then click "
                          f"“{self.use_btn.text()}”.")
        exact = tmdb.exact_match(results, query)
        for r in results[:20]:
            year = f" ({r.year})" if r.year else ""
            overview = (r.overview[:140] + "…") if len(r.overview) > 140 else r.overview
            item = QListWidgetItem(f"{r.title}{year}\n{overview}")
            item.setData(ID_ROLE, r.id)
            self.results.addItem(item)
            if r.poster_path:
                self._load_thumb(client, item, r.poster_path)
            if exact is r:
                self.results.setCurrentItem(item)
        if exact:
            self.info.setText("One exact title match is pre-selected. Check it, then click "
                              f"“{self.use_btn.text()}”.")

    def _load_thumb(self, client, item, poster_path) -> None:
        def done(path):
            try:
                item.setIcon(QIcon(QPixmap(str(path))))
            except RuntimeError:
                pass  # the list was cleared meanwhile
        run_in_background(lambda _c: client.image(poster_path, "w92"), done, lambda _e: None)

    def use_selected(self) -> None:
        item = self.results.currentItem()
        state = self.state
        client = state.ctx.tmdb() if state else None
        if item is None or client is None:
            return
        self.load_tmdb(item.data(ID_ROLE))

    def use_link(self) -> None:
        """Decision 54: a pasted TMDB address picks the exact title (and movie or TV)."""
        state = self.state
        if state is None:
            return
        found = tmdb.parse_tmdb_url(self.link.text())
        if found is None:
            self.info.setText("That is not a TMDB link. Copy the address of the movie's or show's "
                              "page on themoviedb.org.")
            return
        if state.ctx.tmdb() is None:
            self.info.setText("No TMDB token is set (Settings), so the link cannot be loaded.")
            return
        kind, tmdb_id = found
        if state.session.kind != kind:
            state.set_kind(kind)
            self._show_kind(kind)
        self.load_tmdb(tmdb_id)

    def load_tmdb(self, tmdb_id: int) -> None:
        state = self.state
        client = state.ctx.tmdb() if state else None
        if client is None:
            return
        self.info.setText(f"Loading {self._noun()} details…")
        tv = state.session.kind == "tv"
        seasons = sorted({0, *state.session.tv_seasons})

        def work(_ctx):
            movie = client.tv_details(tmdb_id, seasons) if tv else client.details(tmdb_id)
            poster = str(client.image(movie.poster_path, "w342")) if movie.poster_path else None
            return movie, poster

        def done(result):
            movie, poster = result
            state.set_movie(movie)
            state.session.candidates = [c for c in state.session.candidates if c.source != "tmdb"] + \
                tmdb.extra_candidates(movie)
            state.entry.poster_file = poster
            state.touch("all")
            self._prefetch_artwork(client, movie)
            if self.state is state:
                self.info.setText(f"Using {state.display_title()}.")
                self.warning.setText(runtime_warning(state))
                self._fill_seasons()
                self._show_about()

        def failed(exc):
            if self.state is state:
                self.info.setText(f"Could not load the {self._noun()} from TMDB: {exc}")

        run_in_background(work, done, failed)

    def _prefetch_artwork(self, client, movie: Movie) -> None:
        """Decision 10: download the originals now so Apply can work offline."""
        def work(_ctx):
            for path in (movie.poster_path, movie.backdrop_path, movie.logo_path):
                if path:
                    client.image(path, "original")
        run_in_background(work, None, lambda _e: None)

    def use_manual(self) -> None:
        title = self.manual_title.text().strip()
        if not self.state or not title:
            return
        self.state.set_movie(Movie(kind=self.state.session.kind, title=title,
                                   year=self.manual_year.value() or None))
        self.info.setText(f"Using the manual title {self.state.display_title()}.")
        self.warning.setText("")


    def on_changed(self, area: str) -> None:
        if area in ("movie", "all") and self.state is not None:
            self._show_kind(self.state.session.kind)
            self._fill_seasons()
            self._show_about()

    def _show_about(self) -> None:
        """Decision 55: the chosen title's TMDB description."""
        movie = self.state.session.movie if self.state else None
        text = movie.overview if movie else ""
        self.about.setText(f"About: {text}" if text else "")
        self.about.setVisible(bool(text))

    # --- movie or TV show (section 3d) ----------------------------------------------
    def _noun(self) -> str:
        return "show" if self.state and self.state.session.kind == "tv" else "movie"

    def _show_kind(self, kind: str) -> None:
        tv = kind == "tv"
        for radio, on in ((self.tv_radio, tv), (self.movie_radio, not tv)):
            radio.blockSignals(True)
            radio.setChecked(on)
            radio.blockSignals(False)
        self.query.setPlaceholderText("Show title" if tv else "Movie title")
        self.use_btn.setText("Use this show" if tv else "Use this movie")

    def _kind_toggled(self, tv: bool) -> None:
        state = self.state
        if state is None:
            return
        state.set_kind("tv" if tv else "movie")
        self._show_kind(state.session.kind)
        self._fill_seasons()
        self.results.clear()
        self.warning.setText("")
        if self.query.text().strip() and state.ctx.tmdb() is not None:
            self.search()

    def _fill_seasons(self) -> None:
        """One checkable row per season of the chosen show; specials are always considered."""
        state = self.state
        movie = state.session.movie if state else None
        tv = bool(state and state.session.kind == "tv")
        self.seasons_box.setVisible(tv)
        numbers = [s.number for s in movie.seasons if s.number != 0] if movie else []
        chosen = state.session.tv_seasons if state else []
        rows = []
        for n in sorted(set(numbers) | set(chosen if not numbers else [])):
            season = next((s for s in (movie.seasons if movie else []) if s.number == n), None)
            label = f"Season {n}"
            if season and season.name and season.name != label:
                label += f": {season.name}"
            if season and season.episode_count:
                label += f" ({season.episode_count} episodes)"
            rows.append((n, label, n in chosen))
        current = [(self.seasons.item(i).data(ID_ROLE), self.seasons.item(i).text(),
                    self.seasons.item(i).checkState() == Qt.CheckState.Checked)
                   for i in range(self.seasons.count())]
        if rows == current:
            return  # also keeps the list intact while its own itemChanged signal runs
        self.seasons.blockSignals(True)
        self.seasons.clear()
        for n, label, checked in rows:
            item = QListWidgetItem(label)
            item.setData(ID_ROLE, n)
            item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            self.seasons.addItem(item)
        self.seasons.blockSignals(False)

    def checked_seasons(self) -> list[int]:
        return [self.seasons.item(i).data(ID_ROLE) for i in range(self.seasons.count())
                if self.seasons.item(i).checkState() == Qt.CheckState.Checked]

    def _seasons_changed(self, _item=None) -> None:
        state = self.state
        if state is None:
            return
        chosen = self.checked_seasons()
        if not chosen:
            return
        state.set_tv_seasons(chosen)
        movie, client = state.session.movie, state.ctx.tmdb()
        if not movie or not movie.tmdb_id or client is None:
            return
        missing = [s.number for s in movie.seasons if s.number in chosen and not s.episodes]
        if not missing:
            return

        def work(_ctx):
            return {n: client.season(movie.tmdb_id, n, movie.runtime_minutes) for n in missing}

        def done(found):
            for season in movie.seasons:
                if season.number in found:
                    season.episodes = found[season.number]
            state.touch("movie")

        def failed(exc):
            if self.state is state:
                self.info.setText(f"Could not load the season's episodes from TMDB: {exc}")

        run_in_background(work, done, failed)


def _year_box() -> QSpinBox:
    box = QSpinBox()
    box.setRange(0, 2100)
    box.setSpecialValueText("—")
    return box
