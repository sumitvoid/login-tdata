<p align="center">
  <img src="assets/telegram.svg" alt="Telegram" width="110">
</p>

<h1 align="center">login-tdata</h1>

<p align="center">
  <b>Terminal Telegram <code>tdata</code> Login Code Reader &amp; Session Manager</b><br>
  Scan workspace <code>tdata</code> folders recursively, verify active sessions &amp; <code>@SpamBot</code> status with an animated progress bar &amp; boxed terminal UI, and receive live <code>777000</code> login codes — all from one <code>login</code> command.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/UI-Boxed%20Terminal-229ED9" alt="Terminal UI">
  <img src="https://img.shields.io/badge/MTProto-Telethon-0088CC" alt="Telethon">
</p>

---

## ⚡ Quick Install

**Linux / macOS / GitHub Codespaces**
```sh
curl -fsSL https://raw.githubusercontent.com/sumitvoid/login-tdata/main/install.sh | sh
```

**Windows (PowerShell)**
```powershell
wsl -e sh -c "curl -fsSL https://raw.githubusercontent.com/sumitvoid/login-tdata/main/install.sh | sh"
```

**Local Repo Setup**
```sh
git clone https://github.com/sumitvoid/login-tdata.git
cd login-tdata
sh install.sh
```

**Start Using**
```sh
login
```

---

## 🚀 Usage

Place your `tdata` folders anywhere in the workspace, then run:

```sh
# Scan workspace & open interactive Terminal UI
login

# Faster scan without @SpamBot check
login --no-spam-check

# Print scan summary only (non-interactive)
login --scan-only
```

### Controls

**Account List Screen**
- `↑` / `↓` (or `j` / `k`): Move selection (`>` indicator, blue number highlight)
- `Enter`: Open selected account in Login Screen UI
- `r`: Rescan workspace
- `q` / `Esc`: Quit

**Login Screen UI**
- `r`: Refresh for new `777000` message
- `l`: Logout from all other devices (keeps current session)
- `c`: Clean all chats & leave all joined groups/channels (preserves name, username, and profile picture)
- `Esc` / `b` / `Backspace`: Back to account list
- `q`: Quit

---

## ✨ Features

- **Boxed Terminal UI**: Minimal animated scan progress, top `SCAN SUMMARY` bar (`Found`, `Active`, `Dead`, `Clean`, `Temp Spam`, `Spam`), and a full-width interactive account selector.
- **Country Flags & Status Badges**: Displays phone numbers with country flag emoji + uppercase country name (e.g. `🇮🇳 INDIA`) and right-aligned status badges.
- **Live Login Code Listener**: Opens a dedicated Login Screen UI that waits with an animated spinner and displays the latest incoming `777000` message & login code as soon as it arrives.
- **Built-in Session Actions**: One-key `l` to terminate all other active devices and `c` to clean all chats/groups without altering profile details.
- **Clean Post-Install**: `install.sh` sets up the global `login` shortcut and automatically removes `README.md`, `assets/`, and `*.sh` from the installed runtime directory.

---

## 📑 Status Meanings

| Status | Meaning |
| :--- | :--- |
| **`CLEAN`** (Green) | Account is active and `@SpamBot` reports no limits applied. |
| **`TEMP SPAM`** (Yellow) | Account is active but has temporary `@SpamBot` restrictions. |
| **`SPAM`** (Red) | Account is active but `@SpamBot` reports spam/permanent limits. |
| **`DEAD`** (Red) | Session is unauthorized, revoked, banned, or failed to connect. |
