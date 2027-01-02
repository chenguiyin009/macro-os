"""
Lightweight Contract & Physical Isolation Tests for Muse System (P0).
Runnable from ANY working directory via __file__-relative paths.
"""
import ast
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

ENGINE_FILES = (
    "modules.py",
    "mod_common.py",
    "mod_liquidity.py",
    "mod_desk.py",
    "mod_usd.py",
    "mod_rmb.py",
    "mod_tv.py",
    "mod_fx.py",
    "modules_research.py",
)


def _read_engine_sources() -> str:
    chunks = []
    for name in ENGINE_FILES:
        path = os.path.join(BASE_DIR, name)
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                chunks.append(f.read())
    return "\n".join(chunks)


def _weekday_series(end_date: str, values: list) -> list:
    day = datetime.strptime(end_date[:10], "%Y-%m-%d").date()
    dates = []
    cur = day
    while len(dates) < len(values):
        if cur.weekday() < 5:
            dates.append(cur.strftime("%Y-%m-%d"))
        cur -= timedelta(days=1)
    dates.reverse()
    return list(zip(dates, values))


def test_raw_key_contract():
    with open(os.path.join(BASE_DIR, "data_fetcher.py"), "r", encoding="utf-8") as f:
        df_src = f.read()
    mod_src = _read_engine_sources()

    # Extract keys returned by fetch_all()
    m = re.search(r"def fetch_all\(.*?return\s+\{(.*?)\n\s*\}", df_src, re.S)
    assert m, "Could not parse fetch_all() return dict in data_fetcher.py"
    returned_keys = set(re.findall(r'"([a-z0-9_]+)"\s*:', m.group(1)))
    consumed_keys = set(re.findall(r"raw\.get\(['\"]([a-z0-9_]+)['\"]", mod_src))

    missing = sorted(consumed_keys - returned_keys)
    assert not missing, f"modules.py consumes keys missing from fetch_all(): {missing}"
    print(f"T1_RAW_KEY_CONTRACT: PASS ({len(consumed_keys)} consumed keys all present in fetch_all)")


def test_snapshot_isolation_and_weights():
    with open(os.path.join(BASE_DIR, "snapshot_latest.json"), "r", encoding="utf-8") as f:
        snap = json.load(f)

    usd = snap["module8_usd_portfolio_v2"]
    rmb = snap.get("module10_ashare_dividend_v22") or snap["module10_ashare_dividend_v21"]
    exp25 = snap["module11_backtest"]["global_rotation_v21_monitor"]
    exp26 = snap["module12_company_research_v4"]
    exp35 = snap["module13_rate_peak_pivot_2027"]

    assert usd.get("isolated") is True, "USD v2.0 not isolated"
    assert abs(float(usd.get("weight_sum_pct", 0)) - 100.0) < 1e-6, "USD weights do not sum to 100%"
    assert rmb.get("isolated") is True, "RMB v2.2 not isolated"
    assert abs(float(rmb.get("weight_sum_pct", 0)) - 100.0) < 1e-6, "RMB weights do not sum to 100%"
    assert exp25.get("isolated") is True, "EXP-025 not isolated"
    assert exp26.get("isolated_from_trading_weights") is True, "EXP-026 not isolated"
    assert exp26.get("override_hard_veto") is False, "EXP-026 must not override hardVeto"
    assert exp35.get("isolated") is True, "EXP-035 not isolated"
    assert exp35.get("isolated_from_trading_weights") is True, "EXP-035 not isolated from weights"
    assert exp35.get("override_hard_veto") is False, "EXP-035 must not override hardVeto"
    assert exp35.get("mode") == "READ_ONLY_OBSERVATION", "EXP-035 must be read-only"
    gold = snap.get("gold_oil_ratio_card") or {}
    fed = snap.get("fed_net_liquidity_card") or {}
    assert isinstance(gold, dict) and gold.get("ratio") is not None, "gold_oil_ratio_card missing from snapshot"
    assert isinstance(fed, dict) and fed.get("net_liq_t") is not None, "fed_net_liquidity_card missing from snapshot"
    assert gold.get("override_hard_veto") is False
    assert fed.get("override_hard_veto") is False
    print("T2_ISOLATION_AND_WEIGHTS_100PCT: PASS")


def test_ssot_research_ledger_sync():
    from modules_research import compute_backtest_verification

    with open(os.path.join(BASE_DIR, "research_ledger.json"), "r", encoding="utf-8") as f:
        ld = json.load(f)
    exp_ids = [e.get("id") for e in ld.get("experiments", [])]
    for req in ("EXP-023", "EXP-024", "EXP-025", "EXP-026", "EXP-034", "EXP-035", "EXP-040"):
        assert req in exp_ids, f"Missing {req} in research_ledger.json"
    exp40 = next(e for e in ld.get("experiments", []) if e.get("id") == "EXP-040")
    assert exp40.get("results_file") == "exp040_results.json"
    assert exp40.get("override_hard_veto") is False
    assert os.path.isfile(os.path.join(BASE_DIR, "exp040_results.json"))

    bt = compute_backtest_verification({})
    assert bt["global_rotation_v21_monitor"]["id"] == "EXP-025"
    assert bt["global_rotation_v21_monitor"]["total_return_pct"] == 270.59
    assert bt["rmb_v22_10y_test"]["exp024_ssot"]["total_return_pct"] == 162.21
    print(f"T3_SSOT_RESEARCH_LEDGER_SYNC: PASS ({exp_ids})")


