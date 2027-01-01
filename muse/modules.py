import json
import os
"""
Muse Investment & Trading Monitoring System (2026-12-16 Spec - Calibrated)
Modules 1-11 Core Engine (Read-only personal decision observation layer).
"""
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional


def _biz_days_lag(as_of_str: str, data_date_str: Optional[str]) -> Optional[int]:
    if not data_date_str or not as_of_str:
        return None
    try:
        d1 = datetime.strptime(as_of_str[:10], "%Y-%m-%d").date()
        d0 = datetime.strptime(data_date_str[:10], "%Y-%m-%d").date()
        if d0 >= d1:
            return 0
        days = 0
        cur = d0 + timedelta(days=1)
        while cur <= d1:
            if cur.weekday() < 5:
                days += 1
            cur += timedelta(days=1)
        return days
    except ValueError:
        return None


def _pct(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None or b == 0:
        return None
    return round((a - b) / b * 100.0, 2)


def _as_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip().replace("$", "").replace(",", "")
        if not text or text == "待核":
            return None
        try:
            return float(text)
        except ValueError:
            return None
    return None


def _sma(vals: List[float], n: int) -> Optional[float]:
    if len(vals) < n:
        return None
    return round(sum(vals[-n:]) / n, 4)


def _fmt_pct_or_pending(value: Optional[float], digits: Optional[int] = None) -> str:
    if value is None:
        return "待核"
    if digits is None:
        return f"{value}%"
    return f"{value:.{digits}f}%"


def _calendar_age_days(as_of_str: Optional[str], data_date_str: Optional[str]) -> Optional[int]:
    if not as_of_str or not data_date_str:
        return None
    try:
        d1 = datetime.strptime(str(as_of_str)[:10], "%Y-%m-%d").date()
        d0 = datetime.strptime(str(data_date_str)[:10], "%Y-%m-%d").date()
        return (d1 - d0).days
    except ValueError:
        return None


def _load_json_file(name: str) -> Any:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _md_label(today_str: str) -> str:
    try:
        dt = datetime.strptime(today_str[:10], "%Y-%m-%d")
        return f"{dt.month}/{dt.day}"
    except Exception:
        return today_str


def _on_rrp_footnote(rrp_bn: Optional[float]) -> str:
    if rrp_bn is None:
        return "ON RRP 待核，不参与每日松紧状态切换"
    if rrp_bn < 10.0:
        return f"ON RRP ${rrp_bn}B < $10B，缓冲见底常态，不参与每日松紧状态切换"
    return f"ON RRP ${rrp_bn}B ≥ $10B，缓冲仍在，不参与每日松紧状态切换"


def _field_audit_entry(as_of: str, source_date: Optional[str], stale_after: int) -> Dict[str, Any]:
    lag = _biz_days_lag(as_of, source_date) if source_date else None
    stale = True if lag is None else lag > stale_after
    return {
        "source_date": source_date,
        "lag_days": lag,
        "stale": stale,
        "stale_after_biz_days": stale_after,
    }


def build_field_dates(raw: Dict[str, Any], liq: Dict[str, Any], today_str: str) -> Dict[str, Any]:
    fred = raw.get("fred") or {}
    yahoo = raw.get("yahoo") or {}
    dxy = yahoo.get("DX-Y.NYB") or {}
    vix = yahoo.get("^VIX") or {}
    nyfed = raw.get("nyfed") or {}
    dts = raw.get("treasury_dts") or {}
    fields = {
        "DFII10": _field_audit_entry(today_str, (fred.get("DFII10") or {}).get("latest_date"), 1),
        "DGS10": _field_audit_entry(today_str, (fred.get("DGS10") or {}).get("latest_date"), 1),
        "SOFR": _field_audit_entry(today_str, liq.get("sofr_date") or ((nyfed.get("sofr") or {}).get("date")), 1),
        "SRF": _field_audit_entry(today_str, liq.get("srf_date") or ((nyfed.get("srf") or {}).get("date")), 1),
        "TGA": _field_audit_entry(today_str, liq.get("tga_date") or dts.get("date"), 1),
        "HY_OAS": _field_audit_entry(today_str, (fred.get("BAMLH0A0HYM2") or {}).get("latest_date"), 1),
        "IG_OAS": _field_audit_entry(today_str, (fred.get("BAMLC0A0CM") or {}).get("latest_date"), 1),
        "DXY": _field_audit_entry(today_str, dxy.get("last_date") or (fred.get("DTWEXBGS") or {}).get("latest_date"), 1),
        "VIX": _field_audit_entry(today_str, vix.get("last_date"), 1),
    }
    stale_keys = [k for k, v in fields.items() if v.get("stale")]
    return {
        "fields": fields,
        "any_stale": bool(stale_keys),
        "stale_keys": stale_keys,
    }


def _ema(vals: List[float], n: int) -> Optional[float]:
    if len(vals) < n:
        return None
    k = 2.0 / (n + 1.0)
    ema = sum(vals[:n]) / n
    for v in vals[n:]:
        ema = v * k + ema * (1.0 - k)
    return ema


def _trend_leg_from_yahoo(obj: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not isinstance(obj, dict):
        return None
    closes = [float(r["close"]) for r in (obj.get("records") or []) if isinstance(r, dict) and r.get("close") is not None]
    if len(closes) < 55:
        return None
    ema21 = _ema(closes, 21)
    ema55 = _ema(closes, 55)
    px = closes[-1]
    if ema21 is None or ema55 is None:
        return None
    below21 = px < ema21
    below55 = px < ema55
    if below21 and below55:
        state = "BEAR"
    elif (not below21) and (not below55):
        state = "BULL"
    else:
        state = "NEUTRAL"
    return {
        "state": state,
        "price": round(px, 4),
        "ema21": round(ema21, 4),
        "ema55": round(ema55, 4),
        "below_ema21": below21,
        "below_ema55": below55,
        "last_date": obj.get("last_date"),
    }


def derive_nq_leg(raw: Dict[str, Any], tv_boards: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    yahoo = raw.get("yahoo") or {}
    for sym in ("NQ=F", "QQQ", "QQQM"):
        trend = _trend_leg_from_yahoo(yahoo.get(sym))
        if trend:
            return {
                "state": trend["state"],
                "source": f"yahoo:{sym}",
                "metric": (
                    f"{sym} {trend['price']} · EMA21 {trend['ema21']} · EMA55 {trend['ema55']}"
                    f" · {'低于' if trend['below_ema21'] else '站上'}EMA21"
                    f"/{'低于' if trend['below_ema55'] else '站上'}EMA55"
                ),
                "trend": trend,
            }
    boards = tv_boards if isinstance(tv_boards, dict) else _load_json_file("tv_superboards.json")
    sb01 = None
    if isinstance(boards, dict):
        sb01 = next((b for b in (boards.get("boards") or []) if b.get("id") == "SB-01"), None)
    if isinstance(sb01, dict) and not sb01.get("stale") and str(sb01.get("status") or "").upper() == "ACTIVE":
        signal = str(sb01.get("signal") or sb01.get("headline") or "").upper()
        if any(tok in signal for tok in ("SELL", "BEAR", "MIXED-WAIT", "RISK-OFF")):
            state = "BEAR"
        elif any(tok in signal for tok in ("BUY", "BULL", "LONG")):
            state = "BULL"
        else:
            state = "NEUTRAL"
        return {
            "state": state,
            "source": "tv:SB-01",
            "metric": f"TV SB-01 {sb01.get('signal') or '待核'} · {sb01.get('headline') or ''}".strip(),
            "trend": None,
        }
    return {
        "state": "PENDING",
        "source": None,
        "metric": "PENDING / 待核",
        "trend": None,
    }


def _fred_yoy_pct(series_obj: Optional[Dict[str, Any]], periods: int = 12) -> Optional[float]:
    if not series_obj:
        return None
    pts = series_obj.get("series") or []
    vals = []
    for p in pts:
        if isinstance(p, (list, tuple)) and len(p) >= 2 and p[1] is not None:
            vals.append(float(p[1]))
        elif isinstance(p, dict) and p.get("val") is not None:
            vals.append(float(p["val"]))
    if len(vals) <= periods or vals[-1 - periods] == 0:
        return None
    return (vals[-1] / vals[-1 - periods] - 1.0) * 100.0


def _monthly_fresh(as_of: str, source_date: Optional[str], max_age_days: int = 75) -> bool:
    age = _calendar_age_days(as_of, source_date)
    return age is not None and 0 <= age <= max_age_days


def _clip_score(value: float) -> float:
    return round(max(-1.0, min(1.0, value)), 2)


def _quadrant_from_scores(growth: Optional[float], inflation: Optional[float], pending_label: str) -> str:
    if growth is None or inflation is None:
        return pending_label
    if growth >= 0 and inflation >= 0:
        return "Overheat (过热/晚周期紧缩)"
    if growth >= 0 and inflation < 0:
        return "Recovery (复苏)"
    if growth < 0 and inflation >= 0:
        return "Stagflation (滞胀)"
    return "Recession / Weak Recovery (弱复苏偏通缩)"


def _parse_utc(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    text = str(ts).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(text.replace("+00:00", "Z"), fmt) if fmt.endswith("Z") else datetime.strptime(text, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _shanghai_now(fetched_at_utc: Optional[str]) -> Optional[datetime]:
    dt = _parse_utc(fetched_at_utc)
    if dt is None:
        return None
    return dt + timedelta(hours=8)


def _a_share_clock_session(fetched_at_utc: Optional[str]) -> bool:
    local = _shanghai_now(fetched_at_utc)
    if local is None:
        return False
    if local.weekday() >= 5:
        return False
    minutes = local.hour * 60 + local.minute
    morning = 9 * 60 + 30 <= minutes <= 11 * 60 + 30
    afternoon = 13 * 60 <= minutes <= 15 * 60
    return morning or afternoon


def _yahoo_last_date(obj: Optional[Dict[str, Any]]) -> Optional[str]:
    if not isinstance(obj, dict):
        return None
    if obj.get("last_date"):
        return str(obj["last_date"])[:10]
    recs = obj.get("records") or []
    if recs and isinstance(recs[-1], dict) and recs[-1].get("date"):
        return str(recs[-1]["date"])[:10]
    return None


def _live_ashare_iopv_session(raw: Dict[str, Any]) -> bool:
    """Live IOPV gate is valid only during A-share cash hours on a session day."""
    fetched = raw.get("fetched_at_utc")
    if not _a_share_clock_session(fetched):
        return False
    local = _shanghai_now(fetched)
    yahoo = raw.get("yahoo") or {}
    last_date = _yahoo_last_date(yahoo.get("513310.SS"))
    if local is None or not last_date:
        return False
    return last_date == local.strftime("%Y-%m-%d")


def _ma55_trend_state(yahoo_obj: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not yahoo_obj or len(yahoo_obj.get("records") or []) < 58:
        return {"ok": False, "closes": [], "ma55": None, "below_ma55_3d": None, "price": None}
    closes = [r["close"] for r in yahoo_obj["records"] if isinstance(r, dict) and r.get("close") is not None]
    if len(closes) < 58:
        return {"ok": False, "closes": closes, "ma55": None, "below_ma55_3d": None, "price": None}
    below_3d = all(
        closes[len(closes) - 1 - k] < sum(closes[len(closes) - 1 - k - 54:len(closes) - k]) / 55.0
        for k in range(3)
    )
    ma55 = round(sum(closes[-55:]) / 55.0, 4)
    return {
        "ok": True,
        "closes": closes,
        "ma55": ma55,
        "below_ma55_3d": below_3d,
        "price": closes[-1],
    }


def _normalize_auction_row(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(row, dict):
        return None
    date = row.get("date") or row.get("auction_date")
    if not date:
        return None
    high_yield = _as_float(row.get("high_yield"))
    wi_yield = _as_float(row.get("wi_yield"))
    tail_bp = _as_float(row.get("tail_bp"))
    if tail_bp is None and high_yield is not None and wi_yield is not None:
        tail_bp = round((high_yield - wi_yield) * 100.0, 2)
    tail_gt = bool(row.get("tail_gt_2bp")) if row.get("tail_gt_2bp") is not None else (tail_bp is not None and tail_bp > 2.0)
    return {
        "date": str(date)[:10],
        "security": row.get("security") or row.get("security_term") or "待核",
        "high_yield": high_yield,
        "wi_yield": wi_yield,
        "tail_bp": tail_bp,
        "tail_gt_2bp": tail_gt if tail_bp is not None else False,
        "settle_date": (str(row.get("settle_date") or row.get("issue_date") or "")[:10] or None),
        "source": row.get("source"),
    }


def _resolve_treasury_auctions(raw: Dict[str, Any], today_str: str) -> Dict[str, Any]:
    payload = raw.get("treasury_auctions") or {}
    rows_in = payload.get("rows") if isinstance(payload, dict) else payload
    if not isinstance(rows_in, list):
        rows_in = []
    rows = []
    for item in rows_in:
        norm = _normalize_auction_row(item)
        if norm:
            rows.append(norm)
    rows.sort(key=lambda r: r["date"])
    latest_date = rows[-1]["date"] if rows else None
    age_days = _calendar_age_days(today_str, latest_date)
    stale = (not rows) or (age_days is None) or (age_days > 40)
    source = None
    if isinstance(payload, dict):
        source = payload.get("source")
    if not source and rows:
        source = rows[-1].get("source")
    status = "待核" if not rows else ("stale / 待核" if stale else "OK")
    tails_known = [r for r in rows if r.get("tail_bp") is not None]
    any_tail = any(r.get("tail_gt_2bp") for r in rows)
    if not rows:
        detail = "国债拍卖结果待核（无官方或 fallback 记录）"
    elif stale:
        detail = f"stale / 待核：最近 10Y/30Y 拍卖 {latest_date}，距 {today_str} {age_days} 日"
    elif not tails_known:
        bits = []
        for r in rows[-2:]:
            hy = f"{r['high_yield']:.3f}%" if r.get("high_yield") is not None else "待核"
            bits.append(f"{r['date'][5:].replace('-', '/')} {r['security']} 中标 {hy}（尾部待核）")
        detail = " · ".join(bits) + "；WI 缺失，尾部待核"
    else:
        bits = []
        for r in rows[-2:]:
            if r.get("tail_bp") is None:
                bits.append(f"{r['date'][5:].replace('-', '/')} {r['security']} 尾部待核")
            else:
                bits.append(f"{r['date'][5:].replace('-', '/')} {r['security']} tail {r['tail_bp']:+.1f}bp")
        detail = " · ".join(bits) + ("（有>2bp尾部）" if any_tail else "（无>2bp尾部）")
    return {
        "rows": rows,
        "latest_date": latest_date,
        "age_days": age_days,
        "stale": stale,
        "status": status,
        "source": source or "待核",
        "r8_triggered": bool(any_tail) and not stale,
        "r8_detail": detail,
        "tails_known": bool(tails_known),
    }


def _realized_vol_21d(closes: List[float]) -> Optional[float]:
    if len(closes) < 22:
        return None
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 21, len(closes)) if closes[i - 1] > 0 and closes[i] > 0]
    if len(rets) < 15:
        return None
    mean_r = sum(rets) / len(rets)
    var = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
    return round(math.sqrt(var) * math.sqrt(252) * 100.0, 2)


# ---------------------------------------------------------------------------
# MODULE 2: Liquidity Framework v1.2 (Calibrated: 7d ΔTGA primary, ON RRP footnote)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# READ-ONLY JUDGMENT-LAYER UPGRADES (EXP-020 / EXP-021 / EXP-022)
# Strictly read-only: override_hard_veto = False, zero position-weight changes.
# ---------------------------------------------------------------------------
def _series_delta(series: Optional[Dict[str, Any]], lookback: int = 5) -> Optional[float]:
    if not series:
        return None
    pts = series.get("series") or series.get("points") or series.get("history") or []
    vals = []
    for p in pts:
        if isinstance(p, dict) and p.get("val") is not None:
            vals.append(float(p["val"]))
        elif isinstance(p, (list, tuple)) and len(p) >= 2 and p[1] is not None:
            vals.append(float(p[1]))
    if len(vals) <= lookback:
        return None
    return round(vals[-1] - vals[-1 - lookback], 4)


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




def _wilder_rsi(closes: List[float], period: int = 14) -> Optional[float]:
    if not closes or len(closes) <= period:
        return None
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    for g, l in zip(gains[period:], losses[period:]):
        avg_g = (avg_g * (period - 1) + g) / period
        avg_l = (avg_l * (period - 1) + l) / period
    if avg_l == 0:
        return 100.0
    rs = avg_g / avg_l
    return round(100.0 - 100.0 / (1.0 + rs), 2)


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


def compute_desk_data(
    raw: Dict[str, Any],
    liq: Dict[str, Any],
    today_str: str = "2026-12-16",
    tv_boards: Optional[Dict[str, Any]] = None,
    watch_events: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    fred = raw.get("fred", {})
    yahoo = raw.get("yahoo", {})

    dfii10 = fred.get("DFII10", {})
    real_rate = dfii10.get("latest_val")
    real_rate_prev = dfii10.get("prev_val")
    real_rate_date = dfii10.get("latest_date")

    dxy_yf = yahoo.get("DX-Y.NYB")
    dxy_price = dxy_yf["price"] if dxy_yf else None
    dxy_prev = dxy_yf["prev_close"] if dxy_yf else None

    vix_yf = yahoo.get("^VIX")
    vix_price = vix_yf["price"] if vix_yf else None

    qqqm_yf = yahoo.get("QQQM")
    rsp_yf = yahoo.get("RSP")
    qqqm_price = qqqm_yf["price"] if qqqm_yf else None
    rsp_price = rsp_yf["price"] if rsp_yf else None

    # 4-leg resonance: ①分母 ②减震器(流动性) ③主题(美元/波动) ④NQ
    leg1_denom = "BEAR" if (real_rate is not None and real_rate >= 2.25) else "NEUTRAL"
    leg2_shock = "BULL" if liq["state"] == "GREEN" else ("WARN" if liq["state"] in ("YELLOW", "GRAY") else "BEAR")
    if liq["state"] == "GRAY":
        leg2_shock = "BEAR"
    leg3_theme = "BEAR" if (dxy_price is not None and dxy_price >= 104.0) or (vix_price is not None and vix_price >= 22.0) else "NEUTRAL"
    nq_leg = derive_nq_leg(raw, tv_boards)
    leg4_nq = nq_leg["state"]

    bear_legs = sum(1 for x in (leg1_denom, leg2_shock, leg3_theme, leg4_nq) if x == "BEAR")
    soft_landing_ok = (
        real_rate is not None and real_rate_prev is not None and real_rate < real_rate_prev
        and dxy_price is not None and dxy_prev is not None and dxy_price < dxy_prev
    )

    gray_fail_closed = liq["state"] == "GRAY"
    hard_veto = liq["state"] == "RED" or gray_fail_closed or (vix_price is not None and vix_price >= 35.0)
    hard_veto_reason = None
    if gray_fail_closed:
        hard_veto_reason = "LIQUIDITY_GRAY_DATA_MISSING_FAIL_CLOSED"
    elif liq["state"] == "RED":
        hard_veto_reason = "LIQUIDITY_RED"
    elif vix_price is not None and vix_price >= 35.0:
        hard_veto_reason = "VIX_STRESS"
    if hard_veto:
        stance, mode, composite_cap = "risk_off", "defend", 0.20
    elif bear_legs >= 3 and liq["state"] == "GREEN":
        stance, mode, composite_cap = "risk_off", "defend", 0.40
    elif bear_legs >= 3:
        stance, mode, composite_cap = "risk_off", "defend", 0.25
    elif bear_legs == 2:
        stance, mode, composite_cap = "risk_off", "谨慎", 0.55
    else:
        stance, mode, composite_cap = "risk_on", "进攻", 0.85

    if liq["state"] == "GREEN":
        theme_tag = "美元利率死亡循环·分母高企但流动性v1.2绿灯喘息"
    elif liq["state"] == "ORANGE":
        theme_tag = "美元利率死亡循环·分母高企与7d TGA抽水共振"
    elif liq["state"] == "RED":
        theme_tag = "美元利率死亡循环·融资压力红灯硬防守"
    elif liq["state"] == "GRAY":
        theme_tag = "流动性数据待核·按Fail-Closed防守"
    else:
        theme_tag = f"美元利率死亡循环·流动性{liq['state']}观察"

    stale_sources = []
    for lbl, dt_val in [
        ("DFII10", real_rate_date),
        ("SOFR", liq.get("sofr_date")),
        ("TGA", liq.get("tga_date")),
    ]:
        lag = _biz_days_lag(today_str, dt_val)
        if lag is not None and lag > 1:
            stale_sources.append(f"{lbl} ({dt_val}, {lag}d stale)")
    dtwex_obj = fred.get("DTWEXBGS") or {}
    dtwex_date = dtwex_obj.get("latest_date")
    dtwex_lag = _biz_days_lag(today_str, dtwex_date) if dtwex_date else None
    # Fed H.10 releases weekly on Mondays at 16:15 ET; up to 4 biz days lag (incl. holiday ND) is normal official cadence
    if dtwex_lag is not None and dtwex_lag > 4:
        stale_sources.append(f"DTWEXBGS ({dtwex_date}, {dtwex_lag}d stale >4d H.10阈值)")

    field_dates = build_field_dates(raw, liq, today_str)
    for key in field_dates.get("stale_keys") or []:
        entry = (field_dates.get("fields") or {}).get(key) or {}
        tag = f"{key} ({entry.get('source_date')}, {entry.get('lag_days')}d stale)"
        if tag not in stale_sources and not any(str(s).startswith(f"{key} ") for s in stale_sources):
            stale_sources.append(tag)

    tga_delta = liq.get("tga_7d_delta_bn")
    tga_txt = f"{tga_delta:+.2f}B" if isinstance(tga_delta, (int, float)) else "待核"
    gse_txt = "GSE窗" if liq.get("in_gse_window") else "非GSE窗"
    four_leg_breakdown = [
        {"leg": "① 分母 (Rates)", "state": leg1_denom, "metric": f"DFII10 {real_rate}% · 政策利率 4.25%"},
        {"leg": "② 减震器 (Liquidity)", "state": leg2_shock, "metric": f"{liq['state']} · 7d ΔTGA {tga_txt} · {gse_txt}"},
        {"leg": "③ 主题 (Dollar/Vol)", "state": leg3_theme, "metric": f"DXY {round(dxy_price,2) if dxy_price else '待核'} · VIX {round(vix_price,2) if vix_price else '待核'}"},
        {"leg": "④ NQ (State Machine)", "state": leg4_nq, "metric": nq_leg.get("metric") or "PENDING / 待核"},
    ]
    upcoming = _upcoming_watch_labels(today_str, watch_events, 2)
    watch_txt = "、".join(upcoming) if upcoming else "日历待核（请更新 watch_events）"
    plumbing_credit = compute_plumbing_credit_divergence(raw, liq, today_str)
    rrp_bn = liq.get("on_rrp_bn")
    rrp_dont = _on_rrp_footnote(rrp_bn if isinstance(rrp_bn, (int, float)) else None)

    return {
        "version": f"{today_str}.v3",
        "as_of": today_str,
        "stance": stance,
        "mode": mode,
        "composite_cap": composite_cap,
        "hardVeto": hard_veto,
        "hardVeto_reason": hard_veto_reason,
        "theme_tag": theme_tag,
        "arbitration_rule": "NQ > 打法框架 > 叙事",
        "stale_yellow_badge": len(stale_sources) > 0 or bool(field_dates.get("any_stale")),
        "stale_sources": stale_sources,
        "field_dates": field_dates,
        "plumbing_credit_divergence": plumbing_credit,
        "four_leg_breakdown": four_leg_breakdown,
        "nq_leg": nq_leg,
        "do_today": [
            f"保持 USD 账本防御姿态（cap={composite_cap:.2f}，流动性 {liq['state']}），跟踪 QQQM 下一未跨越回撤档与 NQ 状态机",
            "按独立 RMB v2.2 账本核对 70% A/H 红利底仓 + 13% 黄金(518880) + 双腿 12% 趋势卫星(6% 513310.XSHG + 6% 159915.XSHE 独立 MA55 开关，IOPV<2.5% 门控仅限 513310) + 5% 日利（严禁跨账本混仓）",
            f"跟踪 {watch_txt}；同步核对 DTS Table II 现金流拆解与 SOFR-IORB 利差演进",
        ],
        "dont_today": [
            f"不在 NQ 状态 {leg4_nq} 且 DFII10 {real_rate}% 高位时追高美股科技或手动加杠杆",
            f"{rrp_dont}；不把 TGA 净增直接等同于准备金同额下降",
            "不在 TV 黄金板 Danger 待核且大框架偏空时逆势追多 XAUUSD（区分 GC1! 期货溢价）",
        ],
        "legs": {
            "rates_real_rate": {"state": leg1_denom, "dfii10": real_rate, "dfii10_date": real_rate_date, "fed_upper": 4.25},
            "dollar_dxy": {
                "state": leg3_theme,
                "dxy": round(dxy_price, 3) if dxy_price else None,
                "dxy_proxy_date": dxy_yf.get("last_date") if dxy_yf else None,
                "dxy_proxy_label": "日频美元代理参考 (DX-Y.NYB)，不覆写官方 DTWEXBGS",
                "dtwexbgs": dtwex_obj.get("latest_val"),
                "dtwexbgs_date": dtwex_date,
                "dtwexbgs_lag_biz_days": dtwex_lag,
                "dtwexbgs_status": (
                    "待核" if dtwex_lag is None
                    else ("OK (H.10周更正常滞后)" if dtwex_lag <= 4 else "stale")
                ),
            },
            "liquidity_v12": {"state": leg2_shock, "liq_state": liq["state"], "label": liq["label"]},
            "vol_breadth": {"state": leg4_nq, "vix": round(vix_price, 2) if vix_price else None, "qqqm": qqqm_price, "rsp": rsp_price, "nq_source": nq_leg.get("source"), "nq_metric": nq_leg.get("metric")},
        },
        "macro_framework": {
            "name": "美元利率死亡循环",
            "soft_landing_condition": "实际利率(DFII10)下行 + 美元(DXY)下行",
            "soft_landing_met": soft_landing_ok,
            "key_levels": {
                "DFII10": {"current": real_rate, "watch_support": 2.50, "stress_ceil": 2.85},
                "DXY": {"current": round(dxy_price, 3) if dxy_price else None, "watch_break": 104.0, "stress_ceil": 106.5},
                "VIX": {"current": round(vix_price, 2) if vix_price else None, "calm_below": 20.0, "stress_above": 25.0},
                "US10Y_FRED": {"current": (fred.get("DGS10") or {}).get("latest_val"), "stress_ceil": 5.00},
            },
        },
        "credit_growth_check": _compute_credit_growth_check(raw, today_str),
        "gold_stance": f"中性偏空/等回抽 (受实际利率{real_rate}%+强美元{round(dxy_price,2) if dxy_price else '待核'}压制，不追高)",
        "revision_log": [
            {"version": f"{today_str}.v3", "ts": raw.get("fetched_at_utc"), "note": f"实时状态：{stance}/{mode} cap={composite_cap:.2f}；流动性v1.2={liq['state']} (7d ΔTGA {tga_txt})，已接入DTS Table II归因、SOFR/IORB多日利差与Fed鹰鸽指数。"}
        ],
    }


# ---------------------------------------------------------------------------
# MODULE 3: Fed / Treasury Brief
# ---------------------------------------------------------------------------
def compute_fed_treasury_brief(raw: Dict[str, Any], liq: Dict[str, Any]) -> Dict[str, Any]:
    fred = raw.get("fred", {})
    releases = [
        {"id": "FED-20261209", "source": "Fed Board", "date": "2026-12-09", "title": "FOMC加息25bp至4.00%-4.25% (一致通过)，IORB上调至4.15%", "dedup_hash": "fomc-20261209-425"},
        {"id": "TREAS-20261210", "source": "US Treasury / FSOC", "date": "2026-12-10", "title": "FSOC发布2026年度报告及非银金融机构指定新指引", "dedup_hash": "fsoc-20261210"},
        {"id": "TREAS-20261215", "source": "US Treasury", "date": "2026-12-15", "title": "发布10月TIC国际资本流动数据；10Y/30Y再融资债券同日交割", "dedup_hash": "treas-tic-20261215"},
        {"id": "NYFED-20261215", "source": "NY Fed", "date": "2026-12-15", "title": f"SRF(净到期口径) {liq.get('srf_accepted_bn')}B (上限{liq.get('srf_cap_rate')}%), SOFR-IORB({liq.get('funding_progression_summary')}), 7d ΔTGA {liq.get('tga_7d_delta_bn'):+.2f}B", "dedup_hash": "nyfed-ops-20261215"},
    ]
    return {
        "releases": releases,
        "fred_snapshot": {
            "DFII10": (fred.get("DFII10") or {}).get("latest_val"),
            "DFII10_date": (fred.get("DFII10") or {}).get("latest_date"),
            "DGS10": (fred.get("DGS10") or {}).get("latest_val"),
            "DGS10_date": (fred.get("DGS10") or {}).get("latest_date"),
            "DGS2": (fred.get("DGS2") or {}).get("latest_val"),
            "DGS2_date": (fred.get("DGS2") or {}).get("latest_date"),
            "DGS1": (fred.get("DGS1") or {}).get("latest_val"),
            "DGS1_date": (fred.get("DGS1") or {}).get("latest_date"),
            "spread_2s10s_bp": round(((fred.get("DGS10") or {}).get("latest_val") - (fred.get("DGS2") or {}).get("latest_val")) * 100, 1) if ((fred.get("DGS10") or {}).get("latest_val") is not None and (fred.get("DGS2") or {}).get("latest_val") is not None) else None,
            "spread_10y1y_bp": round(((fred.get("DGS10") or {}).get("latest_val") - (fred.get("DGS1") or {}).get("latest_val")) * 100, 1) if ((fred.get("DGS10") or {}).get("latest_val") is not None and (fred.get("DGS1") or {}).get("latest_val") is not None) else None,
            "DTWEXBGS": (fred.get("DTWEXBGS") or {}).get("latest_val"),
            "DTWEXBGS_date": (fred.get("DTWEXBGS") or {}).get("latest_date"),
            "DTWEXBGS_cadence": "Fed H.10 每周一 16:15 ET 周更发布（含圣诞 ND 假期）",
            "DTWEXBGS_status": (
                "待核" if not (fred.get("DTWEXBGS") or {}).get("latest_date")
                else ("OK (H.10周更正常滞后)" if (_biz_days_lag((raw.get("fetched_at_utc") or "")[:10], (fred.get("DTWEXBGS") or {}).get("latest_date")) or 99) <= 4 else "stale")
            ),
            "DXY_proxy": round(((raw.get("yahoo") or {}).get("DX-Y.NYB") or {}).get("price"), 3) if ((raw.get("yahoo") or {}).get("DX-Y.NYB") or {}).get("price") is not None else None,
            "DXY_proxy_date": ((raw.get("yahoo") or {}).get("DX-Y.NYB") or {}).get("last_date"),
            "DXY_proxy_note": "日频美元代理参考 (DX-Y.NYB)，严禁覆写官方 DTWEXBGS",
            "RRPONTSYD_bn": (fred.get("RRPONTSYD") or {}).get("latest_val"),
            "RRPONTSYD_date": (fred.get("RRPONTSYD") or {}).get("latest_date"),
        },
        "fed_hawk_dove": raw.get("fed_hawk_dove") or {"status": "待核", "note": "external_feeds.json 未配置或不可达"},
        "upcoming_watch_events": [
            e for e in [
                {"date": "2026-12-24", "label": "12/24 美股13:00 ET提前休市 · 08:30 ET初请失业金"},
                {"date": "2026-12-25", "label": "12/25 圣诞节美股休市"},
                {"date": "2026-12-28", "label": "12/28-29 2Y/5Y/7Y美债拍卖 (12/31交割)"},
                {"date": "2026-12-30", "label": "12/30 09:45 ET芝加哥PMI · 14:00 ET FOMC纪要"},
                {"date": "2026-12-31", "label": "12/31 08:30 ET初请失业金 · 年末债市交割"},
                {"date": "2027-01-01", "label": "01/01 元旦美股休市"},
                {"date": "2027-01-08", "label": "01/08 08:30 ET 非农就业报告 (12月)"},
                {"date": "2027-01-13", "label": "01/13 08:30 ET 美国CPI (12月)"},
                {"date": "2027-01-27", "label": "01/27 14:00 ET FOMC利率决议"},
            ] if e["date"] >= (raw.get("fetched_at_utc") or "2026-12-24")[:10]
        ][:4],
        "look_ahead_levels": (
            [e["label"] for e in [
                {"date": "2026-12-24", "label": "12/24 美股13:00 ET提前休市 · 08:30 ET初请失业金"},
                {"date": "2026-12-25", "label": "12/25 圣诞节美股休市"},
                {"date": "2026-12-28", "label": "12/28-29 2Y/5Y/7Y美债拍卖 (12/31交割)"},
                {"date": "2026-12-30", "label": "12/30 09:45 ET芝加哥PMI · 14:00 ET FOMC纪要"},
                {"date": "2026-12-31", "label": "12/31 08:30 ET初请失业金 · 年末债市交割"},
                {"date": "2027-01-01", "label": "01/01 元旦美股休市"},
                {"date": "2027-01-08", "label": "01/08 08:30 ET 非农就业报告 (12月)"},
                {"date": "2027-01-13", "label": "01/13 08:30 ET 美国CPI (12月)"},
                {"date": "2027-01-27", "label": "01/27 14:00 ET FOMC利率决议"},
            ] if e["date"] >= (raw.get("fetched_at_utc") or "2026-12-24")[:10]][:2]
            + [
                f"资金面关口: 7d ΔTGA {liq.get('tga_7d_delta_bn'):+.2f}B (警戒 >+$50B)；债务上限剩余 ${liq['debt_ceiling']['remaining_headroom_bn']}B (预计 X-date 2027-02-16)",
                f"利率关口: DFII10 {(fred.get('DFII10') or {}).get('latest_val')}%；10Y美债 5.00%心理关口",
            ]
        ),
    }


# ---------------------------------------------------------------------------
# MODULE 4: Merrill Lynch Clock
# ---------------------------------------------------------------------------
def compute_merrill_clock(desk: Dict[str, Any], raw: Optional[Dict[str, Any]] = None, today_str: Optional[str] = None) -> Dict[str, Any]:
    raw = raw or {}
    as_of = today_str or desk.get("as_of") or (raw.get("fetched_at_utc") or "")[:10]
    fred = raw.get("fred") or {}
    pending = "PENDING / 待核"

    cpi = fred.get("CPIAUCSL") or {}
    unrate = fred.get("UNRATE") or {}
    indpro = fred.get("INDPRO") or {}
    cli = fred.get("CHNLOLITOAASTSAM") or {}

    us_cpi_yoy = _fred_yoy_pct(cpi, 12) if _monthly_fresh(as_of, cpi.get("latest_date")) else None
    us_unrate = unrate.get("latest_val") if _monthly_fresh(as_of, unrate.get("latest_date")) else None
    us_indpro_yoy = _fred_yoy_pct(indpro, 12) if _monthly_fresh(as_of, indpro.get("latest_date")) else None
    china_cli = cli.get("latest_val") if _monthly_fresh(as_of, cli.get("latest_date")) else None

    us_growth = None
    us_growth_basis = []
    if us_indpro_yoy is not None:
        us_growth = _clip_score(us_indpro_yoy / 5.0)
        us_growth_basis.append(f"INDPRO同比 {us_indpro_yoy:.2f}% ({indpro.get('latest_date')})")
    elif us_unrate is not None:
        us_growth = _clip_score((4.5 - float(us_unrate)) / 2.0)
        us_growth_basis.append(f"UNRATE {us_unrate}% ({unrate.get('latest_date')})")

    us_infl = None
    us_infl_basis = []
    if us_cpi_yoy is not None:
        us_infl = _clip_score((us_cpi_yoy - 2.0) / 2.0)
        us_infl_basis.append(f"CPI同比 {us_cpi_yoy:.2f}% ({cpi.get('latest_date')})")

    china_growth = None
    china_growth_basis = []
    if china_cli is not None:
        china_growth = _clip_score((float(china_cli) - 100.0) / 2.0)
        china_growth_basis.append(f"OECD中国CLI {china_cli} ({cli.get('latest_date')})")

    # China CPI on FRED is structurally stale in this environment; fail-closed instead of inventing a print.
    china_infl = None
    china_infl_basis = ["中国CPI实时序列待核"]

    us_ok = us_growth is not None and us_infl is not None
    china_ok = china_growth is not None and china_infl is not None
    return {
        "us": {
            "growth_score": us_growth,
            "inflation_score": us_infl,
            "quadrant": _quadrant_from_scores(us_growth, us_infl, pending) if us_ok else pending,
            "basis_label": " · ".join(us_growth_basis + us_infl_basis) if us_ok else pending,
            "status": "OK" if us_ok else pending,
        },
        "china": {
            "growth_score": china_growth,
            "inflation_score": china_infl,
            "quadrant": _quadrant_from_scores(china_growth, china_infl, pending) if china_ok else pending,
            "basis_label": " · ".join(china_growth_basis + china_infl_basis) if china_growth is not None else pending,
            "status": "OK" if china_ok else pending,
        },
        "gold_stance_note": f"黄金姿态不独立发令，直接服从 desk_data: {desk['gold_stance']}",
        "history_log": [
            {
                "date": as_of,
                "us": "OK" if us_ok else pending,
                "china": "OK" if china_ok else pending,
                "note": "增长/通胀分数由已抓取宏观序列计算；缺数时标记 PENDING / 待核，禁止回填固定常数。",
            }
        ],
    }


# ---------------------------------------------------------------------------
# MODULE 5: BTC 3-Layer Resonance (with Dec 7-11 vs Dec 9-15 reconciliation)
# ---------------------------------------------------------------------------
def compute_btc_3layer(raw: Dict[str, Any], today_str: str = "2026-12-16") -> Dict[str, Any]:
    fred = raw.get("fred", {})
    dgs10_s = (fred.get("DGS10") or {}).get("series", [])
    dgs1_s = (fred.get("DGS1") or {}).get("series", [])

    l1_state = "待核"
    spread_bp = None
    spread_20d_chg_bp = None
    y1_20d_chg_bp = None
    if len(dgs10_s) >= 21 and len(dgs1_s) >= 21:
        map1 = dict(dgs1_s)
        aligned = [(d, v, map1[d]) for d, v in dgs10_s if d in map1]
        if len(aligned) >= 21:
            _, v10, v1 = aligned[-1]
            _, prev10, prev1 = aligned[-21]
            spread_bp = round((v10 - v1) * 100.0, 1)
            spread_20d_chg_bp = round(spread_bp - (prev10 - prev1) * 100.0, 1)
            y1_20d_chg_bp = round((v1 - prev1) * 100.0, 1)
            cond1 = (spread_bp < 50.0) and (spread_20d_chg_bp < -15.0)
            cond2 = y1_20d_chg_bp > 15.0
            l1_state = "STRESS" if (cond1 or cond2) else ("WATCH (<50bp)" if spread_bp < 50.0 else "NORMAL")

    event_created = "2026-12-09"
    ttl_days = 14
    weight = 0.8
    try:
        days_elapsed = max(0, (datetime.strptime(today_str[:10], "%Y-%m-%d").date() - datetime.strptime(event_created, "%Y-%m-%d").date()).days)
    except Exception:
        days_elapsed = None
    if days_elapsed is None:
        decayed_weight = None
        expired = True
    else:
        expired = days_elapsed > ttl_days
        decayed_weight = 0.0 if expired else round(weight * max(0.0, 1.0 - (days_elapsed / float(ttl_days))), 2)
    l2_events = [
        {
            "event_id": "EVT-FOMC-1209",
            "label": "FOMC 12/9 加息25bp至4.25%",
            "polarity": "BEARISH_LIQ",
            "weight": weight,
            "created": event_created,
            "ttl_days": ttl_days,
            "days_elapsed": days_elapsed,
            "decayed_weight": decayed_weight,
            "expired": expired,
        },
    ]

    raw_flows = raw.get("farside_btc_flows", [])
    flows = []
    for x in raw_flows:
        row = dict(x)
        # Skip incomplete intraday rows where neither IBIT nor FBTC is published yet
        if row.get("ibit") is None and row.get("fbtc") is None:
            continue
        # Preserve the source status from external_feeds / live Farside.
        # Do not rewrite FINAL or FINAL_EX_TBIT just because ARKB/TBIT is 0 or absent.
        if not str(row.get("status") or "").strip():
            row["status"] = "待核"
        flows.append(row)
    latest_flow_date = flows[-1]["date"] if flows else None
    lag_days = _biz_days_lag(today_str, latest_flow_date)
    if lag_days is None:
        lag_days = 99
    degraded = lag_days > 2

    # Window 1: Dec 7 - Dec 11 (all FINAL)
    dec7_11 = [x for x in flows if "2026-12-07" <= x["date"] <= "2026-12-11"]
    sum_dec7_11 = round(sum(x["total"] for x in dec7_11), 1)
    outflows_dec7_11 = sum(1 for x in dec7_11 if x["total"] < 0)

    # Window 2: Trailing 5 completed sessions
    last5 = flows[-5:] if len(flows) >= 5 else flows
    sum_5d = round(sum(x["total"] for x in last5), 1)
    outflow_streak = 0
    for x in reversed(flows):
        if x["total"] < 0:
            outflow_streak += 1
        else:
            break

    latest_ibit = flows[-1]["ibit"] if flows else 0
    latest_tot = flows[-1]["total"] if flows else 0
    ibit_div = False if (latest_ibit is None or latest_tot is None) else ((latest_ibit < 0 and latest_tot > 0) or (latest_ibit < -100 and latest_ibit / latest_tot > 0.5 if latest_tot < 0 else False))
    btc_yf = raw.get("yahoo", {}).get("BTC-USD")
    btc_price = btc_yf["price"] if btc_yf else None

    return {
        "note": "纯状态输出，不生成交易信号",
        "btc_price_usd": round(btc_price, 2) if btc_price else None,
        "layer1_rates": {
            "state": l1_state,
            "spread_10y_1y_bp": spread_bp,
            "spread_20d_chg_bp": spread_20d_chg_bp,
            "dgs1_20d_chg_bp": y1_20d_chg_bp,
            "date": dgs10_s[-1][0] if dgs10_s else None,
        },
        "layer2_manual_events": {
            "schema": "manual_json_ttl_decay_only",
            "active_events": l2_events,
        },
        "layer3_etf_flows": {
            "source": "Farside Investors",
            "latest_date": latest_flow_date,
            "lag_days": lag_days,
            "lag_alert": "DEGRADED" if degraded else ("WATCH_BORDERLINE" if lag_days == 2 else "OK"),
            "status": (
                "DEGRADED" if degraded
                else (
                    "OK (FINAL_EX_TBIT)"
                    if flows and str(flows[-1].get("status", "")).upper() == "FINAL_EX_TBIT"
                    else (
                        "OK (FINAL)"
                        if flows and str(flows[-1].get("status", "")).upper() == "FINAL"
                        else "PRELIM (部分待核)"
                    )
                )
            ),
            "latest_total_m": None if degraded else latest_tot,
            "latest_ibit_m": None if degraded else latest_ibit,
            "sum_5d_m": None if degraded else sum_5d,
            "sum_5d_m_stale_audit": sum_5d if degraded else None,
            "live_flow_active": (not degraded) and bool(flows),
            "fail_closed": degraded or not flows,
            "sum_dec7_11_m": sum_dec7_11,
            "outflows_dec7_11": f"{outflows_dec7_11}/5",
            "reconciliation_note": (
                f"Farside 滞后 {lag_days} 个交易日（>2），Layer-3 失败关闭：不把过期五日合计当作实时流量。"
                if degraded
                else f"口径对账：近5个已完成交易日合计 ${sum_5d}M；连续流出 {outflow_streak} 日。"
            ),
            "trigger_5d_lt_neg1b": False if degraded else (sum_5d < -1000.0),
            "outflow_streak_days": None if degraded else outflow_streak,
            "trigger_streak_ge_4d": False if degraded else (outflow_streak >= 4),
            "z120": "待核 (样本<120个交易日)",
            "ibit_basis_unwind_warning": bool(ibit_div),
            "recent_flows": flows[-7:],
        },
    }


# ---------------------------------------------------------------------------
# MODULE 7: US Stocks Layer
# ---------------------------------------------------------------------------
def compute_us_stocks(raw: Dict[str, Any]) -> Dict[str, Any]:
    yahoo = raw.get("yahoo", {})
    mom_tickers = ["NVDA", "MSFT", "GOOGL", "TSM", "AAPL", "SPCX", "AMZN", "META", "TSLA", "AMD", "AVGO", "ORCL"]
    def_tickers = ["KO", "LLY", "BRK-B", "SCHD", "GLD", "RSP", "TQQQ"]

    bands_36, watch_today, vol21_rows, trinity_rows = [], [], [], []
    for sym in mom_tickers:
        y = yahoo.get(sym)
        if not y:
            for tier, dd in [("T1 (-10%)", 0.10), ("T2 (-20%)", 0.20), ("T3 (-30%)", 0.30)]:
                bands_36.append({"symbol": sym, "tier": tier, "price": None, "w52_high": None, "band_upper": None, "dist_pct": None, "status": "待核"})
            continue

        price, w52h, recs = y["price"], y["w52_high"], y["records"]
        closes = [r["close"] for r in recs]
        n_days = len(closes)

        for tier, dd in [("T1 (-10%)", 0.10), ("T2 (-20%)", 0.20), ("T3 (-30%)", 0.30)]:
            band_px = round(w52h * (1.0 - dd), 2)
            dist_pct = round((price - band_px) / band_px * 100.0, 2)
            in_or_near = (price <= band_px) or (0 <= dist_pct <= 3.0)

            band_wins, band_n, rand_wins, rand_n, running_max = 0, 0, 0, 0, 0.0
            for i in range(len(closes) - 20):
                running_max = max(running_max, recs[i]["high"])
                fwd_ret = (closes[i + 20] - closes[i]) / closes[i]
                rand_n += 1
                if fwd_ret > 0:
                    rand_wins += 1
                if running_max > 0 and (running_max - closes[i]) / running_max >= dd:
                    band_n += 1
                    if fwd_ret > 0:
                        band_wins += 1

            row = {
                "symbol": sym, "tier": tier, "dd_pct": int(dd * 100),
                "price": round(price, 2), "w52_high": round(w52h, 2),
                "band_upper": band_px, "dist_pct": dist_pct, "in_watch_today": in_or_near,
                "band_win_rate_20d": round(band_wins / band_n * 100.0, 1) if band_n >= 5 else None,
                "baseline_win_rate_20d": round(rand_wins / rand_n * 100.0, 1) if rand_n >= 20 else None,
                "band_samples": band_n, "last_date": y["last_date"],
            }
            bands_36.append(row)
            if in_or_near:
                watch_today.append(row)

        if n_days < 240:
            vol21_rows.append({"symbol": sym, "price": round(price, 2), "eligible": False, "reason": f"数据仅{n_days}日(<1年), 仅展示价格", "ret_12_1m": None, "vol21": None, "score": None})
        else:
            p_12m = closes[-250] if n_days >= 250 else closes[0]
            p_1m = closes[-21]
            ret_12_1m = (p_1m - p_12m) / p_12m * 100.0
            rv21 = _realized_vol_21d(closes)
            score = round(ret_12_1m / rv21, 3) if (rv21 and rv21 > 0) else None
            vol21_rows.append({"symbol": sym, "price": round(price, 2), "eligible": True, "ret_12_1m": round(ret_12_1m, 2), "vol21": rv21, "score": score})

        sma55, ma60 = _sma(closes, 55), _sma(closes, 60)
        trinity_rows.append({
            "symbol": sym, "price": round(price, 2),
            "sma55": round(sma55, 2) if sma55 else None, "ma60": round(ma60, 2) if ma60 else None,
            "above_sma55": price >= sma55 if sma55 else None, "below_ma60_stop": price < ma60 if ma60 else None,
        })

    eligible_v21 = sorted([r for r in vol21_rows if r["eligible"] and r["score"] is not None], key=lambda x: x["score"], reverse=True)
    defensive_rows = [
        {"symbol": sym, "price": round(yahoo[sym]["price"], 2), "chg_pct": _pct(yahoo[sym]["price"], yahoo[sym]["prev_close"]), "last_date": yahoo[sym]["last_date"]}
        if yahoo.get(sym) else {"symbol": sym, "price": None, "chg_pct": None, "last_date": "待核"}
        for sym in def_tickers
    ]
    price_dates = [r.get("last_date") for r in bands_36 if r.get("last_date")]
    price_as_of = max(price_dates) if price_dates else None
    missing_prices = sum(1 for r in bands_36 if r.get("price") is None)
    return {
        "momentum_pool_count": len(mom_tickers),
        "price_as_of": price_as_of,
        "price_coverage_ok": missing_prices == 0 and bool(price_as_of),
        "bands_36": bands_36,
        "watch_today": watch_today,
        "vol21_ranking": eligible_v21,
        "vol21_excluded": [r for r in vol21_rows if not r["eligible"]],
        "vol21_top3": [r["symbol"] for r in eligible_v21[:3]],
        "defensive_watchlist": defensive_rows,
        "trinity_os": trinity_rows,
        "chip_vs_broad_rs": _compute_chip_vs_broad_rs(raw),
        "sentiment_valuation_panel": _compute_sentiment_valuation_panel(raw),
    }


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


# ---------------------------------------------------------------------------
# MODULE 11: Backtest Verification
# ---------------------------------------------------------------------------
def _calc_metrics(prices: List[float]) -> Dict[str, float]:
    rets = [(prices[i] - prices[i - 1]) / prices[i - 1] for i in range(1, len(prices)) if prices[i - 1] > 0]
    n = len(rets)
    if n < 20:
        return {"cagr_pct": 0.0, "sharpe": 0.0, "max_dd_pct": 0.0, "calmar": 0.0}
    cagr = ((prices[-1] / prices[0]) ** (252.0 / n) - 1.0) * 100.0
    mean_r = sum(rets) / n
    std_r = math.sqrt(sum((r - mean_r) ** 2 for r in rets) / (n - 1))
    sharpe = (mean_r / std_r * math.sqrt(252.0)) if std_r > 0 else 0.0
    peak, max_dd = prices[0], 0.0
    for p in prices:
        peak = max(peak, p)
        max_dd = max(max_dd, (peak - p) / peak * 100.0)
    calmar = (cagr / max_dd) if max_dd > 0 else 0.0
    return {"cagr_pct": round(cagr, 2), "sharpe": round(sharpe, 2), "max_dd_pct": round(max_dd, 2), "calmar": round(calmar, 2)}


def compute_backtest_verification(raw: Dict[str, Any]) -> Dict[str, Any]:
    yahoo = raw.get("yahoo", {})
    qqqm, voo, bil = yahoo.get("QQQM"), yahoo.get("VOO"), yahoo.get("BIL")
    usd_eval = {"status": "待核"}
    if qqqm and voo and bil:
        m_q, m_v, m_b = ({r["date"]: r["adj_close"] for r in x["records"]} for x in (qqqm, voo, bil))
        dates = sorted(set(m_q) & set(m_v) & set(m_b))
        if len(dates) >= 60:
            port, bench = [1.0], [1.0]
            for i in range(1, len(dates)):
                d0, d1 = dates[i - 1], dates[i]
                port.append(port[-1] * (1 + 0.50 * (m_q[d1] / m_q[d0] - 1) + 0.20 * (m_v[d1] / m_v[d0] - 1) + 0.30 * (m_b[d1] / m_b[d0] - 1)))
                bench.append(bench[-1] * (m_q[d1] / m_q[d0]))
            pm, bm = _calc_metrics(port), _calc_metrics(bench)
            usd_eval = {
                "window": f"{dates[0]} ~ {dates[-1]} ({len(dates)}d)",
                "strategy_proxy": pm, "benchmark_qqqm": bm,
                "pass_sharpe": pm["sharpe"] > bm["sharpe"], "pass_calmar": pm["calmar"] > bm["calmar"],
                "pass_mdd": pm["max_dd_pct"] < bm["max_dd_pct"],
                "all_3_passed": (pm["sharpe"] > bm["sharpe"]) and (pm["calmar"] > bm["calmar"]) and (pm["max_dd_pct"] < bm["max_dd_pct"]),
            }
    return {
        "pre_registered_criteria": "Sharpe > Benchmark AND Calmar > Benchmark AND MaxDD < Benchmark (三项全过才算通过)",
        "usd_v2_proxy_test": usd_eval,
        "rmb_v22_10y_test": {
            "window": "2017-03-28 ~ 2026-12-17 (9.75年 / 2359交易日)",
            "v22_advanced": {"total_pct": 135.3, "cagr_pct": 9.17, "sharpe": 0.59, "calmar": 0.58, "max_dd_pct": 15.90},
            "v21_baseline": {"total_pct": 87.1, "cagr_pct": 6.64, "sharpe": 0.48, "calmar": 0.54, "max_dd_pct": 12.25},
            "recent_3_2y_cagr_pct": 17.79,
            "recent_3_2y_max_dd_pct": 9.33,
        },
        "research_ledger": (lambda: (
            (lambda ld: {
                "policy": ld.get("policy"),
                "entries_sha256_16": ld.get("entries_sha256_16"),
                "total_variants_k": len(ld.get("entries", [])),
                "active_count": sum(1 for e in ld.get("entries", []) if e.get("status") == "ACTIVE"),
                "rejected_or_failed_count": sum(1 for e in ld.get("entries", []) if e.get("status") in ("REJECTED", "FAILED_FORWARD")),
                "carver_haircut_multiplier": 0.5,
                "rmb_v22_backtest_sharpe_95y": 0.643,
                "rmb_v22_carver_expected_live_sharpe": round(0.643 * 0.5, 3),
                "usd_v2_carver_expected_live_sharpe": round(0.91 * 0.5, 3),
                "ma_blend_test_verdict": "MA55_3D 胜出 (9.47年 Sharpe 0.643 / MaxDD 17.73% vs MA20/55/120混合 0.620 / 18.22%，保留现行 MA55_3D，失败试验永久留档)",
                "overfitting_note": f"已永久记录 K={len(ld.get('entries', []))} 个试验变体（含跑输/前向失败）；按 Carver 0.5× 经验折减及 Vertox 有效独立试验数 N(Σ)<K 口径，实盘预期夏普须按回测约 50% 评估，严禁按回测最大回撤盲目加杠杆。",
                "recent_entries": ld.get("entries", [])[-5:],
            })(json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "research_ledger.json"), "r", encoding="utf-8")))
            if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "research_ledger.json"))
            else {"policy": "MISSING", "total_variants_k": 0}
        ))(),
        "global_rotation_v21_monitor": {
            "id": "EXP-025",
            "ledger": "GLOBAL_ROTATION_V2_1",
            "status": "ACTIVE_OBSERVATION",
            "mode": "READ_ONLY_CHALLENGER_MONITOR",
            "isolated": True,
            "isolated_note": "物理隔离于 USD v2.0 与 RMB v2.2 (EXP-024)，只读观察不混算权重",
            "script": "jq_global_rotation_iopv_v2.py",
            "pool_preset": "POOL_ALL_WEATHER",
            "pool_etfs": [
                        "510500.XSHG",
                        "159915.XSHE",
                        "513180.XSHG",
                        "513100.XSHG",
                        "513520.XSHG",
                        "513730.XSHG",
                        "518880.XSHG",
                        "511090.XSHG"
            ],
            "cash_sweep": "511880.XSHG",
            "rules": "RISK_ADJ (20d/vol) · MA25 · TOP2 (50%/槽) · ExitRank 4 · Confirm 3d · Deadband ±5% · QDII_ONLY IOPV (<2.5%买/>5%截) · 14:40调仓",
            "window": "2019-01-01 ~ 2026-12-24",
            "total_return_pct": 270.59,
            "benchmark_000300_pct": 30.52,
            "alpha": 0.15,
            "beta": 0.53,
            "sharpe": 0.82,
            "max_dd_pct": 22.99,
            "carver_05x_sharpe": 0.41,
            "rebalances": 273,
            "cash_sweep_511880_trades": 189,
            "cash_sweep_reduction_vs_v1_pct": -67.4,
            "rejected_variants": [
                        {
                                    "name": "v2.2 CONFIRM=2",
                                    "total_return_pct": 233.59,
                                    "sharpe": 0.74,
                                    "max_dd_pct": 22.09
                        },
                        {
                                    "name": "v2.3 SLOPE_R2",
                                    "total_return_pct": 189.07,
                                    "sharpe": 0.59,
                                    "max_dd_pct": 23.32
                        }
            ]
},
        "disclosures": [
            "样本选择偏差披露：12只动量池标的(NVDA/MSFT/META等)为当前市值与主题龙头，存在后视幸存者偏差。",
            "代理口径披露：USD组合回测使用静态50% QQQM + 20% VOO + 30% BIL作为v2.0简化代理，未含盘中滑点与动态Gate A切换成本。",
        ],
    }


# ---------------------------------------------------------------------------
# DAY-OVER-DAY SNAPSHOT DIFF (snapshots/YYYY-MM-DD.json)
# ---------------------------------------------------------------------------
def compute_day_over_day_diff(curr: Dict[str, Any], prev: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not prev:
        return {
            "has_previous": False,
            "prev_as_of": None,
            "summary": "首次归档，暂无前日基准快照（后续每日运行自动生成较昨日变化）。",
            "items": [],
        }

    def _d(a, b, unit="", digits=2):
        if a is None or b is None:
            return "待核"
        diff = round(a - b, digits)
        sign = "+" if diff > 0 else ""
        return f"{b} → {a} ({sign}{diff}{unit})"

    c1, p1 = curr["module1_desk_data"], prev["module1_desk_data"]
    c2, p2 = curr["module2_liquidity_v12"], prev["module2_liquidity_v12"]
    c8, p8 = curr["module8_usd_portfolio_v2"], prev["module8_usd_portfolio_v2"]
    c10, p10 = curr.get("module10_ashare_dividend_v21") or {}, prev.get("module10_ashare_dividend_v21") or {}
    chd = curr["module3_fed_treasury"].get("fed_hawk_dove") or {}
    phd = prev["module3_fed_treasury"].get("fed_hawk_dove") or {}

    items = [
        {"metric": "desk_data 姿态 / 上限", "change": f"{p1['stance']}/{p1['mode']} ({p1['composite_cap']}) → {c1['stance']}/{c1['mode']} ({c1['composite_cap']})"},
        {"metric": "流动性 v1.2 状态", "change": f"{p2['state']} → {c2['state']} | 7d ΔTGA {_d(c2.get('tga_7d_delta_bn'), p2.get('tga_7d_delta_bn'), 'B')}"},
        {"metric": "SOFR 中位 / 债务上限剩余", "change": f"SOFR {_d(c2.get('sofr_median'), p2.get('sofr_median'), '%')} | 剩余 {_d((c2.get('debt_ceiling') or {}).get('remaining_headroom_bn'), (p2.get('debt_ceiling') or {}).get('remaining_headroom_bn'), 'B')}"},
        {"metric": "DFII10 / DXY / VIX", "change": f"DFII10 {_d(c1['legs']['rates_real_rate'].get('dfii10'), p1['legs']['rates_real_rate'].get('dfii10'), '%')} | DXY {_d(c1['legs']['dollar_dxy'].get('dxy'), p1['legs']['dollar_dxy'].get('dxy'))} | VIX {_d(c1['legs']['vol_breadth'].get('vix'), p1['legs']['vol_breadth'].get('vix'))}"},
        {"metric": "USD 账本 QQQM / Gate A", "change": f"QQQM {_d(c8.get('qqqm_price'), p8.get('qqqm_price'))} | Gate A {p8.get('gate_a')} → {c8.get('gate_a')}"},
        {"metric": "RMB 账本 AH 溢价 / CN10Y", "change": f"AH {_d(c10.get('ah_premium'), p10.get('ah_premium'))} ({p10.get('ah_state')} → {c10.get('ah_state')}) | CN10Y {_d(c10.get('cn10y_pct'), p10.get('cn10y_pct'), '%', 4)}"},
        {"metric": "Fed 鹰鸽指数 (driven.ai)", "change": f"{_d(chd.get('index'), phd.get('index'))} | 1/27加息 {_d((chd.get('polymarket_jan27') or {}).get('hike_25bp_pct'), (phd.get('polymarket_jan27') or {}).get('hike_25bp_pct'), '%', 1)}"},
    ]
    return {
        "has_previous": True,
        "prev_as_of": prev["meta"]["as_of"],
        "curr_as_of": curr["meta"]["as_of"],
        "summary": f"自动对比 {prev['meta']['as_of']} → {curr['meta']['as_of']} 关键状态与指标变动",
        "items": items,
    }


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
        "id": "SB-06", "name": "美股广度与板块轮动板", "status": "ACTIVE", "source": "AUTO_SYNTH (Yahoo)",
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
        "id": "SB-07", "name": "美债曲线与实际利率板", "status": "ACTIVE", "source": "AUTO_SYNTH (FRED)",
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
        "id": "SB-08", "name": "美元与外汇动量板", "status": "ACTIVE", "source": "AUTO_SYNTH (Yahoo+FRED)",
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
        "id": "SB-09", "name": "BTC 链上与衍生品板", "status": "ACTIVE", "source": "AUTO_SYNTH (OKX+Deribit+Farside)",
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
        "id": "SB-10", "name": "大宗商品与铜金比板", "status": "ACTIVE", "source": "AUTO_SYNTH (COMEX/NYMEX)",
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
            new_boards.append(synth_map[bid])
        else:
            new_boards.append(b)

    out["boards"] = new_boards
    out["active_count"] = sum(1 for b in new_boards if b.get("status") == "ACTIVE")
    out["unconfigured_count"] = sum(1 for b in new_boards if b.get("status") != "ACTIVE")
    return out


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


def _median(vals: List[float]) -> Optional[float]:
    if not vals:
        return None
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return s[mid]
    return (s[mid - 1] + s[mid]) / 2.0


def _rolling_corr_beta(raw_yahoo: Dict[str, Any], fx_sym: str, eq_sym: str = "SPY", window: int = 60) -> Dict[str, Optional[Any]]:
    """Compute trailing 60D daily log-return correlation and beta of fx_sym on eq_sym."""
    fx_recs = (raw_yahoo.get(fx_sym) or {}).get("records") or []
    eq_recs = (raw_yahoo.get(eq_sym) or {}).get("records") or []
    fx_map = {r["date"]: float(r["close"]) for r in fx_recs if r.get("date") and r.get("close")}
    eq_map = {r["date"]: float(r["close"]) for r in eq_recs if r.get("date") and r.get("close")}
    dates = sorted(set(fx_map.keys()) & set(eq_map.keys()))
    if len(dates) < 32:
        return {"corr_60d": None, "beta_60d": None, "obs": 0}
    dates = dates[-(window + 1):]
    rx, ry = [], []
    for i in range(1, len(dates)):
        d0, d1 = dates[i - 1], dates[i]
        if fx_map[d0] > 0 and fx_map[d1] > 0 and eq_map[d0] > 0 and eq_map[d1] > 0:
            rx.append(math.log(eq_map[d1] / eq_map[d0]))
            ry.append(math.log(fx_map[d1] / fx_map[d0]))
    n = len(rx)
    if n < 30:
        return {"corr_60d": None, "beta_60d": None, "obs": n}
    mx, my = sum(rx) / n, sum(ry) / n
    cov = sum((rx[i] - mx) * (ry[i] - my) for i in range(n)) / (n - 1)
    vx = sum((rx[i] - mx) ** 2 for i in range(n)) / (n - 1)
    vy = sum((ry[i] - my) ** 2 for i in range(n)) / (n - 1)
    if vx <= 0 or vy <= 0:
        return {"corr_60d": None, "beta_60d": None, "obs": n}
    corr = round(cov / math.sqrt(vx * vy), 3)
    beta = round(cov / vx, 3)
    return {"corr_60d": corr, "beta_60d": beta, "obs": n}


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


def compute_company_research_v4() -> Dict[str, Any]:
    """Load strictly read-only, physically isolated Company Research Framework v4 (EXP-026)."""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "company_research_v4.json")
    if os.path.exists(p):
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "id": "EXP-026",
        "version": "v4",
        "status": "MISSING",
        "override_hard_veto": False,
        "isolated_from_trading_weights": True,
        "stocks": [],
    }


# --- P1 Compatibility Aliases & Modular Re-exports ---
compute_ashare_dividend_v21 = compute_ashare_dividend_v22
from modules_research import (  # noqa: E402,F401
    compute_backtest_verification,
    compute_company_research_v4,
    compute_rate_peak_pivot_2027,
)
