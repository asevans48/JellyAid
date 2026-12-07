"""AI router client: transcription, vision identification, series grouping.

Three separate retry layers (decision 14): transport, response_format rejection, validation.
A module-level lock keeps exactly one AI request in flight.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import threading
import time
import wave
from pathlib import Path
from typing import Callable

import httpx
from pydantic import ValidationError

from disc_extras_namer.core.models import CATEGORIES, AiResult
from disc_extras_namer.services import ai_text
from disc_extras_namer.services.ai_text import AiError, AiValidationError

log = logging.getLogger(__name__)

MEDIA_MODE_MESSAGE = ("The AI server is not in media mode. On the server run: "
                      "sudo swap-model media")
_AI_LOCK = threading.Lock()
_MODEL_MISSING = ("model not found", "model_not_found", "invalid model", "does not exist",
                  "no deployments", "unknown model", "not a valid model")


class MediaModeError(AiError):
    """Connection failure or unknown model: both mean the router is not in media mode."""

    def __init__(self, detail: str = "", kind: str = "model") -> None:
        super().__init__(MEDIA_MODE_MESSAGE + (f" ({detail})" if detail else ""))
        self.kind = kind  # "connect" or "model"


class AiAuthError(AiError):
    pass


class AiUnavailable(AiError):
    pass


class _ResponseFormatRejected(AiError):
    pass


def result_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "candidate_index": {"type": ["integer", "null"]},
            "title": {"type": "string", "minLength": 1, "maxLength": 120},
            "category": {"type": "string", "enum": list(CATEGORIES)},
            "confidence": {"type": "number"},
            "reason": {"type": "string", "maxLength": 200},
            "season": {"type": ["integer", "null"]},
        },
        "required": ["candidate_index", "title", "category", "confidence", "reason", "season"],
        "additionalProperties": False,
    }


def parse_result(text: str, candidate_count: int) -> AiResult:
    """Strip fences, parse, validate, clamp confidence, null an out-of-range index."""
    data = ai_text.load_json_object(text)
    if isinstance(data.get("category"), str):
        data["category"] = data["category"].strip().lower()
    try:
        result = AiResult.model_validate(data)
    except ValidationError as exc:
        raise AiValidationError(ai_text.short_errors(exc)) from exc
    result.confidence = min(1.0, max(0.0, result.confidence))
    if result.candidate_index is not None and not 1 <= result.candidate_index <= candidate_count:
        result.candidate_index = None
    result.title = result.title.strip()
    if result.season is not None and result.season < 1:
        result.season = None
    return result


class AiClient:
    def __init__(self, base_url: str, api_key: str | None, vision_model: str = "vision",
                 transcribe_model: str = "transcribe", max_tokens: int = 600,
                 send_enable_thinking: bool = False, transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], None] = time.sleep, timeout: float = 180.0,
                 backoff: tuple[float, ...] = (5.0, 20.0)) -> None:
        self.base_url = base_url.rstrip("/")
        self.vision_model, self.transcribe_model = vision_model, transcribe_model
        self.max_tokens, self.send_enable_thinking = max_tokens, send_enable_thinking
        self.sleep, self.backoff = sleep, backoff
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx.Client(transport=transport, timeout=httpx.Timeout(timeout),
                                  headers=headers)
        self.response_format_ok = True  # remembered for the session once rejected
        self.requests = 0

    def close(self) -> None:
        self._http.close()

    # --- layer 1: transport ---------------------------------------------------

    def _post(self, path: str, cancel: threading.Event | None = None, **kwargs) -> dict:
        url = f"{self.base_url}{path}"
        for attempt in range(len(self.backoff) + 1):
            if cancel is not None and cancel.is_set():
                raise AiError("Cancelled")
            retry_reason = ""
            with _AI_LOCK:
                self.requests += 1
                try:
                    resp = self._http.post(url, **kwargs)
                except httpx.TimeoutException:
                    retry_reason = "timed out"
                except httpx.TransportError as exc:
                    raise MediaModeError(f"cannot connect: {type(exc).__name__}", "connect") from exc
            if not retry_reason:
                if resp.status_code >= 500:
                    retry_reason = f"HTTP {resp.status_code}"
                else:
                    return self._check(resp)
            if attempt < len(self.backoff):
                wait = self.backoff[attempt]
                log.info("AI request %s; retrying in %.0f s", retry_reason, wait)
                if cancel is not None:
                    if cancel.wait(wait):
                        raise AiError("Cancelled")
                else:
                    self.sleep(wait)
        raise AiUnavailable(f"The AI server did not answer ({retry_reason}) after retries. Check "
                             "that the router is running, then analyze again; files it could not "
                             "identify can be named by hand in Review.")

    def _check(self, resp: httpx.Response) -> dict:
        body = resp.text[:2000]
        low = body.lower()
        if resp.status_code in (401, 403):
            raise AiAuthError("The AI server rejected the API key (unauthorized). Check the key in "
                              "Settings > AI server.")
        if resp.status_code == 404 or (resp.status_code in (400, 422) and
                                       any(s in low for s in _MODEL_MISSING)):
            raise MediaModeError(f"HTTP {resp.status_code}")
        if resp.status_code in (400, 422) and ("response_format" in low or "json_schema" in low):
            raise _ResponseFormatRejected(body)
        if resp.status_code >= 400:
            raise AiError(f"The AI server returned HTTP {resp.status_code}: {body[:200]}")
        try:
            return resp.json()
        except ValueError as exc:
            raise AiError("The AI server returned a non-JSON response.") from exc

    # --- transcription ---------------------------------------------------------

    def transcribe(self, wav_path: Path | str, cancel: threading.Event | None = None) -> str:
        path = Path(wav_path)
        with open(path, "rb") as fh:
            data = self._post("/audio/transcriptions", cancel,
                              files={"file": (path.name, fh.read(), "audio/wav")},
                              data={"model": self.transcribe_model})
        return str(data.get("text") or "").strip()

    # --- chat with layers 2 and 3 ---------------------------------------------

    def _chat(self, messages: list[dict], schema_name: str, schema: dict,
              cancel: threading.Event | None) -> str:
        body = {"model": self.vision_model, "messages": messages, "max_tokens": self.max_tokens,
                "temperature": 0.2}
        if self.send_enable_thinking:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        if self.response_format_ok:
            body["response_format"] = {"type": "json_schema", "json_schema": {
                "name": schema_name, "strict": True, "schema": schema}}
        try:
            data = self._post("/chat/completions", cancel, json=body)
        except _ResponseFormatRejected:
            log.info("Server rejected response_format; continuing without it this session")
            self.response_format_ok = False
            body.pop("response_format", None)
            data = self._post("/chat/completions", cancel, json=body)
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise AiValidationError("The reply had no message content.") from exc

    def _chat_validated(self, messages: list[dict], schema_name: str, schema: dict,
                        parse: Callable[[str], object], cancel: threading.Event | None):
        text = self._chat(messages, schema_name, schema, cancel)
        try:
            return parse(text)
        except AiValidationError as exc:
            log.info("AI reply failed validation (%s); retrying once", exc)
            retry = messages + [
                {"role": "assistant", "content": text[:2000]},
                {"role": "user", "content": f"Your reply was not valid: {exc}. Respond again "
                                            "with JSON only, matching the schema exactly."}]
            return parse(self._chat(retry, schema_name, schema, cancel))

    def identify(self, frames: list[Path], context: ai_text.IdentifyContext, system_prompt: str,
                 cancel: threading.Event | None = None) -> AiResult:
        content: list[dict] = [{"type": "text", "text": ai_text.identify_text(context)}]
        for frame in frames:
            b64 = base64.b64encode(Path(frame).read_bytes()).decode()
            content.append({"type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
        messages = [{"role": "system", "content": system_prompt},
                    {"role": "user", "content": content}]
        count = len(context.candidates)
        return self._chat_validated(messages, "extra_identification", result_schema(),
                                    lambda t: parse_result(t, count), cancel)

    def group_series(self, items: list[dict], cancel: threading.Event | None = None
                     ) -> list[ai_text.SeriesGroup]:
        """Decision 41: one text-only call grouping similar extras under a shared base title."""
        ids = {str(i["id"]) for i in items}
        messages = [{"role": "system", "content": ai_text.SERIES_PROMPT},
                    {"role": "user", "content": json.dumps(items, ensure_ascii=False)}]
        return self._chat_validated(messages, "series_groups", ai_text.series_schema(),
                                    lambda t: ai_text.parse_series(t, ids), cancel)

    def guess_seasons(self, info: dict, valid: set[int], cancel: threading.Event | None = None
                      ) -> ai_text.SeasonGuess:
        """Decision 63: one text-only call naming the seasons a TV disc holds."""
        messages = [{"role": "system", "content": ai_text.SEASON_PROMPT},
                    {"role": "user", "content": json.dumps(info, ensure_ascii=False)}]
        return self._chat_validated(messages, "disc_seasons", ai_text.season_schema(),
                                    lambda t: ai_text.parse_seasons(t, valid), cancel)

    # --- Settings "Test connection" buttons --------------------------------------

    def test_chat(self) -> str:
        body = {"model": self.vision_model, "max_tokens": 5, "temperature": 0.2,
                "messages": [{"role": "user", "content": "Reply with OK."}]}
        return self._test(lambda: self._post("/chat/completions", json=body), self.vision_model)

    def test_transcription(self) -> str:
        def call():
            return self._post("/audio/transcriptions",
                              files={"file": ("silence.wav", silence_wav(), "audio/wav")},
                              data={"model": self.transcribe_model})
        return self._test(call, self.transcribe_model)

    def _test(self, call: Callable[[], dict], model: str) -> str:
        saved, self.backoff = self.backoff, ()
        try:
            data = call()
            return f"OK ({data.get('model') or model})"
        except AiAuthError:
            return "Unauthorized: check the AI API key"
        except MediaModeError as exc:
            if exc.kind == "connect":
                return f"Unreachable: cannot connect to {self.base_url}"
            return (f'Wrong model name or server not in media mode: "{model}" is not served. '
                    "On the server run: sudo swap-model media")
        except AiError as exc:
            return f"Unreachable: {exc}"
        finally:
            self.backoff = saved


def silence_wav(seconds: float = 1.0, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))
    return buf.getvalue()