def test_tencent_fallback_fail_closed():
    from data_fetcher import fetch_tencent_etf_fallback

    # Must not raise even when network is blocked/offline
    res = fetch_tencent_etf_fallback(["1.510300", "0.159915"], timeout=2.0)
    assert isinstance(res, dict)
    for _, row in res.items():
        assert row.get("source") == "tencent_qt_fallback"
        assert row.get("shares_status") == "待核"
        assert row.get("f38") is None
    print(f"T4_TENCENT_FALLBACK_FAIL_CLOSED: PASS (returned {len(res)} rows)")


def _tv_compute_inputs():
    with open(os.path.join(BASE_DIR, "tv_superboards.json"), "r", encoding="utf-8") as f:
        tv_boards = json.load(f)
    desk = {
        "legs": {
            "rates_real_rate": {"dfii10": 2.9},
            "dollar_dxy": {"dxy": 107.447},
        }
    }
    liq = {"state": "RED"}
    btc = {"layer3_etf_flows": {"sum_5d_m": 0.0}}
    raw = {"yahoo": {"GC=F": {"price": 3596.7}}, "fred": {}, "btc_derivatives": {}, "fetched_at_utc": "2027-01-01T00:00:00Z"}
    return raw, tv_boards, desk, liq, btc


def test_sb03_dynamic_futures_spot_spread():
    from modules import compute_tv_superboards

    mod_src = _read_engine_sources()
    assert "约+$19" not in mod_src, "SB-03 headline must not hardcode an approximate +$19 spread"
    assert "+$19溢价" not in mod_src

    raw, tv_boards, desk, liq, btc = _tv_compute_inputs()
    out = compute_tv_superboards(raw, tv_boards, desk, liq, btc)
    sb03 = next(b for b in out["boards"] if b.get("id") == "SB-03")
    metrics = sb03.get("metrics") or {}
    headline = sb03.get("headline") or ""

    assert "约+$19" not in headline and "+$19溢价" not in headline
    assert "XAUUSD" in headline and "GC1!" in headline
    assert metrics.get("xauusd_spot") == 3519.86
    assert metrics.get("gc1_futures") == 3528.6
    assert metrics.get("futures_spot_spread") == 8.74
    assert metrics.get("futures_spot_spread_status") == "OK"
    assert "+$8.74" in headline
    assert "$3,519.86" in headline and "$3,528.60" in headline

    missing = json.loads(json.dumps(tv_boards))
    for board in missing["boards"]:
        if board.get("id") == "SB-03":
            board["metrics"] = dict(board.get("metrics") or {})
            board["metrics"].pop("xauusd_spot", None)
            board["metrics"].pop("gc1_futures", None)
            board["metrics"].pop("futures_spot_spread", None)
        if board.get("id") == "SB-02":
            board["metrics"] = dict(board.get("metrics") or {})
            board["metrics"].pop("xauusd_spot_tv", None)
    raw_missing = {"yahoo": {}, "fred": {}, "btc_derivatives": {}, "fetched_at_utc": "2027-01-01T00:00:00Z"}
    closed = compute_tv_superboards(raw_missing, missing, desk, liq, btc)
    sb03_closed = next(b for b in closed["boards"] if b.get("id") == "SB-03")
    assert "待核" in (sb03_closed.get("headline") or "")
    assert (sb03_closed.get("metrics") or {}).get("futures_spot_spread") is None
    assert (sb03_closed.get("metrics") or {}).get("futures_spot_spread_status") == "待核"
    print("T5_SB03_DYNAMIC_FUTURES_SPOT_SPREAD: PASS")


def _farside_as_of_with_lag(latest_date: str, lag_days: int) -> str:
    from modules import _biz_days_lag

    cur = datetime.strptime(latest_date[:10], "%Y-%m-%d")
    for _ in range(21):
        cur += timedelta(days=1)
        candidate = cur.strftime("%Y-%m-%d")
        if _biz_days_lag(candidate, latest_date) == lag_days:
            return candidate
    raise AssertionError(f"could not find as_of with lag {lag_days} after {latest_date}")


def test_farside_status_preserved_and_stale_degraded():
    from modules import compute_btc_3layer

    with open(os.path.join(BASE_DIR, "external_feeds.json"), "r", encoding="utf-8") as f:
        feeds = json.load(f)
    rows = feeds["farside_btc_flows"]["rows"]
    # Use an independent fixture to keep testing preservation of partial statuses,
    # even after the saved feed receives completed live data.
    rows = json.loads(json.dumps(rows))
    for fixture_row in rows:
        if fixture_row["date"] in ("2026-12-24", "2026-12-28"):
            fixture_row["status"] = "FINAL_EX_TBIT"
            fixture_row.pop("tbit", None)
    source_status = {r["date"]: r["status"] for r in rows}
    raw = {"farside_btc_flows": rows, "fred": {}, "yahoo": {}}
    latest = max(source_status)

    fresh = compute_btc_3layer(raw, latest)
    fresh_layer = fresh["layer3_etf_flows"]
    fresh_by_date = {r["date"]: r["status"] for r in fresh_layer["recent_flows"]}
    for date_key, status in source_status.items():
        if date_key in fresh_by_date:
            assert fresh_by_date[date_key] == status, (
                f"{date_key} source status {status} was rewritten to {fresh_by_date[date_key]}"
            )
            if status == "FINAL":
                assert "EX_TBIT" not in str(fresh_by_date[date_key])
    assert fresh_layer["lag_days"] == 0
    latest_status = str(source_status[latest]).upper()
    if latest_status == "FINAL":
        assert fresh_layer["status"] == "OK (FINAL)"
    elif latest_status == "FINAL_EX_TBIT":
        assert fresh_layer["status"] == "OK (FINAL_EX_TBIT)"
    assert fresh_layer["lag_alert"] == "OK"

    borderline_as_of = _farside_as_of_with_lag(latest, 2)
    borderline = compute_btc_3layer(raw, borderline_as_of)["layer3_etf_flows"]
    assert borderline["lag_days"] == 2
    assert borderline["lag_alert"] == "WATCH_BORDERLINE"
    assert borderline["fail_closed"] is False

    stale_as_of = _farside_as_of_with_lag(latest, 3)
    stale = compute_btc_3layer(raw, stale_as_of)
    stale_layer = stale["layer3_etf_flows"]
    stale_by_date = {r["date"]: r["status"] for r in stale_layer["recent_flows"]}
    assert stale_layer["lag_days"] > 2
    assert stale_layer["status"] == "DEGRADED"
    assert stale_layer["lag_alert"] == "DEGRADED"
    for date_key, status in source_status.items():
        if date_key in stale_by_date:
            assert stale_by_date[date_key] == status
    print("T6_FARSIDE_STATUS_PRESERVED_AND_STALE_DEGRADED: PASS")


