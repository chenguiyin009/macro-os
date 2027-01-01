"""RMB A-share dividend v2.2 and A-share ETF dashboard. Locked weights stay in this module."""
import json
import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from mod_common import (
    _calendar_age_days,
    _fmt_pct_or_pending,
    _live_ashare_iopv_session,
    _ma55_trend_state,
    _shanghai_now,
)



# ---------------------------------------------------------------------------
# MODULE 9: A-Share ETF Fund Dashboard
# ---------------------------------------------------------------------------
def compute_ashare_etf_dashboard(raw: Dict[str, Any]) -> Dict[str, Any]:
    from data_fetcher import A_SHARE_20_ETFS
    em = raw.get("eastmoney_etfs", {})
    rows = []
    for code, _, _, name in A_SHARE_20_ETFS:
        q = em.get(code)
        if q:
            mf = q.get("main_net_inflow_rmb")
            mf_dt = q.get("main_net_inflow_date") or ""
            if mf is not None:
                mf_m = round(mf / 1e6, 1)
                inflow_str = f"+¥{mf_m}M (盘口主力)" if mf_m >= 0 else f"-¥{abs(mf_m)}M (盘口主力)"
                lag_str = f"主力{mf_dt[5:]} · 份额已归档" if mf_dt else "盘口主力 · 份额已归档"
            else:
                inflow_str = "待核"
                lag_str = "实时快照 / 资金流待核"
            rows.append({
                "code": code, "name": q.get("name") or name, "price": q.get("price"), "chg_pct": q.get("chg_pct"),
                "turnover_rmb_m": round(q["turnover_rmb"] / 1e6, 2) if q.get("turnover_rmb") else None,
                "total_shares": q.get("total_shares"),
                "main_net_inflow_rmb_m": round(mf / 1e6, 2) if mf is not None else None,
                "net_inflow_rmb": inflow_str,
                "accum_index_100": "待次日归档",
                "lag_label": lag_str,
            })
        else:
            rows.append({"code": code, "name": name, "price": None, "chg_pct": None, "turnover_rmb_m": None, "total_shares": None, "main_net_inflow_rmb_m": None, "net_inflow_rmb": "待核", "accum_index_100": "待核", "lag_label": "超时/缺失"})

    nt_codes = ["510300", "510500", "512100", "588000"]
    nt_turnover_bn = sum((em[c]["turnover_rmb"] or 0) for c in nt_codes if c in em) / 1e9
    nt_mf_vals = [em[c]["main_net_inflow_rmb"] for c in nt_codes if c in em and em[c].get("main_net_inflow_rmb") is not None]
    if nt_mf_vals:
        nt_mf_bn = round(sum(nt_mf_vals) / 1e9, 2)
        est_txt = f"盘口主力净流 +¥{nt_mf_bn}B（二级市场口径，非官方申赎）" if nt_mf_bn >= 0 else f"盘口主力净流 -¥{abs(nt_mf_bn)}B（二级市场口径，非官方申赎）"
    else:
        est_txt = "待核 (无官方日度持仓披露)"
    return {
        "currency": "RMB", "etf_count": len(rows), "etfs": rows,
        "national_team_card": {
            "tracked_proxies": ["510300 (沪深300)", "510500 (中证500)", "512100 (中证1000)", "588000 (科创50)"],
            "combined_turnover_bn_rmb": round(nt_turnover_bn, 2),
            "estimated_net_buy": est_txt,
            "methodology_note": "严格口径分离：二级市场盘口主力净流 ≠ 一级市场官方份额变化×NAV",
        },
    }



