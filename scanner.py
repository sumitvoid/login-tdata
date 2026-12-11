"""Workspace TData discovery, Telethon session verification, SpamBot status, and login code extraction."""

from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable, Optional

from tdesktop_decrypter.decrypter import TdataReader, TdataReaderException
from telethon import TelegramClient
from telethon.crypto import AuthKey
from telethon.errors import (
    AuthKeyDuplicatedError,
    AuthKeyUnregisteredError,
    FloodWaitError,
    SessionRevokedError,
    UserDeactivatedBanError,
    UserDeactivatedError,
)
from telethon.sessions import MemorySession
from telethon.tl.functions.auth import ResetAuthorizationsRequest
from telethon.tl.functions.channels import LeaveChannelRequest
from telethon.tl.functions.messages import DeleteChatUserRequest, DeleteHistoryRequest

from countries import format_phone, lookup_country, normalize_phone

# Telegram Desktop official open-source API credentials (override via env if needed)
DEFAULT_API_ID = int(os.environ.get("TG_API_ID", "2040"))
DEFAULT_API_HASH = os.environ.get("TG_API_HASH", "b18441a1ff607e10a989891a5462e627")

DC_IPS: dict[int, str] = {
    1: "149.154.175.53",
    2: "149.154.167.51",
    3: "149.154.175.100",
    4: "149.154.167.91",
    5: "91.108.56.130",
}

SKIP_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".mypy_cache",
    ".pytest_cache",
}

TELEGRAM_SERVICE_ID = 777000

# Patterns to extract Telegram login codes from 777000 messages
_CODE_PATTERNS = [
    re.compile(r"(?:login\s*code|code)\s*[:：]\s*(\d{5,6})", re.IGNORECASE),
    re.compile(r"\b(\d{5})\b"),
]


@dataclass
class LoginCode:
    code: str
    date: datetime
    message: str


@dataclass
class ServiceMessage:
    date: datetime
    message: str
    code: Optional[str] = None
    msg_id: int = 0


@dataclass
class AccountInfo:
    tdata_path: Path
    phone: str
    flag: str
    country: str
    status: str  # "CLEAN", "TEMP SPAM", "SPAM", "UNKNOWN"
    active: bool
    user_id: Optional[int] = None
    dc_id: Optional[int] = None
    first_name: str = ""
    last_name: str = ""
    username: Optional[str] = None
    premium: bool = False
    spam_detail: str = ""
    error: str = ""

    @property
    def full_name(self) -> str:
        parts = [p for p in (self.first_name, self.last_name) if p]
        return " ".join(parts) or "N/A"

    @property
    def display_phone(self) -> str:
        return format_phone(self.phone)


@dataclass
class ScanSummary:
    total_found: int = 0
    active: int = 0
    dead: int = 0
    clean: int = 0
    temp_spam: int = 0
    spam: int = 0
    unknown: int = 0


def find_tdata_dirs(root: Path) -> list[Path]:
    """Recursively find all tdata directories in the workspace."""
    found: list[Path] = []
    seen: set[Path] = set()
    root = root.resolve()

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        current = Path(dirpath)

        has_key_file = "key_datas" in filenames or "key_data" in filenames
        if has_key_file or current.name == "tdata":
            if has_key_file:
                resolved = current.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    found.append(resolved)
                # Do not descend into subdirs of a tdata folder
                dirnames[:] = []

    return sorted(found)


def _infer_phone_from_path(tdata_path: Path) -> str:
    """Fallback phone extraction from parent directory name if needed."""
    parent_name = tdata_path.parent.name
    digits = normalize_phone(parent_name)
    return digits if len(digits) >= 7 else ""


def extract_tdata_credentials(tdata_path: Path) -> tuple[int, int, bytes]:
    """Decrypt tdata and return (user_id, dc_id, auth_key_bytes)."""
    reader = TdataReader(str(tdata_path))
    parsed = reader.read()
    if not parsed.accounts:
        raise TdataReaderException("No accounts found in tdata")

    account = parsed.accounts.get(0) or next(iter(parsed.accounts.values()))
    mtp = account.mtp_data
    dc_id = mtp.current_dc_id
    auth_key = mtp.keys.get(dc_id)
    if not auth_key:
        raise TdataReaderException(f"No auth key for DC {dc_id}")
    return mtp.user_id, dc_id, auth_key


