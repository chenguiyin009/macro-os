"""Attach read-only observation cards to a Muse snapshot.

The daily snapshot used to drop gold_oil_ratio_card and fed_net_liquidity_card.
This module writes them back from a live recompute when the sources answer,
otherwise from the last saved card files. Missing inputs are marked stale or
待核. Numbers are never invented.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

BASE_DIR = Path(__file__).resolve().parent
GOLD_PATH = BASE_DIR / "gold_oil_ratio_latest.json"
FED_PATH = BASE_DIR / "fed_net_liquidity_latest.json"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept-Encoding": "identity",
}
FRED_HEADERS = {
    "User-Agent": "MuseDashboard/1.0 (read-only observation; contact=local)",
    "Accept": "text/csv,*/*",
}

GOLD_BENCHMARK = {
    "high_gt80": "SPY +5.28%/+10.33% · GLD +3.38%/+6.43% · XLE +5.48%/+9.96% (63d/126d)",
    "high_split_xle_126d": "黄金上涨主导 XLE 126d +13.77% vs 油价下跌主导 +5.74%",
    "low_lt20": "SPY -2.44%/-3.56% (63d/126d)",
}
GOLD_FOOTNOTE = (
    "EXP-040 仅金油比列为 EFFECTIVE（中长周期宏观状态过滤）；"
    ">1.0 ATR 突破在股票端动能衰减（已标 REJECTED 作择时，仅提示勿追高）。"
)
FED_NOTE = (
    "锁定周三同日 FRED 口径（WALCL - WTREGEN - RRPONTSYD），"
    "避免与 DTS 日度 TGA 混频；仅作慢频背景水位线，SRF/SOFR 仍为快频日度警报。"
)


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _has_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(float(value))


def _age_days(as_of: str, point_date: str | None) -> int | None:
    if not point_date:
        return None
    try:
        return (
            datetime.strptime(as_of, "%Y-%m-%d").date()
            - datetime.strptime(point_date, "%Y-%m-%d").date()
        ).days
    except ValueError:
        return None


def _fetch_fred_map(series_id: str) -> dict[str, float]:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    last_error = "no attempt"
    for attempt in range(3):
        try:
            r = requests.get(url, headers=FRED_HEADERS, timeout=30)
            if r.status_code != 200:
                last_error = f"status {r.status_code}"
                continue
            lines = r.text.splitlines()
            if not lines or not lines[0].startswith("observation_date"):
                last_error = "response was not a FRED CSV"
                continue
            out: dict[str, float] = {}
            for line in lines[1:]:
                parts = line.strip().split(",")
                if len(parts) < 2 or not parts[1] or parts[1] == ".":
                    continue
                try:
                    value = float(parts[1])
                except ValueError:
                    continue
                if math.isfinite(value):
                    out[parts[0]] = value
            if out:
                return out
            last_error = "CSV contained no numeric observations"
        except Exception as exc:  # noqa: BLE001 - retry then fail closed
            last_error = str(exc)
    raise RuntimeError(f"FRED {series_id} unavailable: {last_error}")


def _fetch_yahoo_closes(symbol: str) -> dict[str, float]:
    end_ts = int(datetime.now(timezone.utc).timestamp()) + 86400
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        f"{symbol}?period1=946684800&period2={end_ts}&interval=1d"
    )
    r = requests.get(url, headers=HEADERS, timeout=25)
    r.raise_for_status()
    result = r.json()["chart"]["result"][0]
    stamps = result.get("timestamp") or []
    quote = result["indicators"]["quote"][0]
    closes = quote.get("close") or []
    out: dict[str, float] = {}
    for stamp, close in zip(stamps, closes):
        if close is None or not math.isfinite(close) or close <= 0:
            continue
        day = datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d")
        out[day] = float(close)
    return out


def _pct_rank(window: list[float], value: float) -> float:
    if not window:
        return 50.0
    count = sum(1 for item in window if item <= value)
    return round(100.0 * count / len(window), 1)


def _pending_gold(reason: str) -> dict[str, Any]:
    return {
        "id": "EXP-040_GOLD_OIL_RATIO",
        "mode": "READ_ONLY_OBSERVATION",
        "isolated_from_trading_weights": True,
        "override_hard_veto": False,
        "status": "待核",
        "ratio": None,
        "stale_flag": True,
        "stale_note": reason,
        "updated_at_utc": _now_utc(),
    }


def _pending_fed(reason: str) -> dict[str, Any]:
    return {
        "id": "WEEKLY_FED_NET_LIQUIDITY_WATERLINE",
        "mode": "READ_ONLY_OBSERVATION",
        "isolated_from_trading_weights": True,
        "override_hard_veto": False,
        "status": "待核",
        "net_liq_t": None,
        "stale_flag": True,
        "note": reason,
        "updated_at_utc": _now_utc(),
    }


def compute_gold_oil_card(as_of: str) -> dict[str, Any]:
    gold = _fetch_yahoo_closes("GC=F")
    oil_raw = _fetch_fred_map("DCOILWTICO")
    oil = {day: value for day, value in oil_raw.items() if value > 1.0}
    if not gold or not oil:
        raise RuntimeError("gold or oil series empty")

    gold_days = sorted(day for day in gold if day <= as_of)
    oil_days = sorted(day for day in oil if day <= as_of)
    if not gold_days or not oil_days:
        raise RuntimeError("gold or oil series has no point on or before as_of")

    common = sorted(set(gold_days) & set(oil_days))
    if len(common) < 252:
        raise RuntimeError("gold/oil common history shorter than 252 sessions")

    common_day = common[-1]
    ratio = gold[common_day] / oil[common_day]
    ratios = [gold[day] / oil[day] for day in common]
    percentiles = {}
    for lookback in (252, 756, 1260, 2520):
        window = ratios[-lookback:] if len(ratios) >= lookback else ratios
        percentiles[str(lookback)] = _pct_rank(window, ratio)

    ref_day = common[-64] if len(common) >= 64 else common[0]
    gold_pct = round((gold[common_day] / gold[ref_day] - 1.0) * 100.0, 2)
    oil_pct = round((oil[common_day] / oil[ref_day] - 1.0) * 100.0, 2)
    if gold_pct > 0 and abs(gold_pct) >= abs(oil_pct):
        attribution = {"tag": "GOLD_UP_LED", "label": "黄金上涨主导"}
    elif oil_pct < 0 and abs(oil_pct) > abs(gold_pct):
        attribution = {"tag": "OIL_DOWN_LED", "label": "油价下跌主导"}
    else:
        attribution = {"tag": "MIXED", "label": "金油共同变动"}

    gc_latest = gold_days[-1]
    oil_latest = oil_days[-1]
    stale = oil_latest < gc_latest or common_day < as_of
    stale_note = ""
    if oil_latest < gc_latest:
        stale_note = f"DCOILWTICO 最新至 {oil_latest}（滞后于 GC=F {gc_latest}）"
    elif common_day < as_of:
        stale_note = f"共同交易日 {common_day} 早于快照日 {as_of}"

    cached = _load_json(GOLD_PATH) or {}
    return {
        "id": "EXP-040_GOLD_OIL_RATIO",
        "mode": "READ_ONLY_OBSERVATION",
        "isolated_from_trading_weights": True,
        "override_hard_veto": False,
        "as_of_common_date": common_day,
        "gc_latest_date": gc_latest,
        "gc_latest_close": round(gold[gc_latest], 1),
        "oil_latest_date": oil_latest,
        "oil_latest_close": round(oil[oil_latest], 1),
        "common_gc_close": round(gold[common_day], 1),
        "common_oil_close": round(oil[common_day], 1),
        "ratio": round(ratio, 2),
        "stale_flag": stale,
        "stale_note": stale_note,
        "percentiles": percentiles,
        "chg_63d": {
            "gold_pct": gold_pct,
            "oil_pct": oil_pct,
            "ref_date": ref_day,
        },
        "attribution": attribution,
        "exp040_benchmark_1260d": cached.get("exp040_benchmark_1260d") or GOLD_BENCHMARK,
        "footnote": cached.get("footnote") or GOLD_FOOTNOTE,
        "updated_at_utc": _now_utc(),
    }


def compute_fed_net_liquidity_card(as_of: str) -> dict[str, Any]:
    walcl = _fetch_fred_map("WALCL")
    wtregen = _fetch_fred_map("WTREGEN")
    rrp = _fetch_fred_map("RRPONTSYD")
    common = sorted(day for day in (set(walcl) & set(wtregen) & set(rrp)) if day <= as_of)
    if len(common) < 14:
        raise RuntimeError("fed net liquidity common history too short")

    def _point(day: str) -> float:
        return walcl[day] / 1000.0 - wtregen[day] / 1000.0 - rrp[day]

    as_of_day = common[-1]
    net_liq_b = round(_point(as_of_day), 2)
    series_days = common[-52:]
    series = [{"date": day, "net_liq_b": round(_point(day), 2)} for day in series_days]

    def _delta(weeks: int) -> tuple[float | None, str | None]:
        if len(common) <= weeks:
            return None, None
        ref = common[-1 - weeks]
        return round(net_liq_b - _point(ref), 2), ref

    delta_1w, _ref_1w = _delta(1)
    delta_4w, ref_4w = _delta(4)
    delta_13w, ref_13w = _delta(13)
    age = _age_days(as_of, as_of_day)
    stale = age is None or age > 10
    if delta_4w is None:
        direction = "待核"
    elif delta_4w > 0:
        direction = "扩张 (EXPANDING)"
    elif delta_4w < 0:
        direction = "收缩 (CONTRACTING)"
    else:
        direction = "持平 (FLAT)"

    return {
        "id": "WEEKLY_FED_NET_LIQUIDITY_WATERLINE",
        "mode": "READ_ONLY_OBSERVATION",
        "isolated_from_trading_weights": True,
        "override_hard_veto": False,
        "status": "OK",
        "as_of_date": as_of_day,
        "age_days": age,
        "stale_flag": stale,
        "walcl_b": round(walcl[as_of_day] / 1000.0, 2),
        "wtregen_b": round(wtregen[as_of_day] / 1000.0, 2),
        "rrp_b": round(rrp[as_of_day], 3),
        "net_liq_b": net_liq_b,
        "net_liq_t": round(net_liq_b / 1000.0, 3),
        "delta_1w_b": delta_1w,
        "delta_4w_b": delta_4w,
        "delta_4w_ref_date": ref_4w,
        "delta_13w_b": delta_13w,
        "delta_13w_ref_date": ref_13w,
        "direction_4w": direction,
        "series_52w": series,
        "note": FED_NOTE,
        "updated_at_utc": _now_utc(),
    }


def _fallback_card(path: Path, as_of: str, date_key: str, reason: str) -> dict[str, Any] | None:
    cached = _load_json(path)
    if not cached:
        return None
    card = dict(cached)
    age = _age_days(as_of, card.get(date_key) if isinstance(card.get(date_key), str) else None)
    card["stale_flag"] = True
    card["stale_note"] = reason if not card.get("stale_note") else f"{card.get('stale_note')}；{reason}"
    if age is not None:
        card["age_days"] = age
    card["fallback_from_cache"] = True
    return card


def mark_manual_feeds_stale(snapshot: dict[str, Any], as_of: str) -> None:
    """Keep manual values, and mark them stale when no newer source arrived."""
    checks = (
        (("module3_fed_treasury", "fed_hawk_dove"), "as_of_date", 7, "鹰鸽指数无新来源"),
        (
            ("module7_us_stocks", "sentiment_valuation_panel", "valuation_pe_anchors"),
            "as_of_date",
            14,
            "估值锚无新来源",
        ),
    )
    for path, date_key, max_age, note in checks:
        cursor: Any = snapshot
        for key in path:
            if not isinstance(cursor, dict):
                cursor = None
                break
            cursor = cursor.get(key)
        if not isinstance(cursor, dict):
            continue
        age = _age_days(as_of, cursor.get(date_key) if isinstance(cursor.get(date_key), str) else None)
        if age is None or age > max_age:
            cursor["stale_flag"] = True
            cursor["stale_note"] = f"{note}，保留原值，标过期/待核"
            if age is not None:
                cursor["age_days"] = age

    liquidity = snapshot.get("module2_liquidity_v12")
    if isinstance(liquidity, dict):
        gate = liquidity.get("persistence_gate") if isinstance(liquidity.get("persistence_gate"), dict) else {}
        zq = gate.get("cond_b_zq_sr1_widening") or liquidity.get("cond_b_zq_sr1_widening")
        if isinstance(zq, dict) and str(zq.get("status", "")).startswith("待核"):
            zq["stale_flag"] = True
            zq["stale_note"] = "ZQ−SR1 无新的实时来源，保留基准值并标明待核"
        scoos = liquidity.get("scoos_backdrop")
        if isinstance(scoos, dict) and scoos.get("stale_quarterly"):
            scoos["stale_note"] = "SCOOS 季度锚已过期，保留原值"


def attach_observation_cards(
    snapshot: dict[str, Any],
    as_of: str,
    refresh: bool = True,
) -> dict[str, Any]:
    gold: dict[str, Any] | None = None
    fed: dict[str, Any] | None = None
    errors: list[str] = []

    if refresh:
        try:
            gold = compute_gold_oil_card(as_of)
            _write_json(GOLD_PATH, gold)
        except Exception as exc:  # noqa: BLE001 - fail closed to cache
            errors.append(f"gold_oil live refresh failed: {exc}")
            gold = _fallback_card(
                GOLD_PATH,
                as_of,
                "as_of_common_date",
                f"金油比实时重算失败，沿用上次卡片并标过期：{exc}",
            )
        try:
            fed = compute_fed_net_liquidity_card(as_of)
            _write_json(FED_PATH, fed)
        except Exception as exc:  # noqa: BLE001 - fail closed to cache
            errors.append(f"fed_net_liquidity live refresh failed: {exc}")
            fed = _fallback_card(
                FED_PATH,
                as_of,
                "as_of_date",
                f"净流动性实时重算失败，沿用上次卡片并标过期：{exc}",
            )
    else:
        gold = _load_json(GOLD_PATH)
        fed = _load_json(FED_PATH)

    if not isinstance(gold, dict) or not _has_number(gold.get("ratio")):
        gold = gold if isinstance(gold, dict) else _pending_gold("金油比卡片缺失，标待核")
        errors.append("gold_oil_ratio_card has no ratio")
    if not isinstance(fed, dict) or not _has_number(fed.get("net_liq_t")):
        fed = fed if isinstance(fed, dict) else _pending_fed("净流动性卡片缺失，标待核")
        errors.append("fed_net_liquidity_card has no net_liq_t")

    snapshot["gold_oil_ratio_card"] = gold
    snapshot["fed_net_liquidity_card"] = fed
    mark_manual_feeds_stale(snapshot, as_of)
    snapshot.setdefault("meta", {})["observation_cards_attached_utc"] = _now_utc()
    if errors:
        snapshot["meta"]["observation_card_errors"] = errors
    return snapshot


def cards_ready(snapshot: dict[str, Any]) -> bool:
    gold = snapshot.get("gold_oil_ratio_card")
    fed = snapshot.get("fed_net_liquidity_card")
    return (
        isinstance(gold, dict)
        and _has_number(gold.get("ratio"))
        and isinstance(fed, dict)
        and _has_number(fed.get("net_liq_t"))
    )
