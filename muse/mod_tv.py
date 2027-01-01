"""TradingView superboards: Gmail SB-01..05 plus synthesized SB-06..10."""
import json
import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from mod_common import _as_float

SYNTH_STATUS = "SYNTHESIZED"
SYNTH_STATUS_LABEL = "SYNTHESIZED / 合成板"


def _synthesized_board(board: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(board)
    out["status"] = SYNTH_STATUS
    out["status_label"] = SYNTH_STATUS_LABEL
    out["synthesized"] = True
    out["source_status"] = "UNCONFIGURED"
    return out



# ---------------------------------------------------------------------------
# MODULE 6: TradingView Superboards (SB-01..05 Gmail + SB-03 Macro Layer + SB-06..10 Live Synth)
# ---------------------------------------------------------------------------
def compute_tv_superboards(
    raw: Dict[str, Any],
    tv_boards: Dict[str, Any],
    desk: Dict[str, Any],
    liq: Dict[str, Any],
    btc: Dict[str, Any],
) -> Dict[str, Any]:
    out = json.loads(json.dumps(tv_boards))
    yahoo = raw.get("yahoo", {})
    fred = raw.get("fred", {})
    deriv = raw.get("btc_derivatives") or {}
    now_utc = raw.get("fetched_at_utc", "")

    def _y_last(sym: str) -> Optional[float]:
        y = yahoo.get(sym)
        return round(float(y["price"]), 2) if (y and y.get("price") is not None) else None

    def _y_ret(sym: str, n: int = 20) -> Optional[float]:
        y = yahoo.get(sym) or {}
        recs = y.get("records") or []
        c = [r["close"] for r in recs if r.get("close") is not None]
        if len(c) <= n:
            return None
        return round((c[-1] / c[-1 - n] - 1.0) * 100.0, 2)

    def _f_last(sid: str) -> Optional[float]:
        f = fred.get(sid) or {}
        v = f.get("latest_val") if f.get("latest_val") is not None else f.get("latest")
        if v is None and f.get("values"):
            v = f["values"][-1]
        return round(float(v), 2) if v is not None else None

    dfii10 = desk["legs"]["rates_real_rate"].get("dfii10")
    dxy_v = desk["legs"]["dollar_dxy"].get("dxy")
    liq_st = liq.get("state", "GRAY")
    danger_hits = 0
    danger_reasons = []
    if dfii10 is not None and dfii10 >= 2.2:
        danger_hits += 1
        danger_reasons.append(f"DFII10 {dfii10}%≥2.2%")
    if dxy_v is not None and dxy_v >= 105.0:
        danger_hits += 1
        danger_reasons.append(f"DXY {dxy_v}≥105")
    if liq_st in ("YELLOW", "ORANGE", "RED"):
        danger_hits += 1
        danger_reasons.append(f"LIQ {liq_st}")
    macro_danger_label = "HIGH (3/3 压制)" if danger_hits == 3 else f"ELEVATED ({danger_hits}/3)" if danger_hits == 2 else f"LOW ({danger_hits}/3)"

    rsp_p, spy_p = _y_last("RSP"), _y_last("SPY")
    xlk_r20, iwm_r20 = _y_ret("XLK", 20), _y_ret("IWM", 20)
    rsp_spy_ratio = round(rsp_p / spy_p, 4) if (rsp_p and spy_p) else None
    rsp_r20, spy_r20 = _y_ret("RSP", 20), _y_ret("SPY", 20)
    breadth_diff = round(rsp_r20 - spy_r20, 2) if (rsp_r20 is not None and spy_r20 is not None) else None
    sb06 = {
        "id": "SB-06", "name": "美股广度与板块轮动板", "status": SYNTH_STATUS, "status_label": SYNTH_STATUS_LABEL, "synthesized": True, "source_status": "UNCONFIGURED", "source": "AUTO_SYNTH (Yahoo)",
        "timestamp_utc": now_utc,
        "signal": "DEFENSIVE_ROTATION" if (breadth_diff is not None and breadth_diff > 0) else "NARROW_LEADERSHIP",
        "headline": f"RSP/SPY={rsp_spy_ratio}（20D等权相对强弱 {breadth_diff:+.2f}%）；XLK 20D {xlk_r20:+.2f}% vs IWM {iwm_r20:+.2f}%。" if all(x is not None for x in [rsp_spy_ratio, breadth_diff, xlk_r20, iwm_r20]) else "美股广度实盘合成",
        "metrics": {
            "rsp_spy_ratio": rsp_spy_ratio,
            "xlk_20d_pct": f"{xlk_r20:+.2f}%" if xlk_r20 is not None else "待核",
            "iwm_20d_pct": f"{iwm_r20:+.2f}%" if iwm_r20 is not None else "待核",
        },
    }

    dgs10, dgs2, dgs1 = _f_last("DGS10"), _f_last("DGS2"), _f_last("DGS1")
    s10_2 = round((dgs10 - dgs2) * 100) if (dgs10 is not None and dgs2 is not None) else None
    s10_1 = round((dgs10 - dgs1) * 100) if (dgs10 is not None and dgs1 is not None) else None
    sb07 = {
        "id": "SB-07", "name": "美债曲线与实际利率板", "status": SYNTH_STATUS, "status_label": SYNTH_STATUS_LABEL, "synthesized": True, "source_status": "UNCONFIGURED", "source": "AUTO_SYNTH (FRED)",
        "timestamp_utc": now_utc,
        "signal": "BEAR_STEEPEN_HIGH_REAL" if (dfii10 is not None and dfii10 >= 2.5) else "NEUTRAL",
        "headline": f"DFII10={dfii10}% 高位压制估值；10Y-2Y={s10_2:+d}bp，10Y-1Y={s10_1:+d}bp（DGS10 {dgs10}% / DGS2 {dgs2}%）。" if all(x is not None for x in [dfii10, s10_2, s10_1, dgs10, dgs2]) else "美债曲线实盘合成",
        "metrics": {
            "dfii10_real": f"{dfii10}%",
            "spread_10y_2y": f"{s10_2:+d}bp" if s10_2 is not None else "待核",
            "spread_10y_1y": f"{s10_1:+d}bp" if s10_1 is not None else "待核",
        },
    }

    jpy_p, cny_p = _y_last("JPY=X"), _y_last("CNY=X")
    dtwex = _f_last("DTWEXBGS")
    sb08 = {
        "id": "SB-08", "name": "美元与外汇动量板", "status": SYNTH_STATUS, "status_label": SYNTH_STATUS_LABEL, "synthesized": True, "source_status": "UNCONFIGURED", "source": "AUTO_SYNTH (Yahoo+FRED)",
        "timestamp_utc": now_utc,
        "signal": "STRONG_USD_PRESSURE" if (dxy_v is not None and dxy_v >= 105.0) else "NEUTRAL",
        "headline": f"DXY={dxy_v} 维持强势；广义美元 DTWEXBGS={dtwex}；USD/JPY={jpy_p}，USD/CNY={cny_p}。",
        "metrics": {
            "dxy_spot": dxy_v,
            "usd_jpy": jpy_p,
            "usd_cny": cny_p,
        },
    }

    btc_p = btc.get("btc_price_usd")
    okx_fr = deriv.get("okx_funding_rate_pct")
    db_oi = deriv.get("deribit_oi_usd_m")
    f5d = btc.get("layer3_etf_flows", {}).get("sum_5d_m")
    sb09 = {
        "id": "SB-09", "name": "BTC 链上与衍生品板", "status": SYNTH_STATUS, "status_label": SYNTH_STATUS_LABEL, "synthesized": True, "source_status": "UNCONFIGURED", "source": "AUTO_SYNTH (OKX+Deribit+Farside)",
        "timestamp_utc": now_utc,
        "signal": "BEAR_OUTFLOW" if (f5d is not None and f5d < 0) else "NEUTRAL",
        "headline": f"BTC ${btc_p:,.0f}；OKX 永续资金费率 {okx_fr:+.4f}%；Deribit OI ${db_oi}M；近5日现货 ETF 净流 ${f5d}M（不含迁移期 TBIT）。" if all(x is not None for x in [btc_p, okx_fr, db_oi, f5d]) else f"BTC ${btc_p} 衍生品实盘合成",
        "metrics": {
            "okx_funding_8h": f"{okx_fr:+.4f}%" if okx_fr is not None else "待核",
            "deribit_oi": f"${db_oi}M" if db_oi is not None else "待核",
            "etf_5d_flow": f"${f5d}M" if f5d is not None else "待核",
        },
    }

    hg_p, gc_p, cl_p = _y_last("HG=F"), _y_last("GC=F"), _y_last("CL=F")
    cu_au = round((hg_p / gc_p) * 1000.0, 3) if (hg_p and gc_p) else None
    hg_r20, gc_r20 = _y_ret("HG=F", 20), _y_ret("GC=F", 20)
    sb10 = {
        "id": "SB-10", "name": "大宗商品与铜金比板", "status": SYNTH_STATUS, "status_label": SYNTH_STATUS_LABEL, "synthesized": True, "source_status": "UNCONFIGURED", "source": "AUTO_SYNTH (COMEX/NYMEX)",
        "timestamp_utc": now_utc,
        "signal": "RISK_OFF_DEFENSIVE" if (hg_r20 is not None and gc_r20 is not None and hg_r20 < gc_r20) else "REFLATION_TILT",
        "headline": f"COMEX 铜 ${hg_p}/lb · 金 ${gc_p}/oz · 铜金比(×1000)={cu_au}；WTI 原油 ${cl_p}/bbl（铜20D {hg_r20:+.1f}% vs 金20D {gc_r20:+.1f}%）。" if all(x is not None for x in [hg_p, gc_p, cu_au, cl_p, hg_r20, gc_r20]) else "大宗商品与铜金比实盘合成",
        "metrics": {
            "cu_au_x1000": cu_au,
            "gc1_futures": f"${gc_p}",
            "wti_crude": f"${cl_p}",
        },
    }

    sb02_spot = None
    for src_board in out.get("boards", []):
        if src_board.get("id") == "SB-02":
            sb02_spot = _as_float((src_board.get("metrics") or {}).get("xauusd_spot_tv"))
            break

    synth_map = {"SB-06": sb06, "SB-07": sb07, "SB-08": sb08, "SB-09": sb09, "SB-10": sb10}
    new_boards = []
    for b in out.get("boards", []):
        bid = b.get("id")
        if bid == "SB-03":
            b = dict(b)
            b["metrics"] = dict(b.get("metrics") or {})
            metrics = b["metrics"]
            spot = _as_float(metrics.get("xauusd_spot"))
            if spot is None:
                spot = sb02_spot
            fut = _as_float(metrics.get("gc1_futures"))
            fut_source = "GC1!"
            if fut is None and gc_p is not None:
                # Yahoo GC=F is the live COMEX gold futures fallback when the TV GC1! leg is missing.
                fut = float(gc_p)
                fut_source = "GC=F"
            spread = round(fut - spot, 2) if (fut is not None and spot is not None) else None
            metrics["macro_danger"] = macro_danger_label
            metrics["macro_drivers"] = " / ".join(danger_reasons) if danger_reasons else "无明显压制"
            if spread is not None:
                metrics["xauusd_spot"] = round(spot, 2)
                metrics["gc1_futures"] = round(fut, 2)
                metrics["futures_spot_spread"] = spread
                metrics["futures_spot_spread_status"] = "OK"
                sign = "+" if spread >= 0 else "-"
                gold_leg = (
                    f"XAUUSD 现货 ${spot:,.2f} vs {fut_source} 期货 ${fut:,.2f}"
                    f"（期货−现货 {sign}${abs(spread):.2f}）"
                )
            else:
                metrics["futures_spot_spread"] = None
                metrics["futures_spot_spread_status"] = "待核"
                if spot is not None:
                    metrics["xauusd_spot"] = round(spot, 2)
                if fut is not None:
                    metrics["gc1_futures"] = round(fut, 2)
                gold_leg = "XAUUSD 现货 vs GC1! 期货 待核（缺现货或期货报价）"
            b["headline"] = (
                f"{gold_leg}；已注入 desk_data 宏观层 → Macro Danger: {macro_danger_label}"
                f"（{'、'.join(danger_reasons)}）。"
            )
            new_boards.append(b)
        elif bid in synth_map and b.get("status") != "ACTIVE":
            new_boards.append(_synthesized_board(synth_map[bid]))
        else:
            new_boards.append(b)

    out["boards"] = new_boards
    out["active_count"] = sum(1 for b in new_boards if b.get("status") == "ACTIVE")
    out["synthesized_count"] = sum(1 for b in new_boards if b.get("status") == SYNTH_STATUS or b.get("synthesized") is True)
    out["unconfigured_count"] = sum(
        1 for b in new_boards if b.get("status") not in ("ACTIVE", SYNTH_STATUS) and b.get("synthesized") is not True
    )
    return out
