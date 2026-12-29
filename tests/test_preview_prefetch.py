"""Tests for translation prefetching with progress bar and interrupt handling."""

import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "python"))

import preview_skill


def test_prefetch_translations_shows_progress_and_saves(tmp_path, capsys):
    skills_dir = tmp_path / ".agents" / "skills"
    for name in ("alpha-skill", "beta-skill"):
        d = skills_dir / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Desc for {name}\n---\n", encoding="utf-8")

    data_dir = tmp_path / "zfl_data"
    data_dir.mkdir(parents=True)
    saved = {}

    def fake_save(path, obj):
        saved["path"] = path
        saved["data"] = obj

    empty_cfg = {"provider": "custom", "protocol": "openai", "base_url": "", "model": "", "api_key": "", "has_api_key": False, "timeout": 10}
    with patch.object(preview_skill, "SKILLS_DIR", str(skills_dir)), \
         patch.object(preview_skill, "DATA_DIR", str(data_dir)), \
         patch.object(preview_skill, "resolve_llm_config", return_value=empty_cfg), \
         patch.object(preview_skill, "load_secret", return_value=""), \
         patch.object(preview_skill, "load_user_translations", return_value={}), \
         patch.object(preview_skill, "translate_text", side_effect=lambda t: f"译:{t}"), \
         patch.object(preview_skill, "atomic_save_json", side_effect=fake_save):
        preview_skill.prefetch_translations(["alpha-skill", "beta-skill"], is_zh=True)

    out = capsys.readouterr().out
    assert "为 2 个技能预抓取中文翻译" in out
    assert "2/2 (100%)" in out
    assert "中文翻译预抓取完成 (2/2)" in out
    assert saved["data"]["alpha-skill"]["name_zh"] == "译:alpha-skill"
    assert saved["data"]["beta-skill"]["desc_zh"] == "译:Desc for beta-skill"


def test_prefetch_translations_handles_keyboard_interrupt(tmp_path, capsys):
    skills_dir = tmp_path / ".agents" / "skills"
    d = skills_dir / "alpha-skill"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: alpha-skill\ndescription: Desc\n---\n", encoding="utf-8")

    data_dir = tmp_path / "zfl_data"
    data_dir.mkdir(parents=True)

    empty_cfg = {"provider": "custom", "protocol": "openai", "base_url": "", "model": "", "api_key": "", "has_api_key": False, "timeout": 10}
    with patch.object(preview_skill, "SKILLS_DIR", str(skills_dir)), \
         patch.object(preview_skill, "DATA_DIR", str(data_dir)), \
         patch.object(preview_skill, "resolve_llm_config", return_value=empty_cfg), \
         patch.object(preview_skill, "load_secret", return_value=""), \
         patch.object(preview_skill, "load_user_translations", return_value={}), \
         patch("concurrent.futures.as_completed", side_effect=KeyboardInterrupt):
        preview_skill.prefetch_translations(["alpha-skill"], is_zh=True)

    out = capsys.readouterr().out
    assert "已跳过剩余翻译" in out


def test_prefetch_translations_noop_when_non_zh(capsys):
    preview_skill.prefetch_translations(["alpha-skill"], is_zh=False)
    assert capsys.readouterr().out == ""


def test_cmd_translate_group_runs_prefetch(capsys):
    with patch.object(preview_skill, "get_group", return_value={"name": "Sales", "skills": ["a-skill", "b-skill"]}), \
         patch.object(preview_skill, "prefetch_translations", return_value=2) as mock_prefetch:
        ret = preview_skill.cmd_translate_group(["uncommon-sales-skills"], is_zh=True)
        assert ret == 0
        mock_prefetch.assert_called_once_with(["a-skill", "b-skill"], is_zh=True, force=False)


def test_cmd_translate_group_force_flag(capsys):
    with patch.object(preview_skill, "get_group", return_value={"name": "Sales", "skills": ["a-skill"]}), \
         patch.object(preview_skill, "prefetch_translations", return_value=1) as mock_prefetch:
        ret = preview_skill.cmd_translate_group(["--force", "sales"], is_zh=True)
        assert ret == 0
        mock_prefetch.assert_called_once_with(["a-skill"], is_zh=True, force=True)


def test_translate_skill_metadata_uses_gemini_when_key_set():
    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"candidates":[{"content":{"parts":[{"text":"{\\"name_zh\\": \\"\\u5ba2\\u6237\\u89c4\\u5212\\", \\"desc_zh\\": \\"\\u5236\\u5b9a\\u5ba2\\u6237\\u7b56\\u7565\\"}"}]}}]}'

    import json as _json
    empty_cfg = {"provider": "custom", "protocol": "openai", "base_url": "", "model": "", "api_key": "", "has_api_key": False, "timeout": 10}
    with patch.object(preview_skill, "resolve_llm_config", return_value=empty_cfg), \
         patch.object(preview_skill, "load_secret", return_value="secret-gemini-key"), \
         patch("urllib.request.urlopen", return_value=FakeResp()) as mock_open:
        zh_name, zh_desc = preview_skill.translate_skill_metadata("account-planning", "Build a point of view")
        assert zh_name == "客户规划"
        assert zh_desc == "制定客户策略"
        req = mock_open.call_args[0][0]
        assert "gemini-4-hydrogen:generateContent" in req.full_url
        assert req.headers["X-goog-api-key"] == "secret-gemini-key"
        body = _json.loads(req.data.decode("utf-8"))
        assert body["generationConfig"]["thinkingConfig"]["thinkingLevel"] == "LOW"


