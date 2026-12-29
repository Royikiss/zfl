"""Unit tests for skill_engine._mount."""

import os
import sys
import tempfile
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "python")))

from skill_engine import (
    get_project_skills_dir, get_connected_skills, mount_skills_to_project,
    unlink_skills_from_project, eject_skills_in_project,
    export_project_manifest, read_project_manifest,
    list_promotable_skills, promote_skills_from_project
)
import skill_engine._mount as mount_mod
import skill_engine._store as store_mod


@pytest.fixture
def mock_env(monkeypatch, tmp_path):
    """Set up global skills directory and project root."""
    global_dir = tmp_path / "global_skills"
    global_dir.mkdir()
    project_dir = tmp_path / "my_project"
    project_dir.mkdir()

    # Create dummy global skills
    s1 = global_dir / "skill-alpha"
    s1.mkdir()
    (s1 / "SKILL.md").write_text("# Skill Alpha\nDescription of Alpha")

    s2 = global_dir / "skill-beta"
    s2.mkdir()
    (s2 / "SKILL.md").write_text("# Skill Beta\nDescription of Beta")

    monkeypatch.setattr(mount_mod, "SKILLS_DIR", str(global_dir))
    monkeypatch.setattr(store_mod, "SKILLS_DIR", str(global_dir))

    return {
        "global_dir": str(global_dir),
        "project_dir": str(project_dir)
    }


def test_get_project_skills_dir(mock_env):
    proj = mock_env["project_dir"]
    expected = os.path.join(proj, ".agents", "skills")
    assert get_project_skills_dir(proj) == expected


def test_mount_symlinks(mock_env):
    proj = mock_env["project_dir"]
    res = mount_skills_to_project(["skill-alpha"], copy_entity=False, project_root=proj)

    assert res["resolved"] == ["skill-alpha"]
    assert res["success"] == ["skill-alpha"]
    assert res["failed"] == []

    # Check file system
    conn = get_connected_skills(proj)
    assert len(conn) == 1
    assert conn[0]["name"] == "skill-alpha"
    assert conn[0]["is_link"] is True
    assert conn[0]["mode"] == "symlink"
    assert conn[0]["is_broken"] is False


def test_mount_copy(mock_env):
    proj = mock_env["project_dir"]
    res = mount_skills_to_project(["skill-beta"], copy_entity=True, project_root=proj)

    assert res["success"] == ["skill-beta"]
    conn = get_connected_skills(proj)
    assert len(conn) == 1
    assert conn[0]["name"] == "skill-beta"
    assert conn[0]["is_link"] is False
    assert conn[0]["mode"] == "copy"


def test_eject_skills(mock_env):
    proj = mock_env["project_dir"]
    # First mount as symlink
    mount_skills_to_project(["skill-alpha"], copy_entity=False, project_root=proj)
    conn_before = get_connected_skills(proj)
    assert conn_before[0]["is_link"] is True

    # Eject symlink to physical copy
    res = eject_skills_in_project(["skill-alpha"], project_root=proj)
    assert "skill-alpha" in res["ejected"]
    assert res["failed"] == []

    conn_after = get_connected_skills(proj)
    assert len(conn_after) == 1
    assert conn_after[0]["name"] == "skill-alpha"
    assert conn_after[0]["is_link"] is False
    assert conn_after[0]["mode"] == "copy"


def test_unlink_skills(mock_env):
    proj = mock_env["project_dir"]
    mount_skills_to_project(["skill-alpha", "skill-beta"], copy_entity=False, project_root=proj)
    assert len(get_connected_skills(proj)) == 2

    res = unlink_skills_from_project(["skill-alpha"], project_root=proj)
    assert res["removed"] == ["skill-alpha"]
    assert res["failed"] == []

    conn_remaining = get_connected_skills(proj)
    assert len(conn_remaining) == 1
    assert conn_remaining[0]["name"] == "skill-beta"