def test_snapshot_gold_and_farside_consistency():
    with open(os.path.join(BASE_DIR, "snapshot_latest.json"), "r", encoding="utf-8") as f:
        snap = json.load(f)
    with open(os.path.join(BASE_DIR, "external_feeds.json"), "r", encoding="utf-8") as f:
        feeds = json.load(f)
    with open(os.path.join(BASE_DIR, "dashboard_template.html"), "r", encoding="utf-8") as f:
        template = f.read()

    sb03 = next(b for b in snap["module6_tv_superboards"]["boards"] if b.get("id") == "SB-03")
    headline = sb03.get("headline") or ""
    metrics = sb03.get("metrics") or {}
    assert "约+$19" not in headline and "+$19溢价" not in headline
    assert "约 +$19" not in template
    spot = metrics.get("xauusd_spot")
    fut = metrics.get("gc1_futures")
    spread = metrics.get("futures_spot_spread")
    if spot is None or fut is None:
        assert "待核" in headline
        assert metrics.get("futures_spot_spread_status") == "待核"
    else:
        expected = round(float(fut) - float(spot), 2)
        assert spread == expected
        assert metrics.get("futures_spot_spread_status") == "OK"
        assert "XAUUSD" in headline and ("GC1!" in headline or "GC=F" in headline)

    source_status = {r["date"]: r["status"] for r in feeds["farside_btc_flows"]["rows"]}
    recent = snap["module5_btc_3layer"]["layer3_etf_flows"]["recent_flows"]
    for row in recent:
        src = source_status.get(row["date"])
        if src:
            assert row["status"] == src, f"{row['date']} snapshot status {row['status']} != feed {src}"
            if src == "FINAL":
                assert "EX_TBIT" not in str(row["status"])
                assert row["status"] != "待核"
    print("T7_SNAPSHOT_GOLD_AND_FARSIDE_CONSISTENCY: PASS")


def _yahoo_trend(up: bool, last_date: str, n: int = 70, start: float = 1.0) -> dict:
    records = []
    px = start
    for i in range(n):
        px = px + 0.01 if up else max(0.2, px - 0.01)
        records.append({"date": last_date, "close": round(px, 4), "adj_close": round(px, 4), "high": px, "low": px})
    return {"price": records[-1]["close"], "last_date": last_date, "records": records, "prev_close": records[-2]["close"], "w52_high": records[-1]["close"]}


def _rmb_raw(*, session: str, iopv: float | None, semi_up: bool, cyb_up: bool, last_date: str, ah=None) -> dict:
    return {
        "fetched_at_utc": session,
        "yahoo": {
            "518880.SS": _yahoo_trend(True, last_date, start=7.0),
            "513310.SS": _yahoo_trend(semi_up, last_date, start=3.0),
            "159915.SZ": _yahoo_trend(cyb_up, last_date, start=2.0),
            "513630.SS": _yahoo_trend(True, last_date, n=220, start=1.5),
            "513920.SS": _yahoo_trend(True, last_date, n=220, start=1.5),
            "512890.SS": _yahoo_trend(True, last_date, n=220, start=1.2),
            "515080.SS": _yahoo_trend(True, last_date, n=220, start=1.4),
        },
        "eastmoney_etfs": {
            "513310": {"price": 3.70 if semi_up else 2.40, "iopv": iopv},
            "159915": {"price": 2.70 if cyb_up else 1.40},
            "518880": {"price": 7.70},
        },
        "china_indicators": {
            "ah_premium": ah,
            "cn10y_pct": None,
            "csi_div_yield_pct": 4.17,
            "csi_div_yield_date": "2026-12-15",
            "csi_div_yield_stale": True,
        },
    }


