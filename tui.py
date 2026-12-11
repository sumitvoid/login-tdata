"""Interactive Terminal UI for TData bulk scanning, account selection, and live login code display."""

from __future__ import annotations

import asyncio
import os
import select
import shutil
import sys
import termios
import tty
from datetime import datetime
from pathlib import Path
from typing import Optional

from telethon import events
from wcwidth import wcswidth

from scanner import (
    TELEGRAM_SERVICE_ID,
    AccountInfo,
    LoginCode,
    ScanSummary,
    ServiceMessage,
    build_telethon_client,
    bulk_scan,
    clean_all_chats,
    extract_login_code,
    fetch_service_messages,
    find_tdata_dirs,
    logout_other_devices,
)

# ANSI escape helpers
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
REVERSE = "\033[7m"
CYAN = "\033[36m"
BLUE = "\033[94m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
WHITE = "\033[97m"
GRAY = "\033[90m"
BG_GREEN = "\033[42m"
BLACK = "\033[30m"

HIDE_CURSOR = "\033[?25l"
SHOW_CURSOR = "\033[?25h"
CLEAR_SCREEN = "\033[2J\033[H"
ALT_SCREEN_ON = "\033[?1049h"
ALT_SCREEN_OFF = "\033[?1049l"

SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]


def _display_width(text: str) -> int:
    """Return terminal display width of text (ignoring ANSI codes)."""
    import re

    clean = re.sub(r"\033\[[0-9;]*m", "", text)
    w = wcswidth(clean)
    return w if w >= 0 else len(clean)


def _pad_right(text: str, width: int) -> str:
    cur = _display_width(text)
    if cur >= width:
        return text
    return text + " " * (width - cur)


def _truncate_plain(text: str, max_width: int) -> str:
    if _display_width(text) <= max_width:
        return text
    out = []
    w = 0
    for ch in text:
        cw = wcswidth(ch)
        cw = cw if cw >= 0 else 1
        if w + cw + 1 > max_width:
            out.append("…")
            break
        out.append(ch)
        w += cw
    return "".join(out)


def _wrap_plain(text: str, max_width: int) -> list[str]:
    """Wrap plain text into lines that fit within max_width terminal columns."""
    if max_width < 8:
        max_width = 8
    wrapped: list[str] = []
    for raw_line in text.splitlines() or [""]:
        if not raw_line.strip():
            continue
        words = raw_line.split(" ")
        cur = ""
        for word in words:
            candidate = f"{cur} {word}".strip() if cur else word
            if _display_width(candidate) <= max_width:
                cur = candidate
            else:
                if cur:
                    wrapped.append(cur)
                if _display_width(word) <= max_width:
                    cur = word
                else:
                    wrapped.append(_truncate_plain(word, max_width))
                    cur = ""
        if cur:
            wrapped.append(cur)
    return wrapped or [""]


def _status_badge(status: str) -> str:
    if status == "CLEAN":
        return f"{GREEN}{BOLD}CLEAN{RESET}"
    if status == "TEMP SPAM":
        return f"{YELLOW}{BOLD}TEMP SPAM{RESET}"
    if status == "SPAM":
        return f"{RED}{BOLD}SPAM{RESET}"
    return f"{GRAY}{status}{RESET}"


def _read_key(timeout: float = 0.08) -> Optional[str]:
    """Read a single keypress (including arrow keys) non-blockingly."""
    fd = sys.stdin.fileno()
    rlist, _, _ = select.select([fd], [], [], timeout)
    if not rlist:
        return None
    ch = os.read(fd, 1)
    if ch == b"\x1b":
        # Check for escape sequence (arrow keys, etc.)
        r2, _, _ = select.select([fd], [], [], 0.03)
        if not r2:
            return "ESC"
        seq = os.read(fd, 2)
        if seq == b"[A":
            return "UP"
        if seq == b"[B":
            return "DOWN"
        if seq == b"[5":
            os.read(fd, 1)
            return "PGUP"
        if seq == b"[6":
            os.read(fd, 1)
            return "PGDN"
        return "ESC"
    if ch in (b"\r", b"\n"):
        return "ENTER"
    if ch in (b"\x7f", b"\x08"):
        return "BACKSPACE"
    if ch == b"\x03":
        return "CTRL_C"
    try:
        return ch.decode("utf-8", errors="ignore")
    except Exception:
        return None


def _term_size() -> tuple[int, int]:
    sz = shutil.get_terminal_size((100, 30))
    return max(60, sz.columns), max(18, sz.lines)


