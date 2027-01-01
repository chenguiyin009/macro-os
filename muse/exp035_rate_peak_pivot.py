# -*- coding: utf-8 -*-
"""
EXP-035: 2027 Rate-Peak Pivot Cross-Market Observation Strategy (READ-ONLY)
Strictly isolated from USD Portfolio v2.0 and RMB Dividend v2.2 (EXP-034).

Research grounding:
- LPL Research (2026-09): Post-hike returns bifurcate by recession vs growth/AI regime.
- Schroders / Boston Partners (2024): Small caps (IWM) lead >1000bp post-first-cut via refinancing relief.
- Eastspring: DXY weakening trend is the primary structural catalyst for EM vs DM.
- Longbridge (2026-12) & iFAST (2026): Cheap valuations alone fail without denominator relief.

Design:
- Macro Pivot Gate (M): US10Y (^TNX) < MA55 AND DXY (DX-Y.NYB) < MA55
- Asset Trend Gate (T): Close >= MA55 (2d >= 1.005*MA55 enter, 3d < MA55 exit)
- Inactive sleeves park in BIL (actual cash/T-bill ETF total return).
"""

import argparse
import json
import math
import time
import datetime
from pathlib import Path
import requests
import numpy as np
import pandas as pd

DEFAULT_OUTPUT = Path(__file__).resolve().parent / "exp035_results.json"

UA = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
HEADERS = {"User-Agent": UA, "Accept-Encoding": "identity"}

ASSETS = {
    "TLT": ("TLT", "美债20Y+长久期", "MACRO_BOND"),
    "GLD": ("GLD", "黄金ETF", "MACRO_GOLD"),
    "0388.HK": ("0388.HK", "港交所", "OFFSHORE_HK"),
    "KWEB": ("KWEB", "中概互联", "OFFSHORE_CN"),
    "EEM": ("EEM", "新兴市场ETF", "OFFSHORE_EM"),
    "EWY": ("EWY", "韩国ETF(去中国)", "OFFSHORE_EM"),
    "IWM": ("IWM", "罗素2000小盘", "US_RATE_SENS"),
    "VNQ": ("VNQ", "美国REITs", "US_RATE_SENS"),
    "XBI": ("XBI", "美国生物科技", "US_RATE_SENS"),
    "SCHW": ("SCHW", "嘉信理财", "US_BROKER"),
}
CORE4 = ["0388.HK", "IWM", "TLT", "GLD"]
MACRO_SYMS = {"TNX": "^TNX", "DXY": "DX-Y.NYB", "BIL": "BIL"}


def fetch_adj(sym, rng="10y"):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval=1d"
    for attempt in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=15)
            r.raise_for_status()
            res = r.json()["chart"]["result"][0]
            ts = res["timestamp"]
            adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose")
            cls = adj if adj and any(x is not None for x in adj) else res["indicators"]["quote"][0]["close"]
            rows = {}
            for t, c in zip(ts, cls):
                if c is not None and c > 0:
                    dt = datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%d")
                    rows[dt] = float(c)
            s = pd.Series(rows).sort_index()
            s.index = pd.to_datetime(s.index)
            return s
        except Exception as e:
            if attempt == 2:
                raise
            time.sleep(0.5)


