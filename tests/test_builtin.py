"""Unit and facade tests for skill_engine._builtin and mskill builtin."""

import os
import sys
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "python")))

import manage_skills
from skill_engine import (
    ASSETS_ROOT,
    BUILTIN_INIT_COMMANDS,
    list_builtin_skills,
    get_builtin_skill,
    install_builtin_skill,
    parse_yaml_frontmatter,
)


def test_list_builtin_skills_discovers_official_skills():
    skills = list_builtin_skills()
    names = [s["name"] for s in skills]
    assert "adaptive-skill-architect" in names
    assert "vibecoding-driven-dev" in names

    by_name = {s["name"]: s for s in skills}
    arch = by_name["adaptive-skill-architect"]
    assert arch["frontmatter_name"] == "adaptive-skill-architect"
    assert "meta-cognitive Skill architect" in arch["description"]
    assert arch["file_count"] >= 1
    assert arch["init_command"] is None

    vibe = by_name["vibecoding-driven-dev"]
    assert vibe["init_command"] == BUILTIN_INIT_COMMANDS["vibecoding-driven-dev"]
    assert vibe["file_count"] == 10

    assert list_builtin_skills(assets_root="/nonexistent/path/for/zfl/test") == []


def test_adaptive_skill_architect_asset_integrity():
    skill_md = os.path.join(ASSETS_ROOT, "adaptive-skill-architect", "SKILL.md")
    assert os.path.isfile(skill_md)

    meta = parse_yaml_frontmatter(skill_md)
    assert meta.get("name") == "adaptive-skill-architect"
    assert meta.get("description")

    content = open(skill_md, "r", encoding="utf-8").read()
    assert "# Adaptive Skill Architect" in content
    assert "# 20. Final Operating Directive" in content
    assert content.rstrip().endswith(
        "It is to reliably convert working knowledge into reusable AI capabilities."
    )


def test_get_builtin_skill():
    arch = get_builtin_skill("adaptive-skill-architect")
    assert arch is not None
    assert arch["name"] == "adaptive-skill-architect"

    assert get_builtin_skill("nonexistent-skill") is None
    assert get_builtin_skill("") is None
    assert get_builtin_skill(None) is None


def test_install_builtin_skill_project_lifecycle(tmp_path):
    proj = tmp_path / "demo_proj"
    proj.mkdir()

    # Initial install
    res1 = install_builtin_skill("adaptive-skill-architect", target_root=str(proj))
    assert res1["name"] == "adaptive-skill-architect"
    assert res1["scope"] == "project"
    assert res1["action"] == "installed"
    dest = proj / ".agents" / "skills" / "adaptive-skill-architect"
    assert (dest / "SKILL.md").is_file()

    # Repeat without force -> skipped
    res2 = install_builtin_skill("adaptive-skill-architect", target_root=str(proj), force=False)
    assert res2["action"] == "skipped"

    # Repeat with force -> overwritten
    res3 = install_builtin_skill("adaptive-skill-architect", target_root=str(proj), force=True)
    assert res3["action"] == "overwritten"
    assert (dest / "SKILL.md").is_file()

    # Replace existing symlink when force=True
    symlink_proj = tmp_path / "symlink_proj"
    skills_parent = symlink_proj / ".agents" / "skills"
    skills_parent.mkdir(parents=True)
    dummy_target = tmp_path / "dummy_target"
    dummy_target.mkdir()
    symlink_dest = skills_parent / "adaptive-skill-architect"
    os.symlink(str(dummy_target), str(symlink_dest))
    assert os.path.islink(str(symlink_dest))

    res4 = install_builtin_skill("adaptive-skill-architect", target_root=str(symlink_proj), force=True)
    assert res4["action"] == "overwritten"
    assert not os.path.islink(str(symlink_dest))
    assert (symlink_dest / "SKILL.md").is_file()


def test_install_builtin_skill_global_lifecycle(tmp_path):
    global_skills = tmp_path / "global_skills"
    res1 = install_builtin_skill(
        "adaptive-skill-architect",
        to_global=True,
        skills_dir=str(global_skills),
    )
    assert res1["scope"] == "global"
    assert res1["action"] == "installed"
    assert (global_skills / "adaptive-skill-architect" / "SKILL.md").is_file()

    res2 = install_builtin_skill(
        "adaptive-skill-architect",
        to_global=True,
        force=False,
        skills_dir=str(global_skills),
    )
    assert res2["action"] == "skipped"


