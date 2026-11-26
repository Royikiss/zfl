"""Encrypted secret storage for ZFL / mskill under DATA_DIR."""

import base64
import hashlib
import hmac
import json
import os
import secrets as _secrets_mod
import struct

from ._store import DATA_DIR, atomic_save_json

SECRETS_FILE = os.path.join(DATA_DIR, "secrets.json")


def _load_secrets_file(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _derive_machine_secret():
    """Build deterministic machine/user-bound key material."""
    machine_id = ""
    for p in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    machine_id = f.read().strip()
                if machine_id:
                    break
            except Exception:
                pass
    uid = str(os.getuid()) if hasattr(os, "getuid") else "0"
    home = os.path.expanduser("~")
    return f"zfl-mskill-secrets-v1|{machine_id}|{uid}|{home}".encode("utf-8")


def _derive_keys(salt):
    """Derive 32-byte encryption key and 32-byte MAC key via PBKDF2-HMAC-SHA256."""
    dk = hashlib.pbkdf2_hmac("sha256", _derive_machine_secret(), salt, 200_000, dklen=64)
    return dk[:32], dk[32:]


def _keystream(enc_key, nonce, length):
    """Generate CTR-style HMAC-SHA256 keystream of `length` bytes."""
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(enc_key, nonce + struct.pack(">I", counter), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def _encrypt_value(plaintext):
    salt = _secrets_mod.token_bytes(16)
    nonce = _secrets_mod.token_bytes(16)
    enc_key, mac_key = _derive_keys(salt)
    pt_bytes = plaintext.encode("utf-8")
    ks = _keystream(enc_key, nonce, len(pt_bytes))
    ct = bytes(a ^ b for a, b in zip(pt_bytes, ks))
    tag = hmac.new(mac_key, salt + nonce + ct, hashlib.sha256).digest()
    return {
        "v": 1,
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ct": base64.b64encode(ct).decode("ascii"),
        "tag": base64.b64encode(tag).decode("ascii"),
    }


def _decrypt_value(record):
    if not isinstance(record, dict) or record.get("v") != 1:
        return ""
    try:
        salt = base64.b64decode(record["salt"])
        nonce = base64.b64decode(record["nonce"])
        ct = base64.b64decode(record["ct"])
        tag = base64.b64decode(record["tag"])
        enc_key, mac_key = _derive_keys(salt)
        expected_tag = hmac.new(mac_key, salt + nonce + ct, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected_tag):
            return ""
        ks = _keystream(enc_key, nonce, len(ct))
        pt = bytes(a ^ b for a, b in zip(ct, ks))
        return pt.decode("utf-8")
    except Exception:
        return ""


def _ensure_private_permissions(path):
    try:
        if os.path.exists(path):
            os.chmod(path, 0o600)
    except Exception:
        pass


def save_secret(name, plaintext_value):
    """Encrypt and atomically store a named secret."""
    if not name or not plaintext_value:
        return False
    data = _load_secrets_file(SECRETS_FILE)
    data[name] = _encrypt_value(plaintext_value.strip())
    ok = atomic_save_json(SECRETS_FILE, data)
    if ok:
        _ensure_private_permissions(SECRETS_FILE)
    return ok


def load_secret(name):
    """Load and decrypt a named secret, returning '' if missing or invalid."""
    if not name:
        return ""
    data = _load_secrets_file(SECRETS_FILE)
    if name not in data:
        return ""
    return _decrypt_value(data[name])


def delete_secret(name):
    """Delete a named secret if present."""
    if not name:
        return False
    data = _load_secrets_file(SECRETS_FILE)
    if name not in data:
        return False
    del data[name]
    ok = atomic_save_json(SECRETS_FILE, data)
    if ok:
        _ensure_private_permissions(SECRETS_FILE)
    return ok


def has_secret(name):
    """Return True if a named secret exists and can be decrypted."""
    return bool(load_secret(name))
