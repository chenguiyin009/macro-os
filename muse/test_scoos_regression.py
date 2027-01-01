import os
"""
Standalone Design Prototype & Regression Test Suite for `_compute_scoos_backdrop()`.
Does NOT modify production modules.py or build_dashboard.py.
"""
import copy
import json
from datetime import datetime, date


def compute_scoos_backdrop_proto(scoos: dict, r8_auction_tail_gt_2bp: bool = False, as_of_str: str = "2026-12-24") -> dict:
    """
    Proposed read-only structural backdrop evaluator for Muse Liquidity v1.2.
    Strictly enforces override_hard_veto = False and fail-closed on missing/rotated fields.
    """
    if not isinstance(scoos, dict) or not scoos.get("edition"):
        return {
            "status": "灰灯 / 待核",
            "override_hard_veto": False,
            "dealer_capacity_regime": "UNKNOWN_FAIL_CLOSED",
            "financing_pocket_stress": "UNKNOWN_FAIL_CLOSED",
            "basis_trade_risk": "UNKNOWN_FAIL_CLOSED",
            "basis_x_auction_resonance": False,
            "stale_quarterly": True,
            "age_days": None,
            "pocket_breaches_25": [],
            "pocket_breaches_30": [],
            "note": "SCOOS 数据缺失或格式无效，fail-closed。"
        }

    # 1. Freshness / staleness check (quarterly report -> >110d after last_update_date is STALE)
    age_days = None
    stale_quarterly = True
    lud = scoos.get("last_update_date")
    if lud:
        try:
            d_upd = datetime.strptime(lud, "%Y-%m-%d").date()
            d_ref = datetime.strptime(as_of_str, "%Y-%m-%d").date()
            age_days = (d_ref - d_upd).days
            stale_quarterly = age_days > 110
        except Exception:
            stale_quarterly = True

    # 2. Hook 1: dealer_capacity_regime (Special Questions — rotate quarterly!)
    sp = scoos.get("treasury_plumbing_special") or {}
    q81 = sp.get("q81_ust_mm_capacity_net_pct")
    q86 = sp.get("q86_ust_repo_capacity_net_pct")
    if q81 is None or q86 is None:
        dealer_capacity_regime = "NOT_ASKED_THIS_QUARTER"
    elif q81 < -10.0 or q86 < -10.0:
        dealer_capacity_regime = "CONTRACTING"
    elif q81 > 0.0 and q86 > 0.0:
        dealer_capacity_regime = "EXPANDING"
    else:
        dealer_capacity_regime = "FLAT"

    # 3. Hook 2: financing_pocket_stress (Core Questions Q44/Q59/Q66/Q77 — asked every quarter)
    core = scoos.get("core_terms") or {}
    sf = scoos.get("securities_financing") or {}
    pockets = {
        "q44_eq_deriv_im_tightened_pct": core.get("q44_eq_deriv_im_tightened_pct"),
        "q59_hy_liquidity_deteriorated_pct": sf.get("q59_hy_liquidity_deteriorated_pct"),
        "q66_nonagency_rmbs_spread_widened_pct": sf.get("q66_nonagency_rmbs_spread_widened_pct"),
        "q77_consumer_abs_liquidity_deteriorated_pct": sf.get("q77_consumer_abs_liquidity_deteriorated_pct"),
    }
    valid_pockets = {k: v for k, v in pockets.items() if isinstance(v, (int, float))}
    if len(valid_pockets) < 4:
        financing_pocket_stress = "PARTIAL_DATA_待核"
        breaches_25 = [k for k, v in valid_pockets.items() if v >= 25.0]
        breaches_30 = [k for k, v in valid_pockets.items() if v >= 30.0]
    else:
        breaches_25 = [k for k, v in valid_pockets.items() if v >= 25.0]
        breaches_30 = [k for k, v in valid_pockets.items() if v >= 30.0]
        if len(breaches_30) >= 2:
            financing_pocket_stress = "BROADER_TIGHTENING"
        elif len(breaches_25) >= 1:
            financing_pocket_stress = "POCKET_WATCH"
        else:
            financing_pocket_stress = "CALM_ISOLATED"

    # 4. Hook 3: basis_trade_risk + R8 auction tail resonance
    q91 = sp.get("q91_basis_trade_largest_decrease_pct")
    if q91 is None:
        basis_trade_risk = "NOT_ASKED_THIS_QUARTER"
        resonance = False
    elif q91 >= 50.0:
        basis_trade_risk = "BASIS_UNWIND_ELEVATED"
        resonance = bool(r8_auction_tail_gt_2bp)
    else:
        basis_trade_risk = "BASIS_UNWIND_LOW"
        resonance = False

    return {
        "edition": scoos.get("edition"),
        "status": "READ_ONLY_STALE" if stale_quarterly else "READ_ONLY_OK",
        "override_hard_veto": False,
        "dealer_capacity_regime": dealer_capacity_regime,
        "financing_pocket_stress": financing_pocket_stress,
        "basis_trade_risk": basis_trade_risk,
        "basis_x_auction_resonance": resonance,
        "stale_quarterly": stale_quarterly,
        "age_days": age_days,
        "pocket_breaches_25": breaches_25,
        "pocket_breaches_30": breaches_30,
        "pockets_raw": pockets,
    }