def test_manifest_export_and_read(mock_env):
    proj = mock_env["project_dir"]
    mount_skills_to_project(["skill-alpha"], copy_entity=False, project_root=proj)
    mount_skills_to_project(["skill-beta"], copy_entity=True, project_root=proj)

    res = export_project_manifest(project_root=proj)
    assert res is not None
    rc_path = os.path.join(proj, ".skillsrc")
    assert os.path.exists(rc_path)

    data = read_project_manifest(project_root=proj)
    assert data is not None
    assert "skills" in data
    assert "skill-alpha" in data["skills"]
    assert data["skills"]["skill-alpha"]["mode"] == "symlink"
    assert "skill-beta" in data["skills"]
    assert data["skills"]["skill-beta"]["mode"] == "copy"


def _create_project_skill(proj_dir, name, description="Local workflow skill", with_skill_md=True, with_scripts=True, with_git=False):
    skill_dir = os.path.join(proj_dir, ".agents", "skills", name)
    os.makedirs(skill_dir, exist_ok=True)
    if with_skill_md:
        with open(os.path.join(skill_dir, "SKILL.md"), "w", encoding="utf-8") as f:
            f.write(f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n")
    if with_scripts:
        scripts_dir = os.path.join(skill_dir, "scripts")
        os.makedirs(scripts_dir, exist_ok=True)
        with open(os.path.join(scripts_dir, "run.sh"), "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\necho ok\n")
    if with_git:
        git_dir = os.path.join(skill_dir, ".git")
        os.makedirs(git_dir, exist_ok=True)
        with open(os.path.join(git_dir, "HEAD"), "w", encoding="utf-8") as f:
            f.write("ref: refs/heads/main\n")
    return skill_dir


def test_list_promotable_skills_filters_symlinks_and_parses_metadata(mock_env):
    proj = mock_env["project_dir"]
    mount_skills_to_project(["skill-alpha"], copy_entity=False, project_root=proj)
    _create_project_skill(proj, "local-flow", description="My project flow")
    _create_project_skill(proj, "skill-beta", description="Local beta override")
    _create_project_skill(proj, "broken-dir", with_skill_md=False, with_scripts=False)

    items = list_promotable_skills(project_root=proj)
    names = [i["name"] for i in items]
    assert "skill-alpha" not in names  # symlink excluded
    assert names == ["broken-dir", "local-flow", "skill-beta"]

    by_name = {i["name"]: i for i in items}
    assert by_name["local-flow"]["has_skill_md"] is True
    assert by_name["local-flow"]["description"] == "My project flow"
    assert by_name["local-flow"]["exists_globally"] is False
    assert by_name["skill-beta"]["exists_globally"] is True
    assert by_name["broken-dir"]["has_skill_md"] is False


def test_promote_default_move_and_symlink_back(mock_env):
    proj = mock_env["project_dir"]
    global_dir = mock_env["global_dir"]
    _create_project_skill(proj, "my-workflow", description="Captured flow", with_scripts=True, with_git=True)

    res = promote_skills_from_project(["my-workflow"], link_back=True, project_root=proj)
    assert len(res["promoted"]) == 1
    assert res["failed"] == []
    assert res["conflicts"] == []
    assert res["skipped"] == []

    info = res["promoted"][0]
    assert info["name"] == "my-workflow"
    assert info["global_name"] == "my-workflow"
    assert info["linked_back"] is True
    assert info["overwritten"] is False

    global_skill = os.path.join(global_dir, "my-workflow")
    proj_skill = os.path.join(proj, ".agents", "skills", "my-workflow")
    assert os.path.isdir(global_skill)
    assert os.path.isfile(os.path.join(global_skill, "SKILL.md"))
    assert os.path.isfile(os.path.join(global_skill, "scripts", "run.sh"))
    assert not os.path.exists(os.path.join(global_skill, ".git"))
    assert os.path.islink(proj_skill)
    assert os.path.realpath(proj_skill) == os.path.realpath(global_skill)


def test_promote_no_link_cleans_empty_project_dirs(mock_env):
    proj = mock_env["project_dir"]
    global_dir = mock_env["global_dir"]
    _create_project_skill(proj, "one-off-flow")

    res = promote_skills_from_project(["one-off-flow"], link_back=False, project_root=proj)
    assert len(res["promoted"]) == 1
    assert res["promoted"][0]["linked_back"] is False
    assert res["promoted"][0]["project_path"] is None
    assert res["empty_dir"] is True

    assert os.path.isdir(os.path.join(global_dir, "one-off-flow"))
    assert not os.path.exists(os.path.join(proj, ".agents", "skills"))
    assert not os.path.exists(os.path.join(proj, ".agents"))


def test_promote_conflict_and_force_overwrite(mock_env):
    proj = mock_env["project_dir"]
    global_dir = mock_env["global_dir"]
    _create_project_skill(proj, "skill-alpha", description="Project version of alpha")

    # Without force -> conflict, both global & project untouched
    res = promote_skills_from_project(["skill-alpha"], link_back=True, force=False, project_root=proj)
    assert res["promoted"] == []
    assert len(res["conflicts"]) == 1
    assert res["conflicts"][0]["global_name"] == "skill-alpha"
    proj_skill = os.path.join(proj, ".agents", "skills", "skill-alpha")
    assert os.path.isdir(proj_skill) and not os.path.islink(proj_skill)
    with open(os.path.join(global_dir, "skill-alpha", "SKILL.md"), "r", encoding="utf-8") as f:
        assert "Description of Alpha" in f.read()

    # With force -> overwrites global and symlinks back
    res_force = promote_skills_from_project(["skill-alpha"], link_back=True, force=True, project_root=proj)
    assert len(res_force["promoted"]) == 1
    assert res_force["promoted"][0]["overwritten"] is True
    assert res_force["conflicts"] == []
    assert os.path.islink(proj_skill)
    with open(os.path.join(global_dir, "skill-alpha", "SKILL.md"), "r", encoding="utf-8") as f:
        assert "Project version of alpha" in f.read()


def test_promote_rename_and_validation_guards(mock_env):
    proj = mock_env["project_dir"]
    global_dir = mock_env["global_dir"]
    _create_project_skill(proj, "local-a")
    _create_project_skill(proj, "local-b")

    # Rename single skill
    res = promote_skills_from_project(["local-a"], link_back=True, rename_to="global-a", project_root=proj)
    assert len(res["promoted"]) == 1
    assert res["promoted"][0]["global_name"] == "global-a"
    assert os.path.isdir(os.path.join(global_dir, "global-a"))
    assert not os.path.lexists(os.path.join(proj, ".agents", "skills", "local-a"))
    assert os.path.islink(os.path.join(proj, ".agents", "skills", "global-a"))

    # Invalid rename target
    res_bad_name = promote_skills_from_project(["local-b"], rename_to="../evil", project_root=proj)
    assert len(res_bad_name["failed"]) == 1
    assert res_bad_name["promoted"] == []

    # Invalid source traversal name
    res_bad_src = promote_skills_from_project(["../outside"], project_root=proj)
    assert len(res_bad_src["failed"]) == 1

    # Multi-skill with rename_to rejected
    _create_project_skill(proj, "local-c")
    res_multi = promote_skills_from_project(["local-b", "local-c"], rename_to="single-name", project_root=proj)
    assert len(res_multi["failed"]) == 1
    assert res_multi["promoted"] == []


def test_promote_skips_symlink_rejects_missing_skill_md_and_same_dir(mock_env):
    proj = mock_env["project_dir"]
    global_dir = mock_env["global_dir"]

    mount_skills_to_project(["skill-alpha"], copy_entity=False, project_root=proj)
    _create_project_skill(proj, "no-md", with_skill_md=False, with_scripts=False)

    res = promote_skills_from_project(["skill-alpha", "no-md"], project_root=proj)
    assert res["promoted"] == []
    assert res["skipped"] == [{"name": "skill-alpha", "reason": "already_symlink"}]
    assert len(res["failed"]) == 1
    assert res["failed"][0]["name"] == "no-md"

    # Same directory guard (when project .agents/skills resolves to global SKILLS_DIR)
    fake_home_proj = os.path.dirname(os.path.dirname(global_dir))
    same_root = os.path.join(proj, "same_root")
    os.makedirs(os.path.join(same_root, ".agents"), exist_ok=True)
    os.symlink(global_dir, os.path.join(same_root, ".agents", "skills"))
    assert list_promotable_skills(project_root=same_root) == []
    res_same = promote_skills_from_project(["skill-alpha"], project_root=same_root)
    assert res_same["promoted"] == []
    assert len(res_same["failed"]) == 1