def test_translate_skill_metadata_falls_back_without_key():
    empty_cfg = {"provider": "custom", "protocol": "openai", "base_url": "", "model": "", "api_key": "", "has_api_key": False, "timeout": 10}
    with patch.object(preview_skill, "resolve_llm_config", return_value=empty_cfg), \
         patch.object(preview_skill, "load_secret", return_value=""), \
         patch.object(preview_skill, "translate_text", side_effect=lambda t, *_a: f"fallback:{t}"):
        zh_name, zh_desc = preview_skill.translate_skill_metadata("sales-plays", "Front door")
        assert zh_name == "fallback:sales-plays"
        assert zh_desc == "fallback:Front door"


def test_prefetch_translations_batches_group_in_single_gemini_request(tmp_path, capsys):
    skills_dir = tmp_path / ".agents" / "skills"
    for name in ("skill-one", "skill-two", "skill-three"):
        d = skills_dir / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Desc for {name}\n---\n", encoding="utf-8")

    data_dir = tmp_path / "zfl_data"
    data_dir.mkdir(parents=True)
    saved = {}

    def fake_save(path, obj):
        saved["data"] = obj

    import json as _json
    batch_payload = {
        "skill-one": {"name_zh": "技能一", "desc_zh": "描述一"},
        "skill-two": {"name_zh": "技能二", "desc_zh": "描述二"},
        "skill-three": {"name_zh": "技能三", "desc_zh": "描述三"},
    }
    raw_api_resp = _json.dumps({
        "candidates": [{"content": {"parts": [{"text": _json.dumps(batch_payload, ensure_ascii=False)}]}}]
    }).encode("utf-8")

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return raw_api_resp

    empty_cfg = {"provider": "custom", "protocol": "openai", "base_url": "", "model": "", "api_key": "", "has_api_key": False, "timeout": 10}
    with patch.object(preview_skill, "SKILLS_DIR", str(skills_dir)), \
         patch.object(preview_skill, "DATA_DIR", str(data_dir)), \
         patch.object(preview_skill, "resolve_llm_config", return_value=empty_cfg), \
         patch.object(preview_skill, "load_secret", return_value="secret-gemini-key"), \
         patch.object(preview_skill, "load_user_translations", return_value={}), \
         patch.object(preview_skill, "atomic_save_json", side_effect=fake_save), \
         patch("urllib.request.urlopen", return_value=FakeResp()) as mock_open:
        preview_skill.prefetch_translations(["skill-one", "skill-two", "skill-three"], is_zh=True)

    # All 3 skills translated in ONE single API request
    assert mock_open.call_count == 1
    assert saved["data"]["skill-one"]["name_zh"] == "技能一"
    assert saved["data"]["skill-two"]["desc_zh"] == "描述二"
    assert saved["data"]["skill-three"]["name_zh"] == "技能三"


def test_secrets_encrypted_storage_roundtrip_and_tamper(tmp_path):
    from skill_engine import _secrets

    secrets_path = str(tmp_path / "secrets.json")
    with patch.object(_secrets, "SECRETS_FILE", secrets_path):
        assert _secrets.save_secret("gemini_api_key", "AIzaSyTestSecretKey123")
        raw_content = open(secrets_path, "r", encoding="utf-8").read()
        assert "AIzaSyTestSecretKey123" not in raw_content
        assert _secrets.load_secret("gemini_api_key") == "AIzaSyTestSecretKey123"
        assert _secrets.has_secret("gemini_api_key") is True

        # Tampering ciphertext invalidates MAC and returns empty string
        import json as _json
        obj = _json.loads(raw_content)
        obj["gemini_api_key"]["ct"] = "AAAA" + obj["gemini_api_key"]["ct"][4:]
        open(secrets_path, "w", encoding="utf-8").write(_json.dumps(obj))
        assert _secrets.load_secret("gemini_api_key") == ""

        assert _secrets.delete_secret("gemini_api_key") is True
        assert _secrets.has_secret("gemini_api_key") is False


def test_cmd_translate_group_missing_group(capsys):
    with patch.object(preview_skill, "get_group", return_value=None):
        ret = preview_skill.cmd_translate_group(["nonexistent"], is_zh=True)
        assert ret == 1
        assert "未找到技能分组" in capsys.readouterr().out


def test_cmd_translate_group_already_cached(capsys):
    with patch.object(preview_skill, "get_group", return_value={"name": "Sales", "skills": ["a-skill"]}), \
         patch.object(preview_skill, "prefetch_translations", return_value=0):
        ret = preview_skill.cmd_translate_group(["sales"], is_zh=True)
        assert ret == 0
        assert "均已存在中文翻译缓存" in capsys.readouterr().out