async def run_scan_with_animation(
    workspace: Path, check_spam: bool = True
) -> tuple[list[AccountInfo], ScanSummary]:
    """Discover tdata folders and run bulk scan with minimal progress animation."""
    sys.stdout.write(CLEAR_SCREEN + HIDE_CURSOR)
    sys.stdout.flush()

    print(f"{CYAN}{BOLD}  LOGIN-TDATA{RESET} {GRAY}│{RESET} Scanning workspace: {WHITE}{workspace}{RESET}\n")

    tdata_dirs = find_tdata_dirs(workspace)
    total = len(tdata_dirs)
    if total == 0:
        print(f"  {YELLOW}No tdata directories found in {workspace}.{RESET}\n")
        return [], ScanSummary()

    done_count = 0
    last_label = "initializing..."
    scan_finished = False

    async def on_progress(done: int, tot: int, info: AccountInfo) -> None:
        nonlocal done_count, last_label
        done_count = done
        label = info.display_phone if info.phone else info.tdata_path.parent.name
        last_label = f"{label} ({info.status})"

    async def animator() -> None:
        idx = 0
        bar_width = 24
        while not scan_finished:
            frame = SPINNER_FRAMES[idx % len(SPINNER_FRAMES)]
            filled = int((done_count / total) * bar_width) if total else 0
            bar = "█" * filled + "░" * (bar_width - filled)
            line = (
                f"\r  {CYAN}{frame}{RESET} Scanning [{GREEN}{bar}{RESET}] "
                f"{BOLD}{done_count}/{total}{RESET}  {GRAY}{_truncate_plain(last_label, 36)}{RESET}\033[K"
            )
            sys.stdout.write(line)
            sys.stdout.flush()
            idx += 1
            await asyncio.sleep(0.08)

    anim_task = asyncio.create_task(animator())
    try:
        accounts, summary = await bulk_scan(
            tdata_dirs, check_spam=check_spam, on_progress=on_progress
        )
    finally:
        scan_finished = True
        await anim_task

    # Print final completed progress line
    bar = "█" * 24
    sys.stdout.write(
        f"\r  {GREEN}✓{RESET} Scan complete [{GREEN}{bar}{RESET}] {BOLD}{total}/{total}{RESET}\033[K\n\n"
    )
    sys.stdout.flush()
    return accounts, summary


def _render_account_list(
    accounts: list[AccountInfo],
    summary: ScanSummary,
    selected: int,
    scroll: int,
) -> None:
    cols, rows = _term_size()
    box_w = min(cols - 2, 110)
    inner_w = box_w - 2

    lines: list[str] = []
    # Summary bar at top
    summary_text = (
        f" {BOLD}SCAN SUMMARY{RESET}  "
        f"Found: {BOLD}{summary.total_found}{RESET}  │  "
        f"Active: {GREEN}{BOLD}{summary.active}{RESET}  │  "
        f"Dead: {RED}{summary.dead}{RESET}  │  "
        f"Clean: {GREEN}{summary.clean}{RESET}  │  "
        f"Temp Spam: {YELLOW}{summary.temp_spam}{RESET}  │  "
        f"Spam: {RED}{summary.spam}{RESET}"
    )
    lines.append(f"  {CYAN}┌{'─' * inner_w}┐{RESET}")
    lines.append(f"  {CYAN}│{RESET}{_pad_right(summary_text, inner_w)}{CYAN}│{RESET}")
    lines.append(f"  {CYAN}├{'─' * inner_w}┤{RESET}")

    header = f" {BOLD}ACTIVE TDATA ACCOUNTS ({len(accounts)}){RESET}"
    lines.append(f"  {CYAN}│{RESET}{_pad_right(header, inner_w)}{CYAN}│{RESET}")
    lines.append(f"  {CYAN}├{'─' * inner_w}┤{RESET}")

    # Available height for account rows (top summary + header + bottom action bar)
    list_height = max(5, rows - 10)
    visible = accounts[scroll : scroll + list_height]

    if not visible:
        empty_msg = f" {YELLOW}No active TData accounts found.{RESET}"
        lines.append(f"  {CYAN}│{RESET}{_pad_right(empty_msg, inner_w)}{CYAN}│{RESET}")
    else:
        for i, acc in enumerate(visible):
            idx = scroll + i
            is_sel = idx == selected
            pointer = f"{BLUE}{BOLD}>{RESET}" if is_sel else " "
            phone_str = (
                f"{BLUE}{BOLD}{acc.display_phone:<16}{RESET}"
                if is_sel
                else f"{acc.display_phone:<16}"
            )
            country_str = f"{acc.flag} {acc.country}"
            badge = _status_badge(acc.status)

            left_part = f" {pointer} {phone_str}  {country_str}"
            left_w = _display_width(left_part)
            badge_w = _display_width(badge)
            gap = max(2, inner_w - left_w - badge_w - 1)
            row_content = f"{left_part}{' ' * gap}{badge} "
            if _display_width(row_content) > inner_w:
                max_left = max(20, inner_w - badge_w - 3)
                left_plain = _truncate_plain(
                    f" {'>' if is_sel else ' '} {acc.display_phone:<16}  {acc.flag} {acc.country}",
                    max_left,
                )
                gap = max(1, inner_w - _display_width(left_plain) - badge_w - 1)
                row_content = f"{left_plain}{' ' * gap}{badge} "

            lines.append(f"  {CYAN}│{RESET}{_pad_right(row_content, inner_w)}{CYAN}│{RESET}")

    # Fill remaining box height so it looks like a big screen box
    used_rows = len(visible) if visible else 1
    for _ in range(max(0, list_height - used_rows)):
        lines.append(f"  {CYAN}│{RESET}{' ' * inner_w}{CYAN}│{RESET}")

    lines.append(f"  {CYAN}├{'─' * inner_w}┤{RESET}")
    actions_bar = f" {GRAY}[↑/↓] Choose   [Enter] Open   [r] Rescan   [q] Quit{RESET}"
    lines.append(f"  {CYAN}│{RESET}{_pad_right(actions_bar, inner_w)}{CYAN}│{RESET}")
    lines.append(f"  {CYAN}└{'─' * inner_w}┘{RESET}")

    sys.stdout.write("\033[H" + "\n".join(lines) + "\033[J")
    sys.stdout.flush()


