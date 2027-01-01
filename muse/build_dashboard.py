#!/usr/bin/env python3
"""Rebuild muse-dashboard/index.html from the repo snapshot and template.

This is the standard Muse dashboard publish build. It does not fetch market
data and does not run run_snapshot.py. Paths are resolved from this file, so
the command works from any clone of the repo.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

MUSE_DIR = Path(__file__).resolve().parent
REPO_ROOT = MUSE_DIR.parent
SNAPSHOT_PATH = MUSE_DIR / "snapshot_latest.json"
TEMPLATE_PATH = MUSE_DIR / "dashboard_template.html"
TV_CHARTS_PATH = MUSE_DIR / "tv_charts_data.json"
OUTPUT_PATH = REPO_ROOT / "muse-dashboard" / "index.html"

REQUIRED_CARDS = (
    ("gold_oil_ratio_card", "ratio"),
    ("fed_net_liquidity_card", "net_liq_t"),
)
REQUIRED_HTML_MARKERS = (
    "宏观舵",
    "gold_oil_ratio_card",
    "fed_net_liquidity_card",
)


def _escape_json_for_html(raw: str) -> str:
    return (
        raw.replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _load_snapshot() -> tuple[dict, str]:
    if not SNAPSHOT_PATH.is_file():
        raise SystemExit(f"missing snapshot: {SNAPSHOT_PATH}")
    raw = SNAPSHOT_PATH.read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"snapshot is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise SystemExit("snapshot_latest.json must be a JSON object")
    return data, raw


def _has_value(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str) and not value.strip():
        return False
    return True


def _assert_cards(snapshot: dict) -> list[str]:
    missing = []
    present_values = []
    for key, field in REQUIRED_CARDS:
        card = snapshot.get(key)
        if not isinstance(card, dict):
            missing.append(f"{key} (object)")
            continue
        value = card.get(field)
        if not _has_value(value):
            missing.append(f"{key}.{field} has no value")
            continue
        present_values.append(str(value))
    if missing:
        raise SystemExit(
            "snapshot is missing the published observation cards; "
            "refusing to rebuild. " + "; ".join(missing)
        )
    return present_values


def _assert_html(html: str, extra_markers: list[str] | None = None) -> None:
    markers = list(REQUIRED_HTML_MARKERS)
    if extra_markers:
        markers.extend(extra_markers)
    missing = [marker for marker in markers if marker not in html]
    if missing:
        raise SystemExit(
            "built dashboard is missing required markers: " + ", ".join(missing)
        )


def build_html() -> str:
    snapshot, raw_snapshot = _load_snapshot()
    card_values = _assert_cards(snapshot)
    if not TEMPLATE_PATH.is_file():
        raise SystemExit(f"missing template: {TEMPLATE_PATH}")
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    if "__SNAPSHOT_JSON__" not in template or "__TV_CHARTS_JSON__" not in template:
        raise SystemExit("dashboard_template.html is missing required placeholders")
    if TV_CHARTS_PATH.is_file():
        tv_charts = _escape_json_for_html(TV_CHARTS_PATH.read_text(encoding="utf-8"))
    else:
        tv_charts = "{}"
    as_of = str((snapshot.get("meta") or {}).get("as_of") or "").strip()
    if not as_of:
        raise SystemExit("snapshot meta.as_of is missing; refusing to rebuild dashboard")
    html = (
        template.replace("__SNAPSHOT_JSON__", _escape_json_for_html(raw_snapshot))
        .replace("__TV_CHARTS_JSON__", tv_charts)
        .replace("__AS_OF__", as_of)
        .replace("宏观舵 — 投资与交易监测系统 (2026-12-16)", f"宏观舵 — 投资与交易监测系统 ({as_of})")
    )
    if f"宏观舵 — 投资与交易监测系统 ({as_of})" not in html:
        raise SystemExit("built dashboard title is missing the snapshot as_of date")
    if "2026-12-16" in html.split("<title>", 1)[-1].split("</title>", 1)[0]:
        raise SystemExit("built dashboard title still contains the hardcoded 2026-12-16 date")
    _assert_html(html, card_values)
    return html


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Rebuild muse-dashboard/index.html from muse/snapshot_latest.json "
            "and muse/dashboard_template.html. Does not run a new snapshot."
        )
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify the current published HTML without rewriting it",
    )
    args = parser.parse_args(argv)

    html = build_html()
    if args.check:
        if not OUTPUT_PATH.is_file():
            raise SystemExit(f"missing published file: {OUTPUT_PATH}")
        published = OUTPUT_PATH.read_text(encoding="utf-8")
        snapshot, _raw = _load_snapshot()
        _assert_html(published, _assert_cards(snapshot))
        if published != html:
            raise SystemExit(
                f"{OUTPUT_PATH} does not match a rebuild from the current "
                "snapshot and template"
            )
        print(f"CHECK OK: {OUTPUT_PATH} bytes={OUTPUT_PATH.stat().st_size}")
        return 0

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(html, encoding="utf-8")
    print(f"WROTE: {OUTPUT_PATH} bytes={OUTPUT_PATH.stat().st_size}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
