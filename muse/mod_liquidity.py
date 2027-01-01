"""Liquidity Framework v1.2 and read-only judgment-layer checks."""
import json
import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from mod_common import (
    _biz_days_lag,
    _calendar_age_days,
    _load_json_file,
    _md_label,
    _on_rrp_footnote,
    _pct,
    _resolve_treasury_auctions,
    _series_delta,
    _wilder_rsi,
)



def _compute_calendar_blind_window(today_str: str, watch_events: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    events = watch_events if isinstance(watch_events, list) else (_load_json_file("watch_events.json") or [])
    holiday_phases = {"MARKET_HOLIDAY", "YEAR_END_SETTLEMENT", "YEAR_END_OFFICIAL_CLOSE"}
    matched = []
    try:
        today = datetime.strptime(today_str[:10], "%Y-%m-%d").date()
    except Exception:
        today = None
    if today is not None:
        for ev in events:
            if not isinstance(ev, dict):
                continue
            ev_date = str(ev.get("date") or "")[:10]
            phase = str(ev.get("phase") or "")
            title = str(ev.get("title") or ev.get("label") or "")
            holidayish = phase in holiday_phases or ("休市" in title) or ("提前收盘" in title) or ("提前休市" in title)
            if not holidayish or not ev_date:
                continue
            try:
                d0 = datetime.strptime(ev_date, "%Y-%m-%d").date()
            except Exception:
                continue
            # Blind window covers the holiday/early-close date and the next calendar day
            # until the delayed SOFR/DTS print is typically available.
            if d0 <= today <= (d0 + timedelta(days=1)):
                matched.append(ev)
    active = bool(matched)
    if active:
        labels = [str(e.get("label") or e.get("title") or e.get("date")) for e in matched]
        window_label = " · ".join(labels)
        note = "日历盲窗来自 watch_events 的休市/提前收盘条目；只读降权日历波动，不改硬风控"
    else:
        window_label = f"{today_str} 当前不在 watch_events 休市/提前收盘盲窗内"
        note = "当前不在跨假提前收盘盲窗内"
    return {
        "tag": "CALENDAR_BLIND_WINDOW",
        "active": active,
        "window_label": window_label,
        "override_hard_veto": False,
        "matched_events": [
            {"date": e.get("date"), "label": e.get("label") or e.get("title"), "phase": e.get("phase")}
            for e in matched
        ],
        "note": note,
    }



def _compute_persistence_gate(
    raw: Dict[str, Any],
    sofr_med: Optional[float],
    iorb_val: Optional[float],
    today_str: str,
) -> Dict[str, Any]:
    fred = raw.get("fred", {})
    hy = fred.get("BAMLH0A0HYM2") or {}
    ig = fred.get("BAMLC0A0CM") or {}
    hy_val, hy_dt = hy.get("latest_val"), hy.get("latest_date")
    ig_val, ig_dt = ig.get("latest_val"), ig.get("latest_date")
    hy_5d = _series_delta(hy, 5)
    ig_5d = _series_delta(ig, 5)

    # Condition (a): SOFR - IORB >= +2.0bp (or rolling elevated check)
    sofr_iorb_bp = round((sofr_med - iorb_val) * 100.0, 1) if (sofr_med is not None and iorb_val is not None) else None
    cond_a = (sofr_iorb_bp >= 2.0) if sofr_iorb_bp is not None else None

    # Condition (b): ZQ - SR1*100 manual/scriptable hook (fail-closed 待核 if live absent)
    zq = raw.get("zq_sr1_basis_bp") or {}
    base_bp = zq.get("baseline_settlement_bp") or {"dec_2026": 4.0, "jan_2027": 4.0, "feb_2027": 3.5}
    live_bp = zq.get("latest_bp") or {}
    jan_live, feb_live = live_bp.get("jan_2027"), live_bp.get("feb_2027")
    jan_base, feb_base = base_bp.get("jan_2027"), base_bp.get("feb_2027")
    if jan_live is not None and feb_live is not None and jan_base is not None and feb_base is not None:
        cond_b = (jan_live > jan_base + 1.0) or (feb_live > feb_base + 1.0)
        cond_b_status = f"LIVE (Jan {jan_live} vs {jan_base}bp / Feb {feb_live} vs {feb_base}bp)"
    else:
        cond_b = None
        cond_b_status = f"待核 (仅2026-12-18基准: Dec {base_bp.get('dec_2026')} / Jan {jan_base} / Feb {feb_base}bp)"

    # Condition (c): Credit OAS widening (HY 5d >= +10bp or IG 5d >= +3bp)
    if hy_5d is not None or ig_5d is not None:
        cond_c = ((hy_5d is not None and hy_5d >= 0.10) or (ig_5d is not None and ig_5d >= 0.03))
    else:
        cond_c = None

    all_three = (cond_a is True and cond_b is True and cond_c is True)
    proxy_two = (cond_a is True and cond_c is True)
    if all_three:
        verdict = "PERSISTENT_TIGHTENING"
    elif proxy_two and cond_b is None:
        verdict = "PROXY_WATCH_ZQ_PENDING"
    else:
        verdict = "SHORT_TERM_FRICTION"

    return {
        "verdict": verdict,
        "label": (
            "持续收紧（三项共振）" if verdict == "PERSISTENT_TIGHTENING"
            else "代理两项触发·ZQ-SR1待核" if verdict == "PROXY_WATCH_ZQ_PENDING"
            else "短期日历摩擦（未达持续收紧三项共振）"
        ),
        "override_hard_veto": False,
        "cond_a_sofr_iorb_elevated": {"met": cond_a, "sofr_iorb_bp": sofr_iorb_bp, "threshold_bp": 2.0},
        "cond_b_zq_sr1_widening": {"met": cond_b, "status": cond_b_status, "baseline_bp": base_bp, "live_bp": live_bp},
        "cond_c_credit_oas_widening": {
            "met": cond_c,
            "hy_oas_pct": hy_val, "hy_date": hy_dt, "hy_5d_bp": round(hy_5d * 100.0, 1) if hy_5d is not None else None,
            "ig_oas_pct": ig_val, "ig_date": ig_dt, "ig_5d_bp": round(ig_5d * 100.0, 1) if ig_5d is not None else None,
            "threshold": "HY 5d >= +10bp 或 IG 5d >= +3bp",
        },
        "note": "仅作只读判断层标签；绝不把 305 亿两房提前备付测算或跨年掉期 12bp 报价写成改仓位硬阈值。",
    }



def _compute_credit_growth_check(raw: Dict[str, Any], today_str: str) -> Dict[str, Any]:
    fred = raw.get("fred", {})
    yahoo = raw.get("yahoo", {})
    dfii = fred.get("DFII10") or {}
    hy = fred.get("BAMLH0A0HYM2") or {}
    ig = fred.get("BAMLC0A0CM") or {}

    hy_val, hy_dt = hy.get("latest_val"), hy.get("latest_date")
    ig_val, ig_dt = ig.get("latest_val"), ig.get("latest_date")
    hy_lag = _biz_days_lag(today_str, hy_dt) if hy_dt else None
    ig_lag = _biz_days_lag(today_str, ig_dt) if ig_dt else None
    hy_stale = (hy_lag is not None and hy_lag > 1)
    ig_stale = (ig_lag is not None and ig_lag > 1)

    dfii_5d = _series_delta(dfii, 5)
    dfii_10d = _series_delta(dfii, 10)
    hy_5d = _series_delta(hy, 5)
    ig_5d = _series_delta(ig, 5)

    # RISK_APPETITE_DIVERGENCE: DFII10 5d >= +5bp & HY 5d <= -5bp & IG 5d <= -1bp
    if dfii_5d is None or hy_5d is None or ig_5d is None:
        rad_active = None
        rad_status = "灰灯 / 待核"
    else:
        rad_active = (dfii_5d >= 0.05) and (hy_5d <= -0.05) and (ig_5d <= -0.01)
        rad_status = "ACTIVE" if rad_active else "INACTIVE"

    # GROWTH_SCARE (DESCRIPTIVE_ONLY per EXP-021 backtest): DFII10 10d <= -5bp & RSP/SPY 10d <= -1.0%
    rsp_closes = [r["close"] for r in ((yahoo.get("RSP") or {}).get("records") or []) if r.get("close") is not None]
    spy_closes = [r["close"] for r in ((yahoo.get("SPY") or {}).get("records") or []) if r.get("close") is not None]
    rsp_spy_10d_pct = None
    if len(rsp_closes) >= 11 and len(spy_closes) >= 11:
        r0 = rsp_closes[-11] / spy_closes[-11] if spy_closes[-11] else None
        r1 = rsp_closes[-1] / spy_closes[-1] if spy_closes[-1] else None
        if r0 and r1:
            rsp_spy_10d_pct = round((r1 / r0 - 1.0) * 100.0, 2)

    if dfii_10d is None or rsp_spy_10d_pct is None:
        gs_active = None
        gs_status = "灰灯 / 待核"
    else:
        gs_active = (dfii_10d <= -0.05) and (rsp_spy_10d_pct <= -1.0)
        gs_status = "ACTIVE_DESCRIPTIVE" if gs_active else "INACTIVE"

    return {
        "override_hard_veto": False,
        "hy_oas": {"series": "BAMLH0A0HYM2", "val_pct": hy_val, "date": hy_dt, "lag_days": hy_lag, "stale": hy_stale, "d5_bp": round(hy_5d * 100.0, 1) if hy_5d is not None else None},
        "ig_oas": {"series": "BAMLC0A0CM", "val_pct": ig_val, "date": ig_dt, "lag_days": ig_lag, "stale": ig_stale, "d5_bp": round(ig_5d * 100.0, 1) if ig_5d is not None else None},
        "dfii10_5d_bp": round(dfii_5d * 100.0, 1) if dfii_5d is not None else None,
        "dfii10_10d_bp": round(dfii_10d * 100.0, 1) if dfii_10d is not None else None,
        "rsp_spy_10d_pct": rsp_spy_10d_pct,
        "risk_appetite_divergence": {
            "tag": "RISK_APPETITE_DIVERGENCE",
            "status": rad_status,
            "active": rad_active,
            "backtest_note": "EXP-021 实测 n=59: 20D SPY +2.07% (胜率79.7%), SOXX +4.60% — 提示勿盲目做空",
        },
        "growth_scare": {
            "tag": "GROWTH_SCARE",
            "status": gs_status,
            "active": gs_active,
            "classification": "DESCRIPTIVE_ONLY / 仅作信息参考",
            "backtest_note": "EXP-021 实测 n=54: 2024-2026 AI牛市中 RSP/SPY 走弱反而对应 QQQ 20D +3.34%，不可单凭 RSP/SPY 判定衰退",
        },
    }



def _compute_sentiment_valuation_panel(raw: Dict[str, Any]) -> Dict[str, Any]:
    my = raw.get("yahoo") or {}
    def _closes(sym: str) -> List[float]:
        recs = (my.get(sym) or {}).get("records") or []
        return [float(r["close"]) for r in recs if r.get("close") is not None]
    def _pct_rank(vals: List[float]) -> Optional[float]:
        if len(vals) < 20:
            return None
        last = vals[-1]
        return round(sum(1 for x in vals if x <= last) / len(vals) * 100.0, 1)

    vix_c = _closes("^VIX")
    vix3m_c = _closes("^VIX3M")
    vxn_c = _closes("^VXN")
    voo_c = _closes("VOO")
    qqq_c = _closes("QQQ")

    vix_val = round(vix_c[-1], 2) if vix_c else None
    vix3m_val = round(vix3m_c[-1], 2) if vix3m_c else None
    vxn_val = round(vxn_c[-1], 2) if vxn_c else None
    vix_pct = _pct_rank(vix_c)
    vxn_pct = _pct_rank(vxn_c)
    vix_vix3m = round(vix_val / vix3m_val, 2) if (vix_val is not None and vix3m_val) else None

    voo_rsi14 = _wilder_rsi(voo_c, 14)
    qqq_rsi14 = _wilder_rsi(qqq_c, 14)

    cnn = raw.get("cnn_fear_greed") or None
    cnn_score = cnn.get("score") if cnn else None

    # 3-condition extreme fear resonance (read-only tag, NOT a hard trigger)
    c_vix = (vix_val is not None and vix_val > 30.0)
    c_vxn = (vxn_val is not None and vxn_val > 35.0)
    c_cnn = (cnn_score is not None and cnn_score < 25.0)
    hits = int(c_vix) + int(c_vxn) + int(c_cnn)

    return {
        "mode": "READ_ONLY_SENTIMENT_VALUATION",
        "override_hard_veto": False,
        "double_count_guard": "独立只读观察卡，不进入 desk_data 四腿硬共振",
        "cnn_fear_greed": cnn if cnn else {"status": "待核"},
        "vix": {"val": vix_val, "hist_pct": vix_pct, "threshold": 30.0, "hit": c_vix},
        "vix3m": {"val": vix3m_val},
        "vix_vix3m_ratio": vix_vix3m,
        "vxn": {"val": vxn_val, "hist_pct": vxn_pct, "threshold": 35.0, "hit": c_vxn},
        "rsi14": {"voo": voo_rsi14, "qqq": qqq_rsi14},
        "extreme_fear_resonance": {
            "hits": hits,
            "required": 3,
            "active": hits == 3,
            "label": "极度恐慌共振 (3/3)" if hits == 3 else f"暂未触发 ({hits}/3)",
        },
        "valuation_pe_anchors": raw.get("valuation_pe_anchors") or {"status": "待核"},
    }


def _compute_chip_vs_broad_rs(raw: Dict[str, Any]) -> Dict[str, Any]:
    yahoo = raw.get("yahoo", {})
    soxx = yahoo.get("SOXX") or {}
    spy = yahoo.get("SPY") or {}
    qqq = yahoo.get("QQQ") or {}
    soxx_recs = [r["close"] for r in (soxx.get("records") or []) if r.get("close") is not None]
    spy_recs = [r["close"] for r in (spy.get("records") or []) if r.get("close") is not None]
    qqq_recs = [r["close"] for r in (qqq.get("records") or []) if r.get("close") is not None]
    if not (soxx_recs and spy_recs and qqq_recs):
        return {"status": "灰灯 / 待核", "override_hard_veto": False, "rotation_signal": False}

    def _ratio_stats(nc, dc):
        m = min(len(nc), len(dc))
        if m < 21:
            return {"status": "待核"}
        ratios = [nc[-m + i] / dc[-m + i] for i in range(m) if dc[-m + i]]
        if len(ratios) < 21:
            return {"status": "待核"}
        ma20 = sum(ratios[-20:]) / 20.0
        r_curr, r_1d, r_5d = ratios[-1], ratios[-2], ratios[-6]
        return {
            "ratio": round(r_curr, 4),
            "ma20": round(ma20, 4),
            "above_ma20": r_curr >= ma20,
            "chg_1d_pct": round((r_curr / r_1d - 1.0) * 100.0, 2),
            "chg_5d_pct": round((r_curr / r_5d - 1.0) * 100.0, 2),
            "vs_ma20_pct": round((r_curr / ma20 - 1.0) * 100.0, 2),
        }

    rs_spy = _ratio_stats(soxx_recs, spy_recs)
    rs_qqq = _ratio_stats(soxx_recs, qqq_recs)
    chip_weak = (
        rs_spy.get("above_ma20") is False
        and rs_spy.get("chg_5d_pct") is not None
        and rs_spy.get("chg_5d_pct") <= -2.0
    )
    priority = (
        "先看大盘 ES/VOO/RSP（芯片相对走弱未重新领涨）"
        if chip_weak else
        "中性/芯片未触发显著走弱（仍以 desk_data 总闸门为准）"
    )
    return {
        "status": "OK",
        "override_hard_veto": False,
        "rotation_signal": False,
        "soxx_price": round(soxx.get("price"), 2) if soxx.get("price") else None,
        "soxx_1d_pct": _pct(soxx_recs[-1], soxx_recs[-2]) if len(soxx_recs) >= 2 else None,
        "soxx_spy": rs_spy,
        "soxx_qqq": rs_qqq,
        "chip_weak": chip_weak,
        "offensive_observation_priority": priority,
        "backtest_note": "EXP-022 实测: 机械轮动(10.02%/DD 44.24%)跑输 B&H SPY/QQQ/SOXX，仅作只读观察优先级提示。",
    }




def _compute_h41_readonly_backdrop(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Read-only weekly FRED H.4.1 backdrop & liquidity boundary footnotes (never overrides rules/hardVeto)."""
    fred = raw.get("fred", {}) or {}
    walcl = fred.get("WALCL") or {}
    wresbal = fred.get("WRESBAL") or {}
    wlrral = fred.get("WLRRAL") or {}
    wtregen = fred.get("WTREGEN") or {}
    rrp = fred.get("RRPONTSYD") or {}

    def _to_map(obj: Dict[str, Any]) -> Dict[str, float]:
        return {d: float(v) for d, v in (obj.get("series") or [])}

    m_walcl = _to_map(walcl)
    m_wres = _to_map(wresbal)
    m_wlrral = _to_map(wlrral)
    m_wtreg = _to_map(wtregen)
    m_rrp = _to_map(rrp)

    common_wed = sorted(set(m_walcl) & set(m_wtreg) & set(m_rrp))
    as_of = common_wed[-1] if common_wed else None
    prev_wed = common_wed[-2] if len(common_wed) >= 2 else None

    if as_of:
        walcl_bn = round(m_walcl[as_of] / 1000.0, 2)
        wtregen_bn = round(m_wtreg[as_of] / 1000.0, 2)
        on_rrp_wed_bn = round(m_rrp[as_of], 3)
        net_liq_bn = round(walcl_bn - wtregen_bn - on_rrp_wed_bn, 2)
        wresbal_bn = round(m_wres[as_of] / 1000.0, 2) if as_of in m_wres else None
        wlrral_bn = round(m_wlrral[as_of] / 1000.0, 2) if as_of in m_wlrral else None
        status = "READ_ONLY_OK"
    else:
        walcl_bn = wtregen_bn = on_rrp_wed_bn = net_liq_bn = wresbal_bn = wlrral_bn = None
        status = "待核"

    if as_of and prev_wed:
        prev_net_liq = (m_walcl[prev_wed] / 1000.0) - (m_wtreg[prev_wed] / 1000.0) - m_rrp[prev_wed]
        net_liq_wow_bn = round(net_liq_bn - prev_net_liq, 2)
        walcl_wow_bn = round((m_walcl[as_of] - m_walcl[prev_wed]) / 1000.0, 2)
        wtregen_wow_bn = round((m_wtreg[as_of] - m_wtreg[prev_wed]) / 1000.0, 2)
    else:
        net_liq_wow_bn = walcl_wow_bn = wtregen_wow_bn = None

    return {
        "role": "READ_ONLY_BACKDROP",
        "override_hard_veto": False,
        "status": status,
        "as_of_wed": as_of or "待核",
        "prev_wed": prev_wed,
        "walcl_bn": walcl_bn,
        "walcl_wow_bn": walcl_wow_bn,
        "wresbal_bn": wresbal_bn,
        "wlrral_bn": wlrral_bn,
        "wtregen_bn": wtregen_bn,
        "wtregen_wow_bn": wtregen_wow_bn,
        "on_rrp_wed_bn": on_rrp_wed_bn,
        "net_liquidity_bn": net_liq_bn,
        "net_liquidity_wow_bn": net_liq_wow_bn,
        "formula": "WALCL - WTREGEN - ON_RRP_WED (锁定周三同日口径)",
        "h41_caveat": "净流动性 ≠ 准备金，且勿与 DTS 日度 TGA 混频（曾核出图稿 $74.7B 混频差）",
        "rmp_note": "RMP（买短债）≠ QE：技术性短债购买仅维持准备金底盘，不同于以压低长端利率为目标的 QE；具体起止/恢复时间线标待核",
        "rmp_timeline_status": "待核",
        "fx_distortion_note": "美元计价全球流动性受汇率重估失真影响（例：ECB €5.906T 随 EUR/USD 变动可虚增/虚减数千亿美元）",
        "non_timing_note": "流动性帮你理解市场，但不告诉你何时买入",
        "sources": [
            "https://fred.stlouisfed.org/series/WALCL",
            "https://fred.stlouisfed.org/series/WRESBAL",
            "https://fred.stlouisfed.org/series/WLRRAL",
            "https://fred.stlouisfed.org/series/WTREGEN",
            "https://fred.stlouisfed.org/series/RRPONTSYD",
        ],
    }



def _compute_scoos_backdrop(raw: Dict[str, Any], r8_auction_tail_gt_2bp: bool, today_str: str) -> Dict[str, Any]:
    """
    Read-only quarterly structural backdrop from Federal Reserve SCOOS (EXP-023).
    Strictly override_hard_veto = False; never alters R1-R8 lights, composite_cap, or ledger weights.
    Special questions (Q81-Q94) rotate quarterly -> fail-closed as NOT_ASKED_THIS_QUARTER when absent.
    """
    scoos = raw.get("fed_scoos")
    if not isinstance(scoos, dict) or not scoos.get("edition"):
        return {
            "status": "灰灯 / 待核",
            "edition": None,
            "override_hard_veto": False,
            "dealer_capacity_regime": "UNKNOWN_FAIL_CLOSED",
            "financing_pocket_stress": "UNKNOWN_FAIL_CLOSED",
            "basis_trade_risk": "UNKNOWN_FAIL_CLOSED",
            "basis_x_auction_resonance": False,
            "core_4p_avg_pct": None,
            "core_4p_qoq_pp": None,
            "core_4p_drift_flag": "UNKNOWN",
            "stale_quarterly": True,
            "age_days": None,
            "note": "SCOOS 数据缺失，fail-closed（不改变日频状态机）。",
        }

    age_days = None
    stale_quarterly = True
    lud = scoos.get("last_update_date")
    if lud:
        try:
            d_upd = datetime.strptime(lud, "%Y-%m-%d").date()
            d_ref = datetime.strptime(today_str, "%Y-%m-%d").date()
            age_days = (d_ref - d_upd).days
            stale_quarterly = age_days > 110
        except Exception:
            stale_quarterly = True

    # Hook 1: Dealer capacity regime (special Q81/Q86 - may rotate out in other quarters)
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

    # Hook 2: Core 4-pocket stress (Q44/Q59/Q66/Q77 - asked every quarter) + drift check
    core = scoos.get("core_terms") or {}
    sf = scoos.get("securities_financing") or {}
    pockets = {
        "q44_eq_deriv_im_tightened_pct": core.get("q44_eq_deriv_im_tightened_pct"),
        "q59_hy_liquidity_deteriorated_pct": sf.get("q59_hy_liquidity_deteriorated_pct"),
        "q66_nonagency_rmbs_spread_widened_pct": sf.get("q66_nonagency_rmbs_spread_widened_pct"),
        "q77_consumer_abs_liquidity_deteriorated_pct": sf.get("q77_consumer_abs_liquidity_deteriorated_pct"),
    }
    valid_pockets = {k: v for k, v in pockets.items() if isinstance(v, (int, float))}
    breaches_25 = [k for k, v in valid_pockets.items() if v >= 25.0]
    breaches_30 = [k for k, v in valid_pockets.items() if v >= 30.0]
    core_4p_avg_pct = None
    core_4p_qoq_pp = None
    core_4p_drift_flag = "NORMAL"

    if len(valid_pockets) < 4:
        financing_pocket_stress = "PARTIAL_DATA_待核"
        core_4p_drift_flag = "PARTIAL_DATA"
    else:
        core_4p_avg_pct = round(sum(valid_pockets.values()) / 4.0, 2)
        if len(breaches_30) >= 2:
            financing_pocket_stress = "BROADER_TIGHTENING"
        elif len(breaches_25) >= 1:
            financing_pocket_stress = "POCKET_WATCH"
        else:
            financing_pocket_stress = "CALM_ISOLATED"

        # QoQ delta from persisted history if prior edition exists
        hist = [h for h in (scoos.get("history") or []) if isinstance(h, dict) and h.get("edition") and h.get("core_4p_avg_pct") is not None]
        hist_sorted = sorted(hist, key=lambda x: x["edition"])
        prior = [h for h in hist_sorted if h["edition"] < scoos.get("edition", "")]
        if prior:
            core_4p_qoq_pp = round(core_4p_avg_pct - float(prior[-1]["core_4p_avg_pct"]), 2)

        if core_4p_avg_pct >= 15.0 or (core_4p_qoq_pp is not None and core_4p_qoq_pp >= 8.0):
            core_4p_drift_flag = "DRIFT_UP"

    # Hook 3: Basis-trade unwind x R8 auction tail >2bp resonance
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
        "status": "READ_ONLY_STALE" if stale_quarterly else "READ_ONLY_OK",
        "edition": scoos.get("edition"),
        "survey_window": scoos.get("survey_window"),
        "last_update_date": lud,
        "source_url": scoos.get("source_url"),
        "override_hard_veto": False,
        "dealer_capacity_regime": dealer_capacity_regime,
        "q81_ust_mm_capacity_net_pct": q81,
        "q86_ust_repo_capacity_net_pct": q86,
        "financing_pocket_stress": financing_pocket_stress,
        "core_4p_avg_pct": core_4p_avg_pct,
        "core_4p_qoq_pp": core_4p_qoq_pp,
        "core_4p_drift_flag": core_4p_drift_flag,
        "pocket_breaches_25": breaches_25,
        "pocket_breaches_30": breaches_30,
        "pockets_raw": pockets,
        "basis_trade_risk": basis_trade_risk,
        "q91_basis_trade_largest_decrease_pct": q91,
        "basis_x_auction_resonance": resonance,
        "stale_quarterly": stale_quarterly,
        "age_days": age_days,
        "note": "低频季度结构锚（EXP-023），仅作只读背景注记，严禁覆盖日频 NY Fed/DTS 状态机。",
    }



def compute_liquidity_v12(raw: Dict[str, Any], today_str: str = "2026-12-16") -> Dict[str, Any]:
    nyfed = raw.get("nyfed", {})
    sofr = nyfed.get("sofr")
    srf = nyfed.get("srf")
    on_rrp = nyfed.get("on_rrp")
    dts = raw.get("treasury_dts")

    missing = []
    if not srf or srf.get("accepted_usd") is None:
        missing.append("SRF usage")
    if not sofr or sofr.get("median") is None or sofr.get("p99") is None:
        missing.append("SOFR fixing (median/p99)")
    if not dts or dts.get("delta_7d_bn") is None:
        missing.append("7d ΔTGA (Treasury DTS)")

    cap_rate = (srf.get("cap_rate") if srf else None) or 4.25
    day_of_month = int(today_str.split("-")[2])
    in_gse_window = 15 <= day_of_month <= 25
    is_corp_tax_window = day_of_month in (15, 16)

    auction_state = _resolve_treasury_auctions(raw, today_str)
    auctions = auction_state["rows"]

    if missing:
        return {
            "version": "v1.2-calibrated",
            "state": "GRAY",
            "label": "灰灯·数据待核",
            "r0_fail_closed": True,
            "missing_fields": missing,
            "srf_cap_rate": cap_rate,
            "in_gse_window": in_gse_window,
            "is_corp_tax_window": is_corp_tax_window,
            "rules": [],
            "r1_r2_r3_verdict": [],
            "debt_ceiling": dts.get("debt_ceiling") if dts else None,
            "auctions": auctions,
            "auction_status": auction_state,
            "notes": ["eSLR = structural buffer", "GSIB / Basel III Endgame = 2028"],
            "calendar_blind_window": _compute_calendar_blind_window(today_str),
            "on_rrp_bn": (on_rrp or {}).get("accepted_bn") if on_rrp else None,
            "on_rrp_date": (on_rrp or {}).get("date") if on_rrp else None,
            "on_rrp_footnote": _on_rrp_footnote((on_rrp or {}).get("accepted_bn") if on_rrp else None),
            "sofr_date": (sofr or {}).get("date") if sofr else None,
            "srf_date": (srf or {}).get("date") if srf else None,
            "tga_date": (dts or {}).get("date") if dts else None,
            "tga_7d_delta_bn": (dts or {}).get("delta_7d_bn") if dts else None,
        }

    sofr_med = sofr["median"]
    sofr_p99 = sofr["p99"]
    srf_bn = round(srf["accepted_usd"] / 1e9, 3)
    rrp_bn = on_rrp["accepted_bn"] if (on_rrp and on_rrp.get("accepted_bn") is not None) else None
    tga_7d = dts["delta_7d_bn"]
    tga_1d = dts["delta_1d_bn"]
    tga_close = dts["close_bn"]

    md = _md_label(today_str)
    rrp_footnote = _on_rrp_footnote(rrp_bn)
    # R1-R8 calibrated: R4 ON RRP moved to background footnote; R5 uses 7d ΔTGA > +$50B
    rules = [
        {"id": "R0", "name": "Fail-Closed Gate", "triggered": False, "detail": "SRF, SOFR, 7d ΔTGA 均已到位"},
        {"id": "R1", "name": "SRF Usage Spike (> $10B)", "triggered": srf_bn > 10.0, "detail": f"SRF=${srf_bn}B vs 上限{cap_rate}%"},
        {"id": "R2", "name": "SOFR Median >= SRF Cap", "triggered": sofr_med >= cap_rate, "detail": f"SOFR={sofr_med}% vs {cap_rate}%"},
        {"id": "R3", "name": "SOFR p99 Tail (> cap + 5bp)", "triggered": sofr_p99 > cap_rate + 0.05, "detail": f"p99={sofr_p99}% vs {cap_rate+0.05:.2f}%"},
        {"id": "R4", "name": "ON RRP Background Footnote", "triggered": False, "detail": rrp_footnote},
        {"id": "R5", "name": "7d Weekly ΔTGA Drain (> +$50B)", "triggered": tga_7d > 50.0, "detail": f"7日净变化={tga_7d:+.2f}B ({dts['ref_7d_date']}→{dts['date']})；单日参考{tga_1d:+.2f}B"},
        {"id": "R6", "name": "Tax / Auction Settlement Calendar", "triggered": is_corp_tax_window, "detail": (
            f"{md} 处于每月15-16日企业税/交割观察窗 (日历观察)" if is_corp_tax_window
            else f"{md} 不在每月15-16日企业税/交割观察窗"
        )},
        {"id": "R7", "name": "GSE 15th-25th Buffer Window", "triggered": in_gse_window, "detail": (
            f"{md} 处于GSE 15-25日资金回流喘息窗" if in_gse_window
            else f"{md} 不在GSE 15-25日资金回流喘息窗"
        )},
        {"id": "R8", "name": "Auction Tail > 2bp", "triggered": auction_state["r8_triggered"], "detail": auction_state["r8_detail"]},
    ]

    r1_r2_r3_verdict = [
        {"rule": "R1 (SRF用量)", "value": f"${srf_bn}B", "threshold": "> $10B", "pass": not rules[1]["triggered"]},
        {"rule": "R2 (SOFR中位)", "value": f"{sofr_med}%", "threshold": f">= {cap_rate}%", "pass": not rules[2]["triggered"]},
        {"rule": "R3 (SOFR p99)", "value": f"{sofr_p99}%", "threshold": f"> {cap_rate+0.05:.2f}%", "pass": not rules[3]["triggered"]},
    ]

    if rules[1]["triggered"] or rules[2]["triggered"] or rules[3]["triggered"]:
        state, label = "RED", "红灯·融资压力/准备金紧缩"
    elif rules[5]["triggered"] and rules[6]["triggered"]:
        state, label = "ORANGE", "橙灯·7d TGA大额抽水+交割共振"
    elif rules[5]["triggered"]:
        state, label = "YELLOW", "黄灯·7d TGA净抽水偏紧"
    else:
        if in_gse_window:
            state, label = "GREEN", "绿灯·喘息期 (R1-R3全绿 + 7d TGA净释放 + GSE窗)"
        else:
            state, label = "GREEN", "绿灯·喘息期 (R1-R3全绿 + 7d TGA净释放)"

    # Build multi-day SOFR / EFFR / IORB basis-point progression
    fred_iorb = raw.get("fred", {}).get("IORB") or {}
    iorb_map = dict(fred_iorb.get("series", []))
    effr_hist = {r.get("effectiveDate"): r for r in (nyfed.get("effr") or {}).get("history", [])}
    srf_hist = {r.get("date"): r for r in (srf.get("daily_history") or [])}
    sofr_hist = sorted(sofr.get("history", []), key=lambda x: x.get("effectiveDate", ""))
    funding_progression = []
    for row in sofr_hist:
        dt = row.get("effectiveDate")
        sm = row.get("percentRate")
        sp99 = row.get("percentPercentile99")
        iorb_val = iorb_map.get(dt)
        if iorb_val is None and dt and dt < "2026-12-10":
            iorb_val = 3.90
        elif iorb_val is None:
            iorb_val = fred_iorb.get("latest_val")
        effr_r = effr_hist.get(dt, {})
        srf_r = srf_hist.get(dt, {})
        med_bp = round((sm - iorb_val) * 100) if (sm is not None and iorb_val is not None) else None
        p99_bp = round((sp99 - iorb_val) * 100) if (sp99 is not None and iorb_val is not None) else None
        disp_bp = round((sp99 - sm) * 100) if (sp99 is not None and sm is not None) else None
        funding_progression.append({
            "date": dt,
            "sofr_median": sm,
            "sofr_p99": sp99,
            "sofr_vol_bn": row.get("volumeInBillions"),
            "effr_median": effr_r.get("percentRate"),
            "effr_p99": effr_r.get("percentPercentile99"),
            "effr_vol_bn": effr_r.get("volumeInBillions"),
            "iorb": iorb_val,
            "sofr_minus_iorb_bp": med_bp,
            "p99_minus_iorb_bp": p99_bp,
            "p99_minus_med_bp": disp_bp,
            "srf_acc_m": srf_r.get("total_acc_m"),
            "srf_net_chg_m": srf_r.get("net_change_m"),
        })

    progression_summary = " -> ".join(
        f"{x['date'][5:]}: {x['sofr_minus_iorb_bp']:+d}/{x['p99_minus_iorb_bp']:+d}bp"
        for x in funding_progression[-4:]
        if x["sofr_minus_iorb_bp"] is not None and x["p99_minus_iorb_bp"] is not None
    )

    return {
        "version": "v1.2-calibrated",
        "state": state,
        "label": label,
        "r0_fail_closed": False,
        "missing_fields": [],
        "sofr_date": sofr["date"],
        "sofr_median": sofr_med,
        "sofr_p99": sofr_p99,
        "effr_median": (nyfed.get("effr") or {}).get("median"),
        "effr_p99": (nyfed.get("effr") or {}).get("p99"),
        "effr_vol_bn": (nyfed.get("effr") or {}).get("volume_bn"),
        "iorb": fred_iorb.get("latest_val"),
        "srf_date": srf["date"],
        "srf_accepted_bn": srf_bn,
        "srf_cap_rate": cap_rate,
        "srf_daily_history": srf.get("daily_history", []),
        "srf_yoy_same_day": srf.get("yoy_same_day", "待核"),
        "funding_progression": funding_progression,
        "funding_progression_summary": progression_summary,
        "on_rrp_date": on_rrp["date"] if on_rrp else None,
        "on_rrp_bn": rrp_bn,
        "on_rrp_footnote": rrp_footnote,
        "tga_date": dts["date"],
        "tga_close_bn": tga_close,
        "tga_7d_delta_bn": tga_7d,
        "tga_7d_ref_date": dts["ref_7d_date"],
        "tga_1d_delta_bn": tga_1d,
        "dts_attribution": dts.get("table2_attribution"),
        "debt_ceiling": dts.get("debt_ceiling"),
        "in_gse_window": in_gse_window,
        "is_corp_tax_window": is_corp_tax_window,
        "rmp_ops": "常规公开市场操作，无异常RMP扩张",
        "rules": rules,
        "r1_r2_r3_verdict": r1_r2_r3_verdict,
        "persistence_gate": _compute_persistence_gate(raw, sofr_med, fred_iorb.get("latest_val"), today_str),
        "calendar_blind_window": _compute_calendar_blind_window(today_str),
        "scoos_backdrop": _compute_scoos_backdrop(raw, auction_state["r8_triggered"], today_str),
        "h41_backdrop": _compute_h41_readonly_backdrop(raw),
        "auctions": auctions,
        "auction_status": auction_state,
        "notes": [
            rrp_footnote,
            "TGA 净增不等于银行准备金同额下降",
            "eSLR = structural buffer (非短期信号)",
            "GSIB / Basel III Endgame = 2028时间表",
        ],
    }



# ---------------------------------------------------------------------------
# MODULE 1: desk_data & decision_kernel
# ---------------------------------------------------------------------------
def _upcoming_watch_labels(today_str: str, watch_events: Optional[List[Dict[str, Any]]] = None, limit: int = 2) -> List[str]:
    events = watch_events if isinstance(watch_events, list) else (_load_json_file("watch_events.json") or [])
    labels = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        d = str(ev.get("date") or "")[:10]
        if d and d >= today_str[:10]:
            labels.append(str(ev.get("label") or ev.get("title") or d))
        if len(labels) >= limit:
            break
    return labels



def compute_plumbing_credit_divergence(raw: Dict[str, Any], liq: Dict[str, Any], today_str: str) -> Dict[str, Any]:
    credit = _compute_credit_growth_check(raw, today_str)
    hy = credit.get("hy_oas") or {}
    ig = credit.get("ig_oas") or {}
    hy_d5 = hy.get("d5_bp")
    ig_d5 = ig.get("d5_bp")
    liq_state = liq.get("state")
    badge = "信用确认待核"
    status = "PENDING"
    if liq_state == "RED":
        if hy_d5 is None:
            badge = "水管红灯 · 信用待核"
            status = "PENDING"
        elif hy_d5 <= 0:
            badge = "水管红灯 · 信用未确认（HY 5日收窄）"
            status = "DIVERGENCE_UNCONFIRMED"
        elif hy_d5 > 0 and (ig_d5 is None or ig_d5 > 0):
            badge = "水管红灯 · 信用确认"
            status = "CONFIRMED"
        else:
            badge = "水管红灯 · 信用部分确认"
            status = "PARTIAL"
    elif liq_state == "GRAY":
        badge = "水管灰灯 · 信用对照待核"
        status = "LIQUIDITY_GRAY"
    else:
        badge = f"水管{liq_state or '待核'} · 信用对照只读"
        status = "READ_ONLY"
    return {
        "override_hard_veto": False,
        "mode": "READ_ONLY_OBSERVATION",
        "liq_state": liq_state,
        "hy_oas_pct": hy.get("val_pct"),
        "ig_oas_pct": ig.get("val_pct"),
        "hy_5d_bp": hy_d5,
        "ig_5d_bp": ig_d5,
        "hy_date": hy.get("date"),
        "ig_date": ig.get("date"),
        "status": status,
        "badge": badge,
        "note": "只读对照水管灯号与 HY/IG OAS 5日变动；不改 hardVeto，不改锁定组合权重。",
    }
