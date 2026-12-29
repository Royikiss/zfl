#!/usr/bin/env python3
import getpass
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# Ensure skill_engine can be imported
_current_dir = os.path.dirname(os.path.abspath(__file__))
if _current_dir not in sys.path:
    sys.path.insert(0, _current_dir)

from skill_engine._display import strip_ansi, clean_item_id, circled_num, truncate_display, IS_ZH
from skill_engine._store import get_zfl_data_dir, atomic_save_json, DATA_DIR, SKILLS_DIR
from skill_engine._translations import DEFAULT_TRANSLATIONS, load_user_translations
from skill_engine._groups import resolve_group_targets, get_group
from skill_engine._secrets import load_secret, save_secret, delete_secret, has_secret
from skill_engine._llm import (
    LLM_PROVIDERS,
    call_llm_json,
    clear_llm_config,
    get_last_llm_error,
    get_llm_status_summary,
    list_llm_models,
    normalize_provider,
    resolve_llm_config,
    save_llm_config,
)

DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
DEFAULT_GEMINI_THINKING_LEVEL = "LOW"
_LAST_GEMINI_ERROR = ""


def _get_llm_effective_config():
    """Resolve effective LLM config while honoring preview_skill.load_secret patches in tests."""
    cfg = resolve_llm_config()
    if not cfg.get("api_key"):
        patched_key = load_secret("gemini_api_key")
        if patched_key:
            cfg = dict(cfg)
            cfg["api_key"] = patched_key
            cfg["has_api_key"] = True
            if not cfg.get("base_url"):
                cfg["provider"] = "gemini-native"
                cfg["protocol"] = "gemini-native"
                cfg["base_url"] = LLM_PROVIDERS["gemini-native"]["base_url"]
            if not cfg.get("model"):
                cfg["model"] = (os.environ.get("ZFL_GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip()
    return cfg


def _get_gemini_config():
    """Return (api_key, model) for the active LLM (or legacy Gemini API key)."""
    cfg = _get_llm_effective_config()
    return cfg.get("api_key", ""), cfg.get("model") or DEFAULT_GEMINI_MODEL


def _call_gemini_json(prompt, timeout=15):
    """Call the configured LLM API (OpenAI-compatible or Gemini native) expecting JSON."""
    global _LAST_GEMINI_ERROR
    _LAST_GEMINI_ERROR = ""
    cfg = _get_llm_effective_config()
    if not cfg.get("api_key") and "localhost" not in (cfg.get("base_url") or "") and "127.0.0.1" not in (cfg.get("base_url") or ""):
        return None
    result = call_llm_json(prompt, timeout=timeout, config=cfg)
    _LAST_GEMINI_ERROR = get_last_llm_error()
    return result


def translate_via_gemini(text, to_lang='zh-CN'):
    """Backend 0: Gemini AI single-text translation."""
    if not text or not text.strip():
        return None
    prompt = (
        f"Translate the following AI agent skill text into {to_lang}. "
        "Keep technical terms/abbreviations (e.g. API, Git, SQL, QBR) natural and accurate. "
        'Return JSON only: {"text": "<translated>"}\n\n'
        f"Text: {text.strip()}"
    )
    res = _call_gemini_json(prompt)
    if isinstance(res, dict):
        translated = (res.get("text") or "").strip()
        if translated and translated.lower() != text.strip().lower():
            return translated
    return None


def translate_skill_via_gemini(en_name, en_desc, to_lang='zh-CN'):
    """Translate a skill's name and description together via Gemini AI in one request."""
    prompt = (
        f"You are translating an AI Agent skill card into concise, idiomatic {to_lang}.\n"
        "- name_zh: concise Chinese title (typically 2-10 chars, keep well-known abbreviations like QBR/API/Git if clearer).\n"
        "- desc_zh: accurate, natural Chinese description.\n"
        'Return JSON only: {"name_zh": "...", "desc_zh": "..."}\n\n'
        f"name: {en_name}\n"
        f"description: {en_desc}"
    )
    res = _call_gemini_json(prompt)
    if isinstance(res, dict):
        zh_name = (res.get("name_zh") or "").strip()
        zh_desc = (res.get("desc_zh") or "").strip()
        if zh_name or zh_desc:
            return zh_name or None, zh_desc or None
    return None, None


def translate_skills_batch_via_gemini(items, to_lang='zh-CN'):
    """
    Translate a batch of skills [(skill_id, en_name, en_desc), ...] in ONE Gemini request.
    Returns dict mapping skill_id -> (zh_name, zh_desc).
    """
    if not items:
        return {}
    payload_items = [
        {"id": s, "name": en_name, "description": en_desc}
        for s, en_name, en_desc in items
    ]
    prompt = (
        f"You are translating a group of AI Agent skill cards into concise, idiomatic {to_lang}.\n"
        "For EVERY item in the input JSON array, translate its name and description:\n"
        "- name_zh: concise Chinese title (typically 2-10 chars, keep well-known abbreviations like QBR/API/Git if clearer).\n"
        "- desc_zh: accurate, natural Chinese description.\n"
        'Return a JSON object mapping each exact "id" to {"name_zh": "...", "desc_zh": "..."}.\n'
        "Do not omit any id.\n\n"
        f"Input:\n{json.dumps(payload_items, ensure_ascii=False)}"
    )
    res = _call_gemini_json(prompt, timeout=30)
    mapped = {}
    if isinstance(res, dict):
        # Support direct {id: {name_zh, desc_zh}} or wrapped {"items": [...]}
        if "items" in res and isinstance(res["items"], list):
            for entry in res["items"]:
                if isinstance(entry, dict) and entry.get("id"):
                    sid = str(entry["id"])
                    zh_n = (entry.get("name_zh") or "").strip()
                    zh_d = (entry.get("desc_zh") or "").strip()
                    if zh_n or zh_d:
                        mapped[sid] = (zh_n or None, zh_d or None)
        else:
            for sid, val in res.items():
                if isinstance(val, dict):
                    zh_n = (val.get("name_zh") or "").strip()
                    zh_d = (val.get("desc_zh") or "").strip()
                    if zh_n or zh_d:
                        mapped[str(sid)] = (zh_n or None, zh_d or None)
    return mapped


def translate_skill_metadata(en_name, en_desc, to_lang='zh-CN'):
    """
    Translate a skill's (name, description) pair.
    Uses Gemini AI in a single structured call when configured, otherwise falls back
    to translate_text() (Google GTX -> MyMemory).
    """
    api_key, _ = _get_gemini_config()
    if api_key:
        zh_name, zh_desc = translate_skill_via_gemini(en_name, en_desc, to_lang)
        if zh_name or zh_desc:
            return zh_name, zh_desc
    zh_name = translate_text(en_name) if to_lang == 'zh-CN' else translate_text(en_name, to_lang)
    zh_desc = (translate_text(en_desc) if to_lang == 'zh-CN' else translate_text(en_desc, to_lang)) if en_desc else None
    return zh_name, zh_desc


def translate_via_google(text, to_lang='zh-CN'):
    """
    Backend 1: Google public GTX API (1.5s timeout).
    Returns translated string or None on failure.
    """
    url = ("https://translate.googleapis.com/translate_a/single"
           "?client=gtx&sl=auto&tl=" + to_lang
           + "&dt=t&q=" + urllib.parse.quote(text))
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=1.5) as response:
            body = response.read().decode('utf-8')
            # Google returns HTML "Sorry..." when rate-limited — detect and bail
            if body.lstrip().startswith('<'):
                return None
            res = json.loads(body)
            translated = "".join([item[0] for item in res[0] if item[0]])
            return translated if translated else None
    except Exception:
        return None


def translate_via_mymemory(text, to_lang='zh-CN'):
    """
    Backend 2: MyMemory free API (no key, ~1000 words/day/IP, 3s timeout).
    Returns translated string or None on failure.
    """
    # MyMemory uses 'en|zh-CN' style langpair
    langpair = "en|" + to_lang
    url = ("https://api.mymemory.translated.net/get"
           "?q=" + urllib.parse.quote(text)
           + "&langpair=" + urllib.parse.quote(langpair))
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=3) as response:
            res = json.loads(response.read().decode('utf-8'))
            if res.get('responseStatus') == 200:
                translated = res.get('responseData', {}).get('translatedText', '')
                # MyMemory echoes the source when it fails
                if translated and translated.lower() != text.lower():
                    return translated
            return None
    except Exception:
        return None