def build_telethon_client(tdata_path: Path) -> tuple[TelegramClient, int, int]:
    """Create an unconnected Telethon client from a tdata directory."""
    user_id, dc_id, auth_key = extract_tdata_credentials(tdata_path)
    dc_ip = DC_IPS.get(dc_id, DC_IPS[2])

    session = MemorySession()
    session.set_dc(dc_id, dc_ip, 443)
    session.auth_key = AuthKey(data=auth_key)

    client = TelegramClient(
        session,
        DEFAULT_API_ID,
        DEFAULT_API_HASH,
        device_model="Desktop",
        system_version="Windows 10",
        app_version="4.16.8 x64",
        lang_code="en",
        system_lang_code="en-US",
        connection_retries=2,
        request_retries=2,
        timeout=12,
    )
    return client, user_id, dc_id


def classify_spambot_reply(text: str) -> str:
    """Classify @SpamBot reply text into CLEAN, TEMP SPAM, SPAM, or UNKNOWN."""
    low = text.lower()
    if "no limits are currently applied" in low or "free as a bird" in low:
        return "CLEAN"
    if (
        "limited until" in low
        or "automatically removed" in low
        or "temporary" in low
        or "until " in low
    ):
        return "TEMP SPAM"
    if (
        "limit" in low
        or "spam" in low
        or "blocked" in low
        or "restricted" in low
        or "unfortunately" in low
        or "harsh" in low
    ):
        return "SPAM"
    return "UNKNOWN"


async def query_spambot(client: TelegramClient) -> tuple[str, str]:
    """Query @SpamBot for account restriction status."""
    try:
        async with client.conversation("SpamBot", timeout=8) as conv:
            await conv.send_message("/start")
            resp = await conv.get_response()
            text = (resp.raw_text or "").strip()
            return classify_spambot_reply(text), text
    except FloodWaitError as exc:
        return "UNKNOWN", f"FloodWait {exc.seconds}s"
    except Exception as exc:
        return "UNKNOWN", str(exc)


async def check_single_tdata(
    tdata_path: Path, check_spam: bool = True
) -> AccountInfo:
    """Verify whether a tdata account is active and optionally check SpamBot."""
    fallback_phone = _infer_phone_from_path(tdata_path)
    flag, country = lookup_country(fallback_phone)

    client: Optional[TelegramClient] = None
    try:
        client, user_id, dc_id = build_telethon_client(tdata_path)
        await asyncio.wait_for(client.connect(), timeout=12)

        if not await asyncio.wait_for(client.is_user_authorized(), timeout=10):
            return AccountInfo(
                tdata_path=tdata_path,
                phone=fallback_phone,
                flag=flag,
                country=country,
                status="DEAD",
                active=False,
                user_id=user_id,
                dc_id=dc_id,
                error="Unauthorized session",
            )

        me = await asyncio.wait_for(client.get_me(), timeout=10)
        if me is None:
            return AccountInfo(
                tdata_path=tdata_path,
                phone=fallback_phone,
                flag=flag,
                country=country,
                status="DEAD",
                active=False,
                user_id=user_id,
                dc_id=dc_id,
                error="Failed to fetch account profile",
            )

        phone = normalize_phone(me.phone) or fallback_phone
        flag, country = lookup_country(phone)

        status = "CLEAN"
        spam_detail = "Spam check skipped"
        if check_spam:
            status, spam_detail = await query_spambot(client)

        return AccountInfo(
            tdata_path=tdata_path,
            phone=phone,
            flag=flag,
            country=country,
            status=status,
            active=True,
            user_id=me.id,
            dc_id=dc_id,
            first_name=me.first_name or "",
            last_name=me.last_name or "",
            username=me.username,
            premium=bool(getattr(me, "premium", False)),
            spam_detail=spam_detail,
        )
    except (
        AuthKeyUnregisteredError,
        AuthKeyDuplicatedError,
        SessionRevokedError,
        UserDeactivatedBanError,
        UserDeactivatedError,
    ) as exc:
        return AccountInfo(
            tdata_path=tdata_path,
            phone=fallback_phone,
            flag=flag,
            country=country,
            status="DEAD",
            active=False,
            error=type(exc).__name__,
        )
    except Exception as exc:
        return AccountInfo(
            tdata_path=tdata_path,
            phone=fallback_phone,
            flag=flag,
            country=country,
            status="DEAD",
            active=False,
            error=str(exc) or type(exc).__name__,
        )
    finally:
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass


async def bulk_scan(
    tdata_dirs: list[Path],
    check_spam: bool = True,
    concurrency: int = 4,
    on_progress: Optional[Callable[[int, int, AccountInfo], Awaitable[None] | None]] = None,
) -> tuple[list[AccountInfo], ScanSummary]:
    """Scan all discovered tdata directories concurrently."""
    sem = asyncio.Semaphore(concurrency)
    total = len(tdata_dirs)
    completed = 0
    results: list[AccountInfo] = []
    lock = asyncio.Lock()

    async def _worker(path: Path) -> None:
        nonlocal completed
        async with sem:
            info = await check_single_tdata(path, check_spam=check_spam)
        async with lock:
            completed += 1
            results.append(info)
            if on_progress:
                res = on_progress(completed, total, info)
                if asyncio.iscoroutine(res):
                    await res

    await asyncio.gather(*(_worker(p) for p in tdata_dirs))

    active_accounts = [r for r in results if r.active]
    active_accounts.sort(key=lambda a: (a.country, a.phone))

    summary = ScanSummary(total_found=total)
    for r in results:
        if r.active:
            summary.active += 1
            if r.status == "CLEAN":
                summary.clean += 1
            elif r.status == "TEMP SPAM":
                summary.temp_spam += 1
            elif r.status == "SPAM":
                summary.spam += 1
            else:
                summary.unknown += 1
        else:
            summary.dead += 1

    return active_accounts, summary


def extract_login_code(text: str) -> Optional[str]:
    """Extract a 5-6 digit Telegram login code from a service message."""
    if not text:
        return None
    low = text.lower()
    if "code" not in low and "login" not in low and "telegram" not in low:
        return None
    for pat in _CODE_PATTERNS:
        m = pat.search(text)
        if m:
            return m.group(1)
    return None


async def fetch_previous_codes(
    client: TelegramClient, limit: int = 15
) -> list[LoginCode]:
    """Fetch previous login codes from Telegram Service Notifications (777000)."""
    codes: list[LoginCode] = []
    try:
        async for msg in client.iter_messages(TELEGRAM_SERVICE_ID, limit=limit):
            text = (msg.raw_text or "").strip()
            code = extract_login_code(text)
            if code:
                dt = msg.date.astimezone() if msg.date else datetime.now()
                codes.append(LoginCode(code=code, date=dt, message=text))
    except Exception:
        pass
    return codes


async def fetch_service_messages(
    client: TelegramClient, limit: int = 10
) -> list[ServiceMessage]:
    """Fetch recent actual messages received from Telegram Service Notifications (777000)."""
    messages: list[ServiceMessage] = []
    try:
        async for msg in client.iter_messages(TELEGRAM_SERVICE_ID, limit=limit):
            text = (msg.raw_text or "").strip()
            if not text:
                continue
            dt = msg.date.astimezone() if msg.date else datetime.now()
            messages.append(
                ServiceMessage(
                    date=dt,
                    message=text,
                    code=extract_login_code(text),
                    msg_id=msg.id,
                )
            )
    except Exception:
        pass
    return messages


async def logout_other_devices(client: TelegramClient) -> tuple[bool, str]:
    """Terminate all other active Telegram sessions except the current one."""
    try:
        ok = await asyncio.wait_for(client(ResetAuthorizationsRequest()), timeout=12)
        if ok:
            return True, "Logged out from all other devices (current session kept)."
        return False, "Telegram returned False for ResetAuthorizations."
    except FloodWaitError as exc:
        return False, f"FloodWait: retry after {exc.seconds}s"
    except Exception as exc:
        return False, f"Logout failed: {exc}"


async def clean_all_chats(client: TelegramClient) -> tuple[int, int, str]:
    """Clear all chat messages and leave all joined groups/channels without altering profile."""
    cleared = 0
    left_groups = 0
    errors = 0

    try:
        dialogs = await asyncio.wait_for(client.get_dialogs(limit=None), timeout=20)
    except Exception as exc:
        return 0, 0, f"Failed to fetch dialogs: {exc}"

    for dialog in dialogs:
        try:
            if dialog.is_channel:
                await client(LeaveChannelRequest(dialog.input_entity))
                left_groups += 1
            elif dialog.is_group:
                try:
                    await client(DeleteChatUserRequest(dialog.entity.id, "me"))
                except Exception:
                    pass
                try:
                    await client(
                        DeleteHistoryRequest(
                            peer=dialog.input_entity,
                            max_id=0,
                            just_clear=False,
                            revoke=True,
                        )
                    )
                except Exception:
                    pass
                left_groups += 1
            else:
                await client.delete_dialog(dialog.entity, revoke=True)
                cleared += 1
        except FloodWaitError as exc:
            await asyncio.sleep(min(exc.seconds, 5))
            errors += 1
        except Exception:
            errors += 1

    msg = f"Cleaned {cleared} chat(s), left {left_groups} group/channel(s)"
    if errors:
        msg += f" ({errors} skipped)"
    return cleared, left_groups, msg
