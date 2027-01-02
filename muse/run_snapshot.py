"""
Runs the Muse Monitoring System, archives snapshots/YYYY-MM-DD.json,
computes automatic Day-over-Day Diff against the latest prior snapshot,
and executes automated invariant, schema-contract & fail-closed tests.
"""
import argparse
import glob
import json
import os
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SNAP_DIR = os.path.join(BASE_DIR, "snapshots")
sys.path.insert(0, BASE_DIR)

from data_fetcher import fetch_all
from observation_cards import attach_observation_cards, cards_ready
from modules import (
    compute_liquidity_v12,
    compute_desk_data,
    compute_fed_treasury_brief,
    compute_merrill_clock,
    compute_btc_3layer,
    compute_us_stocks,
    compute_usd_portfolio_v2,
    compute_ashare_etf_dashboard,
    compute_ashare_dividend_v22,
    compute_backtest_verification,
    compute_company_research_v4,
    compute_rate_peak_pivot_2027,
    compute_tv_superboards,
    compute_day_over_day_diff,
    compute_fx_bank_desk_overlay,
)


def load_previous_snapshot(as_of: str):
    if not os.path.isdir(SNAP_DIR):
        return None
    candidates = sorted(glob.glob(os.path.join(SNAP_DIR, "*.json")))
    prior_files = [p for p in candidates if os.path.basename(p).replace(".json", "") < as_of]
    if not prior_files:
        return None
    with open(prior_files[-1], "r", encoding="utf-8") as f:
        return json.load(f)



WATCH_EVENTS_PATH = os.path.join(BASE_DIR, "watch_events.json")


def load_watch_events(as_of: str, prev_snap: dict = None) -> list:
    """
    Loads persistent upcoming_watch_events from watch_events.json, merges any
    entries present in the prior snapshot so manual additions are never dropped
    on rebuild, deduplicates by (date, title), and sorts chronologically.
    """
    merged = {}
    if os.path.exists(WATCH_EVENTS_PATH):
        with open(WATCH_EVENTS_PATH, "r", encoding="utf-8") as f:
            items = json.load(f)
            if isinstance(items, list):
                for e in items:
                    key = (e.get("date", ""), e.get("title", "") or e.get("label", ""))
                    if key[0] and key[1]:
                        merged[key] = e
    if prev_snap and isinstance(prev_snap.get("upcoming_watch_events"), list):
        for e in prev_snap["upcoming_watch_events"]:
            key = (e.get("date", ""), e.get("title", "") or e.get("label", ""))
            if key[0] and key[1] and key not in merged:
                merged[key] = e
    all_events = sorted(merged.values(), key=lambda x: (x.get("date", ""), x.get("title", "")))
    # Persist merged set back to watch_events.json so newly discovered entries survive future rebuilds
    if all_events:
        with open(WATCH_EVENTS_PATH, "w", encoding="utf-8") as f:
            json.dump(all_events, f, ensure_ascii=False, indent=2)
    return [e for e in all_events if e.get("date", "") >= as_of]


