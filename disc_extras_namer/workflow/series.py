"""Decision 41: one text-only AI call groups similar extras under a shared base title."""
from __future__ import annotations

import hashlib
import json
import logging
import threading

from disc_extras_namer.core.models import Proposal, Session
from disc_extras_namer.services import ai as ai_mod
from disc_extras_namer.utils import atomic

log = logging.getLogger(__name__)


def consolidate(s: Session, props: dict[str, Proposal], deps, result,
                cancel: threading.Event) -> None:
    """Rename groups to a shared base title. Skipped quietly when AI is off or fails."""
    loose = [p for p in props.values()
             if p.role == "extra" and not p.applied_name and p.source != "manual"
             and (p.candidate_id is None or p.status == "needs_review")]
    if len(loose) < 2 or deps.ai is None:
        return
    durations = {f.path: (f.probe.duration if f.probe else None) for f in s.files}
    ids = {f"f{i}": p for i, p in enumerate(sorted(loose, key=lambda p: p.path), start=1)}
    items = [{"id": k, "title": p.title, "category": p.category,
              "runtime_seconds": round(durations.get(p.path) or 0), "reason": p.reason}
             for k, p in ids.items()]
    key = hashlib.sha256(json.dumps([items, deps.vision_model]).encode()).hexdigest()
    cache_file = deps.cache_dir / f"series-{key}.json"
    cached = atomic.read_json(cache_file)
    try:
        if cached is not None:
            groups = [(g["file_ids"], g["base_title"]) for g in cached]
        else:
            found = deps.ai.group_series(items, cancel)
            groups = [(g.file_ids, g.base_title) for g in found]
            atomic.write_json(cache_file, [{"file_ids": i, "base_title": t} for i, t in groups])
            result.ai_calls += 1
    except ai_mod.AiError as exc:
        log.info("Series grouping skipped: %s", exc)
        return
    applied = 0
    for file_ids, base in groups:
        members = [ids[i] for i in file_ids if i in ids]
        if len(members) < 2 or len({m.category for m in members}) != 1:
            continue
        for m in members:
            m.title = base
            if "part of a series" not in m.reason:
                m.reason = (m.reason + "; " if m.reason else "") + "part of a series"
        applied += 1
    if applied:
        result.log.append(("analyze", f"Grouped {applied} series of similar extras"))