def test_rmb_v22_dual_satellite_legs_and_iopv_fail_closed():
    from modules import compute_ashare_dividend_v22

    live_session = "2026-12-31T02:00:00Z"  # 10:00 Asia/Shanghai
    after_hours = "2026-12-31T10:00:00Z"  # 18:00 Asia/Shanghai
    last_date = "2026-12-31"

    both_off = compute_ashare_dividend_v22(
        _rmb_raw(session=live_session, iopv=3.70, semi_up=False, cyb_up=False, last_date=last_date),
        as_of=last_date,
    )
    assert both_off["tech_switch"]["513310"]["target_pct"] == 0.0
    assert both_off["tech_switch"]["159915"]["target_pct"] == 0.0
    assert both_off["weights_4part"]["tech_switch_active"] == 0.0
    assert both_off["weights_4part"]["cash_and_511880_reset"] == 17.0
    assert both_off["weight_sum_pct"] == 100.0
    assert both_off["isolated"] is True

    only_a = compute_ashare_dividend_v22(
        _rmb_raw(session=live_session, iopv=3.70, semi_up=True, cyb_up=False, last_date=last_date),
        as_of=last_date,
    )
    # live premium ~0% and MA55 on -> 6%; 159915 off -> cash 11%
    assert only_a["tech_switch"]["513310"]["target_pct"] == 6.0, only_a["tech_switch"]["513310"]
    assert only_a["tech_switch"]["159915"]["target_pct"] == 0.0
    assert only_a["weights_4part"]["tech_switch_active"] == 6.0
    assert only_a["weights_4part"]["cash_and_511880_reset"] == 11.0

    only_b = compute_ashare_dividend_v22(
        _rmb_raw(session=live_session, iopv=3.70, semi_up=False, cyb_up=True, last_date=last_date),
        as_of=last_date,
    )
    assert only_b["tech_switch"]["513310"]["target_pct"] == 0.0
    assert only_b["tech_switch"]["159915"]["target_pct"] == 6.0
    assert only_b["weights_4part"]["tech_switch_active"] == 6.0
    assert only_b["weights_4part"]["cash_and_511880_reset"] == 11.0

    both_on = compute_ashare_dividend_v22(
        _rmb_raw(session=live_session, iopv=3.70, semi_up=True, cyb_up=True, last_date=last_date),
        as_of=last_date,
    )
    assert both_on["tech_switch"]["513310"]["target_pct"] == 6.0
    assert both_on["tech_switch"]["159915"]["target_pct"] == 6.0
    assert both_on["weights_4part"]["tech_switch_active"] == 12.0
    assert both_on["weights_4part"]["cash_and_511880_reset"] == 5.0
    assert both_on["weight_sum_pct"] == 100.0

    after = compute_ashare_dividend_v22(
        _rmb_raw(session=after_hours, iopv=3.70, semi_up=True, cyb_up=True, last_date=last_date),
        as_of=last_date,
    )
    assert after["tech_switch"]["513310"]["target_pct"] == 0.0
    assert "IOPV待核（盘中核验）" in after["tech_switch"]["513310"]["gate_note"]
    assert after["tech_switch"]["159915"]["target_pct"] == 6.0
    assert after["weights_4part"]["cash_and_511880_reset"] == 11.0

    missing_iopv = compute_ashare_dividend_v22(
        _rmb_raw(session=live_session, iopv=None, semi_up=True, cyb_up=True, last_date=last_date),
        as_of=last_date,
    )
    assert missing_iopv["tech_switch"]["513310"]["target_pct"] == 0.0
    assert "IOPV待核（盘中核验）" in missing_iopv["tech_switch"]["513310"]["gate_note"]

    missing_cyb = _rmb_raw(session=live_session, iopv=3.70, semi_up=True, cyb_up=True, last_date=last_date)
    missing_cyb["yahoo"].pop("159915.SZ")
    missing_cyb["eastmoney_etfs"].pop("159915")
    closed_b = compute_ashare_dividend_v22(missing_cyb, as_of=last_date)
    assert closed_b["tech_switch"]["159915"]["target_pct"] == 0.0

    note = both_off["borrow_pool_note"]
    assert "None%" not in note
    assert "待核（股息率已过期）" in note
    assert both_off["dividend_spread_copy"] == "待核（股息率已过期）"
    assert both_off["div_minus_cn10y_pct"] is None
    print("T8_RMB_V22_DUAL_SATELLITE_AND_IOPV_FAIL_CLOSED: PASS")


def test_ah_state_inherited_when_premium_missing():
    from modules import compute_ashare_dividend_v22

    raw = _rmb_raw(
        session="2026-12-31T10:00:00Z",
        iopv=None,
        semi_up=False,
        cyb_up=False,
        last_date="2026-12-31",
        ah=None,
    )
    inherited = compute_ashare_dividend_v22(raw, prev_ah_state="HK-tilt", as_of="2026-12-31")
    assert inherited["ah_premium"] is None
    assert inherited["ah_state"] == "HK-tilt"
    assert inherited["ah_premium_display"] == "待核（沿用上期状态）"
    assert inherited["ah_state_inherited"] is True
    fresh = compute_ashare_dividend_v22(raw, prev_ah_state="NEUTRAL", as_of="2026-12-31")
    assert fresh["ah_state"] == "NEUTRAL"
    print("T9_AH_STATE_INHERITED_WHEN_PREMIUM_MISSING: PASS")


def test_dashboard_title_health_and_no_none_pct():
    with open(os.path.join(BASE_DIR, "dashboard_template.html"), "r", encoding="utf-8") as f:
        template = f.read()
    with open(os.path.join(BASE_DIR, "snapshot_latest.json"), "r", encoding="utf-8") as f:
        snap = json.load(f)
    with open(os.path.join(os.path.dirname(BASE_DIR), "muse-dashboard", "index.html"), "r", encoding="utf-8") as f:
        published = f.read()
    as_of = snap["meta"]["as_of"]
    assert "__AS_OF__" in template
    assert "2026-12-16" not in template.split("<title>", 1)[-1].split("</title>", 1)[0]
    assert f"宏观舵 — 投资与交易监测系统 ({as_of})" in published
    assert "{ name: '行情/回撤带', dt: '12-15', status: 'green' }" not in template
    assert "m10.cn10y_pct === null ? 'CN10Y待核' : '12-15'" not in template
    note = (snap.get("module10_ashare_dividend_v22") or {}).get("borrow_pool_note") or ""
    assert "None%" not in note
    assert "None%" not in published
    assert "NQ 3/3 空" not in template
    assert "NQ BEAR 3/3" not in template
    assert "NQ 3/3 空" not in published
    print("T10_DASHBOARD_TITLE_HEALTH_AND_NO_NONE_PCT: PASS")


