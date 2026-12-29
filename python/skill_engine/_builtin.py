"""Built-in official skills discovery and installation engine."""

import fnmatch
import os
import shutil

from ._store import SKILLS_DIR

from ._frontmatter import parse_yaml_frontmatter

ASSETS_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
BUILTIN_INIT_COMMANDS = {
    "vibecoding-driven-dev": "mskill vibecode_init",
}
_IGNORE_PATTERNS = ("__pycache__", "*.pyc", ".DS_Store")


def _is_ignored(name):
    return any(fnmatch.fnmatch(name, pat) for pat in _IGNORE_PATTERNS)


def list_builtin_skills(assets_root=None):
    """Discover all built-in official skills bundled in assets_root."""
    root = os.path.abspath(assets_root) if assets_root is not None else ASSETS_ROOT
    if not os.path.isdir(root):
        return []

    skills = []
    for entry in sorted(os.listdir(root)):
        if _is_ignored(entry):
            continue
        entry_path = os.path.join(root, entry)
        skill_md = os.path.join(entry_path, "SKILL.md")
        if not os.path.isdir(entry_path) or not os.path.isfile(skill_md):
            continue

        meta = parse_yaml_frontmatter(skill_md)
        file_count = 0
        for cur_root, dirs, files in os.walk(entry_path):
            dirs[:] = [d for d in dirs if not _is_ignored(d)]
            for fname in files:
                if not _is_ignored(fname):
                    file_count += 1

        skills.append({
            "name": entry,
            "frontmatter_name": meta.get("name") or entry,
            "description": meta.get("description") or "",
            "path": entry_path,
            "file_count": file_count,
            "init_command": BUILTIN_INIT_COMMANDS.get(entry),
        })

    return skills


def get_builtin_skill(name, assets_root=None):
    """Return metadata dict for a built-in skill by directory or frontmatter name."""
    if not isinstance(name, str) or not name.strip():
        return None
    target = name.strip()
    for item in list_builtin_skills(assets_root=assets_root):
        if item["name"] == target or item["frontmatter_name"] == target:
            return item
    return None


def install_builtin_skill(
    name,
    target_root=None,
    to_global=False,
    force=False,
    assets_root=None,
    skills_dir=None,
):
    """Copy a built-in official skill into a project or global ~/.local/share/mskill/."""
    info = get_builtin_skill(name, assets_root=assets_root)
    if info is None:
        raise KeyError(f"Unknown built-in skill: {name}")

    src_dir = info["path"]
    if not os.path.isdir(src_dir) or not os.path.isfile(os.path.join(src_dir, "SKILL.md")):
        raise FileNotFoundError(f"Built-in skill asset is missing or invalid: {src_dir}")

    if to_global:
        base_dir = (
            os.path.abspath(skills_dir)
            if skills_dir is not None
            else os.path.abspath(SKILLS_DIR)
        )
        dest = os.path.join(base_dir, info["name"])
        scope = "global"
    else:
        resolved_root = os.path.abspath(target_root if target_root is not None else os.getcwd())
        dest = os.path.join(resolved_root, ".agents", "skills", info["name"])
        scope = "project"

    os.makedirs(os.path.dirname(dest), exist_ok=True)
    exists = os.path.lexists(dest)
    if exists and not force:
        action = "skipped"
    else:
        if exists:
            if os.path.islink(dest) or os.path.isfile(dest):
                os.unlink(dest)
            else:
                shutil.rmtree(dest)
            action = "overwritten"
        else:
            action = "installed"
        shutil.copytree(
            src_dir,
            dest,
            ignore=shutil.ignore_patterns(*_IGNORE_PATTERNS),
        )

    return {
        "name": info["name"],
        "dest": dest,
        "scope": scope,
        "action": action,
        "init_command": info["init_command"],
    }
