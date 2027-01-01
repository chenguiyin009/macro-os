"""FX and bank-desk preceding overlay. Read-only; never overrides cap or hardVeto."""
import json
import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from mod_common import _median, _pct, _rolling_corr_beta, _sma



# ---------------------------------------------------------------------------
# OVERLAY: FX & Bank-Desk Preceding Verification Layer (v1.0, Strictly Read-Only)
# ---------------------------------------------------------------------------
def _forward_liquidity_calendar_14d(today_str: str) -> Dict[str, Any]:
    """Scan T+0 to T+14 known institutional liquidity calendar windows."""
    d0 = datetime.strptime(today_str[:10], "%Y-%m-%d").date()
    events = []
    score = 0.0

    # 1. GSE 15th-25th cash return window (check overlap with [d0, d0+14])
    gse_days = []
    for k in range(15):
        dk = d0 + timedelta(days=k)
        if 15 <= dk.day <= 25:
            gse_days.append(dk)
    if gse_days:
        active_now = (15 <= d0.day <= 25)
        events.append({
            "window": "GSE 15-25日资金回流窗",
            "range": f"{gse_days[0].strftime('%m-%d')} → {gse_days[-1].strftime('%m-%d')}",
            "status": "ACTIVE" if active_now else f"T+{(gse_days[0] - d0).days}",
            "bias": "EASING",
            "note": "房利美/房地美本息资金回流货币市场，阶段性缓解回购压力",
        })
        score += 1.0

    # 2. Corporate Tax Dates (Mar 15, Apr 15, Jun 15, Sep 15, Dec 15 +/- 1d)
    tax_months = {3, 4, 6, 9, 12}
    tax_hits = []
    for k in range(15):
        dk = d0 + timedelta(days=k)
        if dk.month in tax_months and dk.day in (15, 16):
            tax_hits.append(dk)
    if tax_hits:
        events.append({
            "window": "美国企业税缴款抽水窗",
            "range": f"{tax_hits[0].strftime('%m-%d')} → {tax_hits[-1].strftime('%m-%d')}",
            "status": "ACTIVE" if tax_hits[0] == d0 else f"T+{(tax_hits[0] - d0).days}",
            "bias": "TIGHTENING",
            "note": "企业税集中入库推升 TGA，抽离银行准备金（非1:1）",
        })
        score -= 1.0

    # 3. Quarter-End / Year-End G-SIB Balance-Sheet Window (last 6 calendar days of Mar/Jun/Sep/Dec)
    gsib_days = []
    for k in range(15):
        dk = d0 + timedelta(days=k)
        if dk.month in (3, 6, 9, 12) and dk.day >= 26:
            gsib_days.append(dk)
    if gsib_days:
        is_year_end = any(d.month == 12 for d in gsib_days)
        events.append({
            "window": "年末 G-SIB 缩表窗口" if is_year_end else "季末 G-SIB 缩表窗口",
            "range": f"{gsib_days[0].strftime('%m-%d')} → {gsib_days[-1].strftime('%m-%d')}",
            "status": "ACTIVE" if gsib_days[0] == d0 else f"T+{(gsib_days[0] - d0).days}",
            "bias": "TIGHTENING",
            "note": "大型银行年末/季末控制资产负债表规模，回购利差与美元融资易阶段性走紧",
        })
        score -= (1.5 if is_year_end else 1.0)

    # 4. Non-quarter-end month-end settlement (last 2 days of other months)
    if not gsib_days:
        me_days = []
        for k in range(15):
            dk = d0 + timedelta(days=k)
            nxt = dk + timedelta(days=1)
            if nxt.month != dk.month or (dk + timedelta(days=2)).month != dk.month:
                me_days.append(dk)
        if me_days:
            events.append({
                "window": "月末结算微紧窗口",
                "range": f"{me_days[0].strftime('%m-%d')} → {me_days[-1].strftime('%m-%d')}",
                "status": "ACTIVE" if me_days[0] == d0 else f"T+{(me_days[0] - d0).days}",
                "bias": "TIGHTENING",
                "note": "常规月末美债交割与账面微调",
            })
            score -= 0.5

    biases = {e["bias"] for e in events}
    if "EASING" in biases and "TIGHTENING" in biases:
        net_bias = "MIXED_TWO_WAY"
        net_label = "先松后紧 / 双向博弈"
    elif score >= 0.5:
        net_bias = "EASING"
        net_label = "偏松（前瞻宽松窗）"
    elif score <= -0.5:
        net_bias = "TIGHTENING"
        net_label = "偏紧（前瞻抽水/缩表窗）"
    else:
        net_bias = "NEUTRAL"
        net_label = "中性常规窗"

    return {
        "horizon_days": 14,
        "as_of": today_str[:10],
        "net_forward_bias": net_bias,
        "net_forward_label": net_label,
        "events": events,
    }



