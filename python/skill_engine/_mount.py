"""Project-level skill mount, link, eject, and sync engine."""

import os
import shutil
from datetime import datetime

from ._store import SKILLS_DIR, atomic_save_json, load_manifest
from ._display import clean_item_id
from ._frontmatter import parse_yaml_frontmatter
from ._groups import resolve_group_targets


def get_project_skills_dir(project_root=None):
    """
    Return the absolute path of .agents/skills for the given project root.
    If project_root is None, auto-discovers up to the git repository root.
    """
    if project_root:
        return os.path.join(os.path.abspath(project_root), ".agents", "skills")

    curr = os.path.abspath(os.getcwd())
    while True:
        candidate = os.path.join(curr, ".agents", "skills")
        if os.path.exists(candidate) and os.path.isdir(candidate):
            return candidate
        parent = os.path.dirname(curr)
        if parent == curr:
            break
        if os.path.exists(os.path.join(curr, ".git")):
            break
        curr = parent
    return os.path.join(os.getcwd(), ".agents", "skills")


def get_connected_skills(project_root=None):
    """
    Inspect skills mounted in the project directory.
    Returns a sorted list of dicts with skill details.
    """
    proj_skills_dir = get_project_skills_dir(project_root)
    if not os.path.exists(proj_skills_dir):
        return []

    items = sorted(os.listdir(proj_skills_dir))
    connected = []

    for name in items:
        item_path = os.path.join(proj_skills_dir, name)
        is_link = os.path.islink(item_path)
        real_target = os.path.realpath(item_path) if is_link else item_path
        is_broken = is_link and not os.path.exists(real_target)

        connected.append({
            "name": name,
            "path": item_path,
            "is_link": is_link,
            "mode": "symlink" if is_link else "copy",
            "target_path": real_target,
            "is_broken": is_broken
        })

    return connected


def mount_skills_to_project(target_skills, copy_entity=False, project_root=None):
    """
    Mount (symlink or copy) global skills into project .agents/skills/.
    Automatically resolves group identifiers.
    Returns: {"resolved": list, "success": list, "failed": list}
    """
    resolved = resolve_group_targets(target_skills)
    if not resolved:
        return {"resolved": [], "success": [], "failed": []}

    proj_skills_dir = get_project_skills_dir(project_root)
    os.makedirs(proj_skills_dir, exist_ok=True)

    success_list = []
    failed_list = []

    for skill in resolved:
        src = os.path.join(SKILLS_DIR, skill)
        dest = os.path.join(proj_skills_dir, skill)

        if not os.path.isdir(src):
            failed_list.append({"name": skill, "error": f"Global skill does not exist in {SKILLS_DIR}/"})
            continue

        if os.path.lexists(dest):
            try:
                if os.path.islink(dest) or os.path.isfile(dest):
                    os.unlink(dest)
                elif os.path.isdir(dest):
                    shutil.rmtree(dest)
            except Exception as e:
                failed_list.append({"name": skill, "error": f"Failed to clear existing destination: {e}"})
                continue

        try:
            if copy_entity:
                shutil.copytree(src, dest, symlinks=True)
            else:
                os.symlink(src, dest)
            success_list.append(skill)
        except Exception as e:
            failed_list.append({"name": skill, "error": str(e)})

    return {
        "resolved": resolved,
        "success": success_list,
        "failed": failed_list
    }


def unlink_skills_from_project(target_skills=None, unlink_all=False, project_root=None):
    """
    Safely unlink or remove skills from project directory without touching the global library.
    Returns: {"removed": list, "failed": list, "empty_dir": bool}
    """
    proj_skills_dir = get_project_skills_dir(project_root)
    if not os.path.exists(proj_skills_dir):
        return {"removed": [], "failed": [], "empty_dir": True}

    connected = get_connected_skills(project_root)
    all_names = [c["name"] for c in connected]

    to_remove = []
    if unlink_all:
        to_remove = all_names
    elif target_skills:
        resolved = resolve_group_targets(target_skills)
        to_remove = [s for s in resolved if s in all_names]
    else:
        return {"removed": [], "failed": [], "empty_dir": len(all_names) == 0}

    removed_list = []
    failed_list = []

    for name in to_remove:
        dest_path = os.path.join(proj_skills_dir, name)
        try:
            if os.path.islink(dest_path) or os.path.isfile(dest_path):
                os.unlink(dest_path)
            elif os.path.isdir(dest_path):
                shutil.rmtree(dest_path)
            removed_list.append(name)
        except Exception as e:
            failed_list.append({"name": name, "error": str(e)})

    # Clean up empty parent directories
    empty_dir = False
    try:
        if os.path.exists(proj_skills_dir) and not os.listdir(proj_skills_dir):
            os.rmdir(proj_skills_dir)
            empty_dir = True
            agents_dir = os.path.dirname(proj_skills_dir)
            if os.path.exists(agents_dir) and not os.listdir(agents_dir):
                os.rmdir(agents_dir)
    except Exception:
        pass

    return {
        "removed": removed_list,
        "failed": failed_list,
        "empty_dir": empty_dir
    }