def translate_text(text, to_lang='zh-CN'):
    """
    Unified translation entry point with automatic fallback chain:
      1. Google GTX  (fastest, sometimes rate-limited)
      2. MyMemory    (free, no auth, ~500 chars/request limit)
    For long texts (>450 chars), splits into sentence-boundary chunks
    so MyMemory can handle them, then rejoins the results.
    Returns translated string, or None if all backends fail.
    """
    raw_text = text.strip()
    # --- Try Gemini AI first if configured ---
    api_key, _ = _get_gemini_config()
    if api_key:
        result = translate_via_gemini(raw_text, to_lang)
        if result:
            return result

    # --- Try Google first (handles any length) ---
    result = translate_via_google(raw_text, to_lang)
    if result and result.strip():
        if result.strip().lower() != raw_text.lower():
            return result.strip()

    # --- Fallback: MyMemory with chunking for long texts ---
    CHUNK_LIMIT = 450
    if len(raw_text) <= CHUNK_LIMIT:
        res = translate_via_mymemory(raw_text, to_lang)
        if res and res.strip():
            return res.strip()

    # If it is a hyphenated/underscored identifier (e.g. template-skill), try replacing with spaces
    if ("-" in raw_text or "_" in raw_text) and " " not in raw_text:
        cleaned = raw_text.replace("-", " ").replace("_", " ")
        res = translate_via_google(cleaned, to_lang) or translate_via_mymemory(cleaned, to_lang)
        if res and res.strip():
            return res.strip()

    # Split into sentences at '. ', '! ', '? ', '; ' boundaries
    import re as _re
    sentences = _re.split(r'(?<=[.!?;])\s+', text.strip())
    chunks, current = [], ""
    for sent in sentences:
        if len(current) + len(sent) + 1 <= CHUNK_LIMIT:
            current = (current + " " + sent).strip() if current else sent
        else:
            if current:
                chunks.append(current)
            # If a single sentence exceeds limit, hard-split by word
            if len(sent) > CHUNK_LIMIT:
                words = sent.split()
                part = ""
                for w in words:
                    if len(part) + len(w) + 1 <= CHUNK_LIMIT:
                        part = (part + " " + w).strip() if part else w
                    else:
                        if part:
                            chunks.append(part)
                        part = w
                current = part
            else:
                current = sent
    if current:
        chunks.append(current)

    translated_parts = []
    any_translated = False
    for chunk in chunks:
        part = translate_via_mymemory(chunk, to_lang)
        if part and part.strip() and part.strip().lower() != chunk.strip().lower():
            translated_parts.append(part.strip())
            any_translated = True
        else:
            translated_parts.append(chunk)

    return " ".join(translated_parts) if any_translated else None

def parse_md_content(path):
    """
    Parse a markdown file into YAML frontmatter dict and body text.
    """
    if not os.path.exists(path):
        return None, None
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception:
        return None, None

    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
    if m:
        frontmatter = m.group(1)
        body = content[m.end():]
        data = {}
        current_key = None
        for line in frontmatter.split("\n"):
            if not line.strip():
                continue
            if line.startswith(" ") or line.startswith("\t"):
                if current_key:
                    val = line.strip()
                    if val.startswith("-"):
                        data[current_key] += "\n" + val
                    else:
                        data[current_key] += " " + val
            else:
                if ":" in line:
                    key, val = line.split(":", 1)
                    current_key = key.strip()
                    data[current_key] = val.strip()
        
        name = data.get("name", "")
        desc = data.get("description", "")
        if desc.startswith(">"):
            desc = desc[1:]
        desc = desc.replace("\n> ", "\n").replace("\n>", "\n").strip()
        return {"name": name, "description": desc}, body
    return None, content


def format_markdown_line(line):
    """Format markdown line with syntax highlights for terminal preview."""
    # Headers
    if line.startswith("# "):
        return f"\033[1;36m■ {line[2:].strip()}\033[0m"
    if line.startswith("## "):
        return f"\033[1;34m▶ {line[3:].strip()}\033[0m"
    if line.startswith("### "):
        return f"\033[1;33m◆ {line[4:].strip()}\033[0m"
    if line.startswith("#### "):
        return f"\033[1;35m▪ {line[5:].strip()}\033[0m"
    # Blockquotes / Alerts
    if line.startswith("> [!NOTE]") or line.startswith("> [!TIP]"):
        return f"\033[1;36m  💡 {line[2:].strip()}\033[0m"
    if line.startswith("> [!IMPORTANT]") or line.startswith("> [!WARNING]"):
        return f"\033[1;33m  ⚠️  {line[2:].strip()}\033[0m"
    if line.startswith("> "):
        return f"\033[0;90m  │ {line[2:].strip()}\033[0m"
    # List items
    if re.match(r"^[-*]\s+", line):
        return f"\033[0;32m  • \033[0;37m{line[2:].strip()}\033[0m"
    m_num = re.match(r"^(\d+)\.\s+(.*)", line)
    if m_num:
        return f"\033[0;33m  {m_num.group(1)}. \033[0;37m{m_num.group(2)}\033[0m"
    # Code block marker
    if line.startswith("```"):
        return f"\033[0;90m  ───────────────────────────────────────────\033[0m"
    return f"  {line}"

