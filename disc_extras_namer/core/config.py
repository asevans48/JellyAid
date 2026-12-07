"""Settings, secrets (keyring) and the editable system prompt."""
from __future__ import annotations

import hashlib
import logging
import re
from importlib import resources
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from disc_extras_namer.utils import atomic, paths
from disc_extras_namer.utils.logging_setup import register_secret

log = logging.getLogger(__name__)

KEYRING_SERVICE = "DiscExtrasNamer"
AI_KEY = "ai_api_key"
TMDB_TOKEN = "tmdb_token"
SECRET_NAMES = (AI_KEY, TMDB_TOKEN)


class Settings(BaseModel):
    ai_base_url: str = "http://10.0.0.50:4000/v1"
    vision_model: str = "vision"
    transcribe_model: str = "transcribe"
    send_enable_thinking: bool = False
    max_tokens: int = 600
    ai_enabled: bool = True
    tmdb_language: str = "en-US"
    tmdb_region: str = "US"
    makemkv_path: str = ""
    min_title_seconds: int = 30
    library_root: str = ""
    tv_library_root: str = ""  # section 3d
    mkvmerge_path: str = ""
    transfer_mode: Literal["copy", "move"] = "copy"
    tolerance_seconds: float = 3.0
    tolerance_percent: float = 2.0
    save_artwork: bool = True
    save_backdrop: bool = False
    save_logo: bool = False
    add_tmdb_id: bool = True
    write_nfo: bool = True  # section 3f: Jellyfin .nfo files with titles and descriptions
    disc_reader: Literal["auto", "makemkv", "builtin", "ask"] = "auto"


def load_settings(path: Path | None = None) -> Settings:
    path = path or paths.config_file()
    data = atomic.read_json(path, default=None)
    if not data:
        return Settings()
    try:
        return Settings.model_validate(data)
    except ValidationError as exc:
        log.warning("config.json invalid, using defaults for bad fields: %s", exc)
        good = {k: v for k, v in data.items() if k in Settings.model_fields}
        settings = Settings()
        for key, value in good.items():
            try:
                settings = Settings.model_validate({**settings.model_dump(), key: value})
            except ValidationError:
                pass
        return settings


def save_settings(settings: Settings, path: Path | None = None) -> None:
    atomic.write_json(path or paths.config_file(), settings.model_dump())


# --- secrets ---------------------------------------------------------------

def get_secret(name: str) -> str | None:
    import keyring
    try:
        value = keyring.get_password(KEYRING_SERVICE, name)
    except Exception as exc:  # keyring backends raise many types
        log.warning("Could not read %s from the credential store: %s", name, type(exc).__name__)
        return None
    register_secret(value)
    return value or None


def set_secret(name: str, value: str | None) -> None:
    import keyring
    if value:
        register_secret(value)
        keyring.set_password(KEYRING_SERVICE, name, value)
    else:
        try:
            keyring.delete_password(KEYRING_SERVICE, name)
        except Exception:
            pass


def load_secrets() -> None:
    """Read every secret once at startup so the log filter knows them."""
    for name in SECRET_NAMES:
        get_secret(name)


# --- system prompt ---------------------------------------------------------

_VERSION = re.compile(r"^#\s*version\s*:\s*(\d+)\s*$", re.IGNORECASE)
# sha256 of earlier shipped defaults (whole file, stripped): an unedited copy is upgraded in place
SHIPPED_PROMPTS = {"b22cc6c641b12a08250415845a8921b872d5f244fb6a38595a6b215c83ef6279",  # v2
                   "71a887a77532c9c575c92ffb2253025defddf24c8143870fdd16693a92e5265d"}  # v3


def default_prompt_text() -> str:
    return resources.files("disc_extras_namer.resources").joinpath(
        "system_prompt.txt").read_text(encoding="utf-8")


def parse_prompt(text: str) -> tuple[int, str]:
    """Return (version, prompt body). A missing version line counts as version 0."""
    lines = text.splitlines()
    if lines and (m := _VERSION.match(lines[0])):
        return int(m.group(1)), "\n".join(lines[1:]).strip()
    return 0, text.strip()


def load_prompt(path: Path | None = None) -> tuple[int, str]:
    """Load the editable prompt, creating it from the shipped default on first run.

    If the shipped default has a newer version than the user's file, the user's file is
    kept but the newer default is written beside it as system_prompt.new.txt.
    """
    path = path or paths.prompt_file()
    default = default_prompt_text()
    if not path.exists():
        atomic.write_text(path, default)
        return parse_prompt(default)
    text = path.read_text(encoding="utf-8")
    user_version, body = parse_prompt(text)
    default_version, _ = parse_prompt(default)
    if default_version > user_version and \
            hashlib.sha256(text.strip().encode()).hexdigest() in SHIPPED_PROMPTS:
        atomic.write_text(path, default)
        log.info("Upgraded the unedited system prompt from v%s to v%s", user_version, default_version)
        return parse_prompt(default)
    if default_version > user_version:
        atomic.write_text(path.with_name("system_prompt.new.txt"), default)
        log.info("A newer default prompt (v%s) was saved beside the edited one (v%s)",
                 default_version, user_version)
    return user_version, body
