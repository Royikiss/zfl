"""Unified LLM API client supporting OpenAI-compatible and Gemini native REST endpoints."""

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from ._secrets import delete_secret, has_secret, load_secret, save_secret
from ._store import DATA_DIR, atomic_save_json

LLM_CONFIG_FILE = os.path.join(DATA_DIR, "llm_config.json")
LLM_API_KEY_SECRET = "llm_api_key"
LEGACY_GEMINI_KEY_SECRET = "gemini_api_key"

DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
DEFAULT_GEMINI_THINKING_LEVEL = "LOW"
DEFAULT_TIMEOUT = 20

# Official provider presets verified against current vendor API documentation.
# OpenAI GPT, xAI Grok, Gemini OpenAI-compat, DeepSeek, and OpenRouter all use
# POST {base_url}/chat/completions with Authorization: Bearer <API_KEY>.
LLM_PROVIDERS = {
    "openai": {
        "label": "OpenAI (GPT)",
        "base_url": "https://api.openai.com/v1",
        "protocol": "openai",
        "default_model": "gpt-4o-mini",
    },
    "grok": {
        "label": "xAI (Grok)",
        "base_url": "https://api.x.ai/v1",
        "protocol": "openai",
        "default_model": "grok-4.7",
    },
    "gemini": {
        "label": "Google Gemini (OpenAI-compatible)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "protocol": "openai",
        "default_model": DEFAULT_GEMINI_MODEL,
    },
    "gemini-native": {
        "label": "Google Gemini (Native REST)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "protocol": "gemini-native",
        "default_model": DEFAULT_GEMINI_MODEL,
    },
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "protocol": "openai",
        "default_model": "deepseek-chat",
    },
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "protocol": "openai",
        "default_model": "openai/gpt-4o-mini",
    },
    "custom": {
        "label": "Custom (OpenAI-compatible)",
        "base_url": "",
        "protocol": "openai",
        "default_model": "",
    },
}

PROVIDER_ALIASES = {
    "gpt": "openai",
    "xai": "grok",
    "x-ai": "grok",
    "google": "gemini",
    "gemini-rest": "gemini-native",
    "ollama": "custom",
    "vllm": "custom",
}

_LAST_LLM_ERROR = ""


def get_last_llm_error():
    """Return the error message from the most recent LLM call, or ''."""
    return _LAST_LLM_ERROR


def normalize_provider(provider):
    """Normalize provider name or alias to a canonical key in LLM_PROVIDERS."""
    if not provider:
        return ""
    key = provider.strip().lower()
    return PROVIDER_ALIASES.get(key, key)


def normalize_openai_chat_url(base_url):
    """Normalize a user-supplied base URL into a full /chat/completions endpoint URL."""
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return ""
    if url.endswith("/chat/completions"):
        return url
    return f"{url}/chat/completions"


def normalize_openai_models_url(base_url):
    """Normalize a user-supplied base URL into a full /models endpoint URL."""
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return ""
    if url.endswith("/chat/completions"):
        url = url[:-len("/chat/completions")]
    if url.endswith("/models"):
        return url
    return f"{url}/models"


def list_llm_models(base_url=None, api_key=None, protocol=None, timeout=10):
    """Fetch available model IDs from the provider's /models endpoint.

    Returns (models_list, error_message).
    """
    cfg = resolve_llm_config()
    eff_url = (base_url if base_url is not None else cfg.get("base_url") or "").strip().rstrip("/")
    eff_key = api_key if api_key is not None else cfg.get("api_key", "")
    eff_proto = (protocol if protocol is not None else cfg.get("protocol") or "").strip().lower()
    if not eff_proto:
        if "generativelanguage.googleapis.com" in eff_url.lower() and "/openai" not in eff_url.lower():
            eff_proto = "gemini-native"
        else:
            eff_proto = "openai"

    if not eff_url:
        return [], "missing base_url"

    if eff_proto == "gemini-native":
        url = f"{eff_url}/models"
        headers = {}
        if eff_key:
            headers["x-goog-api-key"] = eff_key
    else:
        url = normalize_openai_models_url(eff_url)
        headers = {}
        if eff_key:
            headers["Authorization"] = f"Bearer {eff_key}"

    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            res = json.loads(response.read().decode("utf-8"))
        models = []
        if isinstance(res, dict):
            data = res.get("data")
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and item.get("id"):
                        models.append(str(item["id"]))
                    elif isinstance(item, str):
                        models.append(item)
            elif isinstance(res.get("models"), list):
                for item in res["models"]:
                    if isinstance(item, dict) and item.get("name"):
                        name = str(item["name"])
                        models.append(name.removeprefix("models/"))
                    elif isinstance(item, str):
                        models.append(item.removeprefix("models/"))
        return sorted(dict.fromkeys(models)), ""
    except urllib.error.HTTPError as e:
        return [], _extract_http_error(e)
    except Exception as e:
        return [], str(e)[:100] or type(e).__name__


