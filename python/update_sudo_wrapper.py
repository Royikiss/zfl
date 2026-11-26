#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# description: Notify KDE desktop notification bar when update requires sudo password

from dataclasses import dataclass, field
import os
import re
import shutil
import subprocess
import sys
from typing import Callable, Optional, Sequence


_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")

_LONG_OPTS_NO_ARG_NO_PROMPT = {
    "--version",
    "--help",
    "--remove-timestamp",
    "--askpass",
}

_LONG_OPTS_NO_ARG_ACTION = {
    "--validate",
    "--list",
    "--edit",
    "--login",
    "--shell",
}

_LONG_OPTS_WITH_ARG = {
    "--close-from",
    "--chdir",
    "--group",
    "--host",
    "--prompt",
    "--chroot",
    "--role",
    "--type",
    "--command-timeout",
    "--other-user",
    "--user",
}

_SHORT_OPTS_WITH_ARG = set("CDgpRrtTUu")


@dataclass
class SudoParseResult:
    """Parsed metadata from a sudo command-line invocation."""

    non_interactive: bool = False
    no_prompt_info: bool = False
    reset_timestamp: bool = False
    has_action: bool = False
    cmd_args: list[str] = field(default_factory=list)


def parse_wrapper_args(
    argv: Sequence[str],
) -> tuple[Optional[str], Optional[str], bool, list[str]]:
    """Parse wrapper-specific flags preceding `--`, returning `(real_sudo, shim_dir, no_notify, sudo_argv)`."""
    real_sudo: Optional[str] = None
    shim_dir: Optional[str] = None
    no_notify = False
    saw_wrapper_flag = False

    i = 0
    n = len(argv)
    while i < n:
        arg = argv[i]
        if arg == "--":
            if saw_wrapper_flag:
                return real_sudo, shim_dir, no_notify, list(argv[i + 1 :])
            return real_sudo, shim_dir, no_notify, list(argv)
        if arg == "--real-sudo" and i + 1 < n:
            real_sudo = argv[i + 1]
            saw_wrapper_flag = True
            i += 2
        elif arg.startswith("--real-sudo="):
            real_sudo = arg.split("=", 1)[1]
            saw_wrapper_flag = True
            i += 1
        elif arg == "--shim-dir" and i + 1 < n:
            shim_dir = argv[i + 1]
            saw_wrapper_flag = True
            i += 2
        elif arg.startswith("--shim-dir="):
            shim_dir = arg.split("=", 1)[1]
            saw_wrapper_flag = True
            i += 1
        elif arg == "--no-notify":
            no_notify = True
            saw_wrapper_flag = True
            i += 1
        else:
            break

    if not saw_wrapper_flag:
        return None, None, False, list(argv)
    return real_sudo, shim_dir, no_notify, list(argv[i:])


def find_real_sudo(
    explicit_path: Optional[str] = None,
    shim_dir: Optional[str] = None,
    path_env: Optional[str] = None,
) -> Optional[str]:
    """Locate the real `sudo` executable, avoiding this wrapper and any shim directory."""
    self_real = os.path.realpath(__file__)
    shim_abs = os.path.abspath(shim_dir) if shim_dir else None
    shim_real = os.path.realpath(shim_dir) if shim_dir else None

    def _is_valid_sudo(candidate: Optional[str]) -> bool:
        if not candidate:
            return False
        abs_cand = os.path.abspath(candidate)
        if not os.path.exists(abs_cand) or not os.access(abs_cand, os.X_OK):
            return False
        real_cand = os.path.realpath(abs_cand)
        if not os.path.isfile(real_cand) or real_cand == self_real:
            return False
        if shim_abs:
            cand_dir_abs = os.path.dirname(abs_cand)
            cand_dir_real = os.path.realpath(cand_dir_abs)
            if cand_dir_abs == shim_abs or cand_dir_real == shim_real:
                return False
        return True

    env_explicit = explicit_path or os.environ.get("ZFL_UPDATE_REAL_SUDO")
    if _is_valid_sudo(env_explicit):
        return os.path.abspath(env_explicit)  # type: ignore[arg-type]

    search_path = os.environ.get("PATH", "") if path_env is None else path_env
    for entry in search_path.split(os.pathsep):
        if not entry:
            continue
        candidate = os.path.join(entry, "sudo")
        if _is_valid_sudo(candidate):
            return os.path.abspath(candidate)

    if _is_valid_sudo("/usr/bin/sudo"):
        return "/usr/bin/sudo"
    return None


def parse_sudo_args(argv: Sequence[str]) -> SudoParseResult:
    """Parse `sudo` CLI arguments to extract interaction mode, actions, and target command."""
    result = SudoParseResult()
    i = 0
    n = len(argv)

    while i < n:
        arg = argv[i]
        if arg == "--":
            i += 1
            break
        if not arg.startswith("-") or arg == "-":
            break

        if arg.startswith("--"):
            opt_name = arg.split("=", 1)[0]
            has_eq = "=" in arg
            if opt_name == "--non-interactive":
                result.non_interactive = True
            elif opt_name in _LONG_OPTS_NO_ARG_NO_PROMPT:
                result.no_prompt_info = True
            elif opt_name == "--reset-timestamp":
                result.reset_timestamp = True
            elif opt_name in _LONG_OPTS_NO_ARG_ACTION:
                result.has_action = True
            elif opt_name in _LONG_OPTS_WITH_ARG:
                if not has_eq and i + 1 < n:
                    i += 1
            i += 1
            continue

        # Short option cluster (e.g. -kv, -uroot, -h host)
        chars = arg[1:]
        j = 0
        while j < len(chars):
            ch = chars[j]
            if ch == "n":
                result.non_interactive = True
            elif ch in ("V", "K", "A"):
                result.no_prompt_info = True
            elif ch == "k":
                result.reset_timestamp = True
            elif ch in ("v", "l", "e", "i", "s"):
                result.has_action = True
            elif ch == "h":
                if j + 1 < len(chars):
                    # Remainder of token is the host argument (e.g. -hmyhost)
                    break
                if i + 1 < n:
                    # -h <host>
                    i += 1
                else:
                    # Bare `-h` prints sudo help without prompting
                    result.no_prompt_info = True
            elif ch in _SHORT_OPTS_WITH_ARG:
                if j + 1 < len(chars):
                    # Remainder of token is the option's argument
                    break
                if i + 1 < n:
                    i += 1
                break
            j += 1
        i += 1

    while i < n and _ENV_ASSIGN_RE.match(argv[i]):
        i += 1

    if i < n:
        result.cmd_args = list(argv[i:])

    return result