def test_treasury_auctions_not_hardcoded_in_modules():
    src = _read_engine_sources()
    assert "12/8 10Y stop-through -0.5bp" not in src
    assert '"date": "2026-12-08", "security": "10Y Reopening ($39B)"' not in src
    with open(os.path.join(BASE_DIR, "external_feeds.json"), "r", encoding="utf-8") as f:
        feeds = json.load(f)
    assert "csi_000922_dividend_yield" in feeds
    assert feeds["csi_000922_dividend_yield"]["as_of"]
    assert "treasury_auctions" in feeds
    print("T11_TREASURY_AUCTIONS_AND_DIV_YIELD_FEEDS: PASS")


def _liq_raw_ok(today: str = "2027-01-02") -> dict:
    return {
        "fetched_at_utc": f"{today}T12:00:00Z",
        "nyfed": {
            "sofr": {"date": today, "median": 4.10, "p99": 4.15, "history": []},
            "srf": {"date": today, "accepted_usd": 1.0e9, "cap_rate": 4.25, "daily_history": []},
            "on_rrp": {"date": today, "accepted_bn": 22.276},
        },
        "treasury_dts": {
            "date": today,
            "delta_7d_bn": -12.0,
            "delta_1d_bn": -1.0,
            "close_bn": 800.0,
            "ref_7d_date": "2026-12-24",
        },
        "fred": {
            "IORB": {"latest_val": 4.15, "series": []},
            "DFII10": {"latest_val": 2.1, "prev_val": 2.2, "latest_date": today, "series": []},
            "DGS10": {"latest_val": 4.2, "latest_date": today, "series": []},
            "BAMLH0A0HYM2": {
                "latest_val": 3.10,
                "latest_date": today,
                "series": _weekday_series(today, [3.20, 3.18, 3.16, 3.14, 3.12, 3.10]),
            },
            "BAMLC0A0CM": {
                "latest_val": 0.90,
                "latest_date": today,
                "series": _weekday_series(today, [0.95, 0.94, 0.93, 0.92, 0.91, 0.90]),
            },
        },
        "yahoo": {
            "DX-Y.NYB": {"price": 103.0, "prev_close": 103.2, "last_date": today},
            "^VIX": {"price": 16.0, "last_date": today},
            "QQQM": {"price": 270.0, "last_date": today, "records": []},
            "RSP": {"price": 210.0, "last_date": today, "records": []},
        },
        "treasury_auctions": {"rows": [], "status": "待核"},
    }


def test_p0_dynamic_copy_rrp_r7_btc_days_and_calendar():
    from modules import compute_btc_3layer, compute_desk_data, compute_liquidity_v12

    raw = _liq_raw_ok("2027-01-02")
    liq = compute_liquidity_v12(raw, "2027-01-02")
    assert liq["state"] == "GREEN"
    assert "GSE窗" not in liq["label"]
    r7 = next(r for r in liq["rules"] if r["id"] == "R7")
    r6 = next(r for r in liq["rules"] if r["id"] == "R6")
    assert "12/" not in r7["detail"]
    assert r7["detail"].startswith("1/2 ")
    assert "不在GSE" in r7["detail"]
    assert r6["detail"].startswith("1/2 ")
    assert "12/15-16" not in r6["detail"]
    assert liq["on_rrp_bn"] >= 10
    assert "< $10B" not in liq["on_rrp_footnote"]
    assert "<$10B" not in liq["on_rrp_footnote"]
    assert "≥ $10B" in liq["on_rrp_footnote"] or ">= $10B" in liq["on_rrp_footnote"]
    assert "2026-12-24" not in (liq.get("calendar_blind_window") or {}).get("window_label", "")

    raw_low = json.loads(json.dumps(raw))
    raw_low["nyfed"]["on_rrp"]["accepted_bn"] = 4.2
    liq_low = compute_liquidity_v12(raw_low, "2026-12-18")
    assert "< $10B" in liq_low["on_rrp_footnote"]
    r7_in = next(r for r in liq_low["rules"] if r["id"] == "R7")
    assert r7_in["detail"].startswith("12/18 ")
    assert "处于GSE" in r7_in["detail"]

    desk = compute_desk_data(raw, liq, "2027-01-02")
    joined = " ".join(desk["do_today"])
    assert "12/17 ECB" not in joined
    assert "跟踪 " in joined

    btc = compute_btc_3layer({"farside_btc_flows": [], "fred": {}, "yahoo": {}}, "2027-01-02")
    ev = btc["layer2_manual_events"]["active_events"][0]
    assert ev["days_elapsed"] == 24
    assert ev["days_elapsed"] != 7
    print("T13_P0_DYNAMIC_COPY_RRP_R7_BTC_CALENDAR: PASS")