def _render_account_detail(
    acc: AccountInfo,
    latest_msg: Optional[ServiceMessage],
    status_msg: str,
    action_msg: str,
    spinner_idx: int,
) -> None:
    cols, rows = _term_size()
    box_w = min(cols - 2, 110)
    inner_w = box_w - 2

    lines: list[str] = []
    title = f" {BOLD}{acc.flag} {BLUE}{acc.display_phone}{RESET}  {BOLD}({acc.country}){RESET}"
    lines.append(f"  {CYAN}┌{'─' * inner_w}┐{RESET}")
    lines.append(f"  {CYAN}│{RESET}{_pad_right(title, inner_w)}{CYAN}│{RESET}")
    lines.append(f"  {CYAN}├{'─' * inner_w}┤{RESET}")

    uname = f"@{acc.username}" if acc.username else "N/A"
    prem = f"{YELLOW}Yes ★{RESET}" if acc.premium else "No"
    tg_rows = [
        f" {BOLD}Number:{RESET} {BLUE}{BOLD}{acc.display_phone}{RESET}    {BOLD}Status:{RESET} {_status_badge(acc.status)}    {BOLD}DC:{RESET} {acc.dc_id or '?'}",
        f" {BOLD}Name:{RESET}   {acc.full_name}    {BOLD}Username:{RESET} {uname}    {BOLD}User ID:{RESET} {acc.user_id}",
        f" {BOLD}Premium:{RESET} {prem}    {BOLD}TData:{RESET} {GRAY}{_truncate_plain(str(acc.tdata_path), max(12, inner_w - 28))}{RESET}",
    ]
    for r in tg_rows:
        lines.append(f"  {CYAN}│{RESET}{_pad_right(r, inner_w)}{CYAN}│{RESET}")

    # Live waiting / incoming message section (only shows message received after entering)
    lines.append(f"  {CYAN}├{'─' * inner_w}┤{RESET}")
    frame = SPINNER_FRAMES[spinner_idx % len(SPINNER_FRAMES)]
    scan_hdr = f" {CYAN}{frame}{RESET} {BOLD}WAITING FOR LOGIN CODE...{RESET}  {GRAY}{status_msg}{RESET}"
    lines.append(f"  {CYAN}│{RESET}{_pad_right(scan_hdr, inner_w)}{CYAN}│{RESET}")
    lines.append(f"  {CYAN}├{'─' * inner_w}┤{RESET}")

    msg_area_limit = max(3, rows - len(lines) - 4)
    if latest_msg is not None:
        if latest_msg.code:
            banner = (
                f" {BG_GREEN}{BLACK}{BOLD} LOGIN CODE: {latest_msg.code} {RESET}  "
                f"{GRAY}received at {latest_msg.date.strftime('%H:%M:%S')}{RESET}"
            )
            lines.append(f"  {CYAN}│{RESET}{_pad_right(banner, inner_w)}{CYAN}│{RESET}")
        else:
            ts_row = f" {YELLOW}>{RESET} {BOLD}NEW MESSAGE{RESET} {GRAY}[{latest_msg.date.strftime('%H:%M:%S')}]{RESET}"
            lines.append(f"  {CYAN}│{RESET}{_pad_right(ts_row, inner_w)}{CYAN}│{RESET}")

        lines.append(f"  {CYAN}│{RESET}{' ' * inner_w}{CYAN}│{RESET}")
        for wline in _wrap_plain(latest_msg.message, max(20, inner_w - 4))[: max(1, msg_area_limit - 2)]:
            body_line = f"  {WHITE}{wline}{RESET}"
            lines.append(f"  {CYAN}│{RESET}{_pad_right(body_line, inner_w)}{CYAN}│{RESET}")
    else:
        wait_row = f"  {CYAN}{frame}{RESET} {GRAY}Waiting for new message from Telegram (777000)...{RESET}"
        lines.append(f"  {CYAN}│{RESET}{_pad_right(wait_row, inner_w)}{CYAN}│{RESET}")

    # Pad middle area down to bottom action bar
    while len(lines) < rows - 4:
        lines.append(f"  {CYAN}│{RESET}{' ' * inner_w}{CYAN}│{RESET}")

    lines.append(f"  {CYAN}├{'─' * inner_w}┤{RESET}")
    if action_msg:
        act_status = f" {CYAN}*{RESET} {action_msg}"
        lines.append(f"  {CYAN}│{RESET}{_pad_right(act_status, inner_w)}{CYAN}│{RESET}")
    else:
        lines.append(f"  {CYAN}│{RESET}{' ' * inner_w}{CYAN}│{RESET}")

    actions_bar = (
        f" {GRAY}[r] Refresh   [l] Logout Other Devices   [c] Clean Chats   "
        f"[Esc/b] Back   [q] Quit{RESET}"
    )
    lines.append(f"  {CYAN}│{RESET}{_pad_right(actions_bar, inner_w)}{CYAN}│{RESET}")
    lines.append(f"  {CYAN}└{'─' * inner_w}┘{RESET}")

    sys.stdout.write("\033[H" + "\n".join(lines) + "\033[J")
    sys.stdout.flush()