def _default_check_cached(real_sudo: str) -> bool:
    try:
        proc = subprocess.run(
            [real_sudo, "-n", "-v"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=False,
        )
        return proc.returncode == 0
    except Exception:
        return False


def will_prompt_for_password(
    sudo_argv: Sequence[str],
    real_sudo: str,
    euid: Optional[int] = None,
    check_cached_fn: Optional[Callable[[str], bool]] = None,
) -> bool:
    """Return True when the given `sudo` invocation is expected to prompt for a password."""
    uid = os.geteuid() if euid is None else euid
    if uid == 0:
        return False

    parsed = parse_sudo_args(sudo_argv)
    if parsed.non_interactive or parsed.no_prompt_info:
        return False
    if not parsed.has_action and not parsed.cmd_args:
        return False
    if parsed.reset_timestamp:
        return True

    checker = check_cached_fn or _default_check_cached
    return not checker(real_sudo)


def build_notification_message(cmd_args: Sequence[str], lang: Optional[str]) -> tuple[str, str]:
    """Build localized `(summary, body)` notification strings."""
    is_zh = (lang or "").startswith("zh")
    cmd_label = os.path.basename(cmd_args[0]) if cmd_args else ""

    if is_zh:
        summary = "系统更新需要输入密码"
        if cmd_label:
            body = f"update 正在请求 sudo 权限（{cmd_label}），请切回终端输入密码。"
        else:
            body = "update 正在请求 sudo 权限，请切回终端输入密码。"
    else:
        summary = "System Update Requires Password"
        if cmd_label:
            body = f"update is waiting for your sudo password ({cmd_label}). Please return to the terminal."
        else:
            body = "update is waiting for your sudo password. Please return to the terminal."

    return summary, body


def send_kde_notification(
    summary: str,
    body: str,
    env: Optional[dict[str, str]] = None,
    which_fn: Callable[[str], Optional[str]] = shutil.which,
    run_fn: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> bool:
    """Send a desktop notification to the KDE Plasma notification bar, returning True on success."""
    target_env = os.environ if env is None else env
    if target_env.get("ZFL_UPDATE_NOTIFY") == "0":
        return False
    if not (
        target_env.get("DBUS_SESSION_BUS_ADDRESS")
        or target_env.get("DISPLAY")
        or target_env.get("WAYLAND_DISPLAY")
    ):
        return False

    commands: list[list[str]] = []

    notify_send_bin = which_fn("notify-send")
    if notify_send_bin:
        commands.append(
            [
                notify_send_bin,
                "-a",
                "update",
                "-i",
                "dialog-password",
                "-u",
                "normal",
                "-t",
                "10000",
                summary,
                body,
            ]
        )

    kdialog_bin = which_fn("kdialog")
    if kdialog_bin:
        commands.append(
            [
                kdialog_bin,
                "--title",
                summary,
                "--icon",
                "dialog-password",
                "--passivepopup",
                body,
                "10",
            ]
        )

    gdbus_bin = which_fn("gdbus")
    if gdbus_bin:
        commands.append(
            [
                gdbus_bin,
                "call",
                "--session",
                "--dest",
                "org.freedesktop.Notifications",
                "--object-path",
                "/org/freedesktop/Notifications",
                "--method",
                "org.freedesktop.Notifications.Notify",
                "update",
                "0",
                "dialog-password",
                summary,
                body,
                "[]",
                "{}",
                "10000",
            ]
        )

    for cmd in commands:
        try:
            proc = run_fn(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=False,
            )
            if proc.returncode == 0:
                return True
        except Exception:
            continue

    return False


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    explicit_sudo, shim_dir, no_notify, sudo_argv = parse_wrapper_args(raw_argv)

    real_sudo = find_real_sudo(explicit_path=explicit_sudo, shim_dir=shim_dir)
    if not real_sudo:
        print("[update] Unable to locate real sudo executable.", file=sys.stderr)
        return 127

    if not no_notify and os.environ.get("ZFL_UPDATE_NOTIFY") != "0":
        try:
            if will_prompt_for_password(sudo_argv, real_sudo):
                parsed = parse_sudo_args(sudo_argv)
                lang = os.environ.get("ZFL_LANG") or os.environ.get("LANG", "en")
                summary, body = build_notification_message(parsed.cmd_args, lang)
                send_kde_notification(summary, body)
        except Exception:
            pass

    os.execv(real_sudo, [real_sudo, *sudo_argv])
    return 127


if __name__ == "__main__":
    sys.exit(main())