def compute_metrics(nav: pd.Series, rf_series: pd.Series = None):
    if len(nav) < 5:
        return {}
    years = (nav.index[-1] - nav.index[0]).days / 365.25
    tot = float(nav.iloc[-1] / nav.iloc[0] - 1.0)
    cagr = float((nav.iloc[-1] / nav.iloc[0]) ** (1.0 / years) - 1.0) if years > 0 else 0.0
    rets = nav.pct_change().dropna()
    if rf_series is not None:
        rf_r = rf_series.reindex(nav.index).ffill().pct_change().reindex(rets.index).fillna(0.0)
        ex = rets - rf_r
    else:
        ex = rets - (0.03 / 252.0)
    sharpe = float(ex.mean() * 252.0 / (rets.std() * math.sqrt(252.0))) if rets.std() > 0 else 0.0
    dd = nav / nav.cummax() - 1.0
    mdd = float(-dd.min())
    calmar = float(cagr / mdd) if mdd > 0 else 0.0
    vol = float(rets.std() * math.sqrt(252.0))
    return {
        "tot_pct": round(tot * 100, 2),
        "cagr_pct": round(cagr * 100, 2),
        "sharpe": round(sharpe, 3),
        "mdd_pct": round(mdd * 100, 2),
        "calmar": round(calmar, 3),
        "vol_pct": round(vol * 100, 2),
    }


