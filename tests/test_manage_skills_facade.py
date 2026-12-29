"""Unit tests for manage_skills unified dispatch facade."""

import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "python")))

import manage_skills


def test_facade_list_groups_completion_routing():
    with patch("sys.argv", ["manage_skills.py", "--list-groups-completion"]), \
         patch("resolve_skills.cmd_list_groups_completion", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once()


def test_facade_group_list_routing():
    with patch("sys.argv", ["manage_skills.py", "--group-list"]), \
         patch("resolve_skills.cmd_list_groups_detailed", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once()


def test_facade_group_set_routing():
    with patch("sys.argv", ["manage_skills.py", "--group-set", "my-grp", "skill-a", "skill-b"]), \
         patch("resolve_skills.cmd_set_group", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once_with(["my-grp", "skill-a", "skill-b"])


def test_facade_group_rm_routing():
    with patch("sys.argv", ["manage_skills.py", "--group-rm", "my-grp"]), \
         patch("resolve_skills.cmd_rm_group", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once_with("my-grp")


def test_facade_view_routing():
    with patch("sys.argv", ["manage_skills.py", "--view"]), \
         patch("resolve_skills.cmd_view_connected", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once()


def test_facade_translate_all_routing():
    with patch("sys.argv", ["manage_skills.py", "--translate-all"]), \
         patch("preview_skill.cmd_translate_all", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once()


def test_facade_translate_group_routing():
    with patch("sys.argv", ["manage_skills.py", "--translate-group", "uncommon-sales-skills"]), \
         patch("preview_skill.cmd_translate_group", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once_with(["uncommon-sales-skills"], manage_skills.IS_ZH)


def test_facade_set_gemini_key_routing():
    with patch("sys.argv", ["manage_skills.py", "--set-gemini-key", "--status"]), \
         patch("preview_skill.cmd_set_gemini_key", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once_with(["--status"], manage_skills.IS_ZH)


def test_facade_clear_gemini_key_routing():
    with patch("sys.argv", ["manage_skills.py", "--clear-gemini-key"]), \
         patch("preview_skill.cmd_clear_gemini_key", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once_with(manage_skills.IS_ZH)


def test_facade_interactive_translate_routing():
    with patch("sys.argv", ["manage_skills.py", "--interactive-translate", "test-skill"]), \
         patch("preview_skill.cmd_force_translate", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once_with(["test-skill"])


def test_facade_positional_skills_mount_routing():
    with patch("sys.argv", ["manage_skills.py", "skill-a", "skill-b"]), \
         patch("manage_skills.mount_project_skills", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once_with(target_skills=["skill-a", "skill-b"], copy_entity=False)


def test_facade_copy_flag_skills_mount_routing():
    with patch("sys.argv", ["manage_skills.py", "-c", "skill-a", "skill-b"]), \
         patch("manage_skills.mount_project_skills", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once_with(target_skills=["skill-a", "skill-b"], copy_entity=True)


def test_facade_smart_repo_auto_detect_routing():
    with patch("sys.argv", ["manage_skills.py", "anthropics/quickstarts", "skill-1"]), \
         patch("manage_skills.install_skills_workflow", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once_with("anthropics/quickstarts", specific_skills=["skill-1"])


def test_facade_mount_allowed_in_home_directory():
    with patch("sys.argv", ["manage_skills.py", "skill-a"]), \
         patch("manage_skills.mount_project_skills", return_value=0) as mock_mount:
        ret = manage_skills.main()
        assert ret == 0
        mock_mount.assert_called_once_with(target_skills=["skill-a"], copy_entity=False)

    with patch("sys.argv", ["manage_skills.py", "--eject"]), \
         patch("manage_skills.eject_project_skills", return_value=0) as mock_eject:
        ret = manage_skills.main()
        assert ret == 0
        mock_eject.assert_called_once_with(None)


def test_facade_unknown_option_error():
    with patch("sys.argv", ["manage_skills.py", "--some-bogus-option"]):
        ret = manage_skills.main()
        assert ret == 2


def test_uninstall_skill_with_group_cleanup(tmp_path, monkeypatch):
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    skill_a_dir = skills_dir / "skill-a"
    skill_a_dir.mkdir()
    (skill_a_dir / "SKILL.md").write_text("# Skill A")

    test_groups_file = str(tmp_path / "groups.json")
    test_manifest_file = str(tmp_path / "manifest.json")

    import skill_engine._store as store_mod
    monkeypatch.setattr(store_mod, "GROUPS_FILE", test_groups_file)
    monkeypatch.setattr(store_mod, "MANIFEST_FILE", test_manifest_file)
    monkeypatch.setattr(manage_skills, "SKILLS_DIR", str(skills_dir))
    monkeypatch.setattr(manage_skills, "GROUPS_FILE", test_groups_file)
    monkeypatch.setattr(manage_skills, "MANIFEST_FILE", test_manifest_file)

    init_groups = {
        "dev": {
            "name": "Dev",
            "ordered": False,
            "skills": ["skill-a", "skill-b"]
        }
    }
    store_mod.save_groups(init_groups)
    store_mod.save_manifest({"skill-a": {"repo_url": "dummy"}})

    # Test user says 'y' to remove from group
    with patch("sys.stdin.isatty", return_value=True), \
         patch("manage_skills.safe_input", return_value="y"):
        ret = manage_skills.uninstall_skill_workflow("skill-a")
        assert ret == 0
        assert not skill_a_dir.exists()
        updated_groups = store_mod.load_groups()
        assert "skill-a" not in updated_groups["dev"]["skills"]
        assert updated_groups["dev"]["skills"] == ["skill-b"]


def test_prompt_install_new_skills_auto_join_group(tmp_path, monkeypatch):
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()

    test_groups_file = str(tmp_path / "groups.json")
    test_manifest_file = str(tmp_path / "manifest.json")

    import skill_engine._store as store_mod
    monkeypatch.setattr(store_mod, "GROUPS_FILE", test_groups_file)
    monkeypatch.setattr(store_mod, "MANIFEST_FILE", test_manifest_file)
    monkeypatch.setattr(manage_skills, "SKILLS_DIR", str(skills_dir))
    monkeypatch.setattr(manage_skills, "GROUPS_FILE", test_groups_file)
    monkeypatch.setattr(manage_skills, "MANIFEST_FILE", test_manifest_file)

    init_groups = {
        "my-team": {
            "name": "My Team",
            "ordered": False,
            "skills": ["old-skill"]
        }
    }
    store_mod.save_groups(init_groups)

    # Prepare dummy new skill bundle
    src_skill_dir = tmp_path / "src_skill"
    src_skill_dir.mkdir()
    (src_skill_dir / "SKILL.md").write_text("# New Skill")

    newly_available = {
        "owner__repo": {
            "meta": {"repo_url": "https://github.com/owner/repo", "owner": "owner", "repo": "repo"},
            "cache_dir": str(tmp_path),
            "latest_commit": "abcdef1234567890",
            "current_skills": ["old-skill"],
            "skills": [{
                "name": "new-skill",
                "dir_path": str(src_skill_dir),
                "rel_subpath": "new-skill",
                "description": "A new skill",
                "file_count": 1
            }]
        }
    }

    # Simulate user entering 'y' to install, and 'y' to join group 'my-team'
    inputs = iter(["y", "y"])
    with patch("sys.stdin.isatty", return_value=True), \
         patch("manage_skills.safe_input", side_effect=lambda prompt: next(inputs)):
        manage_skills.prompt_install_new_skills(newly_available)

    # Verify skill installed
    dest_path = skills_dir / "new-skill"
    assert dest_path.exists()
    assert (dest_path / "SKILL.md").exists()

    # Verify skill added to group
    updated_groups = store_mod.load_groups()
    assert "new-skill" in updated_groups["my-team"]["skills"]
    assert updated_groups["my-team"]["skills"] == ["old-skill", "new-skill"]


def test_update_skills_workflow_deprecated_skill_group_removal(tmp_path, monkeypatch):
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    skill_a_dir = skills_dir / "skill-a"
    skill_a_dir.mkdir()
    (skill_a_dir / "SKILL.md").write_text("# Skill A")

    test_groups_file = str(tmp_path / "groups.json")
    test_manifest_file = str(tmp_path / "manifest.json")

    import skill_engine._store as store_mod
    monkeypatch.setattr(store_mod, "GROUPS_FILE", test_groups_file)
    monkeypatch.setattr(store_mod, "MANIFEST_FILE", test_manifest_file)
    monkeypatch.setattr(manage_skills, "SKILLS_DIR", str(skills_dir))
    monkeypatch.setattr(manage_skills, "GROUPS_FILE", test_groups_file)
    monkeypatch.setattr(manage_skills, "MANIFEST_FILE", test_manifest_file)

    init_groups = {
        "dev": {
            "name": "Dev",
            "ordered": False,
            "skills": ["skill-a", "skill-b"]
        }
    }
    store_mod.save_groups(init_groups)
    store_mod.save_manifest({
        "skill-a": {
            "repo_url": "https://github.com/owner/repo",
            "owner": "owner",
            "repo": "repo",
            "cache_name": "owner__repo",
            "subpath": "skills/skill-a",
            "commit_hash": "1111111"
        }
    })

    empty_cache_dir = tmp_path / "cache_empty"
    empty_cache_dir.mkdir()

    with patch("manage_skills.clone_or_fetch_repo", return_value=str(empty_cache_dir)), \
         patch("manage_skills.get_repo_head_commit", return_value="2222222"), \
         patch("manage_skills.scan_skills_in_dir", return_value=[]), \
         patch("sys.stdin.isatty", return_value=True), \
         patch("manage_skills.safe_input", return_value="y"):
        ret = manage_skills.update_skills_workflow(target_skills=["skill-a"])
        assert ret == 0
        updated_groups = store_mod.load_groups()
        assert "skill-a" not in updated_groups["dev"]["skills"]
        assert updated_groups["dev"]["skills"] == ["skill-b"]


def test_facade_group_add_and_remove_routing(tmp_path, monkeypatch):
    test_groups_file = str(tmp_path / "groups.json")
    import skill_engine._store as store_mod
    monkeypatch.setattr(store_mod, "GROUPS_FILE", test_groups_file)
    init_groups = {
        "dev": {
            "name": "Dev",
            "ordered": False,
            "skills": ["skill-a"]
        }
    }
    store_mod.save_groups(init_groups)

    # CLI --group-add dev skill-b
    with patch("sys.argv", ["manage_skills.py", "--group-add", "dev", "skill-b"]):
        ret = manage_skills.main()
        assert ret == 0
        groups = store_mod.load_groups()
        assert groups["dev"]["skills"] == ["skill-a", "skill-b"]

    # CLI --group-remove dev skill-a
    with patch("sys.argv", ["manage_skills.py", "--group-remove", "dev", "skill-a"]):
        ret = manage_skills.main()
        assert ret == 0
        groups = store_mod.load_groups()
        assert groups["dev"]["skills"] == ["skill-b"]


def test_interactive_rm_on_skill_node(tmp_path, monkeypatch):
    test_groups_file = str(tmp_path / "groups.json")
    import skill_engine._store as store_mod
    monkeypatch.setattr(store_mod, "GROUPS_FILE", test_groups_file)
    init_groups = {
        "dev": {
            "name": "Dev",
            "ordered": False,
            "skills": ["skill-a", "skill-b"]
        }
    }
    store_mod.save_groups(init_groups)

    import resolve_skills
    # Focusing on tree-formatted child node '  ├── skill-a'
    with patch("resolve_skills.safe_input", side_effect=["y", ""]):
        ret = resolve_skills.cmd_interactive_rm(["  ├── skill-a"])
        assert ret == 0
        groups = store_mod.load_groups()
        assert groups["dev"]["skills"] == ["skill-b"]


def test_interactive_set_add_and_move_to_existing_group(tmp_path, monkeypatch):
    test_groups_file = str(tmp_path / "groups.json")
    import skill_engine._store as store_mod
    monkeypatch.setattr(store_mod, "GROUPS_FILE", test_groups_file)
    init_groups = {
        "dev": {
            "name": "Dev",
            "ordered": False,
            "skills": ["skill-a"]
        },
        "ops": {
            "name": "Ops",
            "ordered": False,
            "skills": ["skill-b"]
        }
    }
    store_mod.save_groups(init_groups)

    import resolve_skills

    # 1. Test Option 1 (Add to existing group 'dev')
    with patch("resolve_skills.safe_input", side_effect=["1", "1", ""]):
        resolve_skills.interactive_set(["skill-c"])
        groups = store_mod.load_groups()
        assert groups["dev"]["skills"] == ["skill-a", "skill-c"]

    # 2. Test Option 2 (Move skill-c from dev to ops)
    with patch("resolve_skills.safe_input", side_effect=["2", "ops", ""]):
        resolve_skills.interactive_set(["skill-c"])
        groups = store_mod.load_groups()
        assert "skill-c" not in groups["dev"]["skills"]
        assert "skill-c" in groups["ops"]["skills"]


def test_facade_reconcile_routing():
    with patch("sys.argv", ["manage_skills.py", "--reconcile"]), \
         patch("manage_skills.reconcile_manifest_workflow", return_value=0) as mock_fn:
        ret = manage_skills.main()
        assert ret == 0
        mock_fn.assert_called_once()


def test_interactive_unlink_multi_selection():
    # Multi-selection: skill-a, skill-b, skill-c where skill-a and skill-b are connected
    mock_connected = [
        {"name": "skill-a", "is_link": True, "mode": "symlink"},
        {"name": "skill-b", "is_link": False, "mode": "copy"},
    ]
    with patch("manage_skills.get_connected_skills", return_value=mock_connected), \
         patch("manage_skills.safe_input", side_effect=["y", ""]), \
         patch("manage_skills.unlink_project_skills", return_value=0) as mock_unlink:
        ret = manage_skills.interactive_unlink_workflow(["skill-a", "skill-b", "skill-c"])
        assert ret == 0
        mock_unlink.assert_called_once_with(["skill-a", "skill-b"])


def test_interactive_update_multi_selection():
    with patch("manage_skills.safe_input", return_value=""), \
         patch("manage_skills.update_skills_workflow", return_value=0) as mock_update:
        ret = manage_skills.interactive_update_workflow(["skill-1", "skill-2"])
        assert ret == 0
        mock_update.assert_called_once_with(target_skills=["skill-1", "skill-2"])


def test_interactive_unbind_multi_selection(tmp_path, monkeypatch):
    test_manifest = {
        "skill-tracked-1": {"repo_url": "https://github.com/a/b"},
        "skill-tracked-2": {"repo_url": "https://github.com/c/d"},
    }
    with patch("manage_skills.load_manifest", return_value=test_manifest), \
         patch("manage_skills.safe_input", side_effect=["y", ""]), \
         patch("manage_skills.unbind_skills_workflow", return_value=0) as mock_unbind:
        ret = manage_skills.interactive_unbind_workflow(["skill-tracked-1", "skill-tracked-2", "local-skill"])
        assert ret == 0
        mock_unbind.assert_called_once_with(["skill-tracked-1", "skill-tracked-2"])


def test_interactive_edit_multi_selection(tmp_path, monkeypatch):
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    s1 = skills_dir / "s1"
    s1.mkdir()
    f1 = s1 / "SKILL.md"
    f1.write_text("# S1")

    s2 = skills_dir / "s2"
    s2.mkdir()
    f2 = s2 / "SKILL.md"
    f2.write_text("# S2")

    monkeypatch.setattr(manage_skills, "SKILLS_DIR", str(skills_dir))
    with patch("subprocess.run") as mock_run:
        ret = manage_skills.interactive_edit_workflow(["s1", "s2"])
        assert ret == 0
        mock_run.assert_called_once()
        args = mock_run.call_args[0][0]
        assert str(f1) in args
        assert str(f2) in args


def test_interactive_group_rm_multi_selection(tmp_path, monkeypatch):
    test_groups_file = str(tmp_path / "groups.json")
    import skill_engine._store as store_mod
    monkeypatch.setattr(store_mod, "GROUPS_FILE", test_groups_file)
    init_groups = {
        "grp1": {"name": "G1", "ordered": False, "skills": ["skill-x"]},
        "grp2": {"name": "G2", "ordered": False, "skills": ["skill-y"]},
    }
    store_mod.save_groups(init_groups)

    import resolve_skills
    # Multi-selection: delete both grp1 and grp2
    with patch("resolve_skills.safe_input", side_effect=["y", ""]):
        ret = resolve_skills.cmd_interactive_rm(["group:grp1", "group:grp2"])
        assert ret == 0
        groups = store_mod.load_groups()
        assert "grp1" not in groups
        assert "grp2" not in groups


def test_facade_promote_routing():
    for alias in ("promote", "--promote", "adopt", "--adopt"):
        with patch("sys.argv", ["manage_skills.py", alias, "my-skill", "--no-link"]), \
             patch("manage_skills.promote_project_skills", return_value=0) as mock_fn:
            ret = manage_skills.main()
            assert ret == 0
            mock_fn.assert_called_once_with(["my-skill", "--no-link"])


def _setup_promote_env(tmp_path, monkeypatch):
    import skill_engine._mount as mount_mod
    import skill_engine._store as store_mod

    global_dir = tmp_path / "global_skills"
    global_dir.mkdir()
    proj_dir = tmp_path / "project_repo"
    (proj_dir / ".git").mkdir(parents=True)
    proj_skills = proj_dir / ".agents" / "skills"
    proj_skills.mkdir(parents=True)

    manifest_file = str(tmp_path / "manifest.json")
    monkeypatch.setattr(store_mod, "SKILLS_DIR", str(global_dir))
    monkeypatch.setattr(mount_mod, "SKILLS_DIR", str(global_dir))
    monkeypatch.setattr(manage_skills, "SKILLS_DIR", str(global_dir))
    monkeypatch.setattr(store_mod, "MANIFEST_FILE", manifest_file)
    monkeypatch.setattr(manage_skills, "MANIFEST_FILE", manifest_file)
    monkeypatch.chdir(proj_dir)
    return global_dir, proj_dir, proj_skills, store_mod


def _write_skill(base_dir, name, desc="Sample skill"):
    sdir = base_dir / name
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n", encoding="utf-8")
    return sdir


def test_promote_cli_flags_and_errors(tmp_path, monkeypatch):
    global_dir, proj_dir, proj_skills, _ = _setup_promote_env(tmp_path, monkeypatch)
    _write_skill(proj_skills, "wf-one")

    assert manage_skills.promote_project_skills(["--help"]) == 0
    assert manage_skills.promote_project_skills(["--unknown-flag"]) == 2
    assert manage_skills.promote_project_skills(["wf-one", "--as"]) == 2
    assert manage_skills.promote_project_skills(["wf-one", "--as="]) == 2
    assert manage_skills.promote_project_skills(["wf-one", "wf-two", "--as", "x"]) == 2

    # Single auto-detected skill with --as and --no-link
    ret = manage_skills.promote_project_skills(["wf-one", "--as", "wf-global", "--no-link"])
    assert ret == 0
    assert (global_dir / "wf-global" / "SKILL.md").is_file()
    assert not (proj_skills / "wf-one").exists()
    assert not (proj_skills / "wf-global").exists()


def test_promote_all_and_non_tty_multi_skill_guard(tmp_path, monkeypatch):
    global_dir, proj_dir, proj_skills, _ = _setup_promote_env(tmp_path, monkeypatch)
    _write_skill(proj_skills, "flow-a")
    _write_skill(proj_skills, "flow-b")

    # Non-TTY without args or --all returns 1 with guidance
    with patch("sys.stdin.isatty", return_value=False):
        ret = manage_skills.promote_project_skills([])
        assert ret == 1
        assert not (global_dir / "flow-a").exists()

    # --all promotes all local skills and symlinks back
    ret_all = manage_skills.promote_project_skills(["--all"])
    assert ret_all == 0
    assert (global_dir / "flow-a" / "SKILL.md").is_file()
    assert (global_dir / "flow-b" / "SKILL.md").is_file()
    assert (proj_skills / "flow-a").is_symlink()
    assert (proj_skills / "flow-b").is_symlink()


def test_promote_interactive_select_and_conflict_unbinds_manifest(tmp_path, monkeypatch):
    global_dir, proj_dir, proj_skills, store_mod = _setup_promote_env(tmp_path, monkeypatch)
    _write_skill(global_dir, "tracked-skill", desc="Old remote version")
    store_mod.save_manifest({
        "tracked-skill": {"repo_url": "https://github.com/owner/repo", "commit_hash": "abc1234"}
    })

    _write_skill(proj_skills, "tracked-skill", desc="New local version")
    _write_skill(proj_skills, "brand-new", desc="Fresh local workflow")

    # Select item 1 ('brand-new' or 'tracked-skill' sorted alphabetically -> 1=brand-new, 2=tracked-skill)
    # Choose '1 2', then answer 'y' to overwrite tracked-skill
    inputs = iter(["1 2", "y"])
    with patch("sys.stdin.isatty", return_value=True), \
         patch("manage_skills.safe_input", side_effect=lambda _prompt: next(inputs)):
        ret = manage_skills.promote_project_skills([])
        assert ret == 0

    assert (global_dir / "brand-new" / "SKILL.md").is_file()
    assert "New local version" in (global_dir / "tracked-skill" / "SKILL.md").read_text(encoding="utf-8")
    assert (proj_skills / "brand-new").is_symlink()
    assert (proj_skills / "tracked-skill").is_symlink()

    # Overwritten tracked skill should be unbound from remote manifest
    updated_manifest = store_mod.load_manifest()
    assert "tracked-skill" not in updated_manifest





