import json
from pathlib import Path

from disc_extras_namer.core import config


def test_defaults_match_spec():
    s = config.Settings()
    assert s.ai_base_url == "http://10.0.0.50:4000/v1"
    assert (s.vision_model, s.transcribe_model) == ("vision", "transcribe")
    assert s.send_enable_thinking is False and s.max_tokens == 600
    assert (s.tmdb_language, s.tmdb_region) == ("en-US", "US")
    assert s.min_title_seconds == 30 and s.transfer_mode == "copy"
    assert (s.tolerance_seconds, s.tolerance_percent) == (3.0, 2.0)
    assert s.save_artwork and s.add_tmdb_id


def test_save_load_round_trip(isolated_app):
    s = config.Settings(library_root="D:/Movies", transfer_mode="move")
    config.save_settings(s)
    assert config.load_settings() == s


def test_secrets_never_in_config_file(isolated_app):
    config.set_secret(config.AI_KEY, "sk-abc-123456")
    config.save_settings(config.Settings())
    text = (isolated_app / "config.json").read_text()
    assert "sk-abc-123456" not in text
    assert config.get_secret(config.AI_KEY) == "sk-abc-123456"
    config.set_secret(config.AI_KEY, "")
    assert config.get_secret(config.AI_KEY) is None


def test_bad_field_falls_back_to_default(isolated_app):
    (isolated_app / "config.json").write_text(json.dumps({"max_tokens": "lots", "tmdb_region": "GB"}))
    s = config.load_settings()
    assert s.max_tokens == 600 and s.tmdb_region == "GB"


def test_prompt_created_on_first_run_with_version(isolated_app):
    version, body = config.load_prompt()
    assert version == 4
    assert body.startswith("You identify files ripped from a movie or TV disc")
    assert "[TMDB episode]" in body and "[the movie]" in body
    assert "numbering is added later" in body
    assert (isolated_app / "system_prompt.txt").exists()


def test_edited_prompt_is_kept(isolated_app):
    (isolated_app / "system_prompt.txt").write_text("# version: 7\nCustom prompt")
    assert config.load_prompt() == (7, "Custom prompt")


def test_older_edited_prompt_gets_new_default_beside_it(isolated_app):
    (isolated_app / "system_prompt.txt").write_text("# version: 1\nOld")
    assert config.load_prompt() == (1, "Old")
    assert (isolated_app / "system_prompt.new.txt").exists()


def test_unedited_old_prompt_is_upgraded_in_place_edited_one_is_kept(tmp_path):
    from disc_extras_namer.core import config
    old = (Path(__file__).parents[1] / "fixtures" / "system_prompt_v2.txt").read_text(encoding="utf-8")
    path = tmp_path / "system_prompt.txt"
    path.write_text(old, encoding="utf-8")
    version, body = config.load_prompt(path)
    assert version == 4 and "[TMDB episode]" in body and not (tmp_path / "system_prompt.new.txt").exists()
    path.write_text(old + "\n- My own rule.", encoding="utf-8")
    version, body = config.load_prompt(path)
    assert version == 2 and "My own rule" in body
    assert (tmp_path / "system_prompt.new.txt").exists()


def test_unedited_v3_prompt_is_upgraded_too(tmp_path):
    from disc_extras_namer.core import config
    old = (Path(__file__).parents[1] / "fixtures" / "system_prompt_v3.txt").read_text(encoding="utf-8")
    path = tmp_path / "system_prompt.txt"
    path.write_text(old, encoding="utf-8")
    version, body = config.load_prompt(path)
    assert version == 4 and "season (TV shows only" in body