async def run_account_code_listener(acc: AccountInfo) -> str:
    """Open account detail screen, wait for a new 777000 message, and display only that latest message.
    Returns 'back' or 'quit'.
    """
    latest_msg: Optional[ServiceMessage] = None
    baseline_msg_id = 0
    status_msg = "Connecting to Telegram..."
    action_msg = ""
    client = None

    try:
        client, _, _ = build_telethon_client(acc.tdata_path)
        await asyncio.wait_for(client.connect(), timeout=12)
        if not await asyncio.wait_for(client.is_user_authorized(), timeout=10):
            status_msg = "Session is no longer authorized!"
        else:
            status_msg = "Connected — listening for 777000"
            # Record baseline message ID on entry so old messages are ignored
            existing = await fetch_service_messages(client, limit=1)
            if existing:
                baseline_msg_id = existing[0].msg_id

            @client.on(events.NewMessage(from_users=TELEGRAM_SERVICE_ID))
            async def _on_service_msg(event) -> None:
                nonlocal latest_msg, baseline_msg_id
                text = (event.raw_text or "").strip()
                if not text or event.id <= baseline_msg_id:
                    return
                dt = event.date.astimezone() if event.date else datetime.now()
                baseline_msg_id = event.id
                latest_msg = ServiceMessage(
                    date=dt,
                    message=text,
                    code=extract_login_code(text),
                    msg_id=event.id,
                )

            async def _poll_fallback() -> None:
                nonlocal latest_msg, baseline_msg_id
                while True:
                    await asyncio.sleep(2.5)
                    try:
                        newest = await fetch_service_messages(client, limit=1)
                        if newest and newest[0].msg_id > baseline_msg_id:
                            baseline_msg_id = newest[0].msg_id
                            latest_msg = newest[0]
                    except Exception:
                        pass

            poll_task = asyncio.create_task(_poll_fallback())
            spinner_idx = 0
            try:
                while True:
                    _render_account_detail(
                        acc, latest_msg, status_msg, action_msg, spinner_idx
                    )
                    spinner_idx += 1
                    key = _read_key(timeout=0.1)
                    if key in ("ESC", "b", "B", "BACKSPACE"):
                        return "back"
                    if key in ("q", "Q", "CTRL_C"):
                        return "quit"
                    if key in ("r", "R"):
                        action_msg = f"{YELLOW}Checking for new message...{RESET}"
                        _render_account_detail(
                            acc, latest_msg, status_msg, action_msg, spinner_idx
                        )
                        newest = await fetch_service_messages(client, limit=1)
                        if newest and newest[0].msg_id > baseline_msg_id:
                            baseline_msg_id = newest[0].msg_id
                            latest_msg = newest[0]
                            action_msg = f"{GREEN}New message received.{RESET}"
                        else:
                            action_msg = f"{GRAY}No new message yet.{RESET}"
                    elif key in ("l", "L"):
                        action_msg = f"{YELLOW}Logging out from all other devices...{RESET}"
                        _render_account_detail(
                            acc, latest_msg, status_msg, action_msg, spinner_idx
                        )
                        ok, msg = await logout_other_devices(client)
                        action_msg = f"{GREEN if ok else RED}{msg}{RESET}"
                    elif key in ("c", "C"):
                        action_msg = f"{YELLOW}Cleaning chats & leaving groups/channels...{RESET}"
                        _render_account_detail(
                            acc, latest_msg, status_msg, action_msg, spinner_idx
                        )
                        _, _, msg = await clean_all_chats(client)
                        action_msg = f"{GREEN}{msg}{RESET}"
                    await asyncio.sleep(0.02)
            finally:
                poll_task.cancel()
                try:
                    await poll_task
                except asyncio.CancelledError:
                    pass

        # If unauthorized, still show screen until user presses back/quit
        spinner_idx = 0
        while True:
            _render_account_detail(
                acc, latest_msg, status_msg, action_msg, spinner_idx
            )
            spinner_idx += 1
            key = _read_key(timeout=0.1)
            if key in ("ESC", "b", "B", "BACKSPACE"):
                return "back"
            if key in ("q", "Q", "CTRL_C"):
                return "quit"
    except Exception as exc:
        status_msg = f"Connection error: {exc}"
        spinner_idx = 0
        while True:
            _render_account_detail(
                acc, latest_msg, status_msg, action_msg, spinner_idx
            )
            spinner_idx += 1
            key = _read_key(timeout=0.1)
            if key in ("ESC", "b", "B", "BACKSPACE"):
                return "back"
            if key in ("q", "Q", "CTRL_C"):
                return "quit"
    finally:
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass


async def run_tui(workspace: Path, check_spam: bool = True) -> None:
    """Main interactive TUI loop."""
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    sys.stdout.write(ALT_SCREEN_ON + HIDE_CURSOR)
    sys.stdout.flush()

    try:
        tty.setcbreak(fd)
        accounts, summary = await run_scan_with_animation(workspace, check_spam=check_spam)
        selected = 0
        scroll = 0

        while True:
            _, rows = _term_size()
            list_height = max(5, rows - 10)
            if accounts:
                selected = max(0, min(selected, len(accounts) - 1))
                if selected < scroll:
                    scroll = selected
                elif selected >= scroll + list_height:
                    scroll = selected - list_height + 1

            _render_account_list(accounts, summary, selected, scroll)
            key = _read_key(timeout=0.15)
            if key in ("UP", "k", "K"):
                if accounts and selected > 0:
                    selected -= 1
            elif key in ("DOWN", "j", "J"):
                if accounts and selected < len(accounts) - 1:
                    selected += 1
            elif key == "PGUP":
                selected = max(0, selected - list_height)
            elif key == "PGDN":
                if accounts:
                    selected = min(len(accounts) - 1, selected + list_height)
            elif key == "ENTER" and accounts:
                action = await run_account_code_listener(accounts[selected])
                if action == "quit":
                    break
            elif key in ("r", "R"):
                accounts, summary = await run_scan_with_animation(workspace, check_spam=check_spam)
                selected = 0
                scroll = 0
            elif key in ("q", "Q", "ESC", "CTRL_C"):
                break
            await asyncio.sleep(0.01)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        sys.stdout.write(SHOW_CURSOR + ALT_SCREEN_OFF)
        sys.stdout.flush()