def test_p0_leg4_nq_and_merrill_not_hardcoded():
    from modules import compute_desk_data, compute_merrill_clock

    src = _read_engine_sources()
    assert 'leg4_nq = "BEAR"' not in src
    assert '"growth_score": 0.45' not in src
    assert '"inflation_score": 0.65' not in src
    assert '"growth_score": -0.25' not in src
    assert '"inflation_score": -0.35' not in src

    raw = _liq_raw_ok("2027-01-02")
    # Rising QQQ history -> not hardcoded BEAR
    closes = []
    px = 100.0
    records = []
    for i in range(70):
        px += 0.4
        records.append({"date": "2027-01-02", "close": px, "adj_close": px, "high": px, "low": px})
        closes.append(px)
    raw["yahoo"]["QQQ"] = {"price": px, "last_date": "2027-01-02", "records": records, "prev_close": px - 0.4}
    from modules import compute_liquidity_v12
    liq = compute_liquidity_v12(raw, "2027-01-02")
    desk = compute_desk_data(raw, liq, "2027-01-02", tv_boards={"boards": []})
    nq = next(x for x in desk["four_leg_breakdown"] if "NQ" in x["leg"])
    assert nq["state"] == "BULL", nq
    assert nq["state"] != "BEAR"

    missing = compute_desk_data({"yahoo": {}, "fred": {}}, liq, "2027-01-02", tv_boards={"boards": []})
    nq_missing = next(x for x in missing["four_leg_breakdown"] if "NQ" in x["leg"])
    assert nq_missing["state"] == "PENDING"
    assert "待核" in nq_missing["metric"]

    pending_clock = compute_merrill_clock(desk, {"fred": {}}, "2027-01-02")
    assert pending_clock["us"]["growth_score"] is None
    assert pending_clock["us"]["inflation_score"] is None
    assert "PENDING" in pending_clock["us"]["quadrant"] or "待核" in pending_clock["us"]["quadrant"]
    assert pending_clock["china"]["inflation_score"] is None

    live_fred = {
        "CPIAUCSL": {
            "latest_date": "2026-11-01",
            "latest_val": 337.2,
            "series": [(f"2025-{m:02d}-01", 320.0 + m) for m in range(1, 13)] + [("2026-11-01", 337.2)],
        },
        "INDPRO": {
            "latest_date": "2026-11-01",
            "latest_val": 104.0,
            "series": [(f"2025-{m:02d}-01", 100.0) for m in range(1, 13)] + [("2026-11-01", 104.0)],
        },
        "UNRATE": {"latest_date": "2026-11-01", "latest_val": 4.0, "series": [("2026-11-01", 4.0)]},
        "CHNLOLITOAASTSAM": {"latest_date": "2026-11-01", "latest_val": 96.5, "series": [("2026-11-01", 96.5)]},
    }
    live_clock = compute_merrill_clock(desk, {"fred": live_fred}, "2027-01-02")
    assert live_clock["us"]["growth_score"] is not None
    assert live_clock["us"]["inflation_score"] is not None
    assert live_clock["us"]["growth_score"] != 0.45
    assert live_clock["china"]["growth_score"] is not None
    assert live_clock["china"]["inflation_score"] is None
    print("T14_P0_NQ_AND_MERRILL_DYNAMIC: PASS")


def test_p0_liquidity_gray_fail_closed_and_credit_divergence():
    from modules import compute_desk_data, compute_liquidity_v12, compute_plumbing_credit_divergence

    raw = _liq_raw_ok("2027-01-02")
    raw["nyfed"]["sofr"] = None
    liq = compute_liquidity_v12(raw, "2027-01-02")
    assert liq["state"] == "GRAY"
    desk = compute_desk_data(raw, liq, "2027-01-02")
    assert desk["hardVeto"] is True
    assert desk["hardVeto_reason"] == "LIQUIDITY_GRAY_DATA_MISSING_FAIL_CLOSED"
    assert desk["composite_cap"] == 0.20

    red_raw = _liq_raw_ok("2027-01-02")
    red_raw["nyfed"]["srf"]["accepted_usd"] = 20.5e9
    red_liq = compute_liquidity_v12(red_raw, "2027-01-02")
    assert red_liq["state"] == "RED"
    div = compute_plumbing_credit_divergence(red_raw, red_liq, "2027-01-02")
    assert div["override_hard_veto"] is False
    assert div["badge"] == "水管红灯 · 信用未确认（HY 5日收窄）"
    red_desk = compute_desk_data(red_raw, red_liq, "2027-01-02")
    assert red_desk["hardVeto"] is True  # RED still vetoes; divergence does not override
    assert red_desk["plumbing_credit_divergence"]["override_hard_veto"] is False

    widen = json.loads(json.dumps(red_raw))
    widen["fred"]["BAMLH0A0HYM2"]["series"] = _weekday_series("2027-01-02", [3.00, 3.02, 3.04, 3.06, 3.08, 3.20])
    widen["fred"]["BAMLC0A0CM"]["series"] = _weekday_series("2027-01-02", [0.90, 0.91, 0.92, 0.93, 0.94, 0.96])
    widen_liq = compute_liquidity_v12(widen, "2027-01-02")
    confirmed = compute_plumbing_credit_divergence(widen, widen_liq, "2027-01-02")
    assert confirmed["badge"] == "水管红灯 · 信用确认"
    print("T15_P0_GRAY_FAIL_CLOSED_AND_CREDIT_DIVERGENCE: PASS")


