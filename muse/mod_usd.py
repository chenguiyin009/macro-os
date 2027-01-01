"""USD portfolio v2.0 observation ledger. Locked weights stay in this module."""
import json
import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional



# ---------------------------------------------------------------------------
# MODULE 8: USD Portfolio v2.0 Pyramid
# ---------------------------------------------------------------------------
def compute_usd_portfolio_v2(raw: Dict[str, Any], desk: Dict[str, Any]) -> Dict[str, Any]:
    yahoo = raw.get("yahoo", {})
    qqqm, voo, rsp, bil = yahoo.get("QQQM"), yahoo.get("VOO"), yahoo.get("RSP"), yahoo.get("BIL")

    if desk["hardVeto"] or (desk["stance"] == "risk_off" and desk["mode"] == "defend"):
        gate_a, mult = "BEAR", 0.0
    elif desk["mode"] == "谨慎":
        gate_a, mult = "WARN", 0.5
    elif desk["stance"] == "risk_on":
        gate_a, mult = "OFF (OPEN)", 1.0
    else:
        gate_a, mult = "FAIL-CLOSED", 0.0

    qqqm_px = qqqm["price"] if qqqm else None
    qqqm_52h = qqqm["w52_high"] if qqqm else None
    qqqm_dd = round((qqqm_52h - qqqm_px) / qqqm_52h * 100.0, 2) if (qqqm_px and qqqm_52h) else None

    tiers = []
    for i, dd in enumerate([0, 5, 10, 15, 20, 25, 30]):
        trig_px = round(qqqm_52h * (1 - dd / 100.0), 2) if qqqm_52h else None
        dist_to_trig = round((qqqm_px - trig_px) / trig_px * 100.0, 2) if (qqqm_px and trig_px) else None
        tiers.append({
            "tier": f"T{i}", "dd_pct": dd, "trigger_price": trig_px, "dist_pct": dist_to_trig,
            "near_trigger_le_2_5": (dist_to_trig is not None and 0 < dist_to_trig <= 2.5),
            "active": (qqqm_dd is not None and qqqm_dd >= dd),
            "qqqm_step_pct": round(1.5 * mult, 2), "voo_rsp_step_pct": round(0.5 * mult, 2),
        })

    if gate_a in ("BEAR", "FAIL-CLOSED"):
        target_weights = {"QQQM": 20.0, "VOO_RSP": 10.0, "MOMENTUM": 10.0, "BIL": 60.0}
    elif gate_a == "WARN":
        target_weights = {"QQQM": 27.5, "VOO_RSP": 12.5, "MOMENTUM": 15.0, "BIL": 45.0}
    else:
        target_weights = {"QQQM": 35.0, "VOO_RSP": 15.0, "MOMENTUM": 20.0, "BIL": 30.0}

    # EXP-013 active USD_LEDGER_ONLY Rate-of-Change Gate A (20D ΔTNX <= +25bp, 20D ΔMOVE <= 0, SPY >= MA200)
    tnx_obj, move_obj, spy_obj = yahoo.get("^TNX"), yahoo.get("^MOVE"), yahoo.get("SPY")
    def _closes(obj):
        return [float(r["close"]) for r in obj.get("records", []) if isinstance(r, dict) and r.get("close") is not None] if isinstance(obj, dict) else []
    tnx_cl, move_cl, spy_cl = _closes(tnx_obj), _closes(move_obj), _closes(spy_obj)
    if len(tnx_cl) >= 21 and len(move_cl) >= 21 and len(spy_cl) >= 200:
        d_tnx_20d_bp = round((tnx_cl[-1] - tnx_cl[-21]) * 100.0, 1)
        d_move_20d = round(move_cl[-1] - move_cl[-21], 2)
        spy_ma200 = sum(spy_cl[-200:]) / 200.0
        d_tnx_ok = d_tnx_20d_bp <= 25.0
        d_move_ok = d_move_20d <= 0.0
        spy_trend_ok = spy_cl[-1] >= spy_ma200
        exp013_score = int(d_tnx_ok) + int(d_move_ok) + int(spy_trend_ok)
        exp013_mult = {0: 0.0, 1: 0.25, 2: 0.50, 3: 1.0}[exp013_score]
        if desk.get("hardVeto"):
            exp013_mult = 0.0
            exp013_label = "HARD_VETO_OVERRIDE"
        else:
            exp013_label = {0: "BEAR (0.0)", 1: "PROBE (0.25)", 2: "WARN (0.50)", 3: "OPEN (1.0)"}[exp013_score]
        exp013_eq_pct = round(40.0 + 45.0 * exp013_mult, 2)
        exp013_bil_pct = round(100.0 - exp013_eq_pct, 2)
        exp013_weights = {
            "QQQM": round(exp013_eq_pct * 0.50, 2),
            "VOO_RSP": round(exp013_eq_pct * 0.25, 2),
            "MOMENTUM": round(exp013_eq_pct - round(exp013_eq_pct * 0.50, 2) - round(exp013_eq_pct * 0.25, 2), 2),
            "BIL": exp013_bil_pct,
        }
        exp013_gate_a = {
            "id": "EXP-013",
            "scope": "USD_LEDGER_ONLY",
            "override_hard_veto": False,
            "status": "ACTIVE",
            "label": exp013_label,
            "score": exp013_score,
            "multiplier": exp013_mult,
            "tnx_latest": round(tnx_cl[-1], 3),
            "d_tnx_20d_bp": d_tnx_20d_bp,
            "d_tnx_ok": d_tnx_ok,
            "move_latest": round(move_cl[-1], 2),
            "d_move_20d": d_move_20d,
            "d_move_ok": d_move_ok,
            "spy_latest": round(spy_cl[-1], 2),
            "spy_ma200": round(spy_ma200, 2),
            "spy_trend_ok": spy_trend_ok,
            "target_weights": exp013_weights,
            "weight_sum_pct": round(sum(exp013_weights.values()), 2),
            "turnover_caveat": "OOS 年换手 ~901.7%/yr；无防抖快速响应 20D 拐点",
        }
    else:
        exp013_gate_a = {
            "id": "EXP-013",
            "scope": "USD_LEDGER_ONLY",
            "override_hard_veto": False,
            "status": "GRAY_PENDING",
            "label": "待核 (样本不足)",
            "score": None,
            "multiplier": 0.0,
            "target_weights": None,
            "turnover_caveat": "缺 ^TNX/^MOVE/SPY 足够历史序列，fail-closed",
        }

    # EXP-019 / NY Fed SR 1130 CRE Extend-and-Pretend Maturity-Wall Proxy (USD_LEDGER_ONLY, read-only)
    spy_ret_20d = round((spy_cl[-1] / spy_cl[-21] - 1.0) * 100.0, 2) if len(spy_cl) >= 21 and spy_cl[-21] else None
    cre_proxies = {}
    stress_count = 0
    missing_proxies = []
    for sym, desc in (("KRE", "区域银行 (CRE/C&I 资本与展期暴露)"), ("VNQ", "美国 REITs (困境 CRE 关联)"), ("CMBS", "商业抵押支持证券 (表外定价)")):
        cl = _closes(yahoo.get(sym))
        if len(cl) >= 200 and cl[-21] and cl[-1]:
            px = round(cl[-1], 2)
            ma200 = round(sum(cl[-200:]) / 200.0, 2)
            ret_20d = round((cl[-1] / cl[-21] - 1.0) * 100.0, 2)
            rel_spy_20d_pp = round(ret_20d - spy_ret_20d, 2) if spy_ret_20d is not None else None
            below_ma200 = px < ma200
            lagging_spy = (rel_spy_20d_pp is not None and rel_spy_20d_pp < -3.0)
            stressed = below_ma200 or lagging_spy
            if stressed:
                stress_count += 1
            cre_proxies[sym] = {
                "desc": desc,
                "close": px,
                "ma200": ma200,
                "below_ma200": below_ma200,
                "ret_20d_pct": ret_20d,
                "rel_spy_20d_pp": rel_spy_20d_pp,
                "stressed": stressed,
                "bars": len(cl),
            }
        else:
            missing_proxies.append(sym)
            cre_proxies[sym] = {"desc": desc, "status": "GRAY_PENDING", "bars": len(cl)}

    if missing_proxies:
        cre_status = "GRAY_PENDING"
        cre_label = f"待核 (缺/不足200日: {','.join(missing_proxies)})"
    elif stress_count >= 2:
        cre_status = "STRESS"
        cre_label = f"橙/红灯 STRESS ({stress_count}/3 承压：展期风险向表外定价扩散)"
    elif stress_count == 1:
        cre_status = "WATCH"
        cre_label = f"黄灯 WATCH (1/3 承压)"
    else:
        cre_status = "NORMAL"
        cre_label = "绿灯 NORMAL (0/3 承压)"

    cre_extend_pretend_proxy = {
        "id": "EXP-019",
        "source": "NY Fed Staff Report 1130 (Crosignani & Prazad, Oct 2024 / rev. Jun 2026, doi:10.59576/sr1130)",
        "scope": "USD_LEDGER_ONLY",
        "mode": "READ_ONLY_EARLY_WARNING",
        "override_hard_veto": False,
        "status": cre_status,
        "label": cre_label,
        "stress_score": stress_count if not missing_proxies else None,
        "stress_rule": "below_ma200 OR rel_spy_20d_pp < -3.0pp",
        "spy_ret_20d_pct": spy_ret_20d,
        "proxies": cre_proxies,
        "blind_spot": "SR 1130 仅证明银行表内展期保资本与 C&I 挤出，不直接决定长端美债涨跌；需结合 SOFR-IORB、10Y/30Y 拍卖尾部与 HYG/LQD 验证。",
    }

    # SCHD standalone defensive dividend monitor (USD_LEDGER_ONLY, read-only; does not alter 100% 4-part target weights)
    schd_obj = yahoo.get("SCHD")
    schd_cl = _closes(schd_obj)
    if schd_obj and len(schd_cl) >= 200 and schd_cl[-21] and schd_cl[-1]:
        schd_px = round(float(schd_obj.get("price") or schd_cl[-1]), 2)
        schd_52h = round(float(schd_obj.get("w52_high") or max(schd_cl[-252:])), 2)
        schd_dd = round((schd_52h - schd_px) / schd_52h * 100.0, 2) if schd_52h else None
        schd_ma50 = round(sum(schd_cl[-50:]) / 50.0, 2)
        schd_ma200 = round(sum(schd_cl[-200:]) / 200.0, 2)
        schd_ret_20d = round((schd_cl[-1] / schd_cl[-21] - 1.0) * 100.0, 2)
        schd_rel_spy = round(schd_ret_20d - spy_ret_20d, 2) if spy_ret_20d is not None else None
        below_50 = schd_px < schd_ma50
        below_200 = schd_px < schd_ma200
        if below_200:
            schd_status, schd_label = "CAUTION", "警戒 (< MA200)"
        elif below_50 or (schd_rel_spy is not None and schd_rel_spy < -3.0):
            schd_status, schd_label = "WATCH", "观察 (< MA50 或跑输SPY>3pp)"
        else:
            schd_status, schd_label = "INTACT", "稳健 (>= MA50 & MA200)"
        schd_monitor = {
            "symbol": "SCHD",
            "bucket": "STANDALONE_DEFENSIVE_DIVIDEND",
            "scope": "USD_LEDGER_ONLY",
            "mode": "READ_ONLY_MONITOR",
            "override_hard_veto": False,
            "included_in_100pct_target": False,
            "status": schd_status,
            "label": schd_label,
            "price": schd_px,
            "w52_high": schd_52h,
            "drawdown_pct": schd_dd,
            "ma50": schd_ma50,
            "ma200": schd_ma200,
            "below_ma50": below_50,
            "below_ma200": below_200,
            "ret_20d_pct": schd_ret_20d,
            "rel_spy_20d_pp": schd_rel_spy,
            "bars": len(schd_cl),
        }
    else:
        schd_monitor = {
            "symbol": "SCHD",
            "bucket": "STANDALONE_DEFENSIVE_DIVIDEND",
            "scope": "USD_LEDGER_ONLY",
            "mode": "READ_ONLY_MONITOR",
            "override_hard_veto": False,
            "included_in_100pct_target": False,
            "status": "GRAY_PENDING",
            "label": f"待核 (bars={len(schd_cl)})",
            "bars": len(schd_cl),
        }

    static_holdings = {"QQQM": 25.0, "VOO_RSP": 12.0, "MOMENTUM": 13.0, "BIL": 50.0}
    diff = {k: round(target_weights[k] - static_holdings[k], 2) for k in target_weights}

    return {
        "ledger": "USD_PORTFOLIO_V2_0", "currency": "USD", "isolated": True,
        "gate_a": gate_a, "multiplier": mult,
        "exp013_gate_a": exp013_gate_a,
        "cre_extend_pretend_proxy": cre_extend_pretend_proxy,
        "schd_monitor": schd_monitor,
        "qqqm_price": round(qqqm_px, 2) if qqqm_px else None,
        "qqqm_52w_high": round(qqqm_52h, 2) if qqqm_52h else None,
        "qqqm_drawdown_pct": qqqm_dd,
        "recovery_99_price": round(qqqm_52h * 0.99, 2) if qqqm_52h else None,
        "voo_price": round(voo["price"], 2) if voo else None,
        "rsp_price": round(rsp["price"], 2) if rsp else None,
        "bil_price": round(bil["price"], 2) if bil else None,
        "target_weights": target_weights, "weight_sum_pct": round(sum(target_weights.values()), 4),
        "static_holdings": static_holdings, "holdings_diff": diff, "tiers": tiers,
    }
