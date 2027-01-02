"""Fail-closed persistence of live Farside BTC ETF rows into external_feeds.json.

Live rows are merged by date. Existing FINAL rows are never downgraded or
replaced with partial/empty data. A failed or invalid live fetch leaves the
feeds file untouched. Writes are atomic (temp file + replace).
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

MUSE_DIR = Path(__file__).resolve().parent
FEEDS_PATH = MUSE_DIR / "external_feeds.json"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ISSUER_KEYS = (
    "ibit",
    "fbtc",
    "bitb",
    "arkb",
    "tbit",
    "btco",
    "ezbc",
    "brrr",
    "hodl",
    "btcw",
    "msbt",
    "gbtc",
    "btc",
)
META_KEYS = ("date", "status", "source", "total")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def farside_status_rank(status: Any) -> int:
    st = str(status or "").strip().upper()
    if st == "FINAL":
        return 3
    if "FINAL" in st:
        return 2
    if st == "PRELIM":
        return 1
    return 0


def _as_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def is_valid_farside_row(row: Any) -> bool:
    if not isinstance(row, dict):
        return False
    date = str(row.get("date") or "")
    if not DATE_RE.match(date):
        return False
    if _as_float(row.get("total")) is None:
        return False
    if _as_float(row.get("ibit")) is None and _as_float(row.get("fbtc")) is None:
        return False
    return True


def valid_live_farside_rows(live_rows: Any) -> List[Dict[str, Any]]:
    if not isinstance(live_rows, list) or not live_rows:
        return []
    out: List[Dict[str, Any]] = []
    seen = set()
    for row in live_rows:
        if not is_valid_farside_row(row):
            continue
        date = str(row["date"])
        if date in seen:
            continue
        seen.add(date)
        out.append(dict(row))
    return out


def _normalize_live_row(row: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    date = str(out["date"])
    out["date"] = date
    total = _as_float(out.get("total"))
    if total is not None:
        out["total"] = round(total, 1)
    # After the 2026-12-15 ARKB -> TBIT rename, Farside column 4 is TBIT.
    if date >= "2026-12-15" and out.get("tbit") is None and out.get("arkb") is not None:
        out["tbit"] = out.get("arkb")
    if not str(out.get("status") or "").strip():
        out["status"] = "待核"
    if not out.get("source"):
        out["source"] = "Farside Investors"
    return out


def _row_changed(before: Dict[str, Any], after: Dict[str, Any]) -> bool:
    keys = set(before) | set(after)
    for key in keys:
        if before.get(key) != after.get(key):
            return True
    return False


def _fill_from_live(existing: Dict[str, Any], live: Dict[str, Any], *, upgrade: bool) -> Dict[str, Any]:
    merged = dict(existing)
    live_rank = farside_status_rank(live.get("status"))
    existing_rank = farside_status_rank(existing.get("status"))

    if upgrade or live_rank > existing_rank:
        merged["status"] = live.get("status") or existing.get("status")

    live_total = _as_float(live.get("total"))
    if live_total is not None and (upgrade or merged.get("total") is None or live_rank >= existing_rank):
        # Never replace a FINAL total with a weaker live print.
        if existing_rank < 3 or live_rank >= 3:
            merged["total"] = round(live_total, 1)

    for key in ISSUER_KEYS:
        live_val = live.get(key)
        if live_val is None:
            continue
        existing_val = merged.get(key)
        if existing_val is None or upgrade or live_rank > existing_rank:
            merged[key] = live_val
        elif existing_rank < 3 and live_rank >= existing_rank:
            merged[key] = live_val

    if live.get("source") and (upgrade or not merged.get("source")):
        merged["source"] = live.get("source")
    return merged


def merge_farside_rows(
    cached_rows: Iterable[Dict[str, Any]],
    live_rows: Any,
) -> Tuple[List[Dict[str, Any]], bool]:
    """Merge live Farside rows into cached rows by date.

    Returns (sorted_rows, changed). Invalid/empty live input yields the cached
    rows unchanged.
    """
    cached_list = [dict(r) for r in cached_rows if isinstance(r, dict) and r.get("date")]
    by_date: Dict[str, Dict[str, Any]] = {str(r["date"]): dict(r) for r in cached_list}
    original = {d: dict(r) for d, r in by_date.items()}

    valid_live = valid_live_farside_rows(live_rows)
    if not valid_live:
        return [by_date[d] for d in sorted(by_date)], False

    changed = False
    for raw_live in valid_live:
        live = _normalize_live_row(raw_live)
        date = live["date"]
        existing = by_date.get(date)
        if existing is None:
            by_date[date] = live
            changed = True
            continue

        existing_rank = farside_status_rank(existing.get("status"))
        live_rank = farside_status_rank(live.get("status"))

        # Never overwrite FINAL with partial, empty, or weaker live data.
        if existing_rank >= 3 and live_rank < 3:
            continue
        if existing_rank >= 3 and not is_valid_farside_row(live):
            continue

        if live_rank < existing_rank:
            continue

        upgrade = live_rank > existing_rank
        # Same-rank FINAL rows may refresh issuer columns/total from a complete live print.
        allow_refresh = upgrade or live_rank > existing_rank or (
            live_rank == existing_rank and live_rank >= 2
        )
        if not allow_refresh and live_rank == existing_rank:
            # PRELIM -> PRELIM: fill missing issuer columns only.
            filled = dict(existing)
            for key in ISSUER_KEYS:
                if filled.get(key) is None and live.get(key) is not None:
                    filled[key] = live.get(key)
            if _as_float(filled.get("total")) is None and _as_float(live.get("total")) is not None:
                filled["total"] = round(float(live["total"]), 1)
            if _row_changed(existing, filled):
                by_date[date] = filled
                changed = True
            continue

        merged = _fill_from_live(existing, live, upgrade=upgrade)
        if existing_rank >= 3:
            merged["status"] = existing.get("status") or "FINAL"
        if _row_changed(existing, merged):
            by_date[date] = merged
            changed = True

    sorted_rows = [by_date[d] for d in sorted(by_date)]
    if not changed:
        # Preserve original ordering identity if nothing material changed.
        if [original.get(d) for d in sorted(original)] == sorted_rows and set(original) == set(by_date):
            return [original[d] for d in sorted(original)], False
    return sorted_rows, changed


def atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def persist_live_farside_rows(
    live_rows: Any,
    feeds_path: Path | str = FEEDS_PATH,
) -> Dict[str, Any]:
    """Persist valid live rows. Failed/empty/invalid fetches do not mutate the file."""
    path = Path(feeds_path)
    result = {
        "wrote": False,
        "reason": "unchanged",
        "added_dates": [],
        "upgraded_dates": [],
        "path": str(path),
    }
    valid_live = valid_live_farside_rows(live_rows)
    if live_rows is None:
        result["reason"] = "fetch_failed"
        return result
    if not valid_live:
        result["reason"] = "empty_or_invalid"
        return result
    if not path.is_file():
        result["reason"] = "missing_feeds"
        return result

    with path.open("r", encoding="utf-8") as handle:
        feeds = json.load(handle)
    if not isinstance(feeds, dict):
        result["reason"] = "invalid_feeds"
        return result

    block = feeds.get("farside_btc_flows")
    if not isinstance(block, dict):
        block = {"source": "Farside Investors (https://farside.co.uk/btc/)", "rows": []}
        feeds["farside_btc_flows"] = block
    cached_rows = block.get("rows") if isinstance(block.get("rows"), list) else []
    before_status = {str(r.get("date")): str(r.get("status") or "") for r in cached_rows if isinstance(r, dict)}
    before_dates = set(before_status)

    merged_rows, changed = merge_farside_rows(cached_rows, valid_live)
    if not changed:
        result["reason"] = "unchanged"
        return result

    now_utc = _utc_now()
    block["rows"] = merged_rows
    block["updated_at_utc"] = now_utc
    if not block.get("source"):
        block["source"] = "Farside Investors (https://farside.co.uk/btc/)"
    feeds["farside_btc_flows"] = block
    feeds["updated_at_utc"] = now_utc
    atomic_write_json(path, feeds)

    after_status = {str(r.get("date")): str(r.get("status") or "") for r in merged_rows}
    result["wrote"] = True
    result["reason"] = "updated"
    result["added_dates"] = sorted(set(after_status) - before_dates)
    result["upgraded_dates"] = sorted(
        d
        for d, status in after_status.items()
        if d in before_status and farside_status_rank(status) > farside_status_rank(before_status[d])
    )
    return result


def persist_live_farside_from_fetch(
    feeds_path: Path | str = FEEDS_PATH,
    last_n: int = 40,
) -> Dict[str, Any]:
    from data_fetcher import fetch_farside_btc_live

    live_rows = fetch_farside_btc_live(last_n)
    return persist_live_farside_rows(live_rows, feeds_path=feeds_path)