def test_p0_field_dates_ua_farside_fail_closed_and_stale_dividend():
    from modules import compute_ashare_dividend_v22, compute_btc_3layer, compute_desk_data, compute_liquidity_v12

    with open(os.path.join(BASE_DIR, "data_fetcher.py"), "r", encoding="utf-8") as f:
        df_src = f.read()
    with open(os.path.join(BASE_DIR, "exp040_four_lightweight_indicators.py"), "r", encoding="utf-8") as f:
        exp_src = f.read()
    assert "Google-Agent" not in df_src.split("def fetch_farside_btc_live", 1)[-1].split("def fetch_eastmoney", 1)[0]
    assert "MuseDashboard/1.0" in exp_src
    assert "Google-Agent" not in exp_src

    raw = _liq_raw_ok("2027-01-02")
    liq = compute_liquidity_v12(raw, "2027-01-02")
    desk = compute_desk_data(raw, liq, "2027-01-02")
    fields = (desk.get("field_dates") or {}).get("fields") or {}
    for key in ("DFII10", "DGS10", "SOFR", "SRF", "TGA", "HY_OAS", "IG_OAS", "DXY", "VIX"):
        assert key in fields, key
        assert "source_date" in fields[key]
        assert "lag_days" in fields[key]
        assert "stale" in fields[key]

    stale_raw = json.loads(json.dumps(raw))
    stale_raw["fred"]["DFII10"]["latest_date"] = "2026-12-20"
    stale_desk = compute_desk_data(stale_raw, liq, "2027-01-02")
    assert stale_desk["field_dates"]["fields"]["DFII10"]["stale"] is True
    assert stale_desk["stale_yellow_badge"] is True

    with open(os.path.join(BASE_DIR, "external_feeds.json"), "r", encoding="utf-8") as f:
        feeds = json.load(f)
    rows = feeds["farside_btc_flows"]["rows"]
    latest = max(r["date"] for r in rows)
    stale_as_of = _farside_as_of_with_lag(latest, 3)
    stale_btc = compute_btc_3layer({"farside_btc_flows": rows, "fred": {}, "yahoo": {}}, stale_as_of)
    layer = stale_btc["layer3_etf_flows"]
    assert layer["lag_days"] > 2
    assert layer["fail_closed"] is True
    assert layer["live_flow_active"] is False
    assert layer["sum_5d_m"] is None
    assert "失败关闭" in layer["reconciliation_note"]

    stale_div = compute_ashare_dividend_v22(
        _rmb_raw(session="2027-01-02T10:00:00Z", iopv=None, semi_up=False, cyb_up=False, last_date="2026-12-31"),
        as_of="2027-01-02",
    )
    assert stale_div["csi_div_yield_stale"] is True
    assert stale_div["dividend_spread_copy"] == "待核（股息率已过期）"
    print("T16_P0_FIELD_DATES_UA_FARSIDE_STALE_DIVIDEND: PASS")


