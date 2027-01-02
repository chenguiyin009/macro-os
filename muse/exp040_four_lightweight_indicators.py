"""
EXP-040: Strict Read-Only Historical Backtest of 4 Lightweight Macro/Tactical Indicators
(from Substack macro framework article).

Physical isolation: Does NOT touch USD v2.0, RMB v2.2 (EXP-034), 13% 518880 gold anchor,
or dashboard/snapshot files.

Causality & cost discipline:
  - Strictly zero lookahead: signals computed using data <= close[t];
    fills at open[t+1]; h-day forward returns are open[t+1] -> open[t+1+h].
  - One-way transaction cost = 5bp where strategy NAV is simulated.
  - Sample size (N) and date ranges reported for every bucket and regime.
"""
import json
import math
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_JSON = os.path.join(BASE_DIR, "exp040_results.json")
HEADERS = {
    "User-Agent": "MuseDashboard/1.0 (read-only observation; contact=local)",
    "Accept": "text/csv,application/json,*/*",
    "Accept-Encoding": "identity",
}
FRED_HEADERS = {
    "User-Agent": "MuseDashboard/1.0 (read-only observation; contact=local)",
    "Accept": "text/csv,*/*",
}

FEE_ONEWAY = 0.0005
FEE_ONEWAY_BPS = 5
EXECUTION_CONVENTION = "close[t] -> open[t+1]"


def fetch_yahoo_ohlc(symbol: str, start_ts: int = 820454400) -> List[Dict[str, Any]]:
    import requests

    end_ts = int(datetime.now(timezone.utc).timestamp()) + 86400
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1={start_ts}&period2={end_ts}&interval=1d"
    r = requests.get(url, headers=HEADERS, timeout=25)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    ts = res.get("timestamp") or []
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose", q["close"])
    rows: List[Dict[str, Any]] = []
    seen = set()
    for i, t in enumerate(ts):
        dt = datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")
        if dt in seen:
            continue
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        a = adj[i] if adj and i < len(adj) else c
        if c is None or not math.isfinite(c) or c <= 0:
            continue
        o = o if (o is not None and math.isfinite(o) and o > 0) else c
        h = h if (h is not None and math.isfinite(h) and h > 0) else max(o, c)
        l = l if (l is not None and math.isfinite(l) and l > 0) else min(o, c)
        fac = (a / c) if (a is not None and math.isfinite(a) and a > 0 and c > 0) else 1.0
        rows.append({
            "date": dt,
            "open": float(o * fac),
            "high": float(h * fac),
            "low": float(l * fac),
            "close": float(c * fac),
        })
        seen.add(dt)
    rows.sort(key=lambda x: x["date"])
    return rows


def fetch_fred_csv(series_id: str) -> Dict[str, float]:
    import requests

    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    last_err = None
    r = None
    for attempt in range(3):
        try:
            r = requests.get(url, headers=FRED_HEADERS, timeout=30)
            r.raise_for_status()
            last_err = None
            break
        except Exception as e:
            last_err = e
            if attempt == 2:
                raise
            time.sleep(0.6 * (attempt + 1))
    if last_err is not None or r is None:
        raise last_err
    r.raise_for_status()
    out: Dict[str, float] = {}
    for line in r.text.splitlines()[1:]:
        parts = line.strip().split(",")
        if len(parts) < 2 or not parts[1] or parts[1] == ".":
            continue
        try:
            v = float(parts[1])
            if math.isfinite(v):
                out[parts[0]] = v
        except ValueError:
            pass
    return out


def mean(xs: List[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def std(xs: List[float]) -> float:
    n = len(xs)
    if n < 2:
        return 0.0
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))