def test_install_builtin_skill_unknown_raises(tmp_path):
    with pytest.raises(KeyError):
        install_builtin_skill("does-not-exist", target_root=str(tmp_path))


def test_facade_builtin_list_and_completion(monkeypatch, tmp_path, capsys):
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()
    global_skills = fake_home / ".agents" / "skills"
    global_skills.mkdir(parents=True)
    proj = tmp_path / "my_project"
    proj.mkdir()

    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setattr(manage_skills, "SKILLS_DIR", str(global_skills))
    monkeypatch.chdir(proj)

    for argv in (["manage_skills.py", "builtin"], ["manage_skills.py", "builtin", "list"]):
        monkeypatch.setattr(sys, "argv", argv)
        assert manage_skills.main() == 0
        out = capsys.readouterr().out
        assert "adaptive-skill-architect" in out
        assert "vibecoding-driven-dev" in out

    monkeypatch.setattr(sys, "argv", ["manage_skills.py", "--list-builtin-completion"])
    assert manage_skills.main() == 0
    comp_out = capsys.readouterr().out
    assert "adaptive-skill-architect:" in comp_out
    assert "vibecoding-driven-dev:" in comp_out


def test_facade_builtin_install_project_and_global(monkeypatch, tmp_path):
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()
    global_skills = fake_home / ".agents" / "skills"
    global_skills.mkdir(parents=True)
    proj = tmp_path / "my_project"
    proj.mkdir()

    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setattr(manage_skills, "SKILLS_DIR", str(global_skills))

    # 1. Project install from project cwd
    monkeypatch.chdir(proj)
    monkeypatch.setattr(sys, "argv", ["manage_skills.py", "builtin", "adaptive-skill-architect"])
    assert manage_skills.main() == 0
    assert (proj / ".agents" / "skills" / "adaptive-skill-architect" / "SKILL.md").is_file()

    # 2. Global install works even when cwd == HOME
    monkeypatch.chdir(fake_home)
    monkeypatch.setattr(
        sys,
        "argv",
        ["manage_skills.py", "builtin", "install", "adaptive-skill-architect", "--global"],
    )
    assert manage_skills.main() == 0
    assert (global_skills / "adaptive-skill-architect" / "SKILL.md").is_file()

    # 3. Install without --global when cwd == HOME mounts into ~/.agents/skills/
    monkeypatch.setattr(sys, "argv", ["manage_skills.py", "builtin", "vibecoding-driven-dev"])
    assert manage_skills.main() == 0
    assert (fake_home / ".agents" / "skills" / "vibecoding-driven-dev" / "SKILL.md").is_file()

    # 4. --all --force --dir installs both official skills into target dir
    other_proj = tmp_path / "other_project"
    other_proj.mkdir()
    monkeypatch.setattr(
        sys,
        "argv",
        ["manage_skills.py", "builtin", "--all", "--force", "--dir", str(other_proj)],
    )
    assert manage_skills.main() == 0
    assert (other_proj / ".agents" / "skills" / "adaptive-skill-architect" / "SKILL.md").is_file()
    assert (other_proj / ".agents" / "skills" / "vibecoding-driven-dev" / "SKILL.md").is_file()


def test_facade_builtin_errors_and_help(monkeypatch, tmp_path):
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()
    proj = tmp_path / "my_project"
    proj.mkdir()

    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.chdir(proj)

    monkeypatch.setattr(sys, "argv", ["manage_skills.py", "builtin", "-h"])
    assert manage_skills.main() == 0

    monkeypatch.setattr(sys, "argv", ["manage_skills.py", "builtin", "nonexistent"])
    assert manage_skills.main() == 1

    monkeypatch.setattr(sys, "argv", ["manage_skills.py", "builtin", "--bogus"])
    assert manage_skills.main() == 2

    monkeypatch.setattr(sys, "argv", ["manage_skills.py", "builtin", "--global", "--dir", str(proj), "adaptive-skill-architect"])
    assert manage_skills.main() == 2

    monkeypatch.setattr(sys, "argv", ["manage_skills.py", "builtin", "--dir"])
    assert manage_skills.main() == 2
