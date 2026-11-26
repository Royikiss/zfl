import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "python"))
import update_sudo_wrapper as usw


def test_parse_sudo_args_variants():
    res = usw.parse_sudo_args(["pacman", "-Syu"])
    assert not res.non_interactive
    assert not res.no_prompt_info
    assert not res.reset_timestamp
    assert res.cmd_args == ["pacman", "-Syu"]

    res = usw.parse_sudo_args(["-k", "pacman", "-U", "foo.pkg.tar.zst"])
    assert res.reset_timestamp
    assert res.cmd_args == ["pacman", "-U", "foo.pkg.tar.zst"]

    res = usw.parse_sudo_args(["-k"])
    assert res.reset_timestamp
    assert not res.has_action
    assert res.cmd_args == []

    res = usw.parse_sudo_args(["-v"])
    assert res.has_action
    assert res.cmd_args == []

    res = usw.parse_sudo_args(["-kv"])
    assert res.reset_timestamp
    assert res.has_action

    res = usw.parse_sudo_args(["-n", "pacman", "-Syu"])
    assert res.non_interactive
    assert res.cmd_args == ["pacman", "-Syu"]

    res = usw.parse_sudo_args(["-h"])
    assert res.no_prompt_info
    assert res.cmd_args == []

    res = usw.parse_sudo_args(["-h", "myhost", "pacman", "-Syu"])
    assert not res.no_prompt_info
    assert res.cmd_args == ["pacman", "-Syu"]

    for flag in ("--help", "-V", "-K", "-A"):
        res = usw.parse_sudo_args([flag])
        assert res.no_prompt_info

    res = usw.parse_sudo_args(["-u", "root", "pacman", "-Syu"])
    assert res.cmd_args == ["pacman", "-Syu"]

    res = usw.parse_sudo_args(["-uroot", "pacman", "-Syu"])
    assert res.cmd_args == ["pacman", "-Syu"]

    res = usw.parse_sudo_args(["--user=root", "pacman", "-Syu"])
    assert res.cmd_args == ["pacman", "-Syu"]

    res = usw.parse_sudo_args(["FOO=bar", "BAZ=1", "pacman", "-Syu"])
    assert res.cmd_args == ["pacman", "-Syu"]

    res = usw.parse_sudo_args(["--", "pacman", "-Syu"])
    assert res.cmd_args == ["pacman", "-Syu"]


def test_will_prompt_for_password():
    assert not usw.will_prompt_for_password(["pacman", "-Syu"], "/usr/bin/sudo", euid=0)

    for args in (
        ["-n", "pacman", "-Syu"],
        ["-V"],
        ["--help"],
        ["-K"],
        ["-A", "pacman", "-Syu"],
        [],
        ["-k"],
    ):
        assert not usw.will_prompt_for_password(
            args, "/usr/bin/sudo", euid=1000, check_cached_fn=lambda _: False
        )

    # -k with a command always prompts even if credentials are cached
    assert usw.will_prompt_for_password(
        ["-k", "pacman", "-U", "pkg.tar.zst"],
        "/usr/bin/sudo",
        euid=1000,
        check_cached_fn=lambda _: True,
    )

    # Cached credentials -> no prompt
    assert not usw.will_prompt_for_password(
        ["pacman", "-Syu"], "/usr/bin/sudo", euid=1000, check_cached_fn=lambda _: True
    )
    assert not usw.will_prompt_for_password(
        ["-v"], "/usr/bin/sudo", euid=1000, check_cached_fn=lambda _: True
    )

    # Uncached credentials -> prompt
    assert usw.will_prompt_for_password(
        ["pacman", "-Syu"], "/usr/bin/sudo", euid=1000, check_cached_fn=lambda _: False
    )
    assert usw.will_prompt_for_password(
        ["-v"], "/usr/bin/sudo", euid=1000, check_cached_fn=lambda _: False
    )


def test_find_real_sudo_skips_shim_and_finds_path(tmp_path):
    shim_dir = tmp_path / "shim"
    real_dir = tmp_path / "real"
    shim_dir.mkdir()
    real_dir.mkdir()

    shim_sudo = shim_dir / "sudo"
    shim_sudo.write_text("#!/bin/sh\n", encoding="utf-8")
    shim_sudo.chmod(0o755)

    real_sudo = real_dir / "sudo"
    real_sudo.write_text("#!/bin/sh\n", encoding="utf-8")
    real_sudo.chmod(0o755)

    found = usw.find_real_sudo(
        explicit_path=str(shim_sudo),
        shim_dir=str(shim_dir),
        path_env=f"{shim_dir}{os.pathsep}{real_dir}",
    )
    assert found == str(real_sudo)

    found_explicit = usw.find_real_sudo(explicit_path=str(real_sudo), shim_dir=str(shim_dir), path_env="")
    assert found_explicit == str(real_sudo)


def test_build_notification_message():
    summary_zh, body_zh = usw.build_notification_message(["/usr/bin/pacman", "-Syu"], "zh_CN.UTF-8")
    assert "密码" in summary_zh
    assert "pacman" in body_zh

    summary_zh2, body_zh2 = usw.build_notification_message([], "zh_CN.UTF-8")
    assert "密码" in summary_zh2
    assert "sudo" in body_zh2

    summary_en, body_en = usw.build_notification_message(["pacman", "-Syu"], "en_US.UTF-8")
    assert "Password" in summary_en
    assert "pacman" in body_en

    summary_en2, body_en2 = usw.build_notification_message([], "en_US.UTF-8")
    assert "Password" in summary_en2
    assert "sudo" in body_en2


def test_send_kde_notification_backends_and_guards():
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    # Disabled via env
    assert not usw.send_kde_notification(
        "s", "b", env={"ZFL_UPDATE_NOTIFY": "0", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/bus"},
        which_fn=lambda name: f"/usr/bin/{name}", run_fn=fake_run,
    )
    assert calls == []

    # Headless env
    assert not usw.send_kde_notification(
        "s", "b", env={}, which_fn=lambda name: f"/usr/bin/{name}", run_fn=fake_run,
    )
    assert calls == []

    # notify-send preferred
    kde_env = {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus"}
    assert usw.send_kde_notification(
        "Summary", "Body", env=kde_env,
        which_fn=lambda name: "/usr/bin/notify-send" if name == "notify-send" else None,
        run_fn=fake_run,
    )
    assert calls[-1] == [
        "/usr/bin/notify-send", "-a", "update", "-i", "dialog-password",
        "-u", "normal", "-t", "10000", "Summary", "Body",
    ]

    # Fallback to kdialog
    calls.clear()
    assert usw.send_kde_notification(
        "Summary", "Body", env=kde_env,
        which_fn=lambda name: "/usr/bin/kdialog" if name == "kdialog" else None,
        run_fn=fake_run,
    )
    assert calls[-1] == [
        "/usr/bin/kdialog", "--title", "Summary", "--icon", "dialog-password",
        "--passivepopup", "Body", "10",
    ]

    # Fallback to gdbus
    calls.clear()
    assert usw.send_kde_notification(
        "Summary", "Body", env=kde_env,
        which_fn=lambda name: "/usr/bin/gdbus" if name == "gdbus" else None,
        run_fn=fake_run,
    )
    assert calls[-1][0] == "/usr/bin/gdbus"
    assert "org.freedesktop.Notifications.Notify" in calls[-1]

    # Failure / exception resilience
    def failing_run(cmd, **kwargs):
        raise OSError("boom")

    assert not usw.send_kde_notification(
        "Summary", "Body", env=kde_env,
        which_fn=lambda name: f"/usr/bin/{name}",
        run_fn=failing_run,
    )