def run_tests(snapshot: dict, raw: dict) -> None:
    usd_sum = snapshot["module8_usd_portfolio_v2"]["weight_sum_pct"]
    rmb_sum = (snapshot.get("module10_ashare_dividend_v22") or snapshot["module10_ashare_dividend_v21"])["weight_sum_pct"]
    assert abs(usd_sum - 100.0) < 1e-6, f"USD weight sum {usd_sum} != 100"
    assert abs(rmb_sum - 100.0) < 1e-6, f"RMB weight sum {rmb_sum} != 100"
    assert snapshot["module8_usd_portfolio_v2"]["isolated"] is True
    assert (snapshot.get("module10_ashare_dividend_v22") or snapshot["module10_ashare_dividend_v21"])["isolated"] is True
    assert len(snapshot["module7_us_stocks"]["bands_36"]) == 36

    # R0 fail-closed test when SOFR is missing
    broken_raw = json.loads(json.dumps(raw))
    broken_raw["nyfed"]["sofr"] = None
    liq_broken = compute_liquidity_v12(broken_raw, snapshot["meta"]["as_of"])
    assert liq_broken["state"] == "GRAY" and liq_broken["r0_fail_closed"] is True
    desk_broken = compute_desk_data(broken_raw, liq_broken, snapshot["meta"]["as_of"])
    assert desk_broken["hardVeto"] is True
    assert desk_broken.get("hardVeto_reason") == "LIQUIDITY_GRAY_DATA_MISSING_FAIL_CLOSED"
    assert desk_broken["composite_cap"] == 0.20

    # AH Hysteresis test
    test_raw = json.loads(json.dumps(raw))
    test_raw["china_indicators"]["ah_premium"] = 145.0
    assert compute_ashare_dividend_v22(test_raw, "NEUTRAL")["ah_state"] == "HK-tilt"
    test_raw["china_indicators"]["ah_premium"] = 139.0
    assert compute_ashare_dividend_v22(test_raw, "HK-tilt")["ah_state"] == "HK-tilt"
    test_raw["china_indicators"]["ah_premium"] = 137.0
    assert compute_ashare_dividend_v22(test_raw, "HK-tilt")["ah_state"] == "NEUTRAL"

    # Schema-contract tests matching build_dashboard.py
    assert "base_ma200_qfq" in (snapshot.get("module10_ashare_dividend_v22") or snapshot["module10_ashare_dividend_v21"])
    assert "band_samples" in snapshot["module7_us_stocks"]["bands_36"][0]
    assert "fed_hawk_dove" in snapshot["module3_fed_treasury"]
    assert "day_over_day_diff" in snapshot
    # Watch events persistence invariant
    assert isinstance(snapshot.get("upcoming_watch_events"), list), "upcoming_watch_events must be a list"
    assert len(snapshot["upcoming_watch_events"]) > 0, "upcoming_watch_events must not be empty"

    # DTS Table II line-item attribution sum identity test
    attr = snapshot["module2_liquidity_v12"].get("dts_attribution")
    if attr:
        d = attr["daily"]
        d_sum = d["corp_income_tax_bn"] + d["net_treasury_issuance_bn"] + d["coupon_interest_bn"] + d["other_taxes_outlays_bn"]
        assert abs(d_sum - d["delta_tga_bn"]) < 0.01, f"DTS Table II daily sum mismatch: {d_sum} vs {d['delta_tga_bn']}"
        assert attr["caveat"] == "TGA 净增不等于银行准备金同额下降"

    # State consistency test: theme_tag must not say 绿灯 when liquidity is ORANGE/RED
    liq_state = snapshot["module2_liquidity_v12"]["state"]
    theme = snapshot["module1_desk_data"]["theme_tag"]
    if liq_state in ("ORANGE", "RED"):
        assert "绿灯" not in theme, f"Stale 绿灯 in theme_tag while liq={liq_state}"

    # Unit test for Day-over-Day Diff engine using synthetic in-memory prior fixture
    fake_prev = json.loads(json.dumps(snapshot))
    fake_prev["meta"]["as_of"] = "2026-12-15"
    fake_prev["module2_liquidity_v12"]["state"] = "GREEN"
    fake_prev["module1_desk_data"]["composite_cap"] = 0.40
    diff_test = compute_day_over_day_diff(snapshot, fake_prev)
    assert diff_test["has_previous"] is True and len(diff_test["items"]) == 7

    # FX Bank-Desk Overlay invariants & Fail-Closed unit tests
    ov = snapshot["fx_bank_desk_overlay"]
    assert ov["version"] == "v1.1"
    assert ov["override_cap"] is False and ov["override_hard_veto"] is False
    assert ov["governance"]["cross_market_scope"] == "USD_LEDGER_ONLY"
    assert ov["governance"]["theory_sign_locks"]["DXY_to_USD_liquidity"] == -1
    assert "fx_equity_beta" in ov and ov["fx_equity_beta"]["window_days"] == 60
    assert ov["state"] in ("GRAY_PENDING", "TRUE_EASING", "FORWARD_LIQUIDITY_BID", "UNCONFIRMED_RALLY", "BALANCE_SHEET_CONTRACTION", "MIXED_TRANSITION")
    ov_broken_raw = json.loads(json.dumps(raw))
    ov_broken_raw["yahoo"]["DX-Y.NYB"] = None
    ov_broken = compute_fx_bank_desk_overlay(ov_broken_raw, snapshot["module1_desk_data"], snapshot["module2_liquidity_v12"], snapshot["meta"]["as_of"])
    assert ov_broken["state"] == "GRAY_PENDING" and ov_broken["r0_fail_closed"] is True
    rl = snapshot["module11_backtest"].get("research_ledger", {})
    assert rl.get("total_variants_k", 0) >= 10 and rl.get("carver_haircut_multiplier") == 0.5
    rp = snapshot["module13_rate_peak_pivot_2027"]
    assert rp["isolated"] is True and rp["isolated_from_trading_weights"] is True
    assert rp["override_hard_veto"] is False and rp["mode"] == "READ_ONLY_OBSERVATION"
    assert "macro_thermometer" in rp

    gold = snapshot.get("gold_oil_ratio_card") or {}
    fed = snapshot.get("fed_net_liquidity_card") or {}
    assert isinstance(gold, dict) and gold.get("ratio") is not None, "gold_oil_ratio_card missing"
    assert isinstance(fed, dict) and fed.get("net_liq_t") is not None, "fed_net_liquidity_card missing"
    assert gold.get("mode") == "READ_ONLY_OBSERVATION"
    assert fed.get("mode") == "READ_ONLY_OBSERVATION"
    assert gold.get("override_hard_veto") is False
    assert fed.get("override_hard_veto") is False