def eject_skills_in_project(target_skills=None, project_root=None):
    """
    Convert symlinked skills in project directory into standalone physical copies.
    Returns: {"ejected": list, "skipped": list, "failed": list}
    """
    proj_skills_dir = get_project_skills_dir(project_root)
    if not os.path.exists(proj_skills_dir):
        return {"ejected": [], "skipped": [], "failed": []}

    connected = get_connected_skills(project_root)
    symlinked_map = {c["name"]: c for c in connected if c["is_link"]}

    to_eject_names = []
    skipped_list = []

    if target_skills:
        resolved = resolve_group_targets(target_skills)
        for s in resolved:
            if s in symlinked_map:
                to_eject_names.append(s)
            else:
                skipped_list.append(s)
    else:
        to_eject_names = list(symlinked_map.keys())

    ejected_list = []
    failed_list = []

    for name in to_eject_names:
        item_path = os.path.join(proj_skills_dir, name)
        real_src = os.path.realpath(item_path)
        if not os.path.exists(real_src):
            failed_list.append({"name": name, "error": f"Symlink target does not exist: {real_src}"})
            continue

        try:
            os.unlink(item_path)
            shutil.copytree(real_src, item_path, symlinks=True)
            ejected_list.append(name)
        except Exception as e:
            failed_list.append({"name": name, "error": str(e)})

    return {
        "ejected": ejected_list,
        "skipped": skipped_list,
        "failed": failed_list
    }


def export_project_manifest(project_root=None):
    """
    Generate and save .skillsrc specification for declarative tracking.
    Returns the generated dict or None on error.
    """
    root = os.path.abspath(project_root or os.getcwd())
    connected = get_connected_skills(root)
    if not connected:
        return None

    manifest = load_manifest()
    skills_map = {}

    for item in connected:
        name = item["name"]
        meta = manifest.get(name, {})
        skills_map[name] = {
            "mode": item["mode"],
            "source": meta.get("repo_url") or "local",
            "branch": meta.get("branch") or "HEAD",
            "commit": meta.get("commit_hash") or "unknown",
            "subpath": meta.get("subpath") or ""
        }

    rc_data = {
        "version": 1,
        "exported_at": datetime.now().isoformat(),
        "skills": skills_map
    }

    rc_path = os.path.join(root, ".skillsrc")
    if atomic_save_json(rc_path, rc_data):
        return rc_data
    return None