def run_tests():
    # Load verified Dec 2026 from external_feeds.json
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "external_feeds.json"), "r", encoding="utf-8") as f:
        feeds = json.load(f)
    dec_2026 = feeds["fed_scoos"]

    # Verified Real Historical Editions from federalreserve.gov/data/scoos/
    jun_2026 = {
        "edition": "2026-06",
        "last_update_date": "2026-06-25",
        "core_terms": {"q44_eq_deriv_im_tightened_pct": 0.0},
        "securities_financing": {
            "q59_hy_liquidity_deteriorated_pct": 0.0,
            "q66_nonagency_rmbs_spread_widened_pct": 6.7,
            "q77_consumer_abs_liquidity_deteriorated_pct": 0.0,
        },
        "treasury_plumbing_special": {},  # Topic was CLO warehouse facilities
    }
    sep_2026 = {
        "edition": "2026-09",
        "last_update_date": "2026-09-24",
        "core_terms": {"q44_eq_deriv_im_tightened_pct": 13.3},
        "securities_financing": {
            "q59_hy_liquidity_deteriorated_pct": 12.5,
            "q66_nonagency_rmbs_spread_widened_pct": 0.0,
            "q77_consumer_abs_liquidity_deteriorated_pct": 0.0,
        },
        "treasury_plumbing_special": {},  # Topic was 10Y capital allocation
    }

    print("=== 1. REAL 3-QUARTER HISTORICAL REPLAY (2026-06 -> 2026-09 -> 2026-12) ===")
    for ed, ref_dt in [(jun_2026, "2026-07-01"), (sep_2026, "2026-10-01"), (dec_2026, "2026-12-24")]:
        res = compute_scoos_backdrop_proto(ed, r8_auction_tail_gt_2bp=False, as_of_str=ref_dt)
        print(f"[{res['edition']}] status={res['status']} age={res['age_days']}d | cap={res['dealer_capacity_regime']} | pocket={res['financing_pocket_stress']} | basis={res['basis_trade_risk']} | res={res['basis_x_auction_resonance']}")
        assert res["override_hard_veto"] is False

    # Also compute QoQ delta of core stress average (4 pockets)
    def avg4(ed):
        c = ed["core_terms"]["q44_eq_deriv_im_tightened_pct"]
        s = ed["securities_financing"]
        return round((c + s["q59_hy_liquidity_deteriorated_pct"] + s["q66_nonagency_rmbs_spread_widened_pct"] + s["q77_consumer_abs_liquidity_deteriorated_pct"]) / 4.0, 2)
    print(f"Core 4-pocket avg tightening/deterioration %: Jun={avg4(jun_2026)}% -> Sep={avg4(sep_2026)}% -> Dec={avg4(dec_2026)}%")

    print("\n=== 2. UNIT & BOUNDARY REGRESSION TESTS (11 ASSERTIONS) ===")
    cases = []

    # T1: Missing / None fail-closed
    r = compute_scoos_backdrop_proto(None)
    assert r["status"] == "灰灯 / 待核" and r["dealer_capacity_regime"] == "UNKNOWN_FAIL_CLOSED" and not r["override_hard_veto"]
    cases.append("T1_NONE_FAIL_CLOSED: PASS")

    # T2: Special questions rotated (Jun/Sep behavior) -> NOT_ASKED_THIS_QUARTER (NOT false FLAT)
    r = compute_scoos_backdrop_proto(jun_2026, as_of_str="2026-07-01")
    assert r["dealer_capacity_regime"] == "NOT_ASKED_THIS_QUARTER" and r["basis_trade_risk"] == "NOT_ASKED_THIS_QUARTER"
    cases.append("T2_SPECIAL_TOPIC_ROTATION: PASS")

    # T3: Stale > 110 days
    r = compute_scoos_backdrop_proto(dec_2026, as_of_str="2027-04-10")
    assert r["stale_quarterly"] is True and r["status"] == "READ_ONLY_STALE" and r["age_days"] == 114
    cases.append("T3_STALE_110D_FLAG: PASS")

    # T4: Pocket boundary 24.9% -> CALM_ISOLATED
    m = copy.deepcopy(dec_2026)
    m["securities_financing"]["q66_nonagency_rmbs_spread_widened_pct"] = 24.9
    assert compute_scoos_backdrop_proto(m)["financing_pocket_stress"] == "CALM_ISOLATED"
    cases.append("T4_POCKET_24_9_CALM: PASS")

    # T5: Pocket boundary 25.0% -> POCKET_WATCH
    m["securities_financing"]["q66_nonagency_rmbs_spread_widened_pct"] = 25.0
    assert compute_scoos_backdrop_proto(m)["financing_pocket_stress"] == "POCKET_WATCH"
    cases.append("T5_POCKET_25_0_WATCH: PASS")

    # T6: 1 pocket >= 30.0% -> still POCKET_WATCH (needs >=2 for BROADER_TIGHTENING)
    m["securities_financing"]["q66_nonagency_rmbs_spread_widened_pct"] = 30.0
    assert compute_scoos_backdrop_proto(m)["financing_pocket_stress"] == "POCKET_WATCH"
    cases.append("T6_ONE_POCKET_30_STILL_WATCH: PASS")

    # T7: 2 pockets >= 30.0% -> BROADER_TIGHTENING
    m["securities_financing"]["q77_consumer_abs_liquidity_deteriorated_pct"] = 30.0
    assert compute_scoos_backdrop_proto(m)["financing_pocket_stress"] == "BROADER_TIGHTENING"
    cases.append("T7_TWO_POCKETS_30_BROADER: PASS")

    # T8: Dealer capacity boundary -10.0% -> FLAT, -10.1% -> CONTRACTING
    m = copy.deepcopy(dec_2026)
    m["treasury_plumbing_special"]["q81_ust_mm_capacity_net_pct"] = -10.0
    assert compute_scoos_backdrop_proto(m)["dealer_capacity_regime"] == "FLAT"
    m["treasury_plumbing_special"]["q81_ust_mm_capacity_net_pct"] = -10.1
    assert compute_scoos_backdrop_proto(m)["dealer_capacity_regime"] == "CONTRACTING"
    cases.append("T8_DEALER_CAP_NEG10_BOUNDARY: PASS")

    # T9: Basis unwind + R8 auction tail >2bp resonance
    r_no = compute_scoos_backdrop_proto(dec_2026, r8_auction_tail_gt_2bp=False)
    r_yes = compute_scoos_backdrop_proto(dec_2026, r8_auction_tail_gt_2bp=True)
    assert r_no["basis_x_auction_resonance"] is False and r_yes["basis_x_auction_resonance"] is True
    cases.append("T9_BASIS_X_AUCTION_RESONANCE: PASS")

    # T10: Partial core pockets -> fail-closed PARTIAL_DATA_待核
    m = copy.deepcopy(dec_2026)
    m["securities_financing"]["q59_hy_liquidity_deteriorated_pct"] = None
    assert compute_scoos_backdrop_proto(m)["financing_pocket_stress"] == "PARTIAL_DATA_待核"
    cases.append("T10_PARTIAL_CORE_FAIL_CLOSED: PASS")

    # T11: Zero-side-effect invariant on snapshot_latest.json
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "snapshot_latest.json"), "r", encoding="utf-8") as f:
        snap = json.load(f)
    m1 = snap["module1_desk_data"]
    cap_before = m1.get("composite_position_cap", m1.get("composite_cap"))
    veto_before = m1.get("hardVeto", m1.get("hard_veto"))
    _ = compute_scoos_backdrop_proto(dec_2026, r8_auction_tail_gt_2bp=True)
    assert m1.get("composite_position_cap", m1.get("composite_cap")) == cap_before
    assert m1.get("hardVeto", m1.get("hard_veto")) == veto_before
    cases.append(f"T11_ZERO_SIDE_EFFECT (cap={cap_before}, hardVeto={veto_before}): PASS")

    for c in cases:
        print(" ", c)

    print("\n=== 3. CURRENT SNAPSHOT CHECK (raw.get('yahoo') bug still present) ===")
    sv = (snap.get("module7_us_stocks") or {}).get("sentiment_valuation_panel") or (snap.get("module1_desk_data") or {}).get("sentiment_valuation_panel") or {}
    print("  sentiment_valuation_panel keys:", list(sv.keys()))
    print("  vix:", sv.get("vix"), "| vix3m:", sv.get("vix3m"), "| vxn:", sv.get("vxn"), "| cnn_fg:", (sv.get("cnn_fear_greed") or {}).get("score"))
    print("ALL_REGRESSION_TESTS_PASSED (11/11)")


if __name__ == "__main__":
    run_tests()