def main():
    parser = argparse.ArgumentParser(description="Run Muse daily snapshot & archive")
    parser.add_argument("--as-of", type=str, default=datetime.now().strftime("%Y-%m-%d"), help="Snapshot date YYYY-MM-DD")
    args = parser.parse_args()
    as_of = args.as_of

    raw = fetch_all()
    from farside_persist import persist_live_farside_rows

    persist_result = persist_live_farside_rows(raw.get("farside_btc_live_rows"))
    if persist_result.get("wrote"):
        raw["external_feeds_updated_utc"] = json.loads(
            Path(BASE_DIR, "external_feeds.json").read_text(encoding="utf-8")
        ).get("updated_at_utc")
        print(
            "FARSIDE_FEEDS_PERSISTED",
            "added=",
            persist_result.get("added_dates"),
            "upgraded=",
            persist_result.get("upgraded_dates"),
        )
    prev_snap = load_previous_snapshot(as_of)
    fred = raw.get("fred") or {}
    missing_fred = [
        sid
        for sid in ("DFII10", "DGS10", "WALCL", "WTREGEN", "RRPONTSYD")
        if not fred.get(sid)
    ]
    if missing_fred:
        raise SystemExit(
            "critical FRED series missing, refusing to overwrite snapshot_latest.json: "
            + ", ".join(missing_fred)
        )
    with open(os.path.join(BASE_DIR, "tv_superboards.json"), "r", encoding="utf-8") as f:
        tv_boards = json.load(f)

    liq = compute_liquidity_v12(raw, as_of)
    watch_events_preview = load_watch_events(as_of, prev_snap)
    desk = compute_desk_data(raw, liq, as_of, tv_boards=tv_boards, watch_events=watch_events_preview)
    fx_overlay = compute_fx_bank_desk_overlay(raw, desk, liq, as_of)
    liq["fx_bank_desk_overlay"] = fx_overlay
    liq["plumbing_credit_divergence"] = desk.get("plumbing_credit_divergence")
    fed_brief = compute_fed_treasury_brief(raw, liq)
    clock = compute_merrill_clock(desk, raw, as_of)
    btc = compute_btc_3layer(raw, as_of)
    tv_boards = compute_tv_superboards(raw, tv_boards, desk, liq, btc)
    us_stocks = compute_us_stocks(raw)
    usd_port = compute_usd_portfolio_v2(raw, desk)
    etf_dash = compute_ashare_etf_dashboard(raw)
    prev_ah_state = "NEUTRAL"
    if prev_snap:
        prev_rmb = prev_snap.get("module10_ashare_dividend_v22") or prev_snap.get("module10_ashare_dividend_v21") or {}
        inherited = prev_rmb.get("ah_state")
        if inherited in ("NEUTRAL", "HK-tilt", "A-tilt"):
            prev_ah_state = inherited
    rmb_div = compute_ashare_dividend_v22(raw, prev_ah_state=prev_ah_state, as_of=as_of)
    backtest = compute_backtest_verification(raw)
    company_v4 = compute_company_research_v4()
    rate_peak_2027 = compute_rate_peak_pivot_2027()

    snapshot = {
        "meta": {
            "system": f"宏观舵 ({as_of} Calibrated)",
            "as_of": as_of,
            "fetched_at_utc": raw["fetched_at_utc"],
            "external_feeds_updated_utc": raw.get("external_feeds_updated_utc"),
            "elapsed_sec": raw["elapsed_sec"],
            "mode": "READ_ONLY_OBSERVATION",
            "field_dates": desk.get("field_dates"),
        },
        "field_dates": desk.get("field_dates"),
        "module1_desk_data": desk,
        "module2_liquidity_v12": liq,
        "module3_fed_treasury": fed_brief,
        "module4_merrill_clock": clock,
        "module5_btc_3layer": btc,
        "module6_tv_superboards": tv_boards,
        "module7_us_stocks": us_stocks,
        "module8_usd_portfolio_v2": usd_port,
        "module9_ashare_etf_dashboard": etf_dash,
        "module10_ashare_dividend_v22": rmb_div,
        "module11_backtest": backtest,
        "module12_company_research_v4": company_v4,
        "module13_rate_peak_pivot_2027": rate_peak_2027,
        "fx_bank_desk_overlay": fx_overlay,
    }

    watch_events = load_watch_events(as_of, prev_snap)
    snapshot["upcoming_watch_events"] = watch_events
    if watch_events:
        snapshot["module3_fed_treasury"]["upcoming_watch_events"] = [
            {
                "date": e["date"],
                "label": e.get("label") or f"{e['date'][5:].replace('-', '/')} {e.get('title', '')}",
            }
            for e in watch_events[:6]
        ]
    snapshot["day_over_day_diff"] = compute_day_over_day_diff(snapshot, prev_snap)
    attach_observation_cards(snapshot, as_of, refresh=True)
    if not cards_ready(snapshot):
        raise SystemExit(
            "observation cards could not be written back with usable values; "
            "refusing to overwrite snapshot_latest.json"
        )

    run_tests(snapshot, raw)

    os.makedirs(SNAP_DIR, exist_ok=True)
    archive_path = os.path.join(SNAP_DIR, f"{as_of}.json")
    latest_path = os.path.join(BASE_DIR, "snapshot_latest.json")
    for p in (archive_path, latest_path):
        with open(p, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, ensure_ascii=False, indent=2)

    print("ALL_TESTS_PASSED")
    print("archived:", archive_path, "| has_prev_diff:", snapshot["day_over_day_diff"]["has_previous"])
    print("desk_data:", desk["stance"], desk["mode"], "cap=", desk["composite_cap"])
    print("FX Bank-Desk Overlay:", fx_overlay["state"], fx_overlay["label"], "| cal=", fx_overlay["forward_calendar"]["net_forward_bias"])
    print("Liquidity v1.2:", liq["state"], liq["label"], "| 7d dTGA=", liq.get("tga_7d_delta_bn"), "| DebtCeiling=", liq.get("debt_ceiling", {}).get("remaining_headroom_bn"))


if __name__ == "__main__":
    main()
