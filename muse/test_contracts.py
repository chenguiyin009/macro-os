"""
Lightweight Contract & Physical Isolation Tests for Muse System (P0).
Runnable from ANY working directory via __file__-relative paths.
"""
import json
import os
import re
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def test_raw_key_contract():
    with open(os.path.join(BASE_DIR, "data_fetcher.py"), "r", encoding="utf-8") as f:
        df_src = f.read()
    with open(os.path.join(BASE_DIR, "modules.py"), "r", encoding="utf-8") as f:
        mod_src = f.read()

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
    for req in ("EXP-023", "EXP-024", "EXP-025", "EXP-026", "EXP-034", "EXP-035"):
        assert req in exp_ids, f"Missing {req} in research_ledger.json"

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

    with open(os.path.join(BASE_DIR, "modules.py"), "r", encoding="utf-8") as f:
        mod_src = f.read()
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


def test_farside_status_preserved_and_stale_degraded():
    from modules import compute_btc_3layer

    with open(os.path.join(BASE_DIR, "external_feeds.json"), "r", encoding="utf-8") as f:
        feeds = json.load(f)
    rows = feeds["farside_btc_flows"]["rows"]
    source_status = {r["date"]: r["status"] for r in rows}
    raw = {"farside_btc_flows": rows, "fred": {}, "yahoo": {}}

    fresh = compute_btc_3layer(raw, "2026-12-31")
    fresh_layer = fresh["layer3_etf_flows"]
    fresh_by_date = {r["date"]: r["status"] for r in fresh_layer["recent_flows"]}
    for date_key in ("2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-29"):
        assert source_status[date_key] == "FINAL"
        assert fresh_by_date[date_key] == "FINAL", f"{date_key} FINAL was rewritten to {fresh_by_date[date_key]}"
    for date_key in ("2026-12-24", "2026-12-28"):
        assert source_status[date_key] == "FINAL_EX_TBIT"
        assert fresh_by_date[date_key] == "FINAL_EX_TBIT"
    assert fresh_layer["lag_days"] == 2
    assert fresh_layer["status"] == "OK (FINAL)"
    assert fresh_layer["lag_alert"] == "WATCH_BORDERLINE"

    stale = compute_btc_3layer(raw, "2027-01-01")
    stale_layer = stale["layer3_etf_flows"]
    stale_by_date = {r["date"]: r["status"] for r in stale_layer["recent_flows"]}
    assert stale_layer["lag_days"] > 2
    assert stale_layer["status"] == "DEGRADED"
    assert stale_layer["lag_alert"] == "DEGRADED"
    assert stale_by_date["2026-12-29"] == "FINAL"
    assert stale_by_date["2026-12-24"] == "FINAL_EX_TBIT"
    assert stale_by_date["2026-12-18"] == "FINAL"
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


if __name__ == "__main__":
    test_raw_key_contract()
    test_snapshot_isolation_and_weights()
    test_ssot_research_ledger_sync()
    test_tencent_fallback_fail_closed()
    test_sb03_dynamic_futures_spot_spread()
    test_farside_status_preserved_and_stale_degraded()
    test_snapshot_gold_and_farside_consistency()
    print("ALL_CONTRACT_TESTS_PASSED (7/7)")