def compute_fx_bank_desk_overlay(
    raw: Dict[str, Any],
    desk: Dict[str, Any],
    liq: Dict[str, Any],
    today_str: str = "2026-12-17",
) -> Dict[str, Any]:
    """
    FX & Bank-Desk Preceding Verification Layer v1.1 (Strictly Read-Only).
    Upgrades over v1.0 (Macrosynergy empirical takeaways):
      U1. 5D rolling median FX smoothing + single-day spike filter
      U2. 60D FX-SPY rolling correlation & beta risk-sentiment contamination meter
      U3. Explicit non-negative theory-sign locks & USD-only cross-market scope
    NEVER overrides desk_data.composite_cap or hardVeto.
    """
    y = raw.get("yahoo") or {}
    fr = raw.get("fred") or {}

    def _y_closes(sym: str) -> List[float]:
        obj = y.get(sym) or {}
        pts = obj.get("records") or obj.get("closes") or obj.get("series") or []
        out = []
        for c in pts:
            if isinstance(c, dict) and c.get("close") is not None:
                out.append(float(c["close"]))
            elif isinstance(c, (list, tuple)) and len(c) >= 2 and c[1] is not None:
                out.append(float(c[1]))
            elif isinstance(c, (int, float)):
                out.append(float(c))
        return out

    def _y_stats(sym: str) -> Dict[str, Optional[Any]]:
        cs = _y_closes(sym)
        if not cs:
            return {
                "last": None, "ret_5d_pct": None, "med5_now": None, "med5_prev": None,
                "med5_ret_pct": None, "ma20": None, "vs_ma20_pct": None, "spike_filtered": False,
            }
        last = round(cs[-1], 4)
        ret5 = _pct(cs[-1], cs[-6]) if len(cs) >= 6 else None
        med5_now = round(_median(cs[-5:]), 4) if len(cs) >= 5 else last
        med5_prev = round(_median(cs[-10:-5]), 4) if len(cs) >= 10 else None
        med5_ret = _pct(med5_now, med5_prev) if (med5_now is not None and med5_prev is not None) else ret5
        ma20 = _sma(cs, 20)
        vs20 = _pct(med5_now, ma20) if (med5_now is not None and ma20) else None
        spike = False
        if ret5 is not None and med5_ret is not None:
            if (ret5 * med5_ret < 0 and abs(ret5 - med5_ret) >= 0.25) or abs(ret5 - med5_ret) >= 0.50:
                spike = True
        return {
            "last": last,
            "ret_5d_pct": ret5,
            "med5_now": med5_now,
            "med5_prev": med5_prev,
            "med5_ret_pct": med5_ret,
            "ma20": ma20,
            "vs_ma20_pct": vs20,
            "spike_filtered": spike,
        }

    def _fred_stats(sid: str) -> Dict[str, Optional[Any]]:
        obj = fr.get(sid)
        if not obj:
            return {"last": None, "date": None, "delta_5d_bp": None}
        if isinstance(obj, dict):
            pts = obj.get("series") or obj.get("history") or obj.get("points") or []
            vals = []
            for p in pts:
                if isinstance(p, dict) and p.get("value") is not None:
                    vals.append((p.get("date"), float(p["value"])))
                elif isinstance(p, (list, tuple)) and len(p) == 2 and p[1] not in (None, "."):
                    vals.append((p[0], float(p[1])))
            if not vals and obj.get("latest_val") is not None:
                vals = [(obj.get("latest_date"), float(obj["latest_val"]))]
        else:
            vals = [(r[0], float(r[1])) for r in obj if len(r) == 2 and r[1] not in (None, ".")]
        if not vals:
            return {"last": None, "date": None, "delta_5d_bp": None}
        last_d, last_v = vals[-1]
        d5_bp = round((last_v - vals[-6][1]) * 100.0, 1) if len(vals) >= 6 else None
        return {"last": round(last_v, 3), "date": last_d, "delta_5d_bp": d5_bp}

    dxy = _y_stats("DX-Y.NYB")
    eur = _y_stats("EURUSD=X")
    jpy = _y_stats("JPY=X")
    spy = _y_stats("SPY")
    qqqm = _y_stats("QQQM")

    dgs10 = _fred_stats("DGS10")
    dgs2 = _fred_stats("DGS2")
    dfii10 = _fred_stats("DFII10")

    fp = liq.get("funding_progression") or []
    sofr_minus_iorb_bp = fp[-1].get("sofr_minus_iorb_bp") if fp else None
    curve_2s10s_bp = round((dgs10["last"] - dgs2["last"]) * 100.0, 1) if (dgs10["last"] is not None and dgs2["last"] is not None) else None

    # U2: 60D FX-SPY Rolling Correlation & Beta
    dxy_cb = _rolling_corr_beta(y, "DX-Y.NYB", "SPY", 60)
    jpy_cb = _rolling_corr_beta(y, "JPY=X", "SPY", 60)
    eur_cb = _rolling_corr_beta(y, "EURUSD=X", "SPY", 60)
    dxy_corr = dxy_cb["corr_60d"]
    if dxy_corr is None:
        contam_level = "PENDING"
        contam_label = "待核（样本不足）"
    elif abs(dxy_corr) >= 0.55:
        contam_level = "HIGH_RISK_BETA_CONTAMINATION"
        contam_label = "高 Beta 混淆（汇率与股市风险情绪高度绑定）"
    elif abs(dxy_corr) >= 0.30:
        contam_level = "MODERATE_COUPLING"
        contam_label = "中度联动（需结合 SOFR−IORB 交叉核验）"
    else:
        contam_level = "INDEPENDENT_FX_SIGNAL"
        contam_label = "独立汇率信号（风险情绪污染低）"

    fx_equity_beta = {
        "window_days": 60,
        "dxy_spy_corr_60d": dxy_cb["corr_60d"],
        "dxy_spy_beta_60d": dxy_cb["beta_60d"],
        "usdjpy_spy_corr_60d": jpy_cb["corr_60d"],
        "eurusd_spy_corr_60d": eur_cb["corr_60d"],
        "obs": dxy_cb["obs"],
        "contamination_level": contam_level,
        "contamination_label": contam_label,
    }

    # U3: Explicit Theory-Sign Locks & Cross-Market Decoupling Governance
    governance = {
        "cross_market_scope": "USD_LEDGER_ONLY",
        "cross_market_note": "仅作用于 USD 账本观察；与 RMB/A-H 红利 v2.2 物理隔离，不将发达市场宏观-股指映射外推至新兴/A股",
        "theory_sign_locks": {
            "DXY_to_USD_liquidity": -1,
            "SOFR_IORB_to_USD_liquidity": -1,
            "DFII10_to_equity_valuation": -1,
        },
        "sign_lock_note": "强制理论符号锁定（非负经济先验），禁止黑盒反向拟合",
    }

    cal = _forward_liquidity_calendar_14d(today_str)

    missing = []
    if dxy["last"] is None or dxy["med5_ret_pct"] is None:
        missing.append("DXY")
    if dgs10["last"] is None or dgs10["delta_5d_bp"] is None:
        missing.append("DGS10")
    if spy["ret_5d_pct"] is None:
        missing.append("SPY_5D")
    if sofr_minus_iorb_bp is None:
        missing.append("SOFR_IORB")

    unobservable = {
        "fx_forward_hedging": "灰灯 / 免费源不可直接观测（定性校验：债跌时需警惕机构平仓美元空头对冲盘引发的名义美元敞口错配）",
        "xccy_basis_3m": "灰灯 / 需付费终端（当前以 SOFR−IORB + G3 5D中位数汇率共振作为免费先行代理层）",
    }

    if missing:
        return {
            "version": "v1.1",
            "role": "READ_ONLY_PRECEDING_ANNOTATION",
            "override_cap": False,
            "override_hard_veto": False,
            "state": "GRAY_PENDING",
            "label": "灰灯·数据待核",
            "r0_fail_closed": True,
            "beta_caution": False,
            "missing_fields": missing,
            "headline": f"缺失核心先行字段 ({', '.join(missing)})，按 Fail-Closed 挂起，维持原 desk_data 防守框架。",
            "fx_lead": {"state": "PENDING", "dxy": dxy, "eurusd": eur, "usdjpy": jpy},
            "fx_equity_beta": fx_equity_beta,
            "rates_curve": {"dgs10": dgs10, "dgs2": dgs2, "dfii10": dfii10, "curve_2s10s_bp": curve_2s10s_bp, "yield_driver": "PENDING"},
            "equities": {"spy": spy, "qqqm": qqqm},
            "funding": {"sofr_minus_iorb_bp": sofr_minus_iorb_bp},
            "forward_calendar": cal,
            "governance": governance,
            "unobservable_plumbing": unobservable,
        }

    # U1: FX Lead uses 5D median smoothed change (anti-spike)
    dxy_m5 = dxy["med5_ret_pct"]
    dxy_weak = (dxy_m5 <= -0.35) or (dxy["vs_ma20_pct"] is not None and dxy["vs_ma20_pct"] < -0.25 and dxy_m5 <= 0.0)
    dxy_strong = (dxy_m5 >= 0.35) or (dxy["vs_ma20_pct"] is not None and dxy["vs_ma20_pct"] > 0.25 and dxy_m5 >= 0.0)
    if dxy_weak:
        fx_lead_state = "USD_WEAKENING"
        fx_lead_label = "美元转弱（5D中位数放行）"
    elif dxy_strong:
        fx_lead_state = "USD_STRENGTHENING"
        fx_lead_label = "美元走强（5D中位数压制）"
    else:
        fx_lead_state = "USD_RANGE"
        fx_lead_label = "美元高位震荡（5D中位数中性）"

    g3_confirmed = "待核"
    if eur["med5_ret_pct"] is not None and jpy["med5_ret_pct"] is not None:
        if eur["med5_ret_pct"] < 0 and jpy["med5_ret_pct"] > 0:
            g3_confirmed = "G3 中位数共振走强 (EUR↓ / JPY↓)"
        elif eur["med5_ret_pct"] > 0 and jpy["med5_ret_pct"] < 0:
            g3_confirmed = "G3 中位数共振转弱 (EUR↑ / JPY↑)"
        else:
            g3_confirmed = "G3 中位数分化 (单币种扰动)"

    # Yield driver decomposition
    d2_bp = dgs2["delta_5d_bp"]
    d10_bp = dgs10["delta_5d_bp"]
    dfii_bp = dfii10["delta_5d_bp"]
    if d2_bp is not None and d2_bp <= -3.0 and d10_bp >= 0.0:
        yield_driver = "FRONT_END_EASING_STEEPEN"
        yield_driver_cn = "短端下行牛陡（交易未来降息）"
    elif d2_bp is not None and d2_bp >= 3.0:
        yield_driver = "HAWKISH_REPRICING"
        yield_driver_cn = "短端鹰派重定价"
    elif d10_bp >= 3.0 and (d2_bp is None or abs(d2_bp) < 3.0):
        yield_driver = "TERM_PREMIUM_SUPPLY"
        yield_driver_cn = "长端供给/期限溢价走阔"
    elif d10_bp <= -3.0:
        yield_driver = "DURATION_RALLY"
        yield_driver_cn = "长债走强/避险压低利率"
    else:
        yield_driver = "FLAT"
        yield_driver_cn = "利率曲线窄幅震荡"

    equity_up = spy["ret_5d_pct"] >= 0.30
    equity_down = spy["ret_5d_pct"] <= -0.30
    bond_selloff = (d10_bp >= 3.0) or (dgs10["last"] >= 4.50 and d10_bp >= 0.0)
    front_end_easing = (d2_bp is not None and d2_bp <= -3.0)
    funding_tight = sofr_minus_iorb_bp > 0
    funding_loose = sofr_minus_iorb_bp <= 0
    beta_caution = False

    if dfii_bp is not None and dfii_bp <= -3.0 and fx_lead_state == "USD_WEAKENING" and funding_loose:
        state, label = "TRUE_EASING", "共振宽松"
        headline = f"实际利率下行({dfii_bp:+.1f}bp) + 美元5D中位数转弱(DXY {dxy['last']:.2f} / Med5 {dxy_m5:+.2f}%) + SOFR−IORB {sofr_minus_iorb_bp:+d}bp，三方共振转松。"
    elif equity_up and bond_selloff and fx_lead_state == "USD_WEAKENING" and (front_end_easing or cal["net_forward_bias"] == "EASING"):
        state, label = "FORWARD_LIQUIDITY_BID", "抢跑扩表"
        beta_caution = (contam_level == "HIGH_RISK_BETA_CONTAMINATION")
        caution_txt = "【高Beta混淆警示：DXY下跌可能部分源于股市情绪联动】" if beta_caution else ""
        headline = f"债跌股涨(SPY 5D {spy['ret_5d_pct']:+.2f}%)且 DXY 5D中位数转弱({dxy_m5:+.2f}%)，银行体系在提前交易未来资金放松{caution_txt}（仅作注解，不突破 cap={desk.get('composite_cap')}）。"
    elif equity_up and (fx_lead_state == "USD_STRENGTHENING" or (dxy["last"] >= 105.0 and funding_tight)):
        state, label = "UNCONFIRMED_RALLY", "假反弹·汇率未确认"
        headline = f"SPY 5D {spy['ret_5d_pct']:+.2f}% 走高，但 DXY 5D中位数仍强({dxy['last']:.2f} / Med5 {dxy_m5:+.2f}%)且 SOFR−IORB {sofr_minus_iorb_bp:+d}bp 偏紧，汇率未确认宽松。"
    elif equity_down and (fx_lead_state == "USD_STRENGTHENING" or funding_tight):
        state, label = "BALANCE_SHEET_CONTRACTION", "缩表防御"
        headline = f"股跌(SPY 5D {spy['ret_5d_pct']:+.2f}%) + 美元5D中位数/融资偏紧(DXY {dxy['last']:.2f} [Med5 {dxy_m5:+.2f}%] · SOFR−IORB {sofr_minus_iorb_bp:+d}bp · 60D相关性 {dxy_corr})，强化 defend。"
    else:
        state, label = "MIXED_TRANSITION", "观望过渡"
        headline = f"跨市场信号分化（SPY 5D {spy['ret_5d_pct']:+.2f}% · DXY {dxy['last']:.2f} [Med5 {dxy_m5:+.2f}%] · SOFR−IORB {sofr_minus_iorb_bp:+d}bp · 前瞻日历 {cal['net_forward_label']}），按原 desk_data 观察等待。"

    return {
        "version": "v1.1",
        "role": "READ_ONLY_PRECEDING_ANNOTATION",
        "override_cap": False,
        "override_hard_veto": False,
        "state": state,
        "label": label,
        "r0_fail_closed": False,
        "beta_caution": beta_caution,
        "missing_fields": [],
        "headline": headline,
        "fx_lead": {
            "state": fx_lead_state,
            "label": fx_lead_label,
            "g3_confirmation": g3_confirmed,
            "dxy": dxy,
            "eurusd": eur,
            "usdjpy": jpy,
        },
        "fx_equity_beta": fx_equity_beta,
        "rates_curve": {
            "dgs10": dgs10,
            "dgs2": dgs2,
            "dfii10": dfii10,
            "curve_2s10s_bp": curve_2s10s_bp,
            "yield_driver": yield_driver,
            "yield_driver_cn": yield_driver_cn,
            "bond_selloff": bond_selloff,
        },
        "equities": {"spy": spy, "qqqm": qqqm, "equity_up": equity_up, "equity_down": equity_down},
        "funding": {"sofr_minus_iorb_bp": sofr_minus_iorb_bp, "funding_tight": funding_tight},
        "forward_calendar": cal,
        "governance": governance,
        "unobservable_plumbing": unobservable,
    }
