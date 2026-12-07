"""Stand-in for the LiteLLM router (developer tool and test double).

Run:  python tools/fake_ai_server.py [--port 4000] [--not-media-mode] [--reject-response-format]
                                     [--bad-json-once] [--slow SECONDS]
Then point Settings > AI base URL at http://127.0.0.1:4000/v1.

Tests use FakeAi.transport() (an httpx.MockTransport) with the same behaviour.
GET /_stats returns {"requests": N}.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

DEFAULT_REPLY = {"candidate_index": None, "title": "Behind The Scenes Footage",
                 "category": "behind the scenes", "confidence": 0.6,
                 "reason": "Frames show crew and cameras on set"}
DEFAULT_TRANSCRIPT = "Welcome to the making of the film."
MODELS = ("vision", "transcribe")


@dataclass
class FakeAi:
    not_media_mode: bool = False
    reject_response_format: bool = False
    bad_json_once: bool = False
    slow: float = 0.0
    fail_5xx: int = 0  # answer this many requests with HTTP 503 first
    down: bool = False  # connection refused (transport only)
    transcript: str = DEFAULT_TRANSCRIPT
    rules: list[tuple[str, dict]] = field(default_factory=list)  # (substring of user text, reply)
    series_reply: dict = field(default_factory=lambda: {"groups": []})
    seasons_reply: dict = field(default_factory=lambda: {"seasons": [1],
                                                         "reason": "Only one season fits"})
    requests: list[dict] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def count(self) -> int:
        return len(self.requests)

    def handle(self, method: str, path: str, body: bytes, content_type: str) -> tuple[int, dict]:
        if path.endswith("/_stats"):
            return 200, {"requests": self.count}
        with self._lock:
            self.requests.append({"path": path, "body": body[:200000], "type": content_type})
            if self.slow:
                time.sleep(self.slow)
            if self.fail_5xx > 0:
                self.fail_5xx -= 1
                return 503, {"error": "overloaded"}
            if path.endswith("/chat/completions"):
                return self._chat(json.loads(body or b"{}"))
            if path.endswith("/audio/transcriptions"):
                m = re.search(rb'name="model"\r\n\r\n([^\r\n]+)', body)
                model = m.group(1).decode() if m else ""
                if self.not_media_mode or model not in MODELS:
                    return 400, {"error": {"message": f"Invalid model name passed in model={model}"}}
                return 200, {"text": self.transcript, "model": model}
        return 404, {"error": "not found"}

    def _chat(self, req: dict) -> tuple[int, dict]:
        model = req.get("model")
        if self.not_media_mode or model not in MODELS:
            return 404, {"error": {"message": f"model not found: {model}"}}
        if self.reject_response_format and "response_format" in req:
            return 400, {"error": {"message": "response_format json_schema is not supported"}}
        schema = ((req.get("response_format") or {}).get("json_schema") or {}).get("name", "")
        system = next((m.get("content") for m in req.get("messages", []) if m["role"] == "system"), "")
        if schema == "series_groups" or "tidy the names" in str(system):
            reply = self.series_reply
        elif schema == "disc_seasons" or "which seasons" in str(system):
            reply = self.seasons_reply
        else:
            text = _user_text(req)
            reply = next((r for sub, r in self.rules if sub in text), DEFAULT_REPLY)
        content = json.dumps(reply)
        if self.bad_json_once:
            self.bad_json_once = False
            content = "Sure! Here is the JSON: {not valid"
        return 200, {"model": model, "choices": [{"message": {"role": "assistant", "content": content}}]}

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            if self.down:
                raise httpx.ConnectError("Connection refused", request=request)
            status, payload = self.handle(request.method, request.url.path, request.read(),
                                          request.headers.get("content-type", ""))
            return httpx.Response(status, json=payload)
        return httpx.MockTransport(handler)


def _user_text(req: dict) -> str:
    parts = []
    for m in req.get("messages", []):
        if m.get("role") != "user":
            continue
        content = m.get("content")
        if isinstance(content, str):
            parts.append(content)
        else:
            parts += [c.get("text", "") for c in content or [] if c.get("type") == "text"]
    return "\n".join(parts)


def serve(fake: FakeAi, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _reply(self) -> None:
            length = int(self.headers.get("content-length") or 0)
            status, payload = fake.handle(self.command, self.path, self.rfile.read(length),
                                          self.headers.get("content-type", ""))
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = _reply

        def log_message(self, fmt, *args):
            sys.stderr.write(f"[fake-ai] {self.command} {self.path}\n")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--port", type=int, default=4000)
    p.add_argument("--not-media-mode", action="store_true")
    p.add_argument("--reject-response-format", action="store_true")
    p.add_argument("--bad-json-once", action="store_true")
    p.add_argument("--slow", type=float, default=0.0)
    a = p.parse_args()
    fake = FakeAi(not_media_mode=a.not_media_mode, reject_response_format=a.reject_response_format,
                  bad_json_once=a.bad_json_once, slow=a.slow)
    server = serve(fake, a.port)
    print(f"Fake AI router on http://127.0.0.1:{a.port}/v1 (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