def print_hotkeys_footer(is_zh):
    CYAN = "\033[1;36m"
    WHITE = "\033[1;37m"
    YELLOW = "\033[1;33m"
    GREEN = "\033[1;32m"
    GREY = "\033[0;90m"
    RESET = "\033[0m"

    if is_zh:
        print(f"\n{CYAN}╭───────────────────────── ⌨️  快捷键操作全览 ─────────────────────────╮{RESET}")
        print(f"{CYAN}│{RESET}  {YELLOW}🌿 浏览:{RESET}  {WHITE}[Tab / → / ←]{RESET} 折叠/展开组  │  {WHITE}[Ctrl-O]{RESET} 全展/全折  │  {WHITE}[空格]{RESET} 多选")
        print(f"{CYAN}│{RESET}  {YELLOW}⚡ 管理:{RESET}  {WHITE}[Ctrl-G]{RESET} 分组/移入    │  {WHITE}[Ctrl-D]{RESET} 移出/解散组  │  {WHITE}[Ctrl-N]{RESET} 安装新技能")
        print(f"{CYAN}│{RESET}           {WHITE}[Ctrl-U]{RESET} 检查更新    │  {WHITE}[Ctrl-B]{RESET} 解绑Git     │  {WHITE}[Ctrl-T]{RESET} 重新翻译")
        print(f"{CYAN}│{RESET}           {WHITE}[Ctrl-E]{RESET} 编辑SKILL   │  {WHITE}[Ctrl-X]{RESET} 项目解挂    │  {WHITE}[Ctrl-V]{RESET} 预览折行")
        print(f"{CYAN}│{RESET}  {GREEN}🚀 执行:{RESET}  {WHITE}[Enter]{RESET} 软链接到项目  │  {WHITE}[Alt-C]{RESET} 拷贝实体副本")
        print(f"{CYAN}╰─────────────────────────────────────────────────────────────────────╯{RESET}")
    else:
        print(f"\n{CYAN}╭───────────────────────── ⌨️  Hotkeys Reference ──────────────────────╮{RESET}")
        print(f"{CYAN}│{RESET}  {YELLOW}🌿 Browse:{RESET} {WHITE}[Tab / → / ←]{RESET} Toggle Group │ {WHITE}[Ctrl-O]{RESET} Toggle All │ {WHITE}[Space]{RESET} Multi")
        print(f"{CYAN}│{RESET}  {YELLOW}⚡ Manage:{RESET} {WHITE}[Ctrl-G]{RESET} Groups/Add    │ {WHITE}[Ctrl-D]{RESET} Remove/Disband │ {WHITE}[Ctrl-N]{RESET} Install")
        print(f"{CYAN}│{RESET}           {WHITE}[Ctrl-U]{RESET} Update        │ {WHITE}[Ctrl-B]{RESET} Unbind Git   │ {WHITE}[Ctrl-T]{RESET} Translate")
        print(f"{CYAN}│{RESET}           {WHITE}[Ctrl-E]{RESET} Edit SKILL    │ {WHITE}[Ctrl-X]{RESET} Unlink Proj  │ {WHITE}[Ctrl-V]{RESET} Wrap Preview")
        print(f"{CYAN}│{RESET}  {GREEN}🚀 Action:{RESET} {WHITE}[Enter]{RESET} Symlink        │ {WHITE}[Alt-C]{RESET} Copy Entity")
        print(f"{CYAN}╰─────────────────────────────────────────────────────────────────────╯{RESET}")

def translate_all_workflow(is_zh):
    skills_dir = SKILLS_DIR
    if not os.path.exists(skills_dir):
        print(f"未检测到 {skills_dir} 目录。" if is_zh else f"No {skills_dir} found.")
        return 0
    cache_path = os.path.join(DATA_DIR, "skills_zh.json")
    user_translations = load_user_translations()
    all_skills = [d for d in sorted(os.listdir(skills_dir)) if os.path.isdir(os.path.join(skills_dir, d))]
    
    untranslated = [
        s for s in all_skills 
        if (s not in user_translations or user_translations[s].get("name_zh") in (None, "", s) or not user_translations[s].get("desc_zh"))
    ]
    if not untranslated:
        print("\033[1;32m[✓] 所有本地技能均已具备中文翻译缓存！\033[0m" if is_zh else "\033[1;32m[✓] All skills already translated!\033[0m")
        return 0
        
    print(f"\033[1;36m==> 正在为 {len(untranslated)} 个尚未翻译的技能批量拉取中文译名与描述...\033[0m" if is_zh else f"\033[1;36m==> Translating {len(untranslated)} skills...\033[0m")
    success = 0
    for s in untranslated:
        en_path = os.path.join(skills_dir, s, "SKILL.md")
        en_meta, _ = parse_md_content(en_path)
        if not en_meta:
            continue
        en_name = en_meta.get("name") or s
        en_desc = en_meta.get("description") or ""
        zh_name, zh_desc = translate_skill_metadata(en_name, en_desc)
        has_real_name = bool(zh_name and zh_name.strip().lower() != en_name.strip().lower())
        has_real_desc = bool(zh_desc and zh_desc.strip().lower() != en_desc.strip().lower())
        if has_real_name or has_real_desc:
            user_translations[s] = {
                "name_zh": zh_name if has_real_name else en_name,
                "desc_zh": zh_desc if has_real_desc else en_desc
            }
            success += 1
            print(f"  \033[1;32m✓\033[0m {s} -> {zh_name or en_name}")
        else:
            print(f"  \033[1;33m-\033[0m {s} (超时/跳过)")
            
    atomic_save_json(cache_path, user_translations)
    print(f"\033[1;32m\n批量翻译完成！已成功入库 {success}/{len(untranslated)} 个技能。\033[0m" if is_zh else f"\033[1;32m\nTranslation complete! {success}/{len(untranslated)} translated.\033[0m")
    return 0

def cmd_translate_all(is_zh=True):
    return translate_all_workflow(is_zh)

def cmd_force_translate(raw_items):
    if not raw_items:
        return 0
    if isinstance(raw_items, str):
        raw_items = [raw_items]

    skills = resolve_group_targets(raw_items)
    if not skills:
        return 0

    skills_dir = SKILLS_DIR
    cache_path = os.path.join(DATA_DIR, "skills_zh.json")
    user_translations = load_user_translations()
    changed = False

    for skill in skills:
        skill_dir = os.path.join(skills_dir, skill)
        en_path = os.path.join(skill_dir, "SKILL.md")
        if not os.path.exists(en_path):
            continue
        en_meta, _ = parse_md_content(en_path)
        if not en_meta:
            continue
        en_name = en_meta.get("name") or skill
        en_desc = en_meta.get("description") or ""
        zh_name, zh_desc = translate_skill_metadata(en_name, en_desc)
        if zh_name or zh_desc:
            user_translations[skill] = {
                "name_zh": zh_name or en_name,
                "desc_zh": zh_desc or en_desc
            }
            changed = True

    if changed:
        atomic_save_json(cache_path, user_translations)
    return 0

