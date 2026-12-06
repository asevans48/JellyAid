"""Parse a pasted extras list (DVDCompare, Blu-ray.com) into candidates."""
from __future__ import annotations

import re

from disc_extras_namer.core.models import Candidate

_BULLET = re.compile(
    r"^\s*(?:[-*•·◦▪►>+–—]+|\(?\d{1,3}[.):]|\(?[a-zA-Z][.)](?=\s))\s*"
)
_OPEN, _CLOSE = r"[\(\[]\s*", r"\s*[\)\]]"
_SEP = r"(?:\s*[-–—,:]\s*|\s+)"
# Ordered: the first pattern that matches the end of the line wins.
_RUNTIMES: list[tuple[re.Pattern, str]] = [
    # (1:12:44) (7:05) [12:30]
    (re.compile(_OPEN + r"(\d{1,2}):(\d{2})(?::(\d{2}))?" + r"(?:\s*(?:min|mins)\.?)?" + _CLOSE + r"\s*$"),
     "clock"),
    # - 7:05  /  7:05 at the end without brackets
    (re.compile(r"(?:\s*[-–—,]\s*|\s+)(\d{1,2}):(\d{2})(?::(\d{2}))?\s*$"), "clock"),
    # 1h 12m  /  (1 hr 12 min)
    (re.compile(_SEP + r"[\(\[]?\s*(\d+)\s*h(?:ours?|rs?)?\.?\s*(\d+)\s*m(?:in(?:ute)?s?)?\.?\s*[\)\]]?\s*$",
                re.IGNORECASE), "hm"),
    # 12m 30s  /  (12 min 30 sec)
    (re.compile(_SEP + r"[\(\[]?\s*(\d+)\s*m(?:in(?:ute)?s?)?\.?\s*(\d+)\s*s(?:ec(?:ond)?s?)?\.?\s*[\)\]]?\s*$",
                re.IGNORECASE), "ms"),
    # - 2 min  /  12 mins  /  (2 minutes)  /  (2m)
    (re.compile(_SEP + r"[\(\[]?\s*(\d+)\s*(?:m|min|mins|minutes?)\.?\s*[\)\]]?\s*$", re.IGNORECASE),
     "min"),
]
_TRAILING = re.compile(r"[\s\-–—:,;|]+$")
_QUOTES = "\"'“”‘’"


def parse_line(line: str) -> Candidate | None:
    text = line.strip()
    if not text:
        return None
    text = _BULLET.sub("", text, count=1).strip()
    if not text or (text.endswith(":") and len(text) > 1):
        return None
    runtime, precision = None, "s"
    for pattern, kind in _RUNTIMES:
        m = pattern.search(text)
        if not m:
            continue
        runtime, precision = _to_seconds(m, kind)
        text = text[: m.start()]
        break
    title = _TRAILING.sub("", text).strip().strip(_QUOTES).strip()
    if not title:
        return None
    return Candidate(title=title, runtime_seconds=runtime, precision=precision, source="pasted")


def _to_seconds(m: re.Match, kind: str) -> tuple[float, str]:
    g = [int(x) if x is not None else None for x in m.groups()]
    if kind == "clock":
        a, b, c = g
        return float(a * 3600 + b * 60 + c if c is not None else a * 60 + b), "s"
    if kind == "hm":
        return float(g[0] * 3600 + g[1] * 60), "min"
    if kind == "ms":
        return float(g[0] * 60 + g[1]), "s"
    return float(g[0] * 60), "min"


def parse_extras(text: str) -> list[Candidate]:
    out: list[Candidate] = []
    for line in text.splitlines():
        candidate = parse_line(line)
        if candidate is not None:
            out.append(candidate)
    return out
