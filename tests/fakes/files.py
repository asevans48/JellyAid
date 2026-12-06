"""Fake rip folders and tree snapshots."""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

from disc_extras_namer.core.models import MediaFile, ProbeInfo


@dataclass
class FakeTitle:
    name: str
    duration: float
    size: int = 1000
    width: int = 720
    height: int = 480
    sar: str = "32:27"
    audio_languages: list[str] = field(default_factory=lambda: ["eng"])
    chapters: int = 1
    sparse: bool = False


def make_fake_rip(folder: Path, titles: list[FakeTitle]) -> list[MediaFile]:
    """Create small (or sparse) files and the MediaFile records with matching probe data."""
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for t in titles:
        path = folder / t.name
        with open(path, "wb") as fh:
            if t.sparse:
                fh.truncate(t.size)
            else:
                fh.write(_content(t.name, t.size))
        st = path.stat()
        out.append(MediaFile(
            path=str(path), size=st.st_size, mtime=st.st_mtime,
            probe=ProbeInfo(duration=t.duration, width=t.width, height=t.height, sar=t.sar,
                            video_codec="h264", audio_count=len(t.audio_languages),
                            audio_languages=t.audio_languages, chapter_count=t.chapters)))
    return out


def ffprobe_json(t: FakeTitle) -> dict:
    """Canned ffprobe -of json output for a FakeTitle."""
    streams = [{"index": 0, "codec_type": "video", "codec_name": "h264", "width": t.width,
                "height": t.height, "sample_aspect_ratio": t.sar}]
    for i, lang in enumerate(t.audio_languages, start=1):
        streams.append({"index": i, "codec_type": "audio", "codec_name": "ac3",
                        "tags": {"language": lang}})
    chapters = [{"id": i, "start_time": str(i * 60.0)} for i in range(t.chapters)]
    return {"streams": streams, "chapters": chapters,
            "format": {"duration": f"{t.duration:.6f}", "size": str(t.size)}}


def _content(name: str, size: int) -> bytes:
    seed = hashlib.sha256(name.encode()).digest()
    return (seed * (size // len(seed) + 1))[:size]


def snapshot(root: Path) -> dict[str, str]:
    """Relative path -> sha256 of contents ('<dir>' for folders). Used for 'unchanged' asserts."""
    out: dict[str, str] = {}
    if not root.exists():
        return out
    for dirpath, dirs, files in os.walk(root):
        for d in dirs:
            out[Path(dirpath, d).relative_to(root).as_posix() + "/"] = "<dir>"
        for f in files:
            p = Path(dirpath, f)
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def write(path: Path, data: bytes | str = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path