def _render_progress_bar(done, total, label="", bar_width=24):
    """Render an inline terminal progress bar for translation prefetching."""
    ratio = (done / total) if total > 0 else 1.0
    filled = int(bar_width * ratio)
    bar = "█" * filled + "░" * (bar_width - filled)
    pct = int(ratio * 100)
    suffix = f" {truncate_display(label, 28)}" if label else ""
    line = f"  [{bar}] {done}/{total} ({pct:3d}%){suffix}"
    if hasattr(sys.stdout, "isatty") and sys.stdout.isatty():
        sys.stdout.write(f"\r\033[K{line}")
        sys.stdout.flush()
    elif done == total:
        print(line)


def _translate_skill_entry(skill_name, en_name, en_desc, allow_gemini=True):
    """Translate a single skill's name and description."""
    if allow_gemini:
        zh_name, zh_desc = translate_skill_metadata(en_name, en_desc)
    else:
        zh_name = translate_via_google(en_name) or translate_via_mymemory(en_name)
        zh_desc = (translate_via_google(en_desc) or translate_via_mymemory(en_desc)) if en_desc else None
    return skill_name, en_name, en_desc, zh_name, zh_desc


def prefetch_translations(skill_names, is_zh=True, force=False):
    """Prefetch translations for specified skills with a progress bar."""
    if not skill_names or not is_zh:
        return 0
    from concurrent.futures import ThreadPoolExecutor, as_completed

    skills_dir = SKILLS_DIR
    cache_path = os.path.join(DATA_DIR, "skills_zh.json")
    user_translations = load_user_translations()

    pending = []
    for s in skill_names:
        if not force and s in user_translations and user_translations[s].get("name_zh") and user_translations[s].get("name_zh") != s:
            continue
        en_path = os.path.join(skills_dir, s, "SKILL.md")
        if not os.path.exists(en_path):
            continue
        en_meta, _ = parse_md_content(en_path)
        if not en_meta:
            continue
        en_name = en_meta.get("name") or s
        en_desc = en_meta.get("description") or ""
        pending.append((s, en_name, en_desc))

    if not pending:
        return 0

    total = len(pending)
    is_tty = hasattr(sys.stdout, "isatty") and sys.stdout.isatty()
    api_key, model = _get_gemini_config()
    eff_cfg = _get_llm_effective_config()
    provider_name = eff_cfg.get("provider") or "gemini-native"
    use_llm = bool(api_key or ("localhost" in (eff_cfg.get("base_url") or "") or "127.0.0.1" in (eff_cfg.get("base_url") or "")))
    if use_llm:
        engine_label = f"AI ({provider_name} / {model})"
        print(f"⏳ 正在使用 {engine_label} 聚合翻译 {total} 个技能（单次请求，按 Ctrl+C 可跳过）...")
    else:
        print(f"⏳ 正在使用 在线翻译 为 {total} 个技能预抓取中文翻译（按 Ctrl+C 可跳过）...")
    _render_progress_bar(0, total)

    changed = False
    done = 0
    success = 0
    interrupted = False
    remaining = list(pending)
    allow_gemini_fallback = True

    if use_llm:
        batch_size = 30
        unmapped = []
        spinner_frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        batch_executor = ThreadPoolExecutor(max_workers=1)
        try:
            for i in range(0, len(pending), batch_size):
                chunk = pending[i:i + batch_size]
                fut = batch_executor.submit(translate_skills_batch_via_gemini, chunk)
                start_ts = time.monotonic()
                spin_idx = 0
                while not fut.done():
                    if is_tty:
                        elapsed = time.monotonic() - start_ts
                        frame = spinner_frames[spin_idx % len(spinner_frames)]
                        sys.stdout.write(f"\r\033[K  [{frame}] 正在等待 {provider_name} AI 响应... ({elapsed:.1f}s)")
                        sys.stdout.flush()
                        spin_idx += 1
                    time.sleep(0.2)
                batch_res = fut.result()
                if not batch_res and _LAST_GEMINI_ERROR:
                    allow_gemini_fallback = False
                    if is_tty:
                        sys.stdout.write("\r\033[K")
                        sys.stdout.flush()
                    print(f"⚠️  {provider_name} 请求失败 ({_LAST_GEMINI_ERROR})，正在回退到标准翻译...")
                for s, en_name, en_desc in chunk:
                    pair = batch_res.get(s)
                    if pair and (pair[0] or pair[1]):
                        if s not in user_translations:
                            user_translations[s] = {}
                        user_translations[s]["name_zh"] = pair[0] or en_name
                        user_translations[s]["desc_zh"] = pair[1] or en_desc
                        changed = True
                        success += 1
                        done += 1
                        _render_progress_bar(done, total, label=s)
                    else:
                        unmapped.append((s, en_name, en_desc))
            remaining = unmapped
        except KeyboardInterrupt:
            interrupted = True
            remaining = []
            batch_executor.shutdown(wait=False, cancel_futures=True)
        else:
            batch_executor.shutdown(wait=True)
    else:
        remaining = list(pending)

    if remaining and not interrupted:
        executor = ThreadPoolExecutor(max_workers=min(4, len(remaining)))
        try:
            futures = {
                executor.submit(_translate_skill_entry, s, en_name, en_desc, allow_gemini_fallback): s
                for s, en_name, en_desc in remaining
            }
            for future in as_completed(futures):
                skill_id = futures[future]
                done += 1
                try:
                    s, en_name, en_desc, zh_name, zh_desc = future.result()
                    has_real_name = bool(zh_name and zh_name.strip().lower() != en_name.strip().lower())
                    has_real_desc = bool(zh_desc and zh_desc.strip().lower() != en_desc.strip().lower())
                    if has_real_name or has_real_desc:
                        if s not in user_translations:
                            user_translations[s] = {}
                        user_translations[s]["name_zh"] = zh_name if has_real_name else en_name
                        user_translations[s]["desc_zh"] = zh_desc if has_real_desc else en_desc
                        changed = True
                        success += 1
                except Exception:
                    pass
                _render_progress_bar(done, total, label=skill_id)
        except KeyboardInterrupt:
            interrupted = True
            executor.shutdown(wait=False, cancel_futures=True)
        else:
            executor.shutdown(wait=True)

    if changed:
        atomic_save_json(cache_path, user_translations)

    if is_tty:
        sys.stdout.write("\n")
        sys.stdout.flush()

    if interrupted:
        print(f"⚠️  已跳过剩余翻译（已完成 {done}/{total}，已缓存结果已保存）。")
    else:
        print(f"✓ 中文翻译预抓取完成 ({success}/{total})。")
    return total


