"""Unit and facade tests for skill_engine._vibecode and vibecode_init."""

import os
import sys
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "python")))

import manage_skills
from skill_engine import (
    VIBECODE_SKILL_NAME,
    VIBECODE_LEVELS,
    DEFAULT_LEVEL,
    resolve_level,
    render_agents_block,
    upsert_agents_md,
    install_vibecode,
    parse_yaml_frontmatter,
)
from skill_engine._vibecode import ASSET_DIR, BLOCK_BEGIN, BLOCK_END


@pytest.mark.parametrize("token,expected", [
    ("lite", "lite"),
    ("small", "lite"),
    ("s", "lite"),
    ("小", "lite"),
    ("LiTe", "lite"),
    (" Small ", "lite"),
    ("standard", "standard"),
    ("medium", "standard"),
    ("m", "standard"),
    ("中", "standard"),
    ("STANDARD", "standard"),
    ("full", "full"),
    ("large", "full"),
    ("l", "full"),
    ("大", "full"),
    ("FuLl", "full"),
    ("unknown", None),
    ("", None),
    (None, None),
])
def test_resolve_level(token, expected):
    assert resolve_level(token) == expected


def test_render_agents_block_levels():
    lite_block = render_agents_block("lite")
    assert lite_block.startswith(BLOCK_BEGIN)
    assert lite_block.endswith(BLOCK_END)
    assert "sdd → tdd → implement" in lite_block
    assert "不做 ddd、bdd" in lite_block

    std_block = render_agents_block("standard")
    assert std_block.startswith(BLOCK_BEGIN)
    assert std_block.endswith(BLOCK_END)
    assert "sdd → bdd → tdd → implement" in std_block
    assert "不做 ddd" in std_block

    full_block = render_agents_block("full")
    assert full_block.startswith(BLOCK_BEGIN)
    assert full_block.endswith(BLOCK_END)
    assert "sdd → ddd → bdd → tdd → implement" in full_block
    assert "不做" not in full_block

    with pytest.raises(ValueError):
        render_agents_block("invalid-level")


def test_upsert_agents_md_lifecycle(tmp_path):
    agents_file = tmp_path / "AGENTS.md"
    lite_block = render_agents_block("lite")
    full_block = render_agents_block("full")

    # 1. Created
    action1 = upsert_agents_md(str(agents_file), lite_block)
    assert action1 == "created"
    text1 = agents_file.read_text(encoding="utf-8")
    assert lite_block in text1

    # 2. Appended to existing file without trailing newline
    agents_file.write_text("# Existing Header\nSome project rules.", encoding="utf-8")
    action2 = upsert_agents_md(str(agents_file), lite_block)
    assert action2 == "appended"
    text2 = agents_file.read_text(encoding="utf-8")
    assert text2.startswith("# Existing Header\nSome project rules.\n\n")
    assert text2.count(BLOCK_BEGIN) == 1
    assert text2.count(BLOCK_END) == 1

    # 3. Updated (switch level, preserve outside content)
    agents_file.write_text(
        f"# Top\n\n{lite_block}\n\n# Bottom\nKeep me.\n",
        encoding="utf-8",
    )
    action3 = upsert_agents_md(str(agents_file), full_block)
    assert action3 == "updated"
    text3 = agents_file.read_text(encoding="utf-8")
    assert text3.count(BLOCK_BEGIN) == 1
    assert text3.count(BLOCK_END) == 1
    assert "# Top" in text3
    assert "# Bottom\nKeep me." in text3
    assert "sdd → ddd → bdd → tdd → implement" in text3
    assert "sdd → tdd → implement" not in text3


