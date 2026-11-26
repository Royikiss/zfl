# update

`update` 是一个针对 Arch Linux 及 Flatpak 环境的一键系统更新工具。

---

## 📖 用法与示例

```bash
update [选项]
```

### 选项
- `--no-notify`: 禁用请求 sudo 密码时的 KDE 桌面通知提醒（也可设置环境变量 `ZFL_UPDATE_NOTIFY=0`）
- `-h, --help`: 显示帮助信息并退出

### 示例
```bash
update              # 直接更新系统与 Flatpak 软件包
update --no-notify  # 更新时不发送密码输入桌面通知
```

---

## ⚙️ 运作原理

1. 自动检测并优先调用包管理器：
   - 若系统已安装 `yay`，执行 `yay -Syu` 协同更新官方仓库与 AUR 软件包。
   - 若未安装 `yay`，回退至 `sudo pacman -Syu`。
2. **密码输入 KDE 系统通知提醒**：
   - 通过透明 `sudo` 包装器（[update_sudo_wrapper.py](file:///home/royi/.config/zsh/python/update_sudo_wrapper.py)）接入 `yay --sudo` 与临时 `PATH`；当检测到更新过程需要交互式输入 `sudo` 密码（如凭据未缓存或 `makepkg` 调用 `sudo -k`）时，自动通过 `notify-send`（回退 `kdialog` / `gdbus`）向 KDE Plasma 通知栏发送提醒。
3. 若系统配置有 `flatpak` (如 `flathub`)，一并执行 `flatpak update`。
4. 更新成功后，将今日日期（`YYYY-MM-DD`）写入 `~/.cache/zsh/UpdateFlag.lock`，重置当天打开终端时的更新提示。
