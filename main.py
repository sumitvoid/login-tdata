#!/usr/bin/env python3
"""Entrypoint for login-tdata: workspace TData scanner and interactive login-code TUI."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# Ensure local module imports work regardless of current working directory
sys.path.insert(0, str(Path(__file__).resolve().parent))

from scanner import bulk_scan, find_tdata_dirs
from tui import run_tui


def _default_workspace() -> Path:
    cwd = Path.cwd().resolve()
    script_parent = Path(__file__).resolve().parent
    # If launched from inside login-tdata/, scan the parent workspace root
    if cwd == script_parent:
        return script_parent.parent
    return cwd


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scan workspace for TData accounts, check status, and monitor Telegram login codes."
    )
    parser.add_argument(
        "workspace",
        nargs="?",
        type=Path,
        default=_default_workspace(),
        help="Workspace directory to scan (defaults to current workspace root).",
    )
    parser.add_argument(
        "--no-spam-check",
        action="store_true",
        help="Skip @SpamBot check during bulk scan for faster startup.",
    )
    parser.add_argument(
        "--scan-only",
        action="store_true",
        help="Run bulk scan and print summary without opening the interactive TUI.",
    )
    return parser.parse_args()


async def _scan_only(workspace: Path, check_spam: bool) -> None:
    dirs = find_tdata_dirs(workspace)
    print(f"Found {len(dirs)} tdata directory(ies) in {workspace}")
    if not dirs:
        return

    def _prog(done: int, total: int, info) -> None:
        print(f"  [{done}/{total}] {info.display_phone} {info.flag} {info.country} -> {info.status}")

    accounts, summary = await bulk_scan(dirs, check_spam=check_spam, on_progress=_prog)
    print(
        f"\nSummary: Found={summary.total_found}, Active={summary.active}, "
        f"Dead={summary.dead}, Clean={summary.clean}, "
        f"TempSpam={summary.temp_spam}, Spam={summary.spam}"
    )
    for acc in accounts:
        print(f"  {acc.display_phone}  {acc.flag} {acc.country}  [{acc.status}]")


def main() -> None:
    args = parse_args()
    workspace = args.workspace.resolve()
    check_spam = not args.no_spam_check

    if args.scan_only or not sys.stdin.isatty():
        asyncio.run(_scan_only(workspace, check_spam))
    else:
        asyncio.run(run_tui(workspace, check_spam=check_spam))


if __name__ == "__main__":
    main()