def test_install_vibecode_end_to_end(tmp_path):
    proj = tmp_path / "demo_proj"
    proj.mkdir()

    # Initial install
    res = install_vibecode(str(proj), "lite")
    assert res["level"] == "lite"
    assert res["phases"] == ["sdd", "tdd", "implement"]
    assert res["skill_action"] == "installed"
    assert res["agents_action"] == "created"

    skill_dir = proj / ".agents" / "skills" / VIBECODE_SKILL_NAME
    assert (skill_dir / "SKILL.md").is_file()
    for phase in ("sdd", "ddd", "bdd", "tdd", "implement"):
        assert (skill_dir / phase / "GUIDE.md").is_file()
    for phase in ("sdd", "ddd", "bdd", "tdd"):
        assert (skill_dir / phase / "template.md").is_file()

    # Second run without force -> skipped skill, updated AGENTS.md
    res2 = install_vibecode(str(proj), "standard", force=False)
    assert res2["skill_action"] == "skipped"
    assert res2["agents_action"] == "updated"
    assert "sdd → bdd → tdd → implement" in (proj / "AGENTS.md").read_text(encoding="utf-8")

    # Run with force -> overwritten
    res3 = install_vibecode(str(proj), "full", force=True)
    assert res3["skill_action"] == "overwritten"
    assert res3["agents_action"] == "updated"

    # Symlink replaced when force=True
    proj_link = tmp_path / "symlink_proj"
    skills_parent = proj_link / ".agents" / "skills"
    skills_parent.mkdir(parents=True)
    dummy_target = tmp_path / "dummy_target"
    dummy_target.mkdir()
    symlink_skill_dir = skills_parent / VIBECODE_SKILL_NAME
    os.symlink(str(dummy_target), str(symlink_skill_dir))
    assert os.path.islink(str(symlink_skill_dir))

    res4 = install_vibecode(str(proj_link), "lite", force=True)
    assert res4["skill_action"] == "overwritten"
    assert not os.path.islink(str(symlink_skill_dir))
    assert os.path.isdir(str(symlink_skill_dir))
    assert (symlink_skill_dir / "SKILL.md").is_file()


def test_install_vibecode_errors(tmp_path):
    proj = tmp_path / "err_proj"
    proj.mkdir()

    with pytest.raises(FileNotFoundError):
        install_vibecode(str(proj), "lite", asset_dir=str(tmp_path / "missing_assets"))

    with pytest.raises(ValueError):
        install_vibecode(str(proj), "nonexistent")


def test_asset_integrity():
    assert os.path.isdir(ASSET_DIR)
    md_files = []
    for root, _, files in os.walk(ASSET_DIR):
        for fname in files:
            if fname.endswith(".md"):
                md_files.append(os.path.join(root, fname))

    assert len(md_files) == 10
    for path in md_files:
        content = open(path, "r", encoding="utf-8").read()
        assert content.strip() != ""

    skill_md = os.path.join(ASSET_DIR, "SKILL.md")
    skill_text = open(skill_md, "r", encoding="utf-8").read()
    assert "phase-" not in skill_text

    meta = parse_yaml_frontmatter(skill_md)
    assert meta.get("name") == "vibecoding-driven-dev"


def test_facade_vibecode_init_success(monkeypatch, tmp_path):
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()
    proj = tmp_path / "my_project"
    proj.mkdir()

    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.chdir(proj)
    monkeypatch.setattr(sys, "argv", ["manage_skills.py", "vibecode_init", "lite"])

    rc = manage_skills.main()
    assert rc == 0
    agents_text = (proj / "AGENTS.md").read_text(encoding="utf-8")
    assert "lite" in agents_text
    assert "sdd → tdd → implement" in agents_text
    assert (proj / ".agents" / "skills" / VIBECODE_SKILL_NAME / "SKILL.md").is_file()


def test_facade_vibecode_init_unknown_flag(monkeypatch, tmp_path):
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()
    proj = tmp_path / "my_project"
    proj.mkdir()

    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.chdir(proj)
    monkeypatch.setattr(sys, "argv", ["manage_skills.py", "vibecode_init", "--bogus"])

    rc = manage_skills.main()
    assert rc == 2


def test_facade_vibecode_init_in_home(monkeypatch, tmp_path):
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()

    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.chdir(fake_home)
    monkeypatch.setattr(sys, "argv", ["manage_skills.py", "vibecode_init", "lite"])

    rc = manage_skills.main()
    assert rc == 0
    assert (fake_home / ".agents" / "skills" / "vibecoding-driven-dev" / "SKILL.md").is_file()
    assert (fake_home / "AGENTS.md").is_file()


def test_facade_vibecode_init_missing_target_and_help(monkeypatch, tmp_path):
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))

    monkeypatch.setattr(sys, "argv", ["manage_skills.py", "vibecode-init", "-h"])
    assert manage_skills.main() == 0

    monkeypatch.setattr(
        sys,
        "argv",
        ["manage_skills.py", "--vibecode-init", "standard", str(tmp_path / "does_not_exist")],
    )
    assert manage_skills.main() == 1
