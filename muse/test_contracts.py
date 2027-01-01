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


if __name__ == "__main__":
    test_raw_key_contract()
    test_snapshot_isolation_and_weights()
    test_ssot_research_ledger_sync()
    test_tencent_fallback_fail_closed()
    print("ALL_CONTRACT_TESTS_PASSED (4/4)")
