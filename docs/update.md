# update

`update` is a one-click system package updater for Arch Linux and Flatpak environments.

---

## 📖 Usage & Examples

```bash
update [options]
```

### Options
- `--no-notify`: Disable KDE desktop notification when `sudo` prompts for a password (can also be disabled via `ZFL_UPDATE_NOTIFY=0`)
- `-h, --help`: Show help information and exit

### Examples
```bash
update              # Update system packages and Flatpak apps
update --no-notify  # Update without sending desktop password prompt notifications
```

---

## ⚙️ How it Works

1. Automatically checks for package managers in priority order:
   - If `yay` is installed, runs `yay -Syu` to update official repositories and AUR packages.
   - Otherwise, falls back to `sudo pacman -Syu`.
2. **KDE Notification on Password Prompt**:
   - Uses a transparent `sudo` wrapper ([update_sudo_wrapper.py](file:///home/royi/.config/zsh/python/update_sudo_wrapper.py)) via `yay --sudo` and `PATH` so that whenever `sudo` requires interactive password input (e.g., uncached credentials or `makepkg`'s `sudo -k`), a notification is sent to the KDE Plasma notification bar (`notify-send` -> `kdialog` -> `gdbus`) reminding you to return to the terminal.
3. If `flatpak` is installed and has configured remotes (`flathub`), runs `flatpak update`.
4. Upon successful update, writes today's date (`YYYY-MM-DD`) to `~/.cache/zsh/UpdateFlag.lock`, resetting terminal startup reminders for the rest of the day.