def load_llm_config_file():
    """Load raw non-secret LLM configuration from DATA_DIR/llm_config.json."""
    if not os.path.exists(LLM_CONFIG_FILE):
        return {}
    try:
        with open(LLM_CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_llm_config(provider=None, base_url=None, model=None, api_key=None, protocol=None, timeout=None):
    """Persist LLM configuration (non-secret metadata in JSON, API key encrypted in secrets.json)."""
    current = load_llm_config_file()
    if provider is not None:
        norm = normalize_provider(provider)
        preset = LLM_PROVIDERS.get(norm)
        current["provider"] = norm
        if preset:
            if base_url is None and preset["base_url"]:
                current["base_url"] = preset["base_url"]
            if model is None and preset["default_model"]:
                current["model"] = preset["default_model"]
            if protocol is None:
                current["protocol"] = preset["protocol"]
    if base_url is not None:
        current["base_url"] = base_url.strip().rstrip("/")
    if model is not None:
        current["model"] = model.strip()
    if protocol is not None:
        current["protocol"] = protocol.strip().lower()
    if timeout is not None:
        current["timeout"] = int(timeout)

    if not current.get("protocol"):
        # Auto-detect native Gemini endpoint if base_url targets generativelanguage without /openai
        b_url = (current.get("base_url") or "").lower()
        if "generativelanguage.googleapis.com" in b_url and "/openai" not in b_url:
            current["protocol"] = "gemini-native"
        else:
            current["protocol"] = "openai"

    ok = atomic_save_json(LLM_CONFIG_FILE, current)
    if api_key is not None and api_key.strip():
        ok = save_secret(LLM_API_KEY_SECRET, api_key.strip()) and ok
    return ok, current


def clear_llm_config(clear_legacy_gemini=False):
    """Remove saved LLM config metadata and encrypted API key."""
    if os.path.exists(LLM_CONFIG_FILE):
        try:
            os.remove(LLM_CONFIG_FILE)
        except Exception:
            pass
    delete_secret(LLM_API_KEY_SECRET)
    if clear_legacy_gemini:
        delete_secret(LEGACY_GEMINI_KEY_SECRET)
    return True


def resolve_llm_config():
    """Resolve effective LLM configuration (env vars > llm_config.json > legacy gemini_api_key)."""
    file_cfg = load_llm_config_file()

    env_provider = normalize_provider(os.environ.get("ZFL_LLM_PROVIDER", ""))
    env_base_url = (os.environ.get("ZFL_LLM_BASE_URL") or "").strip().rstrip("/")
    env_model = (os.environ.get("ZFL_LLM_MODEL") or "").strip()
    env_api_key = (os.environ.get("ZFL_LLM_API_KEY") or "").strip()

    provider = env_provider or normalize_provider(file_cfg.get("provider", ""))
    preset = LLM_PROVIDERS.get(provider, {})

    llm_key = env_api_key or load_secret(LLM_API_KEY_SECRET)
    legacy_gemini_key = load_secret(LEGACY_GEMINI_KEY_SECRET)
    using_legacy_gemini = False

    if not llm_key and not file_cfg and not env_base_url and legacy_gemini_key:
        # Seamless backward compatibility with existing `mskill --set-gemini-key`
        provider = provider or "gemini-native"
        preset = LLM_PROVIDERS["gemini-native"]
        llm_key = legacy_gemini_key
        using_legacy_gemini = True

    base_url = env_base_url or (file_cfg.get("base_url") or "").strip().rstrip("/") or preset.get("base_url", "")
    model = (
        env_model
        or (file_cfg.get("model") or "").strip()
        or (os.environ.get("ZFL_GEMINI_MODEL") or "").strip() if using_legacy_gemini else ""
    )
    if not model:
        model = env_model or (file_cfg.get("model") or "").strip() or preset.get("default_model", "")

    protocol = (file_cfg.get("protocol") or "").strip().lower() or preset.get("protocol", "")
    if env_base_url and "generativelanguage.googleapis.com" in env_base_url.lower() and "/openai" not in env_base_url.lower():
        protocol = "gemini-native"
    elif not protocol:
        if "generativelanguage.googleapis.com" in base_url.lower() and "/openai" not in base_url.lower():
            protocol = "gemini-native"
        else:
            protocol = "openai"

    timeout = int(file_cfg.get("timeout") or DEFAULT_TIMEOUT)

    return {
        "provider": provider or "custom",
        "base_url": base_url,
        "model": model,
        "protocol": protocol,
        "api_key": llm_key,
        "has_api_key": bool(llm_key),
        "timeout": timeout,
        "using_legacy_gemini": using_legacy_gemini,
    }


def _strip_json_fences(raw_text):
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
    return text


def _extract_http_error(err):
    detail = f"HTTP {err.code}"
    try:
        raw = err.read().decode("utf-8", errors="replace")
        err_body = json.loads(raw)
        if isinstance(err_body, dict):
            err_obj = err_body.get("error")
            if isinstance(err_obj, dict):
                msg = err_obj.get("message", "")
            elif isinstance(err_obj, str):
                msg = err_obj
            else:
                msg = err_body.get("message", "")
            if msg:
                detail = f"HTTP {err.code}: {str(msg).splitlines()[0][:100]}"
    except Exception:
        pass
    return detail


def _call_openai_compat_json(prompt, cfg, timeout=None):
    """Call POST {base_url}/chat/completions expecting JSON output."""
    url = normalize_openai_chat_url(cfg["base_url"])
    if not url or not cfg.get("model"):
        return None, "missing base_url or model"

    headers = {"Content-Type": "application/json"}
    if cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {cfg['api_key']}"

    payload = {
        "model": cfg["model"],
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
    }
    req_timeout = timeout if timeout is not None else cfg.get("timeout", DEFAULT_TIMEOUT)

    for attempt in range(2):
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=req_timeout) as response:
                res = json.loads(response.read().decode("utf-8"))
            choices = res.get("choices") or []
            if not choices:
                return None, "empty choices"
            msg = choices[0].get("message") or {}
            content = msg.get("content", "")
            if isinstance(content, list):
                content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
            raw_text = _strip_json_fences(content)
            if not raw_text:
                return None, "empty response text"
            return json.loads(raw_text), ""
        except urllib.error.HTTPError as e:
            detail = _extract_http_error(e)
            # Retry once without response_format if the endpoint/model doesn't support it
            if attempt == 0 and e.code == 400 and "response_format" in payload and (
                "response_format" in detail.lower() or "json_object" in detail.lower() or "unsupported" in detail.lower()
            ):
                payload.pop("response_format", None)
                continue
            return None, detail
        except Exception as e:
            return None, str(e)[:100] or type(e).__name__

    return None, "request failed"