def cmd_translate_group(raw_groups, is_zh=True):
    """Translate all untranslated (or forced) skills in one or more specified groups."""
    if isinstance(raw_groups, str):
        raw_groups = [raw_groups]
    raw_groups = list(raw_groups or [])
    force = False
    cleaned_groups = []
    for item in raw_groups:
        if item in ("--force", "-f"):
            force = True
        else:
            cleaned_groups.append(item)

    if not cleaned_groups:
        if is_zh:
            print("用法: mskill --translate-group [--force] <分组名称...>")
        else:
            print("Usage: mskill --translate-group [--force] <group_name...>")
        return 1

    skills = []
    for raw_g in cleaned_groups:
        gname = clean_item_id(raw_g).removeprefix("group:")
        ginfo = get_group(gname)
        if ginfo is None:
            if is_zh:
                print(f"[✗] 未找到技能分组: {gname}")
            else:
                print(f"[✗] Skill group not found: {gname}")
            return 1
        g_skills = ginfo.get("skills", []) if isinstance(ginfo, dict) else list(ginfo)
        for s in g_skills:
            cs = clean_item_id(s)
            if cs and cs not in skills:
                skills.append(cs)

    if not skills:
        if is_zh:
            print("提示: 指定分组内暂无技能。")
        else:
            print("Notice: Specified group(s) contain no skills.")
        return 0

    pending_count = prefetch_translations(skills, is_zh=True, force=force)
    if pending_count == 0:
        if is_zh:
            print(f"✓ 分组中的 {len(skills)} 个技能均已存在中文翻译缓存（如需重译请加 --force）。")
        else:
            print(f"✓ All {len(skills)} skill(s) in the group already have cached translations (use --force to re-translate).")
    return 0


def cmd_set_gemini_key(args=None, is_zh=True):
    """Configure and store Gemini API key encrypted on disk via CLI."""
    args = list(args or [])
    if "--status" in args:
        configured = has_secret("gemini_api_key")
        _, model = _get_gemini_config()
        if is_zh:
            state = "已配置（加密存储）" if configured else "未配置"
            print(f"Gemini API Key 状态: {state} | 默认模型: {model} (thinking={DEFAULT_GEMINI_THINKING_LEVEL.lower()})")
        else:
            state = "Configured (encrypted)" if configured else "Not configured"
            print(f"Gemini API Key status: {state} | Model: {model} (thinking={DEFAULT_GEMINI_THINKING_LEVEL.lower()})")
        return 0

    key = ""
    if args and not args[0].startswith("-"):
        key = args[0].strip()
    else:
        try:
            prompt = "请输入 Gemini API Key (输入已隐藏，回车取消): " if is_zh else "Enter Gemini API Key (hidden, Enter to cancel): "
            key = getpass.getpass(prompt).strip()
        except (KeyboardInterrupt, EOFError):
            print()
            return 0

    if not key:
        print("已取消设置。" if is_zh else "Cancelled.")
        return 0

    if save_secret("gemini_api_key", key):
        if is_zh:
            print("✓ Gemini API Key 已加密保存至本地安全存储（权限 600）。")
        else:
            print("✓ Gemini API Key encrypted and saved locally (mode 600).")
        return 0
    print("[✗] 保存密钥失败。" if is_zh else "[✗] Failed to save API key.")
    return 1


def cmd_clear_gemini_key(is_zh=True):
    """Remove stored Gemini API key."""
    if delete_secret("gemini_api_key"):
        print("✓ 已清除本地加密存储的 Gemini API Key。" if is_zh else "✓ Cleared stored Gemini API Key.")
    else:
        print("提示: 当前未存储 Gemini API Key。" if is_zh else "Notice: No Gemini API Key was stored.")
    return 0


def cmd_llm_status(is_zh=True):
    """Display active LLM API configuration without revealing secrets."""
    s = get_llm_status_summary()
    if is_zh:
        state = "已配置" if s["configured"] else "未完整配置"
        key_state = "已加密存储" if s["has_api_key"] else "未设置"
        if s.get("using_legacy_gemini"):
            key_state += "（兼容旧 gemini_api_key）"
        print(f"LLM 状态: {state}")
        print(f"  Provider : {s['provider']} ({s['protocol']})")
        print(f"  Base URL : {s['base_url'] or '(未设置)'}")
        print(f"  Model    : {s['model'] or '(未设置)'}")
        print(f"  API Key  : {key_state}")
    else:
        state = "Configured" if s["configured"] else "Incomplete"
        key_state = "Encrypted" if s["has_api_key"] else "Not set"
        if s.get("using_legacy_gemini"):
            key_state += " (legacy gemini_api_key)"
        print(f"LLM Status: {state}")
        print(f"  Provider : {s['provider']} ({s['protocol']})")
        print(f"  Base URL : {s['base_url'] or '(not set)'}")
        print(f"  Model    : {s['model'] or '(not set)'}")
        print(f"  API Key  : {key_state}")
    return 0


def cmd_clear_llm(is_zh=True):
    """Clear custom LLM config and encrypted API key."""
    clear_llm_config(clear_legacy_gemini=False)
    print("✓ 已清除自定义 LLM API 配置与密钥（保留旧 gemini_api_key 如存在）。" if is_zh else "✓ Cleared custom LLM API config and encrypted key.")
    return 0


def cmd_llm_test(is_zh=True):
    """Send a minimal JSON round-trip test to the configured LLM API."""
    cfg = resolve_llm_config()
    print(
        f"⏳ 正在测试连接: {cfg['provider']} ({cfg['protocol']}) | {cfg['base_url']} | {cfg['model']} ..."
        if is_zh
        else f"⏳ Testing LLM: {cfg['provider']} ({cfg['protocol']}) | {cfg['base_url']} | {cfg['model']} ..."
    )
    res = call_llm_json('Return JSON only: {"ok": true, "msg": "pong"}', timeout=15, config=cfg)
    if isinstance(res, dict) and res.get("ok") is True:
        print("✓ 连接成功！LLM API 响应正常。" if is_zh else "✓ Connection succeeded! LLM API responded properly.")
        return 0
    err = get_last_llm_error() or "invalid JSON response"
    print(f"[✗] 测试失败: {err}" if is_zh else f"[✗] Test failed: {err}")
    return 1