def stats_bucket(xs: List[float], annual_factor: float = 12.0, tail_thresh: float = -0.05) -> Dict[str, Any]:
    n = len(xs)
    if n == 0:
        return {"n": 0}
    m = mean(xs)
    sd = std(xs)
    win = sum(1 for x in xs if x > 0) / n
    tail = sum(1 for x in xs if x <= tail_thresh) / n
    sr = (m / sd) * math.sqrt(annual_factor) if sd > 1e-12 else 0.0
    return {
        "n": n,
        "avg_pct": round(m * 100.0, 3),
        "med_pct": round(sorted(xs)[n // 2] * 100.0, 3),
        "win_rate_pct": round(win * 100.0, 2),
        "tail_le_thresh_pct": round(tail * 100.0, 2),
        "ann_sharpe": round(sr, 3),
    }


def fwd_open_return(opens: List[Optional[float]], signal_i: int, horizon: int) -> Optional[float]:
    """Signal at close[signal_i] fills at open[signal_i+1]; exit open[signal_i+1+horizon]."""
    entry = signal_i + 1
    exit_i = signal_i + 1 + horizon
    if entry < 0 or exit_i >= len(opens):
        return None
    o0, o1 = opens[entry], opens[exit_i]
    if o0 is None or o1 is None:
        return None
    if not (math.isfinite(o0) and math.isfinite(o1) and o0 > 0):
        return None
    return o1 / o0 - 1.0


def forward_max_dd_open(opens: List[Optional[float]], signal_i: int, horizon: int) -> Optional[float]:
    """Max drawdown on the open path from open[signal_i+1] through open[signal_i+1+horizon]."""
    entry = signal_i + 1
    exit_i = signal_i + 1 + horizon
    if entry < 0 or exit_i >= len(opens):
        return None
    base = opens[entry]
    if base is None or not math.isfinite(base) or base <= 0:
        return None
    peak = base
    mdd = 0.0
    for j in range(entry, exit_i + 1):
        c = opens[j]
        if c is None or not math.isfinite(c) or c <= 0:
            return None
        if c > peak:
            peak = c
        mdd = max(mdd, 1.0 - c / peak)
    return -mdd


def calc_ema(vals: List[float], period: int) -> List[float]:
    k = 2.0 / (period + 1.0)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def calc_atr14(rows: List[Dict[str, Any]], period: int = 14) -> List[Optional[float]]:
    n = len(rows)
    trs: List[float] = [rows[0]["high"] - rows[0]["low"]]
    for i in range(1, n):
        pc = rows[i - 1]["close"]
        h, l = rows[i]["high"], rows[i]["low"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    atrs: List[Optional[float]] = [None] * n
    if n < period:
        return atrs
    sm = sum(trs[:period]) / period
    atrs[period - 1] = sm
    for i in range(period, n):
        sm = (sm * (period - 1) + trs[i]) / period
        atrs[i] = sm
    return atrs


def pct_rank(window: List[float], val: float) -> float:
    if not window:
        return 50.0
    cnt = sum(1 for x in window if x <= val)
    return 100.0 * cnt / len(window)


def lo_adjusted_sharpe(rets: List[float], max_lag: int = 10, ann: float = 252.0) -> Tuple[float, float]:
    n = len(rets)
    if n < 30:
        return 0.0, 0.0
    m = mean(rets)
    sd = std(rets)
    if sd < 1e-12:
        return 0.0, 0.0
    naive = (m / sd) * math.sqrt(ann)
    var = sum((x - m) ** 2 for x in rets) / n
    eta = 1.0
    for k in range(1, min(max_lag, n // 4) + 1):
        cov = sum((rets[t] - m) * (rets[t - k] - m) for t in range(k, n)) / n
        rho = cov / var if var > 1e-18 else 0.0
        eta += 2.0 * (1.0 - k / (max_lag + 1.0)) * rho
    lo_sr = naive / math.sqrt(max(eta, 0.1))
    return round(naive, 3), round(lo_sr, 3)


def eval_daily_strategy(
    rows: List[Dict[str, Any]],
    signals: List[int],
    cost_bps: float = 5.0,
    return_path: bool = False,
) -> Dict[str, Any]:
    """signals[i] in {0, 1} computed at close[i], filled at open[i+1].

    Position decided at t earns open[t+1] -> open[t+2]. Fee is one-way on |Δpos|.
    """
    fee = cost_bps / 10000.0
    pos = 0
    rets: List[float] = []
    held: List[int] = []
    trades = 0
    n = min(len(rows), len(signals))
    for i in range(0, max(n - 2, 0)):
        target = int(signals[i])
        cost = abs(target - pos) * fee
        o1 = rows[i + 1]["open"]
        o2 = rows[i + 2]["open"]
        r_mkt = (o2 / o1 - 1.0) if (o1 and o1 > 0 and o2 and o2 > 0) else 0.0
        r = target * r_mkt - cost
        if target != pos:
            trades += 1
        pos = target
        rets.append(r)
        held.append(pos)
    if not rets:
        out = {"n": 0, "days": 0, "sample_size_n": 0}
        if return_path:
            out["rets"] = []
            out["held"] = []
        return out
    eq = peak = 1.0
    mdd = 0.0
    nav = [1.0]
    for r in rets:
        eq *= (1.0 + r)
        peak = max(peak, eq)
        mdd = max(mdd, 1.0 - eq / peak)
        nav.append(eq)
    yrs = len(rets) / 252.0
    cagr = (eq ** (1.0 / yrs) - 1.0) if yrs > 0 and eq > 0 else 0.0
    naive_sr, lo_sr = lo_adjusted_sharpe(rets, max_lag=10, ann=252.0)
    out = {
        "days": len(rets),
        "sample_size_n": len(rets),
        "cagr_pct": round(cagr * 100.0, 2),
        "max_dd_pct": round(mdd * 100.0, 2),
        "sharpe_naive": naive_sr,
        "sharpe_lo": lo_sr,
        "calmar": round((cagr / mdd), 2) if mdd > 1e-6 else 0.0,
        "trades": trades,
        "time_in_mkt_pct": round(100.0 * sum(held) / max(len(held), 1), 1),
        "execution": EXECUTION_CONVENTION,
        "fee_oneway_bps": FEE_ONEWAY_BPS,
    }
    if return_path:
        out["rets"] = rets
        out["held"] = held
        out["nav"] = nav
    return out


def _month_end_dates(dates: List[str]) -> List[str]:
    me_by_ym: Dict[str, str] = {}
    for d in dates:
        me_by_ym[d[:7]] = d
    return [me_by_ym[ym] for ym in sorted(me_by_ym)]


def lagged_month_open_return(dates: List[str], opens: List[float], d_signal: str, d_exit_month_end: str) -> Optional[float]:
    """Month-end close signal on d_signal fills next open; exit open after next month-end."""
    idx = {d: i for i, d in enumerate(dates)}
    if d_signal not in idx or d_exit_month_end not in idx:
        return None
    i = idx[d_signal]
    j = idx[d_exit_month_end]
    return fwd_open_return(opens, i, j - i)


def run_study_1() -> Dict[str, Any]:
    print("Study 1: Rates x HY OAS 2x2 quadrants + 252d percentile...")
    gspc_rows = fetch_yahoo_ohlc("^GSPC", start_ts=820454400)
    gspc_close = {r["date"]: r["close"] for r in gspc_rows}
    gspc_open = {r["date"]: r["open"] for r in gspc_rows}
    dgs10 = fetch_fred_csv("DGS10")
    hy = fetch_fred_csv("BAMLH0A0HYM2")
    common = sorted(set(gspc_close) & set(dgs10) & set(hy))
    opens = [gspc_open[d] for d in common]
    pct_r, pct_hy = {}, {}
    d_vals = [dgs10[d] for d in common]
    h_vals = [hy[d] for d in common]
    for i, d in enumerate(common):
        if i >= 251:
            pct_r[d] = pct_rank(d_vals[i - 251:i + 1], d_vals[i])
            pct_hy[d] = pct_rank(h_vals[i - 251:i + 1], h_vals[i])

    mes = _month_end_dates(common)

    contemp: Dict[str, List[float]] = {k: [] for k in ("R_UP_HY_TIGHT", "R_UP_HY_WIDE", "R_DN_HY_TIGHT", "R_DN_HY_WIDE")}
    lagged: Dict[str, List[float]] = {k: [] for k in ("R_UP_HY_TIGHT", "R_UP_HY_WIDE", "R_DN_HY_TIGHT", "R_DN_HY_WIDE")}
    pct_lagged: Dict[str, List[float]] = {k: [] for k in ("LOW_R_LOW_HY", "HIGH_R_LOW_HY", "LOW_R_HIGH_HY", "HIGH_R_HIGH_HY")}

    for i in range(1, len(mes)):
        d0, d1 = mes[i - 1], mes[i]
        dr = dgs10[d1] - dgs10[d0]
        dh = hy[d1] - hy[d0]
        ret = gspc_close[d1] / gspc_close[d0] - 1.0
        q = ("R_UP_" if dr > 0 else "R_DN_") + ("HY_TIGHT" if dh < 0 else "HY_WIDE")
        contemp[q].append(ret)
        if i + 1 < len(mes):
            d2 = mes[i + 1]
            ret_next = lagged_month_open_return(common, opens, d1, d2)
            if ret_next is None:
                continue
            lagged[q].append(ret_next)
            if d1 in pct_r and d1 in pct_hy:
                pq = ("HIGH_R_" if pct_r[d1] >= 50 else "LOW_R_") + ("HIGH_HY" if pct_hy[d1] >= 50 else "LOW_HY")
                pct_lagged[pq].append(ret_next)

    all_m = [gspc_close[mes[i]] / gspc_close[mes[i - 1]] - 1.0 for i in range(1, len(mes))]
    return {
        "window": f"{mes[0]} ~ {mes[-1]}",
        "months": len(mes) - 1,
        "sample_size_n": len(mes) - 1,
        "daily_overlap": len(common),
        "execution": EXECUTION_CONVENTION,
        "fee_oneway_bps": FEE_ONEWAY_BPS,
        "baseline_all_months": stats_bucket(all_m, 12.0, -0.05),
        "contemporaneous_2x2": {k: stats_bucket(v, 12.0, -0.05) for k, v in contemp.items()},
        "lagged_next_month_2x2": {k: stats_bucket(v, 12.0, -0.05) for k, v in lagged.items()},
        "lagged_252d_pct_2x2": {k: stats_bucket(v, 12.0, -0.05) for k, v in pct_lagged.items()},
    }


def breadth_states(dates: List[str], spy_c: List[float], sec_maps: Dict[str, Dict[str, float]], syms: List[str]):
    """Causal breadth labels at each date using closes through that date."""
    emas = {s: calc_ema([sec_maps[s][d] for d in dates], 20) for s in syms}
    breadth = []
    n_beat_5d = []
    for i in range(len(dates)):
        b = sum(1 for s in syms if sec_maps[s][dates[i]] > emas[s][i])
        breadth.append(b)
        if i >= 5:
            sr = spy_c[i] / spy_c[i - 5] - 1.0
            beat = sum(1 for s in syms if (sec_maps[s][dates[i]] / sec_maps[s][dates[i - 5]] - 1.0) > sr)
            n_beat_5d.append(beat)
        else:
            n_beat_5d.append(0)

    n_sec = len(syms)
    hi_cut = int(math.ceil(n_sec * 0.72))
    lo_cut = int(math.floor(n_sec * 0.30))
    labels = []
    for i in range(len(dates)):
        if i < 25:
            labels.append([])
            continue
        b = breadth[i]
        if b >= hi_cut:
            grp = "HIGH_BREADTH"
        elif b <= lo_cut:
            grp = "LOW_BREADTH"
        else:
            grp = "MID_BREADTH"
        spy_5d = spy_c[i] / spy_c[i - 5] - 1.0
        db = breadth[i] - breadth[i - 5]
        extra = None
        if spy_5d > 0 and db < 0:
            extra = "DIV_UP_FALL_BREADTH"
        elif spy_5d > 0 and db >= 0:
            extra = "HEALTHY_UP_RISE_BREADTH"
        labels.append([grp, extra] if extra else [grp])
    return breadth, labels, hi_cut, lo_cut


def eval_breadth_set(label: str, syms: List[str], spy_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    spy_map_c = {r["date"]: r["close"] for r in spy_rows}
    spy_map_o = {r["date"]: r["open"] for r in spy_rows}
    sec_maps = {}
    for s in syms:
        rows = fetch_yahoo_ohlc(s, start_ts=915148800)
        sec_maps[s] = {r["date"]: r["close"] for r in rows}
    common = set(spy_map_c)
    for s in syms:
        common &= set(sec_maps[s])
    dates = sorted(common)
    spy_c = [spy_map_c[d] for d in dates]
    spy_o = [spy_map_o[d] for d in dates]
    _breadth, labels, hi_cut, lo_cut = breadth_states(dates, spy_c, sec_maps, syms)
    n_sec = len(syms)

    buckets = {"HIGH_BREADTH": [], "MID_BREADTH": [], "LOW_BREADTH": [], "DIV_UP_FALL_BREADTH": [], "HEALTHY_UP_RISE_BREADTH": []}
    for i, tags in enumerate(labels):
        for tag in tags:
            buckets[tag].append(i)

    out = {
        "label": label,
        "sectors": n_sec,
        "window": f"{dates[25]} ~ {dates[-1]}",
        "days": len(dates) - 25,
        "sample_size_n": len(dates) - 25,
        "hi_cut": f">={hi_cut}/{n_sec}",
        "lo_cut": f"<={lo_cut}/{n_sec}",
        "execution": EXECUTION_CONVENTION,
        "regimes": {},
    }
    for tag, idxs in buckets.items():
        r_out = {}
        for h in (5, 21, 63):
            f_rets = [r for i in idxs if (r := fwd_open_return(spy_o, i, h)) is not None]
            f_dds = [dd for i in idxs if (dd := forward_max_dd_open(spy_o, i, h)) is not None]
            st = stats_bucket(f_rets, 252.0 / h, -0.05)
            st["avg_fwd_mdd_pct"] = round(mean(f_dds) * 100.0, 2) if f_dds else 0.0
            r_out[f"fwd_{h}d"] = st
        out["regimes"][tag] = r_out
    return out


def run_study_2() -> Dict[str, Any]:
    print("Study 2: 11-sector breadth & 5d excess rotation...")
    spy_rows = fetch_yahoo_ohlc("SPY", start_ts=915148800)
    spdr_11 = ["XLK", "XLF", "XLV", "XLE", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC"]
    spdr_9 = ["XLK", "XLF", "XLV", "XLE", "XLI", "XLY", "XLP", "XLU", "XLB"]
    return {
        "execution": EXECUTION_CONVENTION,
        "fee_oneway_bps": FEE_ONEWAY_BPS,
        "sectors_11": eval_breadth_set("11_SPDR_2018_2026", spdr_11, spy_rows),
        "sectors_9_robustness": eval_breadth_set("9_SPDR_1999_2026", spdr_9, spy_rows),
    }


def study3_signals(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Causal Study-3 buckets and {0,1} signals using OHLCV through each close."""
    atrs = calc_atr14(rows, 14)
    n = len(rows)
    closes = [r["close"] for r in rows]
    opens = [r["open"] for r in rows]
    buckets_5: Dict[str, List[float]] = {"<0": [], "0-0.5": [], "0.5-1.0": [], ">1.0": []}
    buckets_21: Dict[str, List[float]] = {"<0": [], "0-0.5": [], "0.5-1.0": [], ">1.0": []}
    bucket_at: List[Optional[str]] = [None] * n

    sig_bh = [1] * n
    sig_ma55 = [0] * n
    sig_brk = [0] * n
    sig_fade_cap = [1] * n
    pos_brk = 0
    pos_cap = 1
    for i in range(55, n):
        atr = atrs[i]
        if atr is None or atr <= 1e-8:
            continue
        hi20 = max(rows[j]["high"] for j in range(i - 20, i))
        ext = (closes[i] - hi20) / atr
        if ext < 0:
            bk = "<0"
        elif ext < 0.5:
            bk = "0-0.5"
        elif ext < 1.0:
            bk = "0.5-1.0"
        else:
            bk = ">1.0"
        bucket_at[i] = bk
        r5 = fwd_open_return(opens, i, 5)
        r21 = fwd_open_return(opens, i, 21)
        if r5 is not None:
            buckets_5[bk].append(r5)
        if r21 is not None:
            buckets_21[bk].append(r21)

        ma55 = sum(closes[i - 54:i + 1]) / 55.0
        sig_ma55[i] = 1 if closes[i] > ma55 else 0

        if ext > 0:
            pos_brk = 1
        elif ext < -0.5:
            pos_brk = 0
        sig_brk[i] = pos_brk

        if ext > 1.0:
            pos_cap = 0
        elif ext < 0.5:
            pos_cap = 1
        sig_fade_cap[i] = pos_cap

    return {
        "bucket_at": bucket_at,
        "buckets_5": buckets_5,
        "buckets_21": buckets_21,
        "sig_bh": sig_bh,
        "sig_ma55": sig_ma55,
        "sig_brk": sig_brk,
        "sig_fade_cap": sig_fade_cap,
    }


def run_study_3() -> Dict[str, Any]:
    print("Study 3: Normalized breakout extension (Close - prior_20d_High)/ATR14...")
    out = {}
    for sym in ("SPY", "QQQ", "GLD", "GC=F", "518880.SS"):
        try:
            rows = fetch_yahoo_ohlc(sym, start_ts=1072915200)
        except Exception as e:
            out[sym] = {"status": f"待核 ({e})"}
            continue
        n = len(rows)
        computed = study3_signals(rows)
        sub_rows = rows[55:]
        out[sym] = {
            "window": f"{rows[55]['date']} ~ {rows[-1]['date']}",
            "days": n - 55,
            "sample_size_n": n - 55,
            "execution": EXECUTION_CONVENTION,
            "fee_oneway_bps": FEE_ONEWAY_BPS,
            "fwd_5d_buckets": {k: stats_bucket(v, 252.0 / 5.0, -0.03) for k, v in computed["buckets_5"].items()},
            "fwd_21d_buckets": {k: stats_bucket(v, 12.0, -0.05) for k, v in computed["buckets_21"].items()},
            "strategies_5bp": {
                "BUY_HOLD": eval_daily_strategy(sub_rows, computed["sig_bh"][55:], 5.0),
                "MA55": eval_daily_strategy(sub_rows, computed["sig_ma55"][55:], 5.0),
                "BREAKOUT_LONG_0_m0.5": eval_daily_strategy(sub_rows, computed["sig_brk"][55:], 5.0),
                "AVOID_CHASE_GT1": eval_daily_strategy(sub_rows, computed["sig_fade_cap"][55:], 5.0),
            },
        }
        print(f"  {sym}: {n-55}d ({rows[55]['date']}~{rows[-1]['date']})")
    return out


def gold_oil_regimes(
    common: List[str],
    ratios: List[float],
    gc: Dict[str, float],
    oil: Dict[str, float],
    lb: int,
) -> Dict[str, List[int]]:
    """Causal gold/oil percentile regimes at each date using data through that close."""
    regimes: Dict[str, List[int]] = {
        "LOW_LT20": [],
        "MID_20_80": [],
        "HIGH_GT80": [],
        "HIGH_GOLD_UP_LED": [],
        "HIGH_OIL_DN_LED": [],
    }
    labels: List[Optional[str]] = [None] * len(common)
    for i in range(lb - 1, len(common)):
        pr = pct_rank(ratios[i - lb + 1:i + 1], ratios[i])
        if pr < 20.0:
            regimes["LOW_LT20"].append(i)
            labels[i] = "LOW_LT20"
        elif pr > 80.0:
            regimes["HIGH_GT80"].append(i)
            labels[i] = "HIGH_GT80"
            if i >= 63:
                dg = gc[common[i]] / gc[common[i - 63]] - 1.0
                do = oil[common[i]] / oil[common[i - 63]] - 1.0
                if dg > 0 and abs(dg) >= abs(do):
                    regimes["HIGH_GOLD_UP_LED"].append(i)
                elif do < 0 and abs(do) > abs(dg):
                    regimes["HIGH_OIL_DN_LED"].append(i)
        else:
            regimes["MID_20_80"].append(i)
            labels[i] = "MID_20_80"
    regimes["_labels"] = labels  # type: ignore[assignment]
    return regimes


def study4_forward_buckets(
    idxs: List[int],
    opens: List[Optional[float]],
    horizons: Tuple[int, ...] = (21, 63, 126),
) -> Dict[str, Any]:
    h_out = {}
    for h in horizons:
        rets = [r for i in idxs if (r := fwd_open_return(opens, i, h)) is not None]
        h_out[f"fwd_{h}d"] = stats_bucket(rets, 252.0 / h, -0.05)
    return h_out


def run_study_4() -> Dict[str, Any]:
    print("Study 4: Gold/Oil ratio multi-horizon percentiles (252/756/1260/2520d)...")
    gc_rows = fetch_yahoo_ohlc("GC=F", start_ts=946684800)
    spy_rows = fetch_yahoo_ohlc("SPY", start_ts=946684800)
    gld_rows = fetch_yahoo_ohlc("GLD", start_ts=1072915200)
    xle_rows = fetch_yahoo_ohlc("XLE", start_ts=946684800)
    gc = {r["date"]: r["close"] for r in gc_rows}
    oil = {d: v for d, v in fetch_fred_csv("DCOILWTICO").items() if v > 1.0}
    spy_o = {r["date"]: r["open"] for r in spy_rows}
    gld_o = {r["date"]: r["open"] for r in gld_rows}
    xle_o = {r["date"]: r["open"] for r in xle_rows}

    common = sorted(set(gc) & set(oil) & set(spy_o) & set(xle_o))
    ratios = [gc[d] / oil[d] for d in common]
    assets = {
        "SPY": [spy_o[d] for d in common],
        "XLE": [xle_o[d] for d in common],
        "GLD": [gld_o.get(d) for d in common],
    }

    out: Dict[str, Any] = {
        "window": f"{common[0]} ~ {common[-1]}",
        "days": len(common),
        "sample_size_n": len(common),
        "oil_source": "FRED DCOILWTICO (>1.0 USD/bbl filter)",
        "execution": EXECUTION_CONVENTION,
        "fee_oneway_bps": FEE_ONEWAY_BPS,
        "forward_return": "open[t+1] -> open[t+1+h]",
        "lookbacks": {},
    }
    for lb in (252, 756, 1260, 2520):
        regimes = gold_oil_regimes(common, ratios, gc, oil, lb)
        regimes.pop("_labels", None)
        lb_out: Dict[str, Any] = {"start_date": common[lb - 1], "sample_size_n": len(common) - (lb - 1)}
        for rname, idxs in regimes.items():
            a_out = {}
            for aname, arr in assets.items():
                a_out[aname] = study4_forward_buckets(idxs, arr)
            lb_out[rname] = a_out
        out["lookbacks"][str(lb)] = lb_out
    return out


def main():
    s1 = run_study_1()
    s2 = run_study_2()
    s3 = run_study_3()
    s4 = run_study_4()
    n_candidates = [
        s1.get("sample_size_n") or 0,
        (s2.get("sectors_11") or {}).get("sample_size_n") or 0,
        s4.get("sample_size_n") or 0,
    ]
    res = {
        "id": "EXP-040",
        "mode": "READ_ONLY_OBSERVATION",
        "isolated": True,
        "isolated_from_trading_weights": True,
        "override_hard_veto": False,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "execution": EXECUTION_CONVENTION,
        "fee_oneway_bps": FEE_ONEWAY_BPS,
        "sample_size_n": int(max(n_candidates)),
        "study1_rates_hy_2x2": s1,
        "study2_sector_breadth": s2,
        "study3_breakout_extension": s3,
        "study4_gold_oil_ratio": s4,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print("SAVED:", OUT_JSON)


if __name__ == "__main__":
    main()
