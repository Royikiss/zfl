"""Vibecoding-Driven Development skill installation and AGENTS.md management."""

import os
import shutil

VIBECODE_SKILL_NAME = "vibecoding-driven-dev"
ASSET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", VIBECODE_SKILL_NAME)
BLOCK_BEGIN = "<!-- vibecode:begin -->"
BLOCK_END = "<!-- vibecode:end -->"

ALL_PHASES = ["sdd", "ddd", "bdd", "tdd", "implement"]

VIBECODE_LEVELS = {
    "lite": {
        "phases": ["sdd", "tdd", "implement"],
        "zh": "小项目 / 脚本",
        "en": "small project / script",
    },
    "standard": {
        "phases": ["sdd", "bdd", "tdd", "implement"],
        "zh": "业务功能模块",
        "en": "business feature module",
    },
    "full": {
        "phases": ["sdd", "ddd", "bdd", "tdd", "implement"],
        "zh": "复杂 / 多模块系统",
        "en": "complex multi-module system",
    },
}

DEFAULT_LEVEL = "standard"

LEVEL_ALIASES = {
    "lite": "lite",
    "small": "lite",
    "s": "lite",
    "小": "lite",
    "standard": "standard",
    "medium": "standard",
    "m": "standard",
    "中": "standard",
    "full": "full",
    "large": "full",
    "l": "full",
    "大": "full",
}


def resolve_level(token):
    """Resolve a user-supplied level token or alias to a canonical level name."""
    if not isinstance(token, str):
        return None
    normalized = token.strip().lower()
    return LEVEL_ALIASES.get(normalized)


def render_agents_block(level):
    """Render the managed AGENTS.md block for the given vibecode level."""
    if level not in VIBECODE_LEVELS:
        raise ValueError(f"Unknown vibecode level: {level}")

    info = VIBECODE_LEVELS[level]
    phases = info["phases"]
    skipped = [p for p in ALL_PHASES if p not in phases]

    chain = " → ".join(phases)
    guide_files = "、".join(f"`{p}/GUIDE.md`" for p in phases)

    lines = [
        BLOCK_BEGIN,
        f"## 开发方式：Vibecoding-Driven（{level} · {info['zh']}）",
        "",
        f"本项目的功能开发统一使用技能 `.agents/skills/{VIBECODE_SKILL_NAME}`，流程固定为：",
        "",
        f"**{chain}**",
        "",
    ]

    steps = [
        f"开始前先读 `.agents/skills/{VIBECODE_SKILL_NAME}/SKILL.md`，然后按顺序读：{guide_files}。",
    ]
    if skipped:
        steps.append(f"本项目不做 {'、'.join(skipped)} 阶段，除非用户明确要求。")
    steps.extend([
        "没有规格不写代码；测试不过不开始下一个任务。",
        "修改档位：`mskill vibecode_init <lite|standard|full>`。",
    ])

    for idx, step in enumerate(steps, start=1):
        lines.append(f"{idx}. {step}")

    lines.append(BLOCK_END)
    return "\n".join(lines)


def upsert_agents_md(agents_path, block):
    """Create or idempotently update the vibecode block inside AGENTS.md."""
    if not os.path.exists(agents_path):
        with open(agents_path, "w", encoding="utf-8") as f:
            f.write(block + "\n")
        return "created"

    with open(agents_path, "r", encoding="utf-8") as f:
        content = f.read()

    begin_idx = content.find(BLOCK_BEGIN)
    end_idx = content.find(BLOCK_END, begin_idx + len(BLOCK_BEGIN)) if begin_idx != -1 else -1

    if begin_idx != -1 and end_idx != -1:
        new_content = content[:begin_idx] + block + content[end_idx + len(BLOCK_END):]
        with open(agents_path, "w", encoding="utf-8") as f:
            f.write(new_content)
        return "updated"

    if not content:
        new_content = block + "\n"
    else:
        sep = "\n" if content.endswith("\n") else "\n\n"
        new_content = content + sep + block + "\n"

    with open(agents_path, "w", encoding="utf-8") as f:
        f.write(new_content)
    return "appended"


def install_vibecode(target_root, level, force=False, asset_dir=None):
    """Copy the vibecoding-driven-dev skill to target_root and update AGENTS.md."""
    src_dir = asset_dir if asset_dir is not None else ASSET_DIR
    if not os.path.isdir(src_dir) or not os.path.isfile(os.path.join(src_dir, "SKILL.md")):
        raise FileNotFoundError(f"Vibecode skill asset directory is missing or invalid: {src_dir}")

    if level not in VIBECODE_LEVELS:
        raise ValueError(f"Invalid vibecode level: {level}")

    resolved_root = os.path.abspath(target_root)
    skill_dir = os.path.join(resolved_root, ".agents", "skills", VIBECODE_SKILL_NAME)
    os.makedirs(os.path.dirname(skill_dir), exist_ok=True)

    exists = os.path.lexists(skill_dir)
    if exists and not force:
        skill_action = "skipped"
    else:
        if exists and force:
            if os.path.islink(skill_dir) or os.path.isfile(skill_dir):
                os.unlink(skill_dir)
            else:
                shutil.rmtree(skill_dir)
            skill_action = "overwritten"
        else:
            skill_action = "installed"
        shutil.copytree(
            src_dir,
            skill_dir,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
        )

    agents_path = os.path.join(resolved_root, "AGENTS.md")
    block = render_agents_block(level)
    agents_action = upsert_agents_md(agents_path, block)

    return {
        "level": level,
        "phases": list(VIBECODE_LEVELS[level]["phases"]),
        "skill_dir": skill_dir,
        "skill_action": skill_action,
        "agents_path": agents_path,
        "agents_action": agents_action,
    }