def cmd_set_llm(args=None, is_zh=True):
    """Configure custom or preset LLM API (openai, grok, gemini, deepseek, openrouter, custom)."""
    args = list(args or [])
    if "--status" in args:
        return cmd_llm_status(is_zh)
    if "--test" in args:
        return cmd_llm_test(is_zh)
    if "--clear" in args:
        return cmd_clear_llm(is_zh)

    provider = None
    base_url = None
    model = None
    api_key = None
    protocol = None

    i = 0
    while i < len(args):
        tok = args[i]
        if tok in ("--provider", "-p") and i + 1 < len(args):
            provider = args[i + 1]
            i += 2
        elif tok in ("--base-url", "--url") and i + 1 < len(args):
            base_url = args[i + 1]
            i += 2
        elif tok in ("--model", "-m") and i + 1 < len(args):
            model = args[i + 1]
            i += 2
        elif tok in ("--api-key", "--key") and i + 1 < len(args):
            api_key = args[i + 1]
            i += 2
        elif tok == "--protocol" and i + 1 < len(args):
            protocol = args[i + 1]
            i += 2
        else:
            print(
                f"用法: mskill --set-llm [--provider openai|grok|gemini|gemini-native|deepseek|openrouter|custom] [--base-url URL] [--model MODEL] [--api-key KEY] [--status|--test|--clear]"
                if is_zh
                else "Usage: mskill --set-llm [--provider openai|grok|gemini|gemini-native|deepseek|openrouter|custom] [--base-url URL] [--model MODEL] [--api-key KEY] [--status|--test|--clear]"
            )
            return 1

    # Interactive wizard when no flags were supplied
    if all(v is None for v in (provider, base_url, model, api_key, protocol)):
        preset_keys = ["openai", "grok", "gemini", "gemini-native", "deepseek", "openrouter", "custom"]
        print("请选择 AI 平台预设:" if is_zh else "Select LLM provider preset:")
        for idx, pk in enumerate(preset_keys, 1):
            pinfo = LLM_PROVIDERS[pk]
            hint = pinfo["base_url"] or ("自定义地址" if is_zh else "custom base URL")
            print(f"  {idx}. {pk:<14} {pinfo['label']} ({hint})")
        try:
            choice = input("输入编号或名称 (默认 custom): " if is_zh else "Enter number or name (default custom): ").strip()
            if not choice:
                provider = "custom"
            elif choice.isdigit() and 1 <= int(choice) <= len(preset_keys):
                provider = preset_keys[int(choice) - 1]
            else:
                provider = normalize_provider(choice)

            preset = LLM_PROVIDERS.get(provider, LLM_PROVIDERS["custom"])
            default_url = preset.get("base_url", "")
            url_prompt = (
                f"API Base URL (回车使用 {default_url}): " if default_url else "API Base URL (例如 https://api.openai.com/v1): "
            ) if is_zh else (
                f"API Base URL (Enter for {default_url}): " if default_url else "API Base URL (e.g. https://api.openai.com/v1): "
            )
            raw_url = input(url_prompt).strip()
            base_url = raw_url or default_url

            key_prompt = "API Key (输入已隐藏，回车留空保持不变): " if is_zh else "API Key (hidden, Enter to keep/skip): "
            raw_key = getpass.getpass(key_prompt).strip()
            api_key = raw_key if raw_key else None

            # Use entered key or existing stored key to auto-fetch model list
            eff_cfg = resolve_llm_config()
            fetch_key = api_key if api_key is not None else eff_cfg.get("api_key", "")
            fetch_proto = preset.get("protocol")
            if base_url and "generativelanguage.googleapis.com" in base_url.lower() and "/openai" not in base_url.lower():
                fetch_proto = "gemini-native"
            elif not fetch_proto:
                fetch_proto = "openai"

            models = []
            fetch_err = ""
            if base_url:
                print("⏳ 正在从 API 获取可用模型列表..." if is_zh else "⏳ Fetching available models from API...")
                models, fetch_err = list_llm_models(base_url=base_url, api_key=fetch_key, protocol=fetch_proto)

            default_model = preset.get("default_model", "")
            if models:
                print(f"✓ 获取到 {len(models)} 个模型:" if is_zh else f"✓ Found {len(models)} models:")
                for idx, m_id in enumerate(models, 1):
                    print(f"  {idx}. {m_id}")
                model_prompt = (
                    f"选择模型编号或直接输入模型名 (回车使用 {models[0]}): "
                    if is_zh
                    else f"Select model number or enter name (Enter for {models[0]}): "
                )
                raw_model = input(model_prompt).strip()
                if not raw_model:
                    model = models[0]
                elif raw_model.isdigit() and 1 <= int(raw_model) <= len(models):
                    model = models[int(raw_model) - 1]
                else:
                    model = raw_model
            else:
                if fetch_err:
                    print(
                        f"⚠️  自动获取模型列表失败 ({fetch_err})，请手动输入模型名称。"
                        if is_zh
                        else f"⚠️  Could not fetch model list ({fetch_err}), please enter model name manually."
                    )
                model_prompt = (
                    f"模型名称 Model (回车使用 {default_model}): " if default_model else "模型名称 Model (例如 gpt-4o-mini / grok-4.7): "
                ) if is_zh else (
                    f"Model name (Enter for {default_model}): " if default_model else "Model name (e.g. gpt-4o-mini / grok-4.7): "
                )
                raw_model = input(model_prompt).strip()
                model = raw_model or default_model
        except (KeyboardInterrupt, EOFError):
            print()
            return 0

    ok, saved_cfg = save_llm_config(
        provider=provider,
        base_url=base_url,
        model=model,
        api_key=api_key,
        protocol=protocol,
    )
    if not ok:
        print("[✗] 保存 LLM 配置失败。" if is_zh else "[✗] Failed to save LLM configuration.")
        return 1

    print(
        f"✓ LLM 配置已保存: {saved_cfg.get('provider')} ({saved_cfg.get('protocol')}) | {saved_cfg.get('base_url')} | {saved_cfg.get('model')}"
        if is_zh
        else f"✓ LLM config saved: {saved_cfg.get('provider')} ({saved_cfg.get('protocol')}) | {saved_cfg.get('base_url')} | {saved_cfg.get('model')}"
    )
    if api_key is not None:
        print("✓ API Key 已加密保存至本地安全存储（权限 600）。" if is_zh else "✓ API Key encrypted and saved locally (mode 600).")
    return 0

