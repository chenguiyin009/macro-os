#!/usr/bin/env python3
"""Fetch, snapshot, and rebuild the Muse dashboard.

Fails closed: if the snapshot cannot write both observation cards, the previous
snapshot and muse-dashboard/index.html stay in place.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

MUSE_DIR = Path(__file__).resolve().parent
REPO_ROOT = MUSE_DIR.parent
if str(MUSE_DIR) not in sys.path:
    sys.path.insert(0, str(MUSE_DIR))

from farside_persist import persist_live_farside_from_fetch
SNAPSHOT_PATH = MUSE_DIR / "snapshot_latest.json"
FEEDS_PATH = MUSE_DIR / "external_feeds.json"
DASHBOARD_PATH = REPO_ROOT / "muse-dashboard" / "index.html"


def _cards_ready(path: Path) -> bool:
    data = json.loads(path.read_text(encoding="utf-8"))
    gold = data.get("gold_oil_ratio_card") or {}
    fed = data.get("fed_net_liquidity_card") or {}
    return gold.get("ratio") is not None and fed.get("net_liq_t") is not None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one Muse daily update")
    parser.add_argument("--as-of", default=datetime.now().strftime("%Y-%m-%d"))
    parser.add_argument(
        "--skip-fetch",
        action="store_true",
        help="rebuild the dashboard from the current snapshot without fetching",
    )
    parser.add_argument(
        "--refresh-exp035",
        action="store_true",
        help="optionally refresh muse/exp035_results.json; fail-closed keeps the previous file",
    )
    args = parser.parse_args(argv)

    if args.skip_fetch:
        subprocess.run([sys.executable, str(MUSE_DIR / "build_dashboard.py")], check=True)
        return 0

    if args.refresh_exp035:
        exp035_path = MUSE_DIR / "exp035_results.json"
        exp035_backup = None
        if exp035_path.is_file():
            exp035_backup = exp035_path.read_bytes()
        try:
            subprocess.run(
                [
                    sys.executable,
                    str(MUSE_DIR / "exp035_rate_peak_pivot.py"),
                    "--as-of",
                    args.as_of,
                    "--output",
                    str(exp035_path),
                ],
                check=True,
                cwd=str(MUSE_DIR),
            )
        except Exception as exc:  # noqa: BLE001 - keep last valid research file
            if exp035_backup is not None:
                exp035_path.write_bytes(exp035_backup)
            print(f"EXP035_REFRESH_FAILED: {exc}", file=sys.stderr)
            print("Kept the previous muse/exp035_results.json.", file=sys.stderr)

    backup_dir = MUSE_DIR / ".daily_update_backup"
    backup_dir.mkdir(exist_ok=True)
    snap_backup = backup_dir / "snapshot_latest.json"
    dash_backup = backup_dir / "index.html"
    gold_backup = backup_dir / "gold_oil_ratio_latest.json"
    fed_backup = backup_dir / "fed_net_liquidity_latest.json"
    feeds_backup = backup_dir / "external_feeds.json"
    shutil.copy2(SNAPSHOT_PATH, snap_backup)
    if DASHBOARD_PATH.is_file():
        shutil.copy2(DASHBOARD_PATH, dash_backup)
    if FEEDS_PATH.is_file():
        shutil.copy2(FEEDS_PATH, feeds_backup)
    for src, dst in (
        (MUSE_DIR / "gold_oil_ratio_latest.json", gold_backup),
        (MUSE_DIR / "fed_net_liquidity_latest.json", fed_backup),
    ):
        if src.is_file():
            shutil.copy2(src, dst)

    try:
        persist_result = persist_live_farside_from_fetch(FEEDS_PATH)
        if persist_result.get("wrote"):
            print(
                "FARSIDE_FEEDS_PERSISTED",
                "added=",
                persist_result.get("added_dates"),
                "upgraded=",
                persist_result.get("upgraded_dates"),
            )
        else:
            print("FARSIDE_FEEDS_UNCHANGED", persist_result.get("reason"))
        subprocess.run(
            [sys.executable, str(MUSE_DIR / "run_snapshot.py"), "--as-of", args.as_of],
            check=True,
            cwd=str(MUSE_DIR),
        )
        if not _cards_ready(SNAPSHOT_PATH):
            raise RuntimeError("snapshot finished without both observation cards")
        subprocess.run([sys.executable, str(MUSE_DIR / "build_dashboard.py")], check=True)
    except Exception as exc:  # noqa: BLE001 - restore last good publish inputs
        shutil.copy2(snap_backup, SNAPSHOT_PATH)
        if dash_backup.is_file():
            shutil.copy2(dash_backup, DASHBOARD_PATH)
        if feeds_backup.is_file():
            shutil.copy2(feeds_backup, FEEDS_PATH)
        for src, dst in (
            (gold_backup, MUSE_DIR / "gold_oil_ratio_latest.json"),
            (fed_backup, MUSE_DIR / "fed_net_liquidity_latest.json"),
        ):
            if src.is_file():
                shutil.copy2(src, dst)
        print(f"DAILY_UPDATE_FAILED: {exc}", file=sys.stderr)
        print("Kept the previous snapshot, dashboard, and external_feeds.json.", file=sys.stderr)
        return 1

    print("DAILY_UPDATE_OK")
    print(f"snapshot: {SNAPSHOT_PATH}")
    print(f"dashboard: {DASHBOARD_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