def read_project_manifest(project_root=None):
    """
    Find and load .skillsrc or .skillsrc.json from project root.
    Returns dict or None if not found.
    """
    root = os.path.abspath(project_root or os.getcwd())
    for fname in (".skillsrc", ".skillsrc.json"):
        path = os.path.join(root, fname)
        if os.path.exists(path):
            import json
            try:
                with open(path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return None
    return None


def _is_valid_skill_name(name):
    """Validate that a skill directory name is a safe single path segment."""
    if not isinstance(name, str) or not name:
        return False
    if name != name.strip() or name in (".", "..") or name.startswith("."):
        return False
    if "/" in name or "\\" in name or "\0" in name:
        return False
    if any(ch.isspace() for ch in name):
        return False
    return True


def list_promotable_skills(project_root=None):
    """
    List physical (non-symlink) skill directories in project .agents/skills/.
    Returns a sorted list of dicts describing each local skill directory.
    """
    proj_skills_dir = get_project_skills_dir(project_root)
    if not os.path.exists(proj_skills_dir):
        return []
    if os.path.realpath(proj_skills_dir) == os.path.realpath(SKILLS_DIR):
        return []

    promotable = []
    for name in sorted(os.listdir(proj_skills_dir)):
        item_path = os.path.join(proj_skills_dir, name)
        if os.path.islink(item_path) or not os.path.isdir(item_path):
            continue
        skill_md = os.path.join(item_path, "SKILL.md")
        has_skill_md = os.path.isfile(skill_md)
        meta = parse_yaml_frontmatter(skill_md) if has_skill_md else {}
        global_path = os.path.join(SKILLS_DIR, name)
        promotable.append({
            "name": name,
            "path": item_path,
            "has_skill_md": has_skill_md,
            "description": meta.get("description", ""),
            "exists_globally": os.path.lexists(global_path),
            "global_path": global_path,
        })
    return promotable


def _cleanup_path(path):
    """Remove a file, symlink, or directory tree if it exists."""
    if not os.path.lexists(path):
        return
    if os.path.islink(path) or os.path.isfile(path):
        os.unlink(path)
    elif os.path.isdir(path):
        shutil.rmtree(path)


def promote_skills_from_project(
    target_skills=None,
    link_back=True,
    force=False,
    rename_to=None,
    project_root=None,
):
    """
    Transfer physical skill directories from project .agents/skills/ into global SKILLS_DIR.
    Optionally replaces the project copy with a symlink back to the global skill.
    Returns: {"promoted": list, "skipped": list, "conflicts": list, "failed": list, "empty_dir": bool}
    """
    result = {
        "promoted": [],
        "skipped": [],
        "conflicts": [],
        "failed": [],
        "empty_dir": False,
    }

    proj_skills_dir = get_project_skills_dir(project_root)
    if os.path.realpath(proj_skills_dir) == os.path.realpath(SKILLS_DIR):
        result["failed"].append({
            "name": "",
            "error": "Project skills directory is the same as global skills directory",
        })
        return result

    if not os.path.exists(proj_skills_dir):
        if target_skills:
            for raw in target_skills:
                cleaned = clean_item_id(raw) or str(raw)
                result["failed"].append({
                    "name": cleaned,
                    "error": "Project .agents/skills/ directory does not exist",
                })
        return result

    if target_skills is None:
        candidates = [
            item["name"]
            for item in list_promotable_skills(project_root)
            if item["has_skill_md"]
        ]
    else:
        candidates = []
        seen = set()
        for raw in target_skills:
            cleaned = clean_item_id(raw)
            name = cleaned if cleaned else str(raw).strip()
            if name and name not in seen:
                seen.add(name)
                candidates.append(name)

    if rename_to is not None:
        if not _is_valid_skill_name(rename_to):
            result["failed"].append({
                "name": str(rename_to),
                "error": "Invalid target skill name",
            })
            return result
        if len(candidates) != 1:
            result["failed"].append({
                "name": rename_to,
                "error": "--as can only be used when promoting a single skill",
            })
            return result

    for src_name in candidates:
        if not _is_valid_skill_name(src_name):
            result["failed"].append({
                "name": src_name,
                "error": "Invalid skill name",
            })
            continue

        src_path = os.path.join(proj_skills_dir, src_name)
        if not os.path.lexists(src_path):
            result["failed"].append({
                "name": src_name,
                "error": "Skill does not exist in project .agents/skills/",
            })
            continue

        if os.path.islink(src_path):
            result["skipped"].append({
                "name": src_name,
                "reason": "already_symlink",
            })
            continue

        if not os.path.isdir(src_path):
            result["failed"].append({
                "name": src_name,
                "error": "Not a directory",
            })
            continue

        if not os.path.isfile(os.path.join(src_path, "SKILL.md")):
            result["failed"].append({
                "name": src_name,
                "error": "Missing SKILL.md in skill directory",
            })
            continue

        dest_name = rename_to if rename_to else src_name
        global_dest = os.path.join(SKILLS_DIR, dest_name)

        if link_back and dest_name != src_name:
            link_path = os.path.join(proj_skills_dir, dest_name)
            if os.path.lexists(link_path):
                result["failed"].append({
                    "name": src_name,
                    "error": f"Cannot symlink as '{dest_name}': path already exists in project .agents/skills/",
                })
                continue

        existed_globally = os.path.lexists(global_dest)
        if existed_globally and not force:
            result["conflicts"].append({
                "name": src_name,
                "global_name": dest_name,
                "global_path": global_dest,
            })
            continue

        os.makedirs(SKILLS_DIR, exist_ok=True)
        staging = os.path.join(SKILLS_DIR, f".promote_{dest_name}_{os.getpid()}")
        backup = os.path.join(SKILLS_DIR, f".backup_{dest_name}_{os.getpid()}")
        moved_to_backup = False

        try:
            _cleanup_path(staging)
            _cleanup_path(backup)
            shutil.copytree(
                src_path,
                staging,
                symlinks=True,
                ignore=shutil.ignore_patterns(".git"),
            )
            if existed_globally:
                os.replace(global_dest, backup)
                moved_to_backup = True
            os.replace(staging, global_dest)
            if moved_to_backup:
                _cleanup_path(backup)
                moved_to_backup = False
        except Exception as e:
            if moved_to_backup and not os.path.lexists(global_dest) and os.path.lexists(backup):
                try:
                    os.replace(backup, global_dest)
                except Exception:
                    pass
            try:
                _cleanup_path(staging)
            except Exception:
                pass
            result["failed"].append({
                "name": src_name,
                "error": str(e),
            })
            continue

        try:
            shutil.rmtree(src_path)
            if link_back:
                link_path = os.path.join(proj_skills_dir, dest_name)
                os.symlink(global_dest, link_path)
                final_proj_path = link_path
            else:
                final_proj_path = None
        except Exception as e:
            result["failed"].append({
                "name": src_name,
                "error": str(e),
            })
            continue

        result["promoted"].append({
            "name": src_name,
            "global_name": dest_name,
            "global_path": global_dest,
            "project_path": final_proj_path,
            "linked_back": link_back,
            "overwritten": existed_globally,
        })

    if not link_back:
        try:
            if os.path.exists(proj_skills_dir) and not os.listdir(proj_skills_dir):
                os.rmdir(proj_skills_dir)
                result["empty_dir"] = True
                agents_dir = os.path.dirname(proj_skills_dir)
                if os.path.exists(agents_dir) and not os.listdir(agents_dir):
                    os.rmdir(agents_dir)
        except Exception:
            pass

    return result