def main():
    lang = os.environ.get("ZFL_LANG") or os.environ.get("LANG", "en")
    is_zh = lang.startswith("zh")

    if "--translate-all" in sys.argv:
        return translate_all_workflow(is_zh)

    force_translate = False
    if "--force-translate" in sys.argv:
        force_translate = True
        sys.argv.remove("--force-translate")

    show_full = False
    if "--full" in sys.argv:
        show_full = True
        sys.argv.remove("--full")

    import shutil
    # Detect fzf preview window size to decide whether to show full text
    fzf_preview_cols = int(os.environ.get('FZF_PREVIEW_COLUMNS', '0'))
    total_cols = int(os.environ.get('COLUMNS', '0') or os.environ.get('FZF_COLUMNS', '0') or '0')
    if total_cols == 0:
        total_cols = shutil.get_terminal_size().columns

    if fzf_preview_cols > 0 and total_cols > 0:
        ratio = fzf_preview_cols / total_cols
        if ratio > 0.7:
            show_full = True

    if len(sys.argv) < 2:
        print("Usage: preview_skill.py [--force-translate] [--full] <skill_name>")
        sys.exit(1)

    raw_arg = sys.argv[1]
    skill = clean_item_id(raw_arg)
    if not skill:
        skill = raw_arg.strip()
    
    if force_translate and skill.startswith("group:"):
        sys.exit(0)
    
    lang = os.environ.get("ZFL_LANG") or os.environ.get("LANG", "en")
    is_zh = lang.startswith("zh")

    # ANSI Colors
    CYAN = "\033[1;36m"
    GREEN = "\033[1;32m"
    YELLOW = "\033[1;33m"
    BLUE = "\033[1;34m"
    MAGENTA = "\033[1;35m"
    WHITE = "\033[1;37m"
    GREY = "\033[0;90m"
    RESET = "\033[0m"

    if skill.startswith("group:"):
        # Group preview logic
        gkey = skill[6:]
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        try:
            import resolve_skills
            groups = resolve_skills.load_groups()
        except Exception:
            groups = {}
        
        if gkey not in groups:
            if is_zh:
                print(f"\033[1;31m╭─────────────────────────────────────────────────────────╮\033[0m")
                print(f"\033[1;31m│  [✗] 错误：未找到分组 '{gkey}'                         │\033[0m")
                print(f"\033[1;31m╰─────────────────────────────────────────────────────────╯\033[0m")
            else:
                print(f"\033[1;31m╭─────────────────────────────────────────────────────────╮\033[0m")
                print(f"\033[1;31m│  [✗] Error: Group '{gkey}' not found                   │\033[0m")
                print(f"\033[1;31m╰─────────────────────────────────────────────────────────╯\033[0m")
            sys.exit(0)
            
        ginfo = groups[gkey]
        if isinstance(ginfo, dict):
            gname = ginfo.get("name", gkey)
            gskills = ginfo.get("skills", [])
            is_ordered = ginfo.get("ordered", False)
        else:
            gname = gkey
            gskills = info
            is_ordered = False

        ordered_pill = f"{YELLOW}[⚑ 有序推荐顺序]{RESET}" if is_ordered else f"{MAGENTA}[⚡ 组合技能集合]{RESET}"
        if not is_zh:
            ordered_pill = f"{YELLOW}[⚑ Recommended Order]{RESET}" if is_ordered else f"{MAGENTA}[⚡ Skill Set]{RESET}"

        print(f"{CYAN}╭──────────────────────── 📂 技能分组卡片 ────────────────────────╮{RESET}")
        if is_zh:
            print(f"{CYAN}│{RESET}  📂 技能分组: {GREEN}{gname}{RESET} {WHITE}({gkey}){RESET}  {ordered_pill}")
            print(f"{CYAN}│{RESET}  📊 规模: 包含 {WHITE}{len(gskills)}{RESET} 个技能")
            print(f"{CYAN}├─────────────────────────────────────────────────────────────────┤{RESET}")
            if is_ordered:
                print(f"{CYAN}│{RESET}  {YELLOW}⚑ 推荐按以下顺序依次调用此组技能：{RESET}\n{CYAN}│{RESET}")
            else:
                print(f"{CYAN}│{RESET}  {MAGENTA}💡 该分组包含以下技能 (回车键一键全量批量链接)：{RESET}\n{CYAN}│{RESET}")
        else:
            print(f"{CYAN}│{RESET}  📂 Skill Group: {GREEN}{gname}{RESET} {WHITE}({gkey}){RESET}  {ordered_pill}")
            print(f"{CYAN}│{RESET}  📊 Total Skills: {WHITE}{len(gskills)}{RESET}")
            print(f"{CYAN}├─────────────────────────────────────────────────────────────────┤{RESET}")
            if is_ordered:
                print(f"{CYAN}│{RESET}  {YELLOW}⚑ Recommended execution order:{RESET}\n{CYAN}│{RESET}")
            else:
                print(f"{CYAN}│{RESET}  {MAGENTA}💡 Skills contained in this group (Enter to bulk link):{RESET}\n{CYAN}│{RESET}")
        
        user_translations = load_user_translations()
        skills_dir = SKILLS_DIR
        for idx, s in enumerate(gskills):
            name_display = s
            desc_display = ""
            
            if is_zh:
                if s in user_translations:
                    name_display = user_translations[s].get("name_zh") or user_translations[s].get("name", s)
                    desc_display = user_translations[s].get("desc_zh") or user_translations[s].get("description", "")
                else:
                    zh_paths = [
                        os.path.join(skills_dir, s, "SKILL.zh.md"),
                        os.path.join(skills_dir, s, "SKILL.zh-CN.md")
                    ]
                    zh_data = None
                    for p in zh_paths:
                        if os.path.exists(p):
                            zh_data = parse_md_content(p)[0]
                            if zh_data:
                                break
                    if zh_data:
                        name_display = zh_data.get("name") or s
                        desc_display = zh_data.get("description") or ""
                    else:
                        en_path = os.path.join(skills_dir, s, "SKILL.md")
                        en_data = parse_md_content(en_path)[0]
                        if en_data:
                            name_display = en_data.get("name") or s
                            desc_display = en_data.get("description") or ""
            else:
                en_path = os.path.join(skills_dir, s, "SKILL.md")
                en_data = parse_md_content(en_path)[0]
                if en_data:
                    name_display = en_data.get("name") or s
                    desc_display = en_data.get("description") or ""
            
            if is_ordered:
                bullet = f"{YELLOW}{circled_num(idx + 1)}{RESET}"
            else:
                bullet = f"{GREEN}•{RESET}"
            
            title_part = f" {WHITE}({name_display}){RESET}" if name_display and name_display != s else ""
            print(f"{CYAN}│{RESET}  {bullet} {GREEN}{s}{RESET}{title_part}")
            if desc_display:
                desc_single = " ".join([l.strip() for l in desc_display.split("\n") if l.strip()])
                if len(desc_single) > 60:
                    desc_single = desc_single[:57] + "..."
                print(f"{CYAN}│{RESET}     {GREY}↳ {desc_single}{RESET}")
            print(f"{CYAN}│{RESET}")

        print(f"{CYAN}╰─────────────────────────────────────────────────────────────────╯{RESET}")
        print_hotkeys_footer(is_zh)
        sys.exit(0)

    # Single skill preview logic
    skills_dir = SKILLS_DIR
    skill_dir = os.path.join(skills_dir, skill)
    en_path = os.path.join(skill_dir, "SKILL.md")

    if not os.path.exists(en_path):
        if is_zh:
            print(f"\033[1;31m╭─────────────────────────────────────────────────────────╮\033[0m")
            print(f"\033[1;31m│  [✗] 错误：未找到技能 '{skill}' 的 SKILL.md 文件       │\033[0m")
            print(f"\033[1;31m╰─────────────────────────────────────────────────────────╯\033[0m")
        else:
            print(f"\033[1;31m╭─────────────────────────────────────────────────────────╮\033[0m")
            print(f"\033[1;31m│  [✗] Error: SKILL.md not found for '{skill}'           │\033[0m")
            print(f"\033[1;31m╰─────────────────────────────────────────────────────────╯\033[0m")
        sys.exit(0)

    # 1. Load user cache translation DB
    cache_path = os.path.join(DATA_DIR, "skills_zh.json")
    user_translations = load_user_translations()

    # 2. Check if local Chinese translation file exists
    zh_paths = [
        os.path.join(skill_dir, "SKILL.zh.md"),
        os.path.join(skill_dir, "SKILL.zh-CN.md")
    ]
    zh_path = None
    for p in zh_paths:
        if os.path.exists(p):
            zh_path = p
            break

    en_meta, en_body = parse_md_content(en_path)
    zh_meta, zh_body = None, None
    if zh_path:
        zh_meta, zh_body = parse_md_content(zh_path)

    # 3. Dynamic translation if not found
    cached_to_file = False
    if (is_zh or force_translate) and not zh_meta and en_meta and (skill not in user_translations or force_translate):
        en_name = en_meta.get("name") or skill
        en_desc = en_meta.get("description") or ""
        
        zh_name_trans, zh_desc_trans = translate_skill_metadata(en_name, en_desc)
        
        if zh_name_trans or zh_desc_trans:
            if skill not in user_translations:
                user_translations[skill] = {}
            user_translations[skill]["name_zh"] = zh_name_trans or en_name
            user_translations[skill]["desc_zh"] = zh_desc_trans or en_desc
            try:
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(user_translations, f, indent=2, ensure_ascii=False)
                cached_to_file = True
            except Exception:
                pass

    # Extract display information
    name_en = en_meta.get("name") if en_meta else skill
    desc_en = en_meta.get("description") if en_meta else ""
    
    name_zh = ""
    desc_zh = ""
    usage_zh = ""
    
    if is_zh:
        if skill in user_translations:
            name_zh = user_translations[skill].get("name_zh")
            desc_zh = user_translations[skill].get("desc_zh")
            usage_zh = user_translations[skill].get("usage_zh", "")
        elif zh_meta:
            name_zh = zh_meta.get("name")
            desc_zh = zh_meta.get("description")

    desc_en_lines = [l.strip() for l in desc_en.split("\n") if l.strip()]
    desc_zh_lines = [l.strip() for l in desc_zh.split("\n") if l.strip()] if desc_zh else []

    # Manifest Source Metadata
    manifest_meta = None
    manifest_path = os.path.join(DATA_DIR, "skills_manifest.json")
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                mdata = json.load(f)
                if skill in mdata:
                    manifest_meta = mdata[skill]
        except Exception:
            pass

    # 1. Header Banner
    print(f"{CYAN}╭──────────────────────── 🏷️  技能卡片 (Skill Card) ────────────────────────╮{RESET}")
    if is_zh:
        if name_zh:
            print(f"{CYAN}│{RESET}  🏷️  技能: {GREEN}{name_zh}{RESET} {WHITE}({name_en}){RESET}")
        else:
            print(f"{CYAN}│{RESET}  🏷️  技能: {GREEN}{name_en}{RESET}")
    else:
        print(f"{CYAN}│{RESET}  🏷️  Skill: {GREEN}{name_en}{RESET}")

    # Project mount status detection
    proj_skills_dir = os.path.join(os.getcwd(), ".agents", "skills")
    proj_badge = ""
    if os.path.exists(proj_skills_dir):
        p_dest = os.path.join(proj_skills_dir, skill)
        if os.path.islink(p_dest):
            proj_badge = f"  │  {CYAN}🔗 当前项目: 已软链{RESET}" if is_zh else f"  │  {CYAN}🔗 Project: Linked{RESET}"
        elif os.path.isdir(p_dest):
            proj_badge = f"  │  {GREEN}📄 当前项目: 独立实体{RESET}" if is_zh else f"  │  {GREEN}📄 Project: Copied{RESET}"
        else:
            proj_badge = f"  │  {GREY}▫️ 当前项目: 未引入{RESET}" if is_zh else f"  │  {GREY}▫️ Project: Not linked{RESET}"

    # Metadata bar
    if manifest_meta:
        srepo = manifest_meta.get("repo_url", "")
        if "github.com/" in srepo:
            srepo = srepo.split("github.com/")[-1].removesuffix(".git")
        scommit = manifest_meta.get("commit_hash", "unknown")[:7]
        sdate = manifest_meta.get("installed_at", "")[:10]
        if is_zh:
            print(f"{CYAN}│{RESET}  {BLUE}📦 来源: {srepo}{RESET}  │  {YELLOW}🔖 版本: {scommit}{RESET}  │  {GREY}📅 安装: {sdate}{RESET}{proj_badge}")
        else:
            print(f"{CYAN}│{RESET}  {BLUE}📦 Source: {srepo}{RESET}  │  {YELLOW}🔖 Commit: {scommit}{RESET}  │  {GREY}📅 Installed: {sdate}{RESET}{proj_badge}")
    else:
        local_tag = "本地自建技能 (Local Standalone)" if is_zh else "Local Standalone Skill"
        print(f"{CYAN}│{RESET}  {GREY}🏷️  类型: {local_tag}{RESET}{proj_badge}")

    print(f"{CYAN}╰──────────────────────────────────────────────────────────────────────────╯{RESET}")

    # 2. Chinese Description Card
    if is_zh and desc_zh_lines:
        print(f"{YELLOW}╭─ 🇨🇳 功能描述 (中文) ───────────────────────────────────────────────────╮{RESET}")
        for line in desc_zh_lines:
            print(f"{YELLOW}│{RESET}  {WHITE}{line}{RESET}")
        print(f"{YELLOW}╰─────────────────────────────────────────────────────────────────────────╯{RESET}")

    # 3. English Description Card
    if desc_en_lines:
        title_en = "功能描述 (英文)" if is_zh else "Functional Description"
        print(f"{CYAN}╭─ 🇬🇧 {title_en} ───────────────────────────────────────────────────╮{RESET}")
        for line in desc_en_lines:
            print(f"{CYAN}│{RESET}  {WHITE}{line}{RESET}")
        print(f"{CYAN}╰─────────────────────────────────────────────────────────────────────────╯{RESET}")

    # 4. Usage Scenarios & Guide Card
    if is_zh and usage_zh:
        print(f"{MAGENTA}╭─ 💡 使用场景与操作指南 ─────────────────────────────────────────────────╮{RESET}")
        print(f"{MAGENTA}│{RESET}  {WHITE}{usage_zh}{RESET}")
        print(f"{MAGENTA}╰─────────────────────────────────────────────────────────────────────────╯{RESET}")

    # 5. Body Markdown Content Preview Card
    title_content = "正文内容预览 (SKILL.md)" if is_zh else "Content Preview (SKILL.md)"
    print(f"{BLUE}╭─ 📄 {title_content} ───────────────────────────────────────────╮{RESET}")
    body_to_print = zh_body if (is_zh and zh_body) else en_body
    if body_to_print:
        body_lines = body_to_print.strip().split("\n")
        printed_lines = 0
        for line in body_lines:
            if not show_full and printed_lines >= 30:
                break
            formatted = format_markdown_line(line)
            print(f"{BLUE}│{RESET}{formatted}")
            printed_lines += 1
        if not show_full and len(body_lines) > 30:
            print(f"{BLUE}│{RESET}  {GREY}... (剩余 {len(body_lines) - 30} 行内容已折叠，按 Ctrl-V 展开预览) ...{RESET}")
    print(f"{BLUE}╰─────────────────────────────────────────────────────────────────────────╯{RESET}")
            
    if is_zh and cached_to_file:
        print(f"{GREY}*已自动翻译元数据并持久化至 {DATA_DIR}/skills_zh.json*{RESET}")

    print_hotkeys_footer(is_zh)

if __name__ == "__main__":
    main()