def _call_gemini_native_json(prompt, cfg, timeout=None):
    """Call Google Gemini native REST generateContent expecting JSON output."""
    base_url = (cfg.get("base_url") or LLM_PROVIDERS["gemini-native"]["base_url"]).rstrip("/")
    model = cfg.get("model") or DEFAULT_GEMINI_MODEL
    api_key = cfg.get("api_key") or ""
    if not api_key:
        return None, "missing api_key"

    url = f"{base_url}/models/{urllib.parse.quote(model)}:generateContent"
    gen_cfg = {
        "temperature": 0.2,
        "responseMimeType": "application/json",
    }
    if model.startswith("gemini-"):
        gen_cfg["thinkingConfig"] = {"thinkingLevel": DEFAULT_GEMINI_THINKING_LEVEL}

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": gen_cfg,
    }
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }
    req_timeout = timeout if timeout is not None else cfg.get("timeout", DEFAULT_TIMEOUT)

    for attempt in range(2):
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=req_timeout) as response:
                res = json.loads(response.read().decode("utf-8"))
            candidates = res.get("candidates") or []
            if not candidates:
                return None, "empty candidates"
            parts = candidates[0].get("content", {}).get("parts") or []
            raw_text = _strip_json_fences("".join(p.get("text", "") for p in parts))
            if not raw_text:
                return None, "empty response text"
            return json.loads(raw_text), ""
        except urllib.error.HTTPError as e:
            detail = _extract_http_error(e)
            if attempt == 0 and e.code == 400 and "thinkingConfig" in payload.get("generationConfig", {}):
                payload["generationConfig"].pop("thinkingConfig", None)
                continue
            return None, detail
        except Exception as e:
            return None, str(e)[:100] or type(e).__name__

    return None, "request failed"


def call_llm_json(prompt, timeout=None, config=None):
    """Send a prompt to the configured LLM API and parse its JSON response.

    Returns parsed JSON (dict/list) on success, or None on failure (check get_last_llm_error()).
    """
    global _LAST_LLM_ERROR
    _LAST_LLM_ERROR = ""
    cfg = config if config is not None else resolve_llm_config()
    if not cfg.get("base_url") and cfg.get("protocol") != "gemini-native":
        _LAST_LLM_ERROR = "LLM base_url is not configured"
        return None
    if not cfg.get("model"):
        _LAST_LLM_ERROR = "LLM model is not configured"
        return None

    if cfg.get("protocol") == "gemini-native":
        result, err = _call_gemini_native_json(prompt, cfg, timeout=timeout)
    else:
        result, err = _call_openai_compat_json(prompt, cfg, timeout=timeout)

    _LAST_LLM_ERROR = err
    return result


def get_llm_status_summary():
    """Return a non-secret status dictionary suitable for display."""
    cfg = resolve_llm_config()
    return {
        "configured": bool(cfg.get("base_url") and cfg.get("model") and (cfg.get("has_api_key") or "localhost" in cfg.get("base_url", "") or "127.0.0.1" in cfg.get("base_url", ""))),
        "provider": cfg["provider"],
        "protocol": cfg["protocol"],
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "has_api_key": cfg["has_api_key"],
        "using_legacy_gemini": cfg["using_legacy_gemini"],
        "has_legacy_gemini_key": has_secret(LEGACY_GEMINI_KEY_SECRET),
    }