def backtest(df, tickers, mode="dual_and", ma_win=55, fee_oneway=0.001, start="2018-06-01", end="2026-12-30"):
    dates = df.loc[start:end].index
    n_legs = len(tickers)
    w_leg = 1.0 / n_legs

    # Causal state per asset
    active = {t: False for t in tickers}
    above_cnt = {t: 0 for t in tickers}
    below_cnt = {t: 0 for t in tickers}

    tnx_ma = df["TNX"].rolling(ma_win).mean()
    dxy_ma = df["DXY"].rolling(ma_win).mean()
    asset_ma = {t: df[t].rolling(ma_win).mean() for t in tickers}

    nav = 1.0
    navs = []
    cur_w = {"BIL": 1.0}
    turnover = 0.0
    switches = 0

    for i, dt in enumerate(dates):
        if i > 0:
            prev_dt = dates[i - 1]
            port_r = 0.0
            for k, wk in cur_w.items():
                p0, p1 = df.loc[prev_dt, k], df.loc[dt, k]
                r = (p1 / p0 - 1.0) if (pd.notna(p0) and pd.notna(p1) and p0 > 0) else 0.0
                port_r += wk * r
            nav *= (1.0 + port_r)
            new_w = {}
            for k, wk in cur_w.items():
                p0, p1 = df.loc[prev_dt, k], df.loc[dt, k]
                r = (p1 / p0 - 1.0) if (pd.notna(p0) and pd.notna(p1) and p0 > 0) else 0.0
                new_w[k] = wk * (1.0 + r) / (1.0 + port_r)
            cur_w = new_w

        # Macro state (causal close)
        tnx_ok = bool(pd.notna(tnx_ma.loc[dt]) and df.loc[dt, "TNX"] < tnx_ma.loc[dt])
        dxy_ok = bool(pd.notna(dxy_ma.loc[dt]) and df.loc[dt, "DXY"] < dxy_ma.loc[dt])
        macro_and = tnx_ok and dxy_ok
        macro_or = tnx_ok or dxy_ok

        target = {}
        for t in tickers:
            px = df.loc[dt, t]
            ma = asset_ma[t].loc[dt]
            if pd.isna(px) or pd.isna(ma) or ma <= 0:
                target[t] = 0.0
                continue
            if px < ma:
                below_cnt[t] += 1
                above_cnt[t] = 0
            elif px >= ma * 1.005:
                above_cnt[t] += 1
                below_cnt[t] = 0
            else:
                below_cnt[t] = 0
                above_cnt[t] = 0

            if active[t] and below_cnt[t] >= 3:
                active[t] = False
                switches += 1
            elif (not active[t]) and above_cnt[t] >= 2:
                active[t] = True
                switches += 1

            if mode == "buy_hold":
                on = True
            elif mode == "ma55_only":
                on = active[t]
            elif mode == "macro_and_only":
                on = macro_and
            elif mode == "dual_and":
                on = macro_and and active[t]
            elif mode == "dual_or":
                on = macro_or and active[t]
            else:
                raise ValueError(mode)
            target[t] = w_leg if on else 0.0

        target["BIL"] = max(0.0, 1.0 - sum(target.values()))

        # Rebalance only on state change (or day 0)
        all_keys = set(cur_w.keys()) | set(target.keys())
        need = (i == 0) or any(
            (target.get(k, 0.0) == 0.0 and cur_w.get(k, 0.0) > 1e-6)
            or (cur_w.get(k, 0.0) == 0.0 and target.get(k, 0.0) > 1e-6)
            for k in tickers
        )
        if need:
            one_way = sum(abs(target.get(k, 0.0) - cur_w.get(k, 0.0)) for k in all_keys) / 2.0
            if i > 0:
                nav *= (1.0 - one_way * fee_oneway * 2.0)
                turnover += one_way
            cur_w = {k: v for k, v in target.items() if v > 1e-9}

        navs.append(nav)

    s = pd.Series(navs, index=dates)
    years = (dates[-1] - dates[0]).days / 365.25
    is_s = s.loc[:"2022-12-31"]
    oos_s = s.loc["2023-01-01":]
    # Sub-cycles: 2018-12~2019-12 (pause/cut), 2023-07~2024-12 (pause/Sep24 cut), 2026-01~2026-12 (renewed hike)
    c19 = s.loc["2018-12-01":"2019-12-31"]
    c24 = s.loc["2023-07-01":"2024-12-31"]
    c26 = s.loc["2026-01-01":]

    return {
        "full": compute_metrics(s, df["BIL"]),
        "is_2018_2022": compute_metrics(is_s, df["BIL"]),
        "oos_2023_2026": compute_metrics(oos_s, df["BIL"]),
        "cycle_2019_pivot_pct": round((c19.iloc[-1] / c19.iloc[0] - 1) * 100, 2) if len(c19) > 5 else None,
        "cycle_2023_24_pause_cut_pct": round((c24.iloc[-1] / c24.iloc[0] - 1) * 100, 2) if len(c24) > 5 else None,
        "cycle_2026_hike_pct": round((c26.iloc[-1] / c26.iloc[0] - 1) * 100, 2) if len(c26) > 5 else None,
        "ann_turnover_pct": round((turnover / years) * 100, 1) if years > 0 else 0.0,
        "switches": switches,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="EXP-035 read-only rate-peak pivot tracker")
    parser.add_argument("--as-of", default=datetime.date.today().isoformat(), help="Inclusive end date YYYY-MM-DD")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="Output JSON path")
    args = parser.parse_args(argv)
    as_of = args.as_of
    output_path = Path(args.output)
    if not output_path.is_absolute():
        output_path = (Path.cwd() / output_path).resolve()

    raw = {}
    for k, (sym, _, _) in ASSETS.items():
        raw[k] = fetch_adj(sym, "10y")
    for k, sym in MACRO_SYMS.items():
        raw[k] = fetch_adj(sym, "10y")

    df = pd.DataFrame(raw).sort_index().ffill()
    all_tickers = list(ASSETS.keys())

    # Current live snapshot for the standalone tracker
    last_dt = df.loc[:as_of].index[-1]
    tnx_now = float(df.loc[last_dt, "TNX"])
    tnx_ma55 = float(df["TNX"].rolling(55).mean().loc[last_dt])
    dxy_now = float(df.loc[last_dt, "DXY"])
    dxy_ma55 = float(df["DXY"].rolling(55).mean().loc[last_dt])
    tnx_ok = tnx_now < tnx_ma55
    dxy_ok = dxy_now < dxy_ma55

    asset_rows = []
    for k, (sym, name, bucket) in ASSETS.items():
        s = df[k].dropna()
        dt = s.index[-1]
        px = float(s.iloc[-1])
        prev = float(s.iloc[-2]) if len(s) >= 2 else px
        h52 = float(s.iloc[-252:].max()) if len(s) >= 252 else float(s.max())
        ma55 = float(s.iloc[-55:].mean()) if len(s) >= 55 else px
        ma200 = float(s.iloc[-200:].mean()) if len(s) >= 200 else px
        above55 = px >= ma55
        dual_green = bool(tnx_ok and dxy_ok and above55)
        asset_rows.append({
            "ticker": k,
            "name": name,
            "bucket": bucket,
            "date": dt.strftime("%Y-%m-%d"),
            "close": round(px, 2),
            "chg_1d_pct": round((px / prev - 1) * 100, 2),
            "h52": round(h52, 2),
            "dd_52w_pct": round((px / h52 - 1) * 100, 2),
            "ma55": round(ma55, 2),
            "dist_ma55_pct": round((px / ma55 - 1) * 100, 2),
            "ma200": round(ma200, 2),
            "above_ma55": above55,
            "dual_gate_status": "GREEN" if dual_green else ("WATCH" if above55 else "OFF"),
        })

    variants = [
        ("BH_10_EW", all_tickers, "buy_hold", "10 标的等权持有"),
        ("BH_0388_HK", ["0388.HK"], "buy_hold", "单押 0388.HK 持有"),
        ("A_MA55_ONLY_10", all_tickers, "ma55_only", "仅资产 MA55 趋势过滤"),
        ("B_MACRO_AND_ONLY_10", all_tickers, "macro_and_only", "仅宏观拐点(10Y&DXY<MA55)"),
        ("C_DUAL_AND_10", all_tickers, "dual_and", "双门控(宏观AND+资产MA55) 10标的"),
        ("D_DUAL_OR_10", all_tickers, "dual_or", "宽松双门控(宏观OR+资产MA55) 10标的"),
        ("E_DUAL_AND_CORE4", CORE4, "dual_and", "双门控 核心4腿(0388/IWM/TLT/GLD)"),
        ("F_MA55_CORE4", CORE4, "ma55_only", "仅 MA55 核心4腿(0388/IWM/TLT/GLD)"),
    ]

    results = []
    for vid, tks, mode, label in variants:
        r = backtest(df, tks, mode=mode, end=as_of)
        r["id"] = vid
        r["label"] = label
        results.append(r)
        f, o = r["full"], r["oos_2023_2026"]
        print(
            f"{vid:20s} | Tot={f['tot_pct']:6.1f}% | CAGR={f['cagr_pct']:5.2f}% | Sh={f['sharpe']:+.3f} | "
            f"MDD={f['mdd_pct']:5.2f}% | Cal={f['calmar']:.3f} | OOS_CAGR={o['cagr_pct']:5.2f}% OOS_MDD={o['mdd_pct']:5.2f}% | "
            f"19={r['cycle_2019_pivot_pct']:+5.1f}% 23-24={r['cycle_2023_24_pause_cut_pct']:+5.1f}% 26={r['cycle_2026_hike_pct']:+5.1f}%"
        )

    out = {
        "id": "EXP-035",
        "as_of": last_dt.strftime("%Y-%m-%d"),
        "mode": "READ_ONLY_OBSERVATION",
        "window": f"2018-06-01 ~ {as_of}",
        "macro_thermometer": {
            "tnx_close": round(tnx_now, 3),
            "tnx_ma55": round(tnx_ma55, 3),
            "tnx_below_ma55": tnx_ok,
            "dxy_close": round(dxy_now, 3),
            "dxy_ma55": round(dxy_ma55, 3),
            "dxy_below_ma55": dxy_ok,
            "macro_pivot_state": "GREEN" if (tnx_ok and dxy_ok) else ("MIXED" if (tnx_ok or dxy_ok) else "RED_HIKING"),
        },
        "assets": asset_rows,
        "variants": results,
        "bil_benchmark": compute_metrics(df.loc["2018-06-01":as_of, "BIL"], df["BIL"]),
        "isolated": True,
        "isolated_from_trading_weights": True,
        "override_hard_veto": False,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("\nMACRO_PIVOT_STATE:", out["macro_thermometer"])
    print("WROTE", output_path)


if __name__ == "__main__":
    main()
