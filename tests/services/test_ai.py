import json
import logging
import threading

import httpx
import pytest

from disc_extras_namer.core.models import Candidate
from disc_extras_namer.services import ai
from disc_extras_namer.services.ai_text import IdentifyContext
from disc_extras_namer.utils import logging_setup
from tests.fakes.media import TINY_JPEG, tiny_wav
from tools.fake_ai_server import FakeAi

CANDS = [Candidate(title="The Beast Within", runtime_seconds=4364),
         Candidate(title="Theatrical Trailer", source="tmdb")]


def ctx():
    return IdentifyContext("Alien", 1979, 425, 3, ["eng"], "this is the making of", CANDS)


def make(fake, sleeps=None, **kw):
    return ai.AiClient("http://ai.local/v1", "sk-secret-key-123", transport=fake.transport(),
                       sleep=(sleeps.append if sleeps is not None else lambda s: None), **kw)


def frame(tmp_path):
    p = tmp_path / "f.jpg"
    p.write_bytes(TINY_JPEG)
    return p


def last_body(fake):
    return json.loads(fake.requests[-1]["body"])


def test_identify_request_shape(tmp_path):
    fake = FakeAi()
    result = make(fake).identify([frame(tmp_path)], ctx(), "SYSTEM PROMPT")
    assert result.category == "behind the scenes"
    body = last_body(fake)
    assert body["model"] == "vision" and body["max_tokens"] == 600 and body["temperature"] == 0.2
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"]["properties"]["category"]["enum"][0] == \
        "behind the scenes"
    assert "chat_template_kwargs" not in body
    assert body["messages"][0] == {"role": "system", "content": "SYSTEM PROMPT"}
    user = body["messages"][1]["content"]
    assert "Movie: Alien (1979)" in user[0]["text"]
    assert "1. The Beast Within (1:12:44)" in user[0]["text"]
    assert "2. Theatrical Trailer (runtime unknown) [from TMDB]" in user[0]["text"]
    assert user[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_enable_thinking_flag_only_when_set(tmp_path):
    fake = FakeAi()
    make(fake, send_enable_thinking=True).identify([], ctx(), "S")
    assert last_body(fake)["chat_template_kwargs"] == {"enable_thinking": False}


def test_transcribe_multipart(tmp_path):
    fake = FakeAi(transcript="Hello there")
    wav = tmp_path / "c.wav"
    wav.write_bytes(tiny_wav())
    assert make(fake).transcribe(wav) == "Hello there"
    body = fake.requests[0]["body"]
    assert b'name="model"\r\n\r\ntranscribe' in body and b'name="file"; filename="c.wav"' in body


@pytest.mark.parametrize("text,index,conf", [
    ('{"candidate_index": 1, "title": " Making Of ", "category": "Featurettes", "confidence": 1.7, "reason": "card"}', 1, 1.0),
    ('```json\n{"candidate_index": 9, "title": "X", "category": "other", "confidence": -2, "reason": ""}\n```', None, 0.0),
    ('Here you go: {"candidate_index": null, "title": "X", "category": "trailers", "confidence": 0.4, "reason": "r"} thanks', None, 0.4),
])
def test_parse_result_repairs(text, index, conf):
    r = ai.parse_result(text, 2)
    assert r.candidate_index == index and r.confidence == conf and r.title.strip() == r.title


@pytest.mark.parametrize("text", [
    "not json", '{"title": "X"}', '[1,2]',
    '{"candidate_index": null, "title": "X", "category": "bloopers", "confidence": 0.4, "reason": ""}',
    '{"candidate_index": null, "title": "", "category": "other", "confidence": 0.4, "reason": ""}',
])
def test_parse_result_rejects(text):
    with pytest.raises(ai.AiValidationError):
        ai.parse_result(text, 2)


def test_validation_retry_once_with_error_appended(tmp_path):
    fake = FakeAi(bad_json_once=True)
    result = make(fake).identify([], ctx(), "S")
    assert result.title == "Behind The Scenes Footage" and fake.count == 2
    retry = last_body(fake)["messages"]
    assert retry[-1]["role"] == "user" and "not valid" in retry[-1]["content"]


def test_validation_fails_twice_raises():
    fake = FakeAi(rules=[("Movie", {"bad": True})])
    with pytest.raises(ai.AiValidationError):
        make(fake).identify([], ctx(), "S")
    assert fake.count == 2


def test_response_format_rejected_retry_without_and_remembered():
    fake = FakeAi(reject_response_format=True)
    client = make(fake)
    client.identify([], ctx(), "S")
    assert fake.count == 2 and "response_format" not in last_body(fake)
    client.identify([], ctx(), "S")
    assert fake.count == 3  # no second rejection this session


def test_transport_retries_5xx_with_backoff():
    fake = FakeAi(fail_5xx=2)
    sleeps = []
    make(fake, sleeps).identify([], ctx(), "S")
    assert sleeps == [5.0, 20.0] and fake.count == 3


def test_transport_exhausted_is_unavailable():
    fake = FakeAi(fail_5xx=5)
    with pytest.raises(ai.AiUnavailable):
        make(fake).identify([], ctx(), "S")
    assert fake.count == 3


def test_timeouts_retry_then_unavailable():
    calls = []

    def handler(request):
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=request)

    client = ai.AiClient("http://x/v1", "k", transport=httpx.MockTransport(handler), sleep=lambda s: None)
    with pytest.raises(ai.AiUnavailable):
        client.identify([], ctx(), "S")
    assert len(calls) == 3