def test_p1_modules_facade_exports_and_no_shadowed_duplicates():
    import modules
    from modules_research import (
        compute_backtest_verification as research_bt,
        compute_company_research_v4 as research_cr,
        compute_rate_peak_pivot_2027 as research_rp,
    )

    required = [
        "compute_liquidity_v12",
        "compute_desk_data",
        "compute_fed_treasury_brief",
        "compute_merrill_clock",
        "compute_btc_3layer",
        "compute_us_stocks",
        "compute_usd_portfolio_v2",
        "compute_ashare_etf_dashboard",
        "compute_ashare_dividend_v22",
        "compute_ashare_dividend_v21",
        "compute_backtest_verification",
        "compute_company_research_v4",
        "compute_rate_peak_pivot_2027",
        "compute_tv_superboards",
        "compute_day_over_day_diff",
        "compute_fx_bank_desk_overlay",
        "compute_plumbing_credit_divergence",
    ]
    for name in required:
        assert hasattr(modules, name), f"facade missing {name}"
        assert callable(getattr(modules, name)), name

    assert modules.compute_backtest_verification is research_bt
    assert modules.compute_company_research_v4 is research_cr
    assert modules.compute_rate_peak_pivot_2027 is research_rp
    assert modules.compute_ashare_dividend_v21 is modules.compute_ashare_dividend_v22

    with open(os.path.join(BASE_DIR, "modules.py"), "r", encoding="utf-8") as f:
        facade_src = f.read()
    facade_tree = ast.parse(facade_src)
    facade_defs = [n.name for n in facade_tree.body if isinstance(n, ast.FunctionDef)]
    assert facade_defs == [], f"facade must re-export, not redefine: {facade_defs}"
    assert "def compute_backtest_verification" not in facade_src
    assert "def compute_company_research_v4" not in facade_src
    assert "def _calc_metrics" not in facade_src

    owners = {}
    for fname in ENGINE_FILES:
        if fname == "modules.py":
            continue
        path = os.path.join(BASE_DIR, fname)
        with open(path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("compute_"):
                owners.setdefault(node.name, []).append(fname)
    shadowed = {k: v for k, v in owners.items() if len(v) > 1}
    assert not shadowed, f"shadowed compute_* implementations: {shadowed}"
    assert owners.get("compute_backtest_verification") == ["modules_research.py"]
    assert owners.get("compute_company_research_v4") == ["modules_research.py"]
    print("T17_P1_MODULES_FACADE_EXPORTS: PASS")


def test_p1_ledger_k_counts_entries_and_experiments():
    from modules_research import compute_backtest_verification, ledger_variant_rows

    with open(os.path.join(BASE_DIR, "research_ledger.json"), "r", encoding="utf-8") as f:
        ld = json.load(f)
    entries = ld.get("entries") or []
    experiments = ld.get("experiments") or []
    variants = ledger_variant_rows(ld)
    ids = [row.get("id") for row in variants]
    assert len(entries) == 23
    assert "EXP-023" in ids and "EXP-040" in ids
    assert len(ids) == len(set(ids))
    expected_k = len({e.get("id") for e in entries} | {e.get("id") for e in experiments})
    assert expected_k == len(entries) + len(experiments)
    assert expected_k > len(entries)

    bt = compute_backtest_verification({})
    rl = bt["research_ledger"]
    assert rl["total_variants_k"] == expected_k
    assert rl["total_variants_k"] != len(entries)
    assert f"K={expected_k}" in rl["overfitting_note"]
    rejected_ids = {row["id"] for row in rl["rejected_or_failed"]}
    assert {"EXP-003", "EXP-036", "EXP-037"} <= rejected_ids
    assert rl["rejected_or_failed_count"] == len(rejected_ids)
    assert rl["rejected_or_failed_count"] >= 9
    print(f"T18_P1_LEDGER_K_ENTRIES_PLUS_EXPERIMENTS: PASS (K={expected_k})")


def test_p1_yahoo_eastern_dates_and_fred_aligned_delta():
    from data_fetcher import yahoo_bar_date
    from modules import _series_delta

    # 2027-01-01 01:00 UTC is still 2026-12-31 evening in America/New_York.
    ts = int(datetime(2027, 1, 1, 1, 0, tzinfo=timezone.utc).timestamp())
    utc_date = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
    et_date = datetime.fromtimestamp(ts, tz=ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    assert utc_date == "2027-01-01"
    assert et_date == "2026-12-31"
    assert yahoo_bar_date(ts, "SPY", {"exchangeTimezoneName": "America/New_York"}) == "2026-12-31"
    assert yahoo_bar_date(ts, "SPY", {}) == "2026-12-31"
    shanghai = yahoo_bar_date(ts, "518880.SS", {"exchangeTimezoneName": "Asia/Shanghai"})
    assert shanghai == "2027-01-01"

    with open(os.path.join(BASE_DIR, "data_fetcher.py"), "r", encoding="utf-8") as f:
        df_src = f.read()
    assert "yahoo_bar_date(" in df_src
    assert "timezone.utc).strftime(\"%Y-%m-%d\")" not in df_src.split("def fetch_yahoo_chart", 1)[-1].split("def fetch_btc_derivatives", 1)[0]

    # Holiday gap: 2026-12-25 missing. Five weekdays back from 12-31 is 12-24.
    # Point-count lookback=5 would stretch to 12-23 because the holiday print is absent.
    holiday_series = {
        "series": [
            ("2026-12-21", 1.00),
            ("2026-12-22", 1.01),
            ("2026-12-23", 1.02),
            ("2026-12-24", 1.03),
            ("2026-12-28", 1.04),
            ("2026-12-29", 1.05),
            ("2026-12-30", 1.06),
            ("2026-12-31", 1.10),
        ]
    }
    aligned = _series_delta(holiday_series, 5)
    assert aligned == round(1.10 - 1.03, 4), aligned
    point_count = round(1.10 - 1.02, 4)
    assert aligned != point_count
    print("T19_P1_YAHOO_ET_AND_FRED_ALIGNED_DELTA: PASS")


def test_p1_synthesized_tv_boards_labeled():
    from modules import compute_tv_superboards

    raw, tv_boards, desk, liq, btc = _tv_compute_inputs()
    out = compute_tv_superboards(raw, tv_boards, desk, liq, btc)
    gmail = [b for b in out["boards"] if b.get("id") in {"SB-01", "SB-02", "SB-03", "SB-04", "SB-05"}]
    synth = [b for b in out["boards"] if b.get("id") in {"SB-06", "SB-07", "SB-08", "SB-09", "SB-10"}]
    assert all(b.get("status") == "ACTIVE" for b in gmail)
    assert len(synth) == 5
    for board in synth:
        assert board.get("status") == "SYNTHESIZED", board
        assert board.get("status") != "ACTIVE"
        label = str(board.get("status_label") or "")
        assert "合成板" in label
        assert "SYNTHESIZED" in label
        assert board.get("synthesized") is True
        assert board.get("source_status") == "UNCONFIGURED"
    assert out["active_count"] == 5
    assert out["synthesized_count"] == 5
    assert out["unconfigured_count"] == 0

    with open(os.path.join(BASE_DIR, "dashboard_template.html"), "r", encoding="utf-8") as f:
        template = f.read()
    assert "SYNTHESIZED / 合成板" in template
    assert "合成板: TV SB-06~10" in template
    print("T20_P1_SYNTHESIZED_TV_BOARDS_LABELED: PASS")


def test_exp035_cli_defaults_are_file_relative():
    with open(os.path.join(BASE_DIR, "exp035_rate_peak_pivot.py"), "r", encoding="utf-8") as f:
        src = f.read()
    assert 'Path(__file__).resolve().parent / "exp035_results.json"' in src
    assert "--as-of" in src and "--output" in src
    assert 'with open("exp035_results.json"' not in src
    print("T12_EXP035_OUTPUT_PATH_AND_CLI: PASS")


if __name__ == "__main__":
    test_raw_key_contract()
    test_snapshot_isolation_and_weights()
    test_ssot_research_ledger_sync()
    test_tencent_fallback_fail_closed()
    test_sb03_dynamic_futures_spot_spread()
    test_farside_status_preserved_and_stale_degraded()
    test_snapshot_gold_and_farside_consistency()
    test_rmb_v22_dual_satellite_legs_and_iopv_fail_closed()
    test_ah_state_inherited_when_premium_missing()
    test_dashboard_title_health_and_no_none_pct()
    test_treasury_auctions_not_hardcoded_in_modules()
    test_exp035_cli_defaults_are_file_relative()
    test_p0_dynamic_copy_rrp_r7_btc_days_and_calendar()
    test_p0_leg4_nq_and_merrill_not_hardcoded()
    test_p0_liquidity_gray_fail_closed_and_credit_divergence()
    test_p0_field_dates_ua_farside_fail_closed_and_stale_dividend()
    test_p1_modules_facade_exports_and_no_shadowed_duplicates()
    test_p1_ledger_k_counts_entries_and_experiments()
    test_p1_yahoo_eastern_dates_and_fred_aligned_delta()
    test_p1_synthesized_tv_boards_labeled()
    print("ALL_CONTRACT_TESTS_PASSED (20/20)")