# ---------------------------------------------------------------------------
# MODULE 10: A-Share Dividend Strategy v2.2 EXP-034 v5
# 70% A/H dividend + 13% 518880 gold + 6% 513310 + 6% 159915 + 5% 511880 cash
# ---------------------------------------------------------------------------
def compute_ashare_dividend_v22(
    raw: Dict[str, Any],
    prev_ah_state: str = "NEUTRAL",
    as_of: Optional[str] = None,
) -> Dict[str, Any]:
    em, yahoo, ci = raw.get("eastmoney_etfs", {}), raw.get("yahoo", {}), raw.get("china_indicators", {})
    ah, cn10y, div_yield = ci.get("ah_premium"), ci.get("cn10y_pct"), ci.get("csi_div_yield_pct")
    div_yield_date = ci.get("csi_div_yield_date")
    snapshot_as_of = as_of
    if not snapshot_as_of:
        local = _shanghai_now(raw.get("fetched_at_utc"))
        snapshot_as_of = local.strftime("%Y-%m-%d") if local else None

    ah_pending = ah is None
    new_ah_state = prev_ah_state if prev_ah_state in ("NEUTRAL", "HK-tilt", "A-tilt") else "NEUTRAL"
    if ah is not None:
        if prev_ah_state == "NEUTRAL":
            if ah > 144.0:
                new_ah_state = "HK-tilt"
            elif ah < 126.0:
                new_ah_state = "A-tilt"
        elif prev_ah_state == "HK-tilt" and ah < 138.0:
            new_ah_state = "NEUTRAL"
        elif prev_ah_state == "A-tilt" and ah > 132.0:
            new_ah_state = "NEUTRAL"
    ah_premium_display = ah if ah is not None else "待核（沿用上期状态）"

    # 70.0% A/H Dividend Base (HK-tilt 65/35, A-tilt 35/65, NEUTRAL 50/50)
    if new_ah_state == "HK-tilt":
        base_split = {"513630": 22.75, "513920": 22.75, "512890": 12.25, "515080": 12.25}
    elif new_ah_state == "A-tilt":
        base_split = {"513630": 12.25, "513920": 12.25, "512890": 22.75, "515080": 22.75}
    else:
        base_split = {"513630": 17.50, "513920": 17.50, "512890": 17.50, "515080": 17.50}

    # 13.0% Gold ETF (518880) Core Anchor + dual 6% satellite legs (EXP-034 v5)
    tech_status = {}

    # 518880 Gold ETF (permanent 13% anchor, trend monitored)
    y_gold = yahoo.get("518880.SS")
    em_gold = em.get("518880") or {}
    gold_trend = _ma55_trend_state(y_gold)
    if gold_trend["ok"]:
        tech_status["518880"] = {
            "name": "华安黄金ETF (常驻避险锚)",
            "price": round(em_gold.get("price") or gold_trend["price"], 4),
            "ma55": gold_trend["ma55"],
            "below_ma55_3d": gold_trend["below_ma55_3d"],
            "iopv_premium_pct": None,
            "gate_note": "常驻13%（结合SB-03宏观压制分批落位）",
            "target_pct": 13.0,
        }
    else:
        tech_status["518880"] = {
            "name": "华安黄金ETF (常驻避险锚)",
            "price": em_gold.get("price"), "ma55": None, "below_ma55_3d": None,
            "iopv_premium_pct": None, "gate_note": "常驻13%（行情待核）", "target_pct": 13.0,
        }

    live_iopv_session = _live_ashare_iopv_session(raw)
    y_semi = yahoo.get("513310.SS")
    em_semi = em.get("513310") or {}
    semi_price = em_semi.get("price")
    semi_iopv = em_semi.get("iopv")
    iopv_prem = None
    if live_iopv_session and semi_price and semi_iopv and semi_iopv > 0:
        iopv_prem = round((semi_price / semi_iopv - 1.0) * 100.0, 2)
    semi_trend = _ma55_trend_state(y_semi)
    if not live_iopv_session or iopv_prem is None:
        gate_note = "IOPV待核（盘中核验）"
        prem_ok = False
        iopv_prem_out = None
    elif iopv_prem >= 2.5:
        gate_note = f"IOPV溢价 {iopv_prem:+.2f}% ≥2.5% 门控关闭"
        prem_ok = False
        iopv_prem_out = iopv_prem
    else:
        gate_note = f"IOPV溢价 {iopv_prem:+.2f}% (<2.5% 门控通过)"
        prem_ok = True
        iopv_prem_out = iopv_prem

    if semi_trend["ok"]:
        semi_active = (not semi_trend["below_ma55_3d"]) and prem_ok
        semi_target = 6.0 if semi_active else 0.0
        tech_status["513310"] = {
            "name": "中韩半导体ETF (6% 卫星 · MA55 + 盘中 IOPV<2.5%)",
            "price": round(semi_price or semi_trend["price"], 4),
            "ma55": semi_trend["ma55"],
            "below_ma55_3d": semi_trend["below_ma55_3d"],
            "iopv_premium_pct": iopv_prem_out,
            "gate_note": gate_note if semi_trend["ok"] else "IOPV待核（盘中核验）",
            "target_pct": semi_target,
            "leg": "A",
            "sleeve_pct": 6.0,
        }
        if not prem_ok:
            tech_status["513310"]["gate_note"] = gate_note
        elif semi_trend["below_ma55_3d"]:
            tech_status["513310"]["gate_note"] = f"{gate_note} · 连续三日<MA55 复位"
    else:
        tech_status["513310"] = {
            "name": "中韩半导体ETF (6% 卫星 · MA55 + 盘中 IOPV<2.5%)",
            "price": semi_price, "ma55": None, "below_ma55_3d": None,
            "iopv_premium_pct": iopv_prem_out,
            "gate_note": "IOPV待核（盘中核验）" if (not live_iopv_session or iopv_prem is None) else "MA55/价格待核",
            "target_pct": 0.0, "status": "待核", "leg": "A", "sleeve_pct": 6.0,
        }

    y_cyb = yahoo.get("159915.SZ")
    em_cyb = em.get("159915") or {}
    cyb_price = em_cyb.get("price")
    cyb_trend = _ma55_trend_state(y_cyb)
    if cyb_trend["ok"] and (cyb_price is not None or cyb_trend["price"] is not None) and cyb_trend["ma55"] is not None:
        cyb_active = not cyb_trend["below_ma55_3d"]
        cyb_target = 6.0 if cyb_active else 0.0
        tech_status["159915"] = {
            "name": "创业板ETF易方达 (6% 卫星 · 独立 MA55)",
            "price": round(cyb_price or cyb_trend["price"], 4),
            "ma55": cyb_trend["ma55"],
            "below_ma55_3d": cyb_trend["below_ma55_3d"],
            "iopv_premium_pct": None,
            "gate_note": "独立MA55通过" if cyb_active else "连续三日<MA55 复位至 511880",
            "target_pct": cyb_target,
            "leg": "B",
            "sleeve_pct": 6.0,
        }
    else:
        tech_status["159915"] = {
            "name": "创业板ETF易方达 (6% 卫星 · 独立 MA55)",
            "price": cyb_price, "ma55": None, "below_ma55_3d": None,
            "iopv_premium_pct": None, "gate_note": "价格/MA55待核（fail-closed 0%）",
            "target_pct": 0.0, "status": "待核", "leg": "B", "sleeve_pct": 6.0,
        }

    tech_active_pct = round(
        float(tech_status["513310"]["target_pct"]) + float(tech_status["159915"]["target_pct"]),
        2,
    )

    base_ma200 = {}
    for code, ysym in [("513630", "513630.SS"), ("513920", "513920.SS"), ("512890", "512890.SS"), ("515080", "515080.SS")]:
        y = yahoo.get(ysym)
        if y and len(y["records"]) >= 200:
            adj = [r["adj_close"] for r in y["records"]]
            ma200 = round(sum(adj[-200:]) / 200.0, 4)
            base_ma200[code] = {"price_qfq": round(adj[-1], 4), "ma200_qfq": ma200, "above_ma200": adj[-1] >= ma200}
        else:
            base_ma200[code] = {"price_qfq": em.get(code, {}).get("price"), "ma200_qfq": None, "above_ma200": None}

    div_age = _calendar_age_days(snapshot_as_of, div_yield_date)
    stale_after = 7
    div_stale = bool(ci.get("csi_div_yield_stale")) or (div_age is not None and div_age > stale_after) or div_yield is None
    if div_stale:
        spread_div_cn10 = None
        spread_copy = "待核（股息率已过期）"
    else:
        spread_div_cn10 = round(div_yield - cn10y, 2) if (div_yield is not None and cn10y is not None) else None
        yield_txt = _fmt_pct_or_pending(div_yield)
        date_txt = div_yield_date or "待核"
        if cn10y is None:
            spread_copy = f"000922 股息率 {yield_txt}（{date_txt}）· CN10Y 待核（利差待核）"
        elif spread_div_cn10 is None:
            spread_copy = f"000922 股息率 {yield_txt}（{date_txt}）· CN10Y {_fmt_pct_or_pending(cn10y, 4)} · 利差待核"
        else:
            spread_copy = (
                f"000922 股息率 {yield_txt}（{date_txt}）· CN10Y {_fmt_pct_or_pending(cn10y, 4)}"
                f" · 利差 {spread_div_cn10}%"
            )
    weights_4part = {
        "ah_dividend_base": 70.0,
        "gold_anchor_518880": 13.0,
        "satellite_513310": float(tech_status["513310"]["target_pct"]),
        "satellite_159915": float(tech_status["159915"]["target_pct"]),
        "tech_switch_active": tech_active_pct,
        "cash_and_511880_reset": round(5.0 + (12.0 - tech_active_pct), 2),
        # Compatibility alias for any downstream consumers
        "swing_parked_511880": 13.0,
    }
    w_sum = round(
        weights_4part["ah_dividend_base"]
        + weights_4part["gold_anchor_518880"]
        + weights_4part["tech_switch_active"]
        + weights_4part["cash_and_511880_reset"],
        2,
    )
    return {
        "ledger": "RMB_ASHARE_DIVIDEND_V2_2",
        "version": "v2.2",
        "currency": "RMB",
        "isolated": True,
        "ah_premium": ah,
        "ah_premium_display": ah_premium_display,
        "ah_premium_status": "待核（沿用上期状态）" if ah_pending else "OK",
        "ah_state": new_ah_state,
        "ah_state_inherited": ah_pending,
        "base_split_pct": base_split,
        "base_ma200_qfq": base_ma200,
        "tech_switch": tech_status,
        "csi_div_yield_pct": div_yield,
        "csi_div_yield_date": div_yield_date,
        "csi_div_yield_stale": div_stale,
        "csi_div_yield_source": ci.get("csi_div_yield_source"),
        "cn10y_pct": cn10y,
        "div_minus_cn10y_pct": spread_div_cn10,
        "dividend_spread_copy": spread_copy,
        "borrow_pool_6pct_active": False,
        "borrow_pool_note": (
            "v2.2 进阶结构（JoinQuant v5 / EXP-034 历史回测基准，非本环境实盘执行）："
            "70% A/H 红利底仓 + 13% 黄金(518880) + 双腿 12% 卫星"
            "(6% 513310.XSHG + 6% 159915.XSHE 独立 MA55 开关，3日<MA55各自复位，IOPV<2.5%门控仅限 513310) + "
            f"5% 日利(511880)；{spread_copy}。"
        ),
        "weights_4part": weights_4part,
        "weight_sum_pct": w_sum,
        "execution_profile": "JOINQUANT_V4_P0 (14:48 sell -> 14:50 buy -> 14:55 sweep 511880)",
        "active_research_baseline": {
            "exp_id": "EXP-034",
            "preset": "dual_6_6_hk_cyb",
            "script": "rmb_v22_dual_sat_joinquant_v5.py",
            "allocation": "6% 513310.XSHG + 6% 159915.XSHE (independent MA55 switches)",
            "status": "ACTIVE_RESEARCH_BASELINE",
            "supersedes": "EXP-024",
            "window_recent": "2024-01-01 ~ 2026-12-29",
            "recent_return_pct": 59.63,
            "recent_cagr_pct": 17.50,
            "recent_sharpe": 1.067,
            "recent_max_dd_pct": 11.91,
            "recent_calmar": 1.47,
            "window_full": "2018-12-31 ~ 2026-12-29",
            "full_return_pct": 159.21,
            "full_cagr_pct": 13.07,
            "full_sharpe": 0.752,
            "full_max_dd_pct": 12.07,
            "full_calmar": 1.08,
        },
        "joinquant_v4_baseline": {
            "exp_id": "EXP-024",
            "script": "rmb_v22_joinquant_v4.py",
            "window": "2018-12-31 -> 2026-12-23",
            "total_return_pct": 162.21,
            "cagr_pct": 13.26,
            "excess_return_pct": 100.90,
            "benchmark_000300_pct": 30.52,
            "alpha": 0.095,
            "beta": 0.430,
            "sharpe": 0.765,
            "sortino": 0.984,
            "win_rate_pct": 84.0,
            "wins": 68,
            "losses": 13,
            "profit_loss_ratio": 13.499,
            "max_dd_pct": 14.24,
            "info_ratio": 0.695,
            "vol_pct": 12.1,
            "vs_v3_return_delta_pp": 3.49,
            "vs_v3_sharpe_delta": 0.015,
            "vs_v3_maxdd_delta_pp": -0.05,
        },
    }