@pytest.mark.parametrize("setup", ["down", "not_media", "wrong_model"])
def test_media_mode_errors(setup):
    fake = FakeAi(down=setup == "down", not_media_mode=setup == "not_media")
    client = make(fake, vision_model="vision-x" if setup == "wrong_model" else "vision")
    with pytest.raises(ai.MediaModeError, match="sudo swap-model media"):
        client.identify([], ctx(), "S")


def test_transcription_wrong_model_is_media_mode(tmp_path):
    wav = tmp_path / "c.wav"
    wav.write_bytes(tiny_wav())
    with pytest.raises(ai.MediaModeError):
        make(FakeAi(), transcribe_model="whisper").transcribe(wav)


def test_auth_error():
    def handler(request):
        return httpx.Response(401, json={"error": "bad key"})
    client = ai.AiClient("http://x/v1", "k", transport=httpx.MockTransport(handler))
    with pytest.raises(ai.AiAuthError):
        client.identify([], ctx(), "S")
    assert client.test_chat().startswith("Unauthorized")


def test_settings_test_buttons():
    assert make(FakeAi()).test_chat() == "OK (vision)"
    assert make(FakeAi()).test_transcription() == "OK (transcribe)"
    assert make(FakeAi(), vision_model="nope").test_chat().startswith("Wrong model name")
    assert make(FakeAi(down=True)).test_chat().startswith("Unreachable: cannot connect")
    assert make(FakeAi(fail_5xx=9)).test_chat().startswith("Unreachable")


def test_cancel_during_backoff():
    fake = FakeAi(fail_5xx=5)
    cancel = threading.Event()
    threading.Timer(0.1, cancel.set).start()
    client = make(fake, backoff=(30.0,))
    with pytest.raises(ai.AiError, match="Cancelled"):
        client.identify([], ctx(), "S", cancel=cancel)


def test_only_one_request_in_flight():
    active, peak = [0], [0]
    lock = threading.Lock()

    def handler(request):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        threading.Event().wait(0.05)
        with lock:
            active[0] -= 1
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(
            {"candidate_index": None, "title": "X", "category": "other", "confidence": 0.1,
             "reason": ""})}}]})

    clients = [ai.AiClient("http://x/v1", "k", transport=httpx.MockTransport(handler)) for _ in range(3)]
    threads = [threading.Thread(target=c.identify, args=([], ctx(), "S")) for c in clients]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert peak[0] == 1


def test_api_key_never_logged(tmp_path, caplog):
    handler = logging_setup.setup_logging(tmp_path)
    try:
        logging_setup.register_secret("sk-secret-key-123")
        caplog.set_level(logging.DEBUG)
        logging.getLogger("httpx").setLevel(logging.DEBUG)
        make(FakeAi(fail_5xx=1)).identify([], ctx(), "S")
        handler.flush()
        assert "sk-secret-key-123" not in (tmp_path / "disc-extras-namer.log").read_text()
    finally:
        logging.getLogger().removeHandler(handler)
        handler.close()


def test_group_series():
    fake = FakeAi(series_reply={"groups": [
        {"file_ids": ["a", "b", "zzz"], "base_title": "Making Of A Scene Part 2"},
        {"file_ids": ["c"], "base_title": "Alone"}]})
    groups = make(fake).group_series([{"id": "a"}, {"id": "b"}, {"id": "c"}])
    assert [(g.file_ids, g.base_title) for g in groups] == [(["a", "b"], "Making Of A Scene")]
    assert last_body(fake)["response_format"]["json_schema"]["name"] == "series_groups"
