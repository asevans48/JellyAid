import logging

from disc_extras_namer.utils import logging_setup


def test_redacts_bearer_and_registered_secrets():
    logging_setup.register_secret("sk-super-secret-123")
    text = logging_setup.redact("Authorization: Bearer abc.def and key sk-super-secret-123")
    assert "abc.def" not in text and "sk-super-secret-123" not in text
    assert text.count("[REDACTED]") == 2


def test_file_log_never_contains_secret(tmp_path):
    handler = logging_setup.setup_logging(tmp_path)
    try:
        logging_setup.register_secret("tmdb-token-XYZ987")
        log = logging.getLogger("test.secret")
        log.warning("calling with token %s", "tmdb-token-XYZ987")
        try:
            raise RuntimeError("failed with Bearer tmdb-token-XYZ987")
        except RuntimeError:
            log.exception("boom")
        handler.flush()
        content = (tmp_path / "disc-extras-namer.log").read_text()
        assert "tmdb-token-XYZ987" not in content
        assert "[REDACTED]" in content
    finally:
        logging.getLogger().removeHandler(handler)
        handler.close()
