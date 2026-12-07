"""Review step table: one row per file with the proposal, final library name and approval."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor

from disc_extras_namer.core import naming
from disc_extras_namer.utils.text import format_duration, natural_key
from disc_extras_namer.workflow import transfer, tv

COLS = ("Frames", "File", "Runtime", "Use as", "Category / Episode", "Title", "Version", "Library name",
        "Confidence", "Source", "Reason", "Approve")
(C_FRAMES, C_FILE, C_RUNTIME, C_ROLE, C_CAT, C_TITLE, C_VERSION, C_NAME, C_CONF, C_SOURCE,
 C_REASON, C_APPROVE) = range(len(COLS))
ROLE_LABELS = {"main": "Main feature", "extra": "Extra", "episode": "Episode", "skip": "Excluded"}
ROLE_KEYS = {v: k for k, v in ROLE_LABELS.items()}
THUMBS_ROLE = Qt.ItemDataRole.UserRole + 10
GREEN, AMBER, RED = QColor("#cdeccd"), QColor("#fbe3b3"), QColor("#f6c4c4")


def confidence_color(value: float) -> QColor:
    return GREEN if value >= 0.8 else AMBER if value >= 0.5 else RED


def episode_label(p) -> str:
    if p.season is None or p.episode is None:
        return f"S{p.season:02d}E?? (type e.g. S01E03)" if p.season is not None else "S??E??"
    return naming.episode_code(p.season, p.episode, p.episode_end)


def needs_review(p) -> bool:
    return p.role != "skip" and (not p.approved or p.status in ("needs_review", "ai_failed"))


class ReviewTableModel(QAbstractTableModel):
    edited = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = None
        self.only_review = False
        self.rows: list[str] = []
        self.names: dict[str, str] = {}

    def bind(self, state) -> None:
        self.state = state
        self.refresh()

    def refresh(self) -> None:
        self.beginResetModel()
        self.rows, self.names = [], {}
        if self.state is not None:
            s = self.state.session
            files = sorted((f.path for f in s.files if f.path in s.proposals), key=natural_key)
            self.rows = [p for p in files if not self.only_review or needs_review(s.proposals[p])]
            self._compute_names()
        self.endResetModel()

    def _compute_names(self) -> None:
        s = self.state.session
        root = self.state.destination_root() or "Library"
        plan = transfer.build(s, self.state.ctx.settings, root)
        movie_dir = Path(plan.movie_dir)
        for item in plan.items:
            if item.proposal_path:
                rel = Path(item.destination).relative_to(movie_dir).as_posix()
                note = {"already_present": " (already in library)", "renamed": " (renamed)",
                        "conflict": " (CONFLICT)"}.get(item.state, "")
                self.names[item.proposal_path] = rel + note

    def episode_overview(self, p) -> str | None:
        """Decision 55: TMDB's description of the episode(s), as the title's tooltip."""
        show = self.state.session.movie
        if not show or p.season is None or p.episode is None:
            return None
        parts = []
        for n in range(p.episode, (p.episode_end or p.episode) + 1):
            e = show.episode(p.season, n)
            if e and (e.overview or e.name):
                head = f"{naming.episode_code(p.season, n)} {e.name}".strip()
                date = f" ({e.air_date})" if e.air_date else ""
                parts.append(f"{head}{date}\n{e.overview}".strip())
        return "\n\n".join(parts) or None

    def prop(self, row: int):
        return self.state.session.proposals[self.rows[row]]

    def file(self, row: int):
        path = self.rows[row]
        return next((f for f in self.state.session.files if f.path == path), None)

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(COLS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return COLS[section]
        return None

    def flags(self, index):
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if not index.isValid():
            return base
        p = self.prop(index.row())
        col = index.column()
        if col == C_ROLE or (col in (C_CAT, C_TITLE) and p.role in ("extra", "episode")) or \
                (col == C_VERSION and p.role in ("main", "episode")):
            base |= Qt.ItemFlag.ItemIsEditable
        if col == C_APPROVE and p.role != "skip":
            base |= Qt.ItemFlag.ItemIsUserCheckable
        return base

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        p, f, col = self.prop(index.row()), self.file(index.row()), index.column()
        if role == THUMBS_ROLE:
            return f.thumbs if f else []
        if role == Qt.ItemDataRole.CheckStateRole and col == C_APPROVE and p.role != "skip":
            return Qt.CheckState.Checked if p.approved else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.BackgroundRole and col == C_CONF and p.role != "skip":
            return confidence_color(p.confidence)
        if role == Qt.ItemDataRole.ForegroundRole and p.role == "skip":
            return QColor("#888")
        if role == Qt.ItemDataRole.ToolTipRole:
            if col == C_TITLE and p.role == "episode":
                return self.episode_overview(p)
            return {C_REASON: p.reason, C_FILE: p.path, C_NAME: self.names.get(p.path)}.get(col)
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return None
        duration = f.probe.duration if f and f.probe else None
        return {
            C_FILE: Path(p.path).name,
            C_RUNTIME: format_duration(duration),
            C_ROLE: ROLE_LABELS[p.role],
            C_CAT: episode_label(p) if p.role == "episode" else
            (p.category or "" if p.role == "extra" else ""),
            C_TITLE: p.title if p.role in ("extra", "episode") else
            (self.state.display_title() if p.role == "main" else ""),
            C_VERSION: p.version_label or "" if p.role in ("main", "episode") else "",
            C_NAME: self.names.get(p.path, "" if p.role == "skip" else "(not approved)"),
            C_CONF: f"{p.confidence:.2f}" if p.role != "skip" else "",
            C_SOURCE: {"rule": "rules"}.get(p.source, p.source),
            C_REASON: p.reason,
        }.get(col)

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole) -> bool:
        if not index.isValid():
            return False
        p, col = self.prop(index.row()), index.column()
        if role == Qt.ItemDataRole.CheckStateRole and col == C_APPROVE:
            p.approved = Qt.CheckState(value) == Qt.CheckState.Checked
        elif role == Qt.ItemDataRole.EditRole and col == C_ROLE:
            new = ROLE_KEYS.get(str(value), p.role)
            if new == p.role:
                return False
            p.role, p.source = new, "manual"
            if new == "extra" and not p.category:
                p.category = "extras"
            if new == "episode" and p.season is None:
                seasons = self.state.session.tv_seasons
                p.season = seasons[0] if seasons else 1
            if new == "skip":
                p.approved = False
            if new == "main":
                self._suggest_versions()
        elif role == Qt.ItemDataRole.EditRole and col == C_CAT and p.role == "episode":
            code = naming.parse_episode_code(str(value))
            if code is None:
                return False
            (p.season, p.episode, p.episode_end), p.source = code, "manual"
            tv.suggest_episode_versions(self.state.session)
        elif role == Qt.ItemDataRole.EditRole and col == C_CAT:
            p.category, p.source = str(value), "manual"
        elif role == Qt.ItemDataRole.EditRole and col == C_TITLE:
            text = str(value).strip()
            if not text:
                return False
            p.title, p.source = text, "manual"
        elif role == Qt.ItemDataRole.EditRole and col == C_VERSION:
            p.version_label = naming.clean_version_label(str(value)) or None
        else:
            return False
        if role == Qt.ItemDataRole.EditRole and p.status == "needs_review":
            p.status = "ok"
        self.edited.emit()
        return True

    def _suggest_versions(self) -> None:
        """Decision 26: suggest labels once there are two or more main files."""
        s = self.state.session
        mains = [p for p in s.proposals.values() if p.role == "main"]
        if len(mains) < 2:
            return
        files = {f.path: f for f in s.files}
        durations = {p.path: (files[p.path].probe.duration or 0) if p.path in files and
                     files[p.path].probe else 0 for p in mains}
        shortest = min(durations.values())
        for p in mains:
            if not p.version_label:
                probe = files[p.path].probe if p.path in files else None
                p.version_label = naming.suggest_version_label(
                    probe.display_aspect if probe else None, durations[p.path] - shortest)

    def move_in_series(self, row: int, delta: int) -> bool:
        """Reorder within a series (same category and title) by swapping series_order."""
        s = self.state.session
        p = self.prop(row)
        group = sorted((q for q in s.proposals.values() if q.role == "extra" and
                        q.category == p.category and naming.name_key(q.title) == naming.name_key(p.title)),
                       key=lambda q: (q.series_order if q.series_order is not None else 10**6,
                                      natural_key(q.path)))
        i = group.index(p)
        j = i + delta
        if not 0 <= j < len(group):
            return False
        group[i], group[j] = group[j], group[i]
        for order, q in enumerate(group):
            q.series_order = order
        self.edited.emit()
        return True
