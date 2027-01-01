"""Shared Muse helpers for dates, series math, and field-audit stamps."""
import json
import math
import os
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
def _parse_series_date(value: Any):
    if value is None:
        return None
    text = str(value).strip()[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def _shift_weekdays(day, lookback: int):
    """Move `lookback` weekdays backward from `day` (weekends skipped, holidays kept)."""
    cur = day
    left = max(int(lookback), 0)
    while left > 0:
        cur = cur - timedelta(days=1)
        if cur.weekday() < 5:
            left -= 1
    return cur


def _series_points(series: Optional[Dict[str, Any]]) -> List[tuple]:
    if not series:
        return []
    pts = series.get("series") or series.get("points") or series.get("history") or []
    out = []
    for p in pts:
        date_raw = None
        val = None
        if isinstance(p, dict):
            date_raw = p.get("date") or p.get("d")
            val = p.get("val") if p.get("val") is not None else p.get("value")
        elif isinstance(p, (list, tuple)) and len(p) >= 2:
            date_raw, val = p[0], p[1]
        if val is None:
            continue
        try:
            fval = float(val)
        except (TypeError, ValueError):
            continue
        out.append((date_raw, fval, _parse_series_date(date_raw)))
    return out


def _series_delta(series: Optional[Dict[str, Any]], lookback: int = 5) -> Optional[float]:
    """Date-aligned lookback: latest minus the last observation on/before T-lookback weekdays.

    Point-count windows stretch when FRED skips a holiday. Aligning on trading dates
    keeps a 5-day HY/IG/DFII delta on a 5-weekday horizon even if a holiday print is missing.
    """
    pts = _series_points(series)
    if not pts:
        return None
    dated = [p for p in pts if p[2] is not None]
    if len(dated) != len(pts):
        return None
    dated.sort(key=lambda item: item[2])
    latest_date = dated[-1][2]
    latest_val = dated[-1][1]
    target = _shift_weekdays(latest_date, lookback)
    prior_val = None
    for _, val, dt in dated:
        if dt <= target:
            prior_val = val
        else:
            break
    if prior_val is None:
        return None
    return round(latest_val - prior_val, 4)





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
