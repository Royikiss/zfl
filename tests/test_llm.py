"""Unit tests for skill_engine._llm unified LLM API client."""

import io
import json
import sys
import urllib.error
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
PY_DIR = ROOT / "python"
if str(PY_DIR) not in sys.path:
    sys.path.insert(0, str(PY_DIR))

import skill_engine._llm as llm_mod
import skill_engine._secrets as secrets_mod
import preview_skill


class _FakeResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._raw


def _patch_llm_paths(monkeypatch, tmp_path):
    cfg_file = tmp_path / "llm_config.json"
    sec_file = tmp_path / "secrets.json"
    monkeypatch.setattr(llm_mod, "LLM_CONFIG_FILE", str(cfg_file))
    monkeypatch.setattr(secrets_mod, "SECRETS_FILE", str(sec_file))
    for var in ("ZFL_LLM_PROVIDER", "ZFL_LLM_BASE_URL", "ZFL_LLM_MODEL", "ZFL_LLM_API_KEY", "ZFL_GEMINI_MODEL"):
        monkeypatch.delenv(var, raising=False)
    return cfg_file, sec_file


def test_normalize_provider_and_url():
    assert llm_mod.normalize_provider("gpt") == "openai"
    assert llm_mod.normalize_provider("xAI") == "grok"
    assert llm_mod.normalize_provider("google") == "gemini"
    assert llm_mod.normalize_openai_chat_url("https://api.openai.com/v1/") == "https://api.openai.com/v1/chat/completions"
    assert llm_mod.normalize_openai_chat_url("https://api.x.ai/v1/chat/completions") == "https://api.x.ai/v1/chat/completions"


def test_save_resolve_clear_llm_config_and_secret_isolation(monkeypatch, tmp_path):
    cfg_file, sec_file = _patch_llm_paths(monkeypatch, tmp_path)

    ok, saved = llm_mod.save_llm_config(provider="grok", api_key="xai-super-secret")
    assert ok is True
    assert saved["base_url"] == "https://api.x.ai/v1"
    assert saved["protocol"] == "openai"
    assert "xai-super-secret" not in cfg_file.read_text(encoding="utf-8")
    assert "xai-super-secret" not in sec_file.read_text(encoding="utf-8")

    cfg = llm_mod.resolve_llm_config()
    assert cfg["provider"] == "grok"
    assert cfg["api_key"] == "xai-super-secret"
    assert cfg["has_api_key"] is True

    # Env vars override stored config
    monkeypatch.setenv("ZFL_LLM_BASE_URL", "https://custom.example.com/v1")
    monkeypatch.setenv("ZFL_LLM_MODEL", "my-model")
    cfg2 = llm_mod.resolve_llm_config()
    assert cfg2["base_url"] == "https://custom.example.com/v1"
    assert cfg2["model"] == "my-model"

    llm_mod.clear_llm_config()
    assert not cfg_file.exists()


def test_legacy_gemini_key_fallback(monkeypatch, tmp_path):
    _patch_llm_paths(monkeypatch, tmp_path)
    secrets_mod.save_secret("gemini_api_key", "legacy-gem-key")

    cfg = llm_mod.resolve_llm_config()
    assert cfg["using_legacy_gemini"] is True
    assert cfg["protocol"] == "gemini-native"
    assert cfg["api_key"] == "legacy-gem-key"


def test_call_llm_json_openai_compat_and_fence_strip(monkeypatch, tmp_path):
    _patch_llm_paths(monkeypatch, tmp_path)
    captured = {}

    def fake_urlopen(req, timeout=20):
        captured["url"] = req.full_url
        captured["auth"] = req.get_header("Authorization")
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResponse({
            "choices": [{
                "message": {"content": "```json\n{\"ok\": true, \"lang\": \"zh-CN\"}\n```"}
            }]
        })

    cfg = {
        "provider": "openai",
        "protocol": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "api_key": "sk-test",
        "timeout": 10,
    }
    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        res = llm_mod.call_llm_json("test prompt", config=cfg)

    assert res == {"ok": True, "lang": "zh-CN"}
    assert captured["url"] == "https://api.openai.com/v1/chat/completions"
    assert captured["auth"] == "Bearer sk-test"
    assert captured["body"]["response_format"] == {"type": "json_object"}


def test_call_llm_json_retries_without_response_format(monkeypatch, tmp_path):
    _patch_llm_paths(monkeypatch, tmp_path)
    calls = []

    def fake_urlopen(req, timeout=20):
        body = json.loads(req.data.decode("utf-8"))
        calls.append(body)
        if len(calls) == 1:
            err_body = io.BytesIO(json.dumps({"error": {"message": "response_format is unsupported"}}).encode("utf-8"))
            raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, err_body)
        return _FakeResponse({"choices": [{"message": {"content": '{"ok": true}'}}]})

    cfg = {
        "provider": "custom",
        "protocol": "openai",
        "base_url": "http://localhost:11434/v1",
        "model": "qwen2.5:7b",
        "api_key": "",
        "timeout": 10,
    }
    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        res = llm_mod.call_llm_json("test", config=cfg)

    assert res == {"ok": True}
    assert len(calls) == 2
    assert "response_format" in calls[0]
    assert "response_format" not in calls[1]


def test_translate_text_returns_none_when_all_backends_fail():
    with patch.object(preview_skill, "translate_via_google", return_value=None), \
         patch.object(preview_skill, "translate_via_mymemory", return_value=None):
        assert preview_skill.translate_text("Hand the current conversation off.") is None


def test_list_llm_models_openai_and_error(monkeypatch, tmp_path):
    _patch_llm_paths(monkeypatch, tmp_path)
    assert llm_mod.normalize_openai_models_url("http://c1u.yuzai666.xyz:17864/v1/") == "http://c1u.yuzai666.xyz:17864/v1/models"
    assert llm_mod.normalize_openai_models_url("http://c1u.yuzai666.xyz:17864/v1/chat/completions") == "http://c1u.yuzai666.xyz:17864/v1/models"

    captured = {}

    def fake_urlopen(req, timeout=10):
        captured["url"] = req.full_url
        captured["auth"] = req.get_header("Authorization")
        return _FakeResponse({"data": [{"id": "gpt-4o-mini"}, {"id": "grok-4.7"}, {"id": "gpt-4o-mini"}]})

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        models, err = llm_mod.list_llm_models(
            base_url="http://c1u.yuzai666.xyz:17864/v1",
            api_key="sk-custom",
        )
    assert err == ""
    assert models == ["gpt-4o-mini", "grok-4.7"]
    assert captured["url"] == "http://c1u.yuzai666.xyz:17864/v1/models"
    assert captured["auth"] == "Bearer sk-custom"

    with patch("urllib.request.urlopen", side_effect=OSError("connection refused")):
        models2, err2 = llm_mod.list_llm_models(base_url="http://localhost:9999/v1", api_key="")
    assert models2 == []
    assert "connection refused" in err2
