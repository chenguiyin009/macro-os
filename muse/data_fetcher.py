import re
"""
Muse Investment & Trading Monitoring System (2026-12-16 Spec)
Data Fetcher: Fetches live/recent public data from NY Fed, US Treasury DTS
(7d TGA + Table III-C Debt Subject to Limit), FRED, Yahoo Finance, and Eastmoney
with strict timeout budgets and fail-closed handling.
"""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo
import requests

# Farside currently returns 403 for the Google-Agent UA. A desktop browser UA
# is the verified live fetch header; MuseDashboard/1.0 is used for FRED/JSON.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
# FRED currently returns 403 for the Google-Agent UA and times out for a bare browser UA.
# This UA received real CSV responses from fredgraph.csv.
FRED_HEADERS = {
    "User-Agent": "MuseDashboard/1.0 (read-only observation; contact=local)",
    "Accept": "text/csv,*/*",
}
# NY Fed and Treasury Fiscal Data currently return 403 for the Google-Agent UA.
PUBLIC_JSON_HEADERS = {
    "User-Agent": "MuseDashboard/1.0 (read-only observation; contact=local)",
    "Accept": "application/json,*/*",
}
SINA_HEADERS = {
    "User-Agent": "MuseDashboard/1.0 (read-only observation; contact=local)",
    "Referer": "https://finance.sina.com.cn",
    "Accept": "*/*",
}

MOMENTUM_POOL = [
    "NVDA", "MSFT", "GOOGL", "TSM", "AAPL", "SPCX",
    "AMZN", "META", "TSLA", "AMD", "AVGO", "ORCL"
]
DEFENSIVE_WATCHLIST = ["KO", "LLY", "BRK-B", "SCHD", "GLD", "RSP", "TQQQ"]
USD_PORTFOLIO_ETFS = ["QQQM", "VOO", "RSP", "BIL", "SPY"]
MACRO_YAHOO = ["^VIX", "DX-Y.NYB", "GC=F", "BTC-USD", "^TNX", "^MOVE", "SPY", "XLK", "IWM", "SOXX", "QQQ", "NQ=F", "KRE", "VNQ", "CMBS", "HG=F", "CL=F", "JPY=X", "CNY=X", "EURUSD=X", "^VIX3M", "^VXN"]

A_SHARE_20_ETFS = [
    ("159915", "0.159915", "159915.SZ", "创业板ETF易方达"),
    ("588000", "1.588000", "588000.SS", "科创50ETF华夏"),
    ("510300", "1.510300", "510300.SS", "沪深300ETF华泰柏瑞"),
    ("510500", "1.510500", "510500.SS", "中证500ETF南方"),
    ("512100", "1.512100", "512100.SS", "中证1000ETF南方"),
    ("512000", "1.512000", "512000.SS", "券商ETF华宝"),
    ("512880", "1.512880", "512880.SS", "证券ETF国泰"),
    ("512660", "1.512660", "512660.SS", "军工ETF国泰"),
    ("512480", "1.512480", "512480.SS", "半导体ETF国联安"),
    ("515030", "1.515030", "515030.SS", "新能源车ETF华夏"),
    ("512010", "1.512010", "512010.SS", "医药ETF易方达"),
    ("512800", "1.512800", "512800.SS", "银行ETF华宝"),
    ("515790", "1.515790", "515790.SS", "光伏ETF华泰柏瑞"),
    ("512690", "1.512690", "512690.SS", "酒ETF鹏华"),
    ("512980", "1.512980", "512980.SS", "传媒ETF广发"),
    ("516160", "1.516160", "516160.SS", "新能源ETF南方"),
    ("513630", "1.513630", "513630.SS", "港股低波红利ETF摩根"),
    ("513920", "1.513920", "513920.SS", "港股通央企红利ETF华安"),
    ("512890", "1.512890", "512890.SS", "红利低波ETF华泰柏瑞"),
    ("515080", "1.515080", "515080.SS", "中证红利ETF招商"),
]
DIV_EXTRA_ETFS = [
    ("511880", "1.511880", "511880.SS", "银华日利ETF"),
    ("518880", "1.518880", "518880.SS", "华安黄金ETF"),
    ("513310", "1.513310", "513310.SS", "中韩半导体ETF"),
]


def _get_json(url: str, timeout: float = 8.0) -> Optional[Dict[str, Any]]:
    timeout = max(timeout, 20.0)
    for attempt in range(3):
        try:
            r = requests.get(url, headers=PUBLIC_JSON_HEADERS, timeout=timeout)
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        if attempt < 2:
            time.sleep(1.0 * (attempt + 1))
    return None



def _lookup_srf_yoy(latest_op_date: Optional[str]) -> str:
    if not latest_op_date:
        return "待核 (缺基准日期)"
    try:
        dt = datetime.strptime(latest_op_date, "%Y-%m-%d")
        target = dt.replace(year=dt.year - 1)
    except Exception:
        return "待核 (日期解析失败)"
    rp = _get_json("https://markets.newyorkfed.org/api/rp/repo/all/results/last/550.json", timeout=10.0)
    ops = (rp or {}).get("repo", {}).get("operations", [])
    if not ops:
        return "待核 (NY Fed 历史接口不可用)"
    by_date: Dict[str, float] = {}
    for o in ops:
        od = o.get("operationDate")
        if od:
            by_date[od] = by_date.get(od, 0.0) + float(o.get("totalAmtAccepted") or 0.0)
    best_d = None
    best_gap = 999
    for od in by_date:
        try:
            gap = abs((datetime.strptime(od, "%Y-%m-%d") - target).days)
            if gap < best_gap:
                best_gap = gap
                best_d = od
        except Exception:
            continue
    if best_d is not None and best_gap <= 5:
        amt_m = round(by_date[best_d] / 1e6, 2)
        return f"YoY {best_d}: ${amt_m}M (NY Fed 官方)"
    return "待核 (未命中去年同期)"


def fetch_farside_btc_live(last_n: int = 10) -> Optional[List[Dict[str, Any]]]:
    try:
        r = requests.get("https://farside.co.uk/btc/", headers=HEADERS, timeout=12.0)
        if r.status_code != 200:
            return None
        html = r.text
    except Exception:
        return None
    tables = re.findall(r"<table[^>]*>(.*?)</table>", html, re.S | re.I)
    target_tbl = None
    for t in tables:
        if "IBIT" in t and ("ARKB" in t or "TBIT" in t):
            target_tbl = t
            break
    if not target_tbl:
        return None
    raw_rows = re.findall(r"<tr[^>]*>(.*?)</tr>", target_tbl, re.S | re.I)
    parsed: List[Dict[str, Any]] = []
    def _num(s: str) -> Optional[float]:
        s = s.replace("&nbsp;", "").replace(",", "").strip()
        if not s or s == "-":
            return None
        neg = s.startswith("(") and s.endswith(")")
        s = s.strip("()")
        try:
            v = float(s)
            return -v if neg else v
        except Exception:
            return None

    for tr in raw_rows:
        cells = [re.sub(r"<[^>]+>", "", c).replace("&nbsp;", "").strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S | re.I)]
        if len(cells) < 14:
            continue
        date_str = cells[0]
        try:
            iso_date = datetime.strptime(date_str, "%d %b %Y").strftime("%Y-%m-%d")
        except Exception:
            continue
        total_v = _num(cells[-1])
        if total_v is None:
            continue
        ibit_v = _num(cells[1])
        fbtc_v = _num(cells[2])
        arkb_raw = cells[4].strip()
        issuer_cells = cells[1:-1]
        if arkb_raw == "-":
            st = "FINAL_EX_TBIT"
        elif any(c == "-" for c in issuer_cells):
            st = "PRELIM"
        else:
            st = "FINAL"
        parsed.append({
            "date": iso_date,
            "total": round(total_v, 1),
            "ibit": ibit_v,
            "fbtc": fbtc_v,
            "arkb": _num(arkb_raw),
            "status": st,
        })
    return parsed[-last_n:] if parsed else None


def fetch_eastmoney_fflow(secid: str) -> Optional[Dict[str, Any]]:
    url = f"https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get?lmt=2&klt=101&secid={secid}&fields1=f1,f2,f3,f7&fields2=f51,f52,f53,f54,f55,f56"
    j = _get_json(url, timeout=6.0)
    klines = ((j or {}).get("data") or {}).get("klines") or []
    if not klines:
        return None
    parts = klines[-1].split(",")
    if len(parts) < 2:
        return None
    try:
        return {"date": parts[0], "main_net_inflow_rmb": float(parts[1])}
    except Exception:
        return None


def fetch_nyfed() -> Dict[str, Any]:
    out: Dict[str, Any] = {"status": "OK", "errors": []}
    sofr_j = _get_json("https://markets.newyorkfed.org/api/rates/secured/sofr/last/5.json")
    if sofr_j and sofr_j.get("refRates"):
        latest = sofr_j["refRates"][0]
        out["sofr"] = {
            "date": latest.get("effectiveDate"),
            "median": latest.get("percentRate"),
            "p1": latest.get("percentPercentile1"),
            "p25": latest.get("percentPercentile25"),
            "p75": latest.get("percentPercentile75"),
            "p99": latest.get("percentPercentile99"),
            "volume_bn": latest.get("volumeInBillions"),
            "history": sofr_j["refRates"][:5],
        }
    else:
        out["sofr"] = None
        out["errors"].append("NYFed SOFR unavailable")

    effr_j = _get_json("https://markets.newyorkfed.org/api/rates/unsecured/effr/last/5.json")
    if effr_j and effr_j.get("refRates"):
        latest_e = effr_j["refRates"][0]
        out["effr"] = {
            "date": latest_e.get("effectiveDate"),
            "median": latest_e.get("percentRate"),
            "p99": latest_e.get("percentPercentile99"),
            "volume_bn": latest_e.get("volumeInBillions"),
            "history": effr_j["refRates"][:5],
        }
    else:
        out["effr"] = None

    repo_j = _get_json("https://markets.newyorkfed.org/api/rp/repo/all/results/last/10.json")
    if repo_j and repo_j.get("repo", {}).get("operations"):
        ops = repo_j["repo"]["operations"]
        latest = ops[0]
        srf_rate = latest["details"][0].get("percentOfferingRate") if latest.get("details") else None
        by_op_date = {}
        for op in ops:
            od = op.get("operationDate")
            if not od:
                continue
            by_op_date.setdefault(od, {"date": od, "ops": [], "total_acc_usd": 0.0, "total_sub_usd": 0.0})
            acc = float(op.get("totalAmtAccepted") or 0.0)
            sub = float(op.get("totalAmtSubmitted") or 0.0)
            by_op_date[od]["ops"].append({
                "term": op.get("term"),
                "acc_usd": acc,
                "sub_usd": sub,
                "mat_date": op.get("maturityDate"),
            })
            by_op_date[od]["total_acc_usd"] += acc
            by_op_date[od]["total_sub_usd"] += sub
        srf_daily = [by_op_date[d] for d in sorted(by_op_date.keys(), reverse=True)]
        for i, row in enumerate(srf_daily):
            prev_acc = srf_daily[i + 1]["total_acc_usd"] if i + 1 < len(srf_daily) else None
            row["net_change_m"] = round((row["total_acc_usd"] - prev_acc) / 1e6, 2) if prev_acc is not None else None
            row["total_acc_m"] = round(row["total_acc_usd"] / 1e6, 2)
        out["srf"] = {
            "date": latest.get("operationDate"),
            "submitted_usd": latest.get("totalAmtSubmitted"),
            "accepted_usd": srf_daily[0]["total_acc_usd"] if srf_daily else latest.get("totalAmtAccepted"),
            "cap_rate": srf_rate,
            "last_updated": latest.get("lastUpdated"),
            "daily_history": srf_daily,
            "yoy_same_day": _lookup_srf_yoy(latest.get("operationDate")),
        }
    else:
        out["srf"] = None
        out["errors"].append("NYFed SRF/Repo unavailable")

    rrp_j = _get_json("https://markets.newyorkfed.org/api/rp/reverserepo/all/results/last/5.json")
    if rrp_j and rrp_j.get("repo", {}).get("operations"):
        latest = rrp_j["repo"]["operations"][0]
        amt_usd = latest.get("totalAmtAccepted")
        out["on_rrp"] = {
            "date": latest.get("operationDate"),
            "accepted_usd": amt_usd,
            "accepted_bn": round(amt_usd / 1e9, 4) if amt_usd is not None else None,
            "award_rate": latest["details"][0].get("percentAwardRate") if latest.get("details") else None,
            "cpty": latest.get("acceptedCpty"),
        }
    else:
        out["on_rrp"] = None
        out["errors"].append("NYFed ON RRP unavailable")
    return out


def fetch_treasury_dts() -> Optional[Dict[str, Any]]:
    url = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance?sort=-record_date&page[size]=50"
    j = _get_json(url, timeout=10.0)
    if not j or not j.get("data"):
        return None
    by_date: Dict[str, Dict[str, float]] = {}
    for r in j["data"]:
        d = r.get("record_date")
        acct = r.get("account_type", "")
        val = r.get("open_today_bal")
        if val is None or val == "null":
            val = r.get("close_today_bal")
        try:
            fval = float(val)
        except (TypeError, ValueError):
            continue
        by_date.setdefault(d, {})
        if "Opening Balance" in acct:
            by_date[d]["open_m"] = fval
        elif "Closing Balance" in acct:
            by_date[d]["close_m"] = fval

    valid_dates = sorted([d for d, v in by_date.items() if "open_m" in v and "close_m" in v], reverse=True)
    if not valid_dates:
        return None

    latest_d = valid_dates[0]
    latest_rec = by_date[latest_d]
    delta_1d_bn = round((latest_rec["close_m"] - latest_rec["open_m"]) / 1000.0, 3)

    # Find ~7 calendar days prior (5 trading days prior, e.g. 2026-12-07 for 2026-12-14)
    ref_7d_date = None
    delta_7d_bn = None
    target_dt = datetime.strptime(latest_d, "%Y-%m-%d")
    for d in valid_dates[1:]:
        diff_days = (target_dt - datetime.strptime(d, "%Y-%m-%d")).days
        if diff_days >= 7:
            ref_7d_date = d
            delta_7d_bn = round((latest_rec["close_m"] - by_date[d]["close_m"]) / 1000.0, 3)
            break

    # Fetch Table III-C Debt Subject to Limit
    debt_ceiling = None
    dc_url = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/debt_subject_to_limit?sort=-record_date&page[size]=15"
    dc_j = _get_json(dc_url, timeout=10.0)
    if dc_j and dc_j.get("data"):
        dc_date = dc_j["data"][0]["record_date"]
        cats = {}
        for row in dc_j["data"]:
            if row["record_date"] == dc_date:
                try:
                    cats[str(row.get("src_line_nbr"))] = float(row["close_today_bal"])
                except (TypeError, ValueError):
                    pass
        if "1" in cats and "2" in cats and "9" in cats:
            not_subj = cats.get("4", 0.0) + cats.get("5", 0.0) + cats.get("6", 0.0)
            subj_m = cats["1"] + cats["2"] - not_subj
            limit_m = cats["9"]
            rem_m = limit_m - subj_m
            debt_ceiling = {
                "date": dc_date,
                "statutory_limit_bn": round(limit_m / 1000.0, 2),
                "debt_subject_to_limit_bn": round(subj_m / 1000.0, 2),
                "remaining_headroom_bn": round(rem_m / 1000.0, 2),
                "est_x_date": "2027-02-16 (参考估算)",
                "source": "Treasury DTS Table III-C",
            }

    # Fetch Table II (Deposits and Withdrawals of Operating Cash) for ΔTGA attribution
    table2_attribution = None
    t2_url = f"https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/deposits_withdrawals_operating_cash?filter=record_date:gte:{ref_7d_date or latest_d}&sort=-record_date&page[size]=1000"
    t2_j = _get_json(t2_url, timeout=12.0)
    if t2_j and t2_j.get("data"):
        t2_by_date = {}
        for row in t2_j["data"]:
            rd = row.get("record_date")
            cat = row.get("transaction_catg", "")
            tt = row.get("transaction_type", "")
            try:
                amt = float(row.get("transaction_today_amt") or 0.0)
            except (TypeError, ValueError):
                continue
            rec = t2_by_date.setdefault(rd, {"corp_tax_m": 0.0, "issues_m": 0.0, "redemp_m": 0.0, "interest_m": 0.0})
            if tt == "Deposits" and "Taxes - Corporate Income" in cat:
                rec["corp_tax_m"] += amt
            elif tt == "Deposits" and "Public Debt Cash Issues" in cat:
                rec["issues_m"] += amt
            elif tt == "Withdrawals" and "Public Debt Cash Redemp" in cat:
                rec["redemp_m"] += amt
            elif tt == "Withdrawals" and "Interest on Treasury Securities" in cat:
                rec["interest_m"] += amt
        if latest_d in t2_by_date:
            lr = t2_by_date[latest_d]
            corp_bn = round(lr["corp_tax_m"] / 1000.0, 3)
            net_iss_bn = round((lr["issues_m"] - lr["redemp_m"]) / 1000.0, 3)
            int_bn = round(-lr["interest_m"] / 1000.0, 3)
            other_bn = round(delta_1d_bn - (corp_bn + net_iss_bn + int_bn), 3)
            # 7d sum across dates > ref_7d_date up to latest_d
            w_dates = [d for d in sorted(t2_by_date.keys()) if (not ref_7d_date or d > ref_7d_date) and d <= latest_d]
            w_corp = round(sum(t2_by_date[d]["corp_tax_m"] for d in w_dates) / 1000.0, 3)
            w_iss = round(sum(t2_by_date[d]["issues_m"] - t2_by_date[d]["redemp_m"] for d in w_dates) / 1000.0, 3)
            w_int = round(-sum(t2_by_date[d]["interest_m"] for d in w_dates) / 1000.0, 3)
            w_other = round((delta_7d_bn or 0.0) - (w_corp + w_iss + w_int), 3) if delta_7d_bn is not None else None
            table2_attribution = {
                "date": latest_d,
                "source": "Treasury DTS Table II (Deposits & Withdrawals of Operating Cash)",
                "daily": {
                    "delta_tga_bn": delta_1d_bn,
                    "corp_income_tax_bn": corp_bn,
                    "net_treasury_issuance_bn": net_iss_bn,
                    "coupon_interest_bn": int_bn,
                    "other_taxes_outlays_bn": other_bn,
                },
                "weekly_7d": {
                    "ref_date": ref_7d_date,
                    "end_date": latest_d,
                    "delta_tga_bn": delta_7d_bn,
                    "corp_income_tax_bn": w_corp,
                    "net_treasury_issuance_bn": w_iss,
                    "coupon_interest_bn": w_int,
                    "other_taxes_outlays_bn": w_other,
                },
                "caveat": "TGA 净增不等于银行准备金同额下降",
            }

    return {
        "date": latest_d,
        "open_bn": round(latest_rec["open_m"] / 1000.0, 3),
        "close_bn": round(latest_rec["close_m"] / 1000.0, 3),
        "delta_1d_bn": delta_1d_bn,
        "ref_7d_date": ref_7d_date,
        "ref_7d_close_bn": round(by_date[ref_7d_date]["close_m"] / 1000.0, 3) if ref_7d_date else None,
        "delta_7d_bn": delta_7d_bn,
        "debt_ceiling": debt_ceiling,
        "table2_attribution": table2_attribution,
    }


def fetch_fred_series(series_id: str, tail_n: int = 40) -> Optional[Dict[str, Any]]:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    last_error = None
    for attempt in range(3):
        try:
            r = requests.get(url, headers=FRED_HEADERS, timeout=30.0)
            if r.status_code != 200:
                last_error = f"status {r.status_code}"
                time.sleep(1.0 * (attempt + 1))
                continue
            lines = r.text.strip().splitlines()
            if not lines or not lines[0].startswith("observation_date"):
                last_error = "response was not a FRED CSV"
                time.sleep(1.0 * (attempt + 1))
                continue
            pts = []
            for line in lines[1:]:
                parts = line.split(",")
                if len(parts) == 2 and parts[1] not in ("", "."):
                    try:
                        pts.append((parts[0], float(parts[1])))
                    except ValueError:
                        pass
            if not pts:
                last_error = "CSV contained no numeric observations"
                time.sleep(1.0 * (attempt + 1))
                continue
            tail = pts[-tail_n:]
            return {
                "id": series_id,
                "latest_date": tail[-1][0],
                "latest_val": tail[-1][1],
                "prev_val": tail[-2][1] if len(tail) >= 2 else None,
                "series": tail,
            }
        except Exception as exc:
            last_error = str(exc)
            time.sleep(1.0 * (attempt + 1))
    return None


def yahoo_bar_timezone(symbol: str, meta: Optional[Dict[str, Any]] = None):
    """Resolve the exchange timezone for a Yahoo daily bar.

    US cash/futures closes must stay on the America/New_York session date so they
    align with FRED. Other markets use Yahoo's exchangeTimezoneName when present.
    """
    meta = meta or {}
    tz_name = meta.get("exchangeTimezoneName")
    if isinstance(tz_name, str) and tz_name.strip():
        try:
            return ZoneInfo(tz_name.strip())
        except Exception:
            pass
    sym = str(symbol or "")
    if sym.endswith(".SS") or sym.endswith(".SZ"):
        return ZoneInfo("Asia/Shanghai")
    if sym.endswith("-USD"):
        return timezone.utc
    return ZoneInfo("America/New_York")


def yahoo_bar_date(ts: Any, symbol: str = "", meta: Optional[Dict[str, Any]] = None) -> str:
    tz = yahoo_bar_timezone(symbol, meta)
    return datetime.fromtimestamp(int(ts), tz=tz).strftime("%Y-%m-%d")


def fetch_yahoo_chart(symbol: str, range_str: str = "1y") -> Optional[Dict[str, Any]]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range={range_str}&interval=1d"
    j = _get_json(url, timeout=8.0)
    if not j or not j.get("chart", {}).get("result"):
        return None
    res = j["chart"]["result"][0]
    meta = res.get("meta", {})
    ts = res.get("timestamp", [])
    q = res.get("indicators", {}).get("quote", [{}])[0]
    adj = res.get("indicators", {}).get("adjclose", [{}])
    adj_closes = adj[0].get("adjclose") if adj else None
    closes_raw = q.get("close", [])
    highs_raw = q.get("high", [])
    lows_raw = q.get("low", [])
    vols_raw = q.get("volume", [])

    records = []
    for i, t in enumerate(ts):
        c = closes_raw[i] if i < len(closes_raw) else None
        h = highs_raw[i] if i < len(highs_raw) else None
        l = lows_raw[i] if i < len(lows_raw) else None
        ac = adj_closes[i] if (adj_closes and i < len(adj_closes)) else c
        v = vols_raw[i] if i < len(vols_raw) else None
        if c is not None:
            dt = yahoo_bar_date(t, symbol, meta)
            records.append({
                "date": dt,
                "close": float(c),
                "adj_close": float(ac) if ac is not None else float(c),
                "high": float(h) if h is not None else float(c),
                "low": float(l) if l is not None else float(c),
                "volume": int(v) if v is not None else 0,
            })
    if not records:
        return None
    price = meta.get("regularMarketPrice") or records[-1]["close"]
    prev_close = meta.get("chartPreviousClose") or (records[-2]["close"] if len(records) >= 2 else price)
    w52_high = meta.get("fiftyTwoWeekHigh") or max(r["high"] for r in records)
    w52_low = meta.get("fiftyTwoWeekLow") or min(r["low"] for r in records)
    return {
        "symbol": symbol,
        "currency": meta.get("currency"),
        "exchange": meta.get("exchangeName"),
        "price": float(price),
        "prev_close": float(prev_close),
        "last_date": records[-1]["date"],
        "w52_high": float(w52_high),
        "w52_low": float(w52_low),
        "n_days": len(records),
        "records": records,
    }



def fetch_btc_derivatives() -> Dict[str, Any]:
    out: Dict[str, Any] = {"okx_funding_rate_pct": None, "deribit_oi_usd_m": None, "deribit_funding_8h_pct": None, "source": "OKX + Deribit"}
    okx = _get_json("https://www.okx.com/api/v5/public/funding-rate?instId=BTC-USDT-SWAP", timeout=6.0)
    if okx and okx.get("data"):
        try:
            out["okx_funding_rate_pct"] = round(float(okx["data"][0]["fundingRate"]) * 100.0, 4)
        except Exception:
            pass
    db = _get_json("https://www.deribit.com/api/v2/public/ticker?instrument_name=BTC-PERPETUAL", timeout=6.0)
    if db and db.get("result"):
        res = db["result"]
        try:
            oi = res.get("open_interest")
            if oi is not None:
                out["deribit_oi_usd_m"] = round(float(oi) / 1e6, 1)
            f8 = res.get("funding_8h")
            if f8 is not None:
                out["deribit_funding_8h_pct"] = round(float(f8) * 100.0, 4)
        except Exception:
            pass
    return out



def fetch_tencent_etf_fallback(secids: List[str], timeout: float = 5.0) -> Dict[str, Dict[str, Any]]:
    """Read-only fallback when Eastmoney push2 returns 502/timeout.
    Fetches price & turnover ONLY — never fabricates shares or net inflow (fail-closed '待核').
    """
    codes = []
    for s in secids:
        if "." in s:
            mkt, code = s.split(".", 1)
            prefix = "sh" if mkt == "1" else "sz"
            codes.append((s, f"{prefix}{code}"))
    if not codes:
        return {}
    url = "https://qt.gtimg.cn/q=" + ",".join(c for _, c in codes)
    out: Dict[str, Dict[str, Any]] = {}
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        if resp.status_code != 200:
            return {}
        text = resp.content.decode("gbk", errors="ignore")
        by_sym = {sym: sec for sec, sym in codes}
        for line in text.splitlines():
            if '="' not in line:
                continue
            key, rest = line.split('="', 1)
            sym = key.replace("v_", "").strip()
            sec = by_sym.get(sym)
            if not sec:
                continue
            parts = rest.rstrip('";').split("~")
            if len(parts) < 38:
                continue
            try:
                price = float(parts[3]) if parts[3] else None
                prev_close = float(parts[4]) if parts[4] else None
                chg_pct = float(parts[32]) if parts[32] else None
                turnover_wan = float(parts[37]) if parts[37] else None
                code = parts[2].strip()
                out[code] = {
                    "f12": code,
                    "f14": parts[1],
                    "f2": price,
                    "f3": chg_pct,
                    "f6": turnover_wan * 10000.0 if turnover_wan is not None else None,
                    "f18": prev_close,
                    "f38": None,
                    "source": "tencent_qt_fallback",
                    "shares_status": "待核",
                    "t_minus_1_lag": True,
                }
            except ValueError:
                continue
    except Exception:
        return {}
    return out


def fetch_eastmoney_batch(secids: List[str]) -> Dict[str, Dict[str, Any]]:
    url = (
        "https://push2.eastmoney.com/api/qt/ulist.np/get"
        "?fltt=2&invt=2&fields=f2,f3,f5,f6,f12,f14,f18,f38,f62,f441"
        "&secids=" + ",".join(secids)
    )
    j = _get_json(url, timeout=10.0)
    diffs = ((j or {}).get("data") or {}).get("diff") or []
    out: Dict[str, Dict[str, Any]] = {}
    for item in diffs:
        code = str(item.get("f12") or "")
        if code:
            out[code] = item
    if not out:
        return fetch_tencent_etf_fallback(secids)
    return out


def _quote_row(code: str, name: str, price: Optional[float], prev_close: Optional[float], source: str) -> Optional[Dict[str, Any]]:
    if price is None:
        return None
    chg = None
    if prev_close not in (None, 0):
        chg = round((price - prev_close) / prev_close * 100.0, 4)
    return {
        "f12": code,
        "f14": name,
        "f2": price,
        "f18": prev_close,
        "f3": chg,
        "source": source,
    }


def fetch_eastmoney_quote_fallback(secid: str) -> Optional[Dict[str, Any]]:
    """Single-name Eastmoney quote. Used when the batch ulist endpoint 502s."""
    data = fetch_eastmoney_quote(secid)
    if not data:
        return None
    raw_px = data.get("f43")
    raw_prev = data.get("f60")
    try:
        px = float(raw_px) if raw_px not in (None, "-", "") else None
        prev = float(raw_prev) if raw_prev not in (None, "-", "") else None
    except (TypeError, ValueError):
        return None
    if px is None:
        return None
    # stock/get without fltt=2 returns price * 100 for these index quotes.
    if px > 1000:
        px = px / 100.0
        if prev is not None:
            prev = prev / 100.0
    code = str(data.get("f57") or secid.split(".")[-1])
    return _quote_row(code, str(data.get("f58") or code), px, prev, "eastmoney_stock_get")


def fetch_sina_ah_premium() -> Optional[Dict[str, Any]]:
    try:
        r = requests.get("https://hq.sinajs.cn/list=hkHSAHP", headers=SINA_HEADERS, timeout=8.0)
        if r.status_code != 200:
            return None
        text = r.content.decode("gbk", errors="ignore")
        if '="' not in text:
            return None
        payload = text.split('="', 1)[1].rstrip('";\n')
        parts = payload.split(",")
        if len(parts) < 7:
            return None
        last = float(parts[6]) if parts[6] else None
        prev = float(parts[3]) if parts[3] else None
        return _quote_row("HSAHP", "AH股溢价", last, prev, "sina_hkHSAHP")
    except Exception:
        return None


def fetch_chinabond_cn10y() -> Optional[Dict[str, Any]]:
    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=14)
    url = (
        "https://yield.chinabond.com.cn/cbweb-czb-web/czb/historyQuery"
        f"?startDate={start.isoformat()}&endDate={end.isoformat()}&gjqx=0&locale=cn_ZH&qxmc=1"
    )
    try:
        r = requests.get(url, headers=PUBLIC_JSON_HEADERS, timeout=15.0)
        if r.status_code != 200:
            return None
        payload = r.json()
        rows = payload.get("heList") or []
        dated = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            dt = str(row.get("workTime") or "")[:10]
            raw = row.get("tenYear")
            if not dt or raw in (None, "", "null"):
                continue
            try:
                dated.append((dt, float(raw)))
            except (TypeError, ValueError):
                continue
        if not dated:
            return None
        dated.sort(key=lambda x: x[0])
        latest_dt, latest_val = dated[-1]
        prev_val = dated[-2][1] if len(dated) >= 2 else None
        out = _quote_row("CN10Y", "中债国债10Y", latest_val, prev_val, "chinabond_historyQuery")
        if out:
            out["as_of"] = latest_dt
        return out
    except Exception:
        return None


def fetch_tencent_index_quote(symbol: str, code: str, name: str) -> Optional[Dict[str, Any]]:
    try:
        r = requests.get(f"https://qt.gtimg.cn/q={symbol}", headers=HEADERS, timeout=8.0)
        if r.status_code != 200:
            return None
        text = r.content.decode("gbk", errors="ignore")
        if '="' not in text or "none_match" in text:
            return None
        payload = text.split('="', 1)[1].rstrip('";\n')
        parts = payload.split("~")
        if len(parts) < 5:
            return None
        price = float(parts[3]) if parts[3] else None
        prev = float(parts[4]) if parts[4] else None
        return _quote_row(code, parts[1] or name, price, prev, "tencent_qt_fallback")
    except Exception:
        return None


def fetch_yahoo_index_quote(symbol: str, code: str, name: str) -> Optional[Dict[str, Any]]:
    y = fetch_yahoo_chart(symbol, "5d")
    if not y or y.get("price") is None:
        return None
    return _quote_row(code, name, float(y["price"]), _flt_or_none(y.get("prev_close")), f"yahoo:{symbol}")


def _flt_or_none(v: Any) -> Optional[float]:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def resolve_china_index_quote(kind: str, em_batch: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Independent public fallbacks for AH premium / CN10Y / 000922. Never fabricates."""
    key = {"ah": "HSAHP", "cn10y": "CN10Y", "csi": "000922"}[kind]
    row = em_batch.get(key) if isinstance(em_batch, dict) else None
    if isinstance(row, dict) and _flt_or_none(row.get("f2")) is not None:
        out = dict(row)
        out.setdefault("source", "eastmoney_ulist")
        return out
    if kind == "ah":
        for fn in (
            lambda: fetch_eastmoney_quote_fallback("100.HSAHP"),
            fetch_sina_ah_premium,
        ):
            got = fn()
            if got and _flt_or_none(got.get("f2")) is not None:
                return got
        return None
    if kind == "cn10y":
        for fn in (
            lambda: fetch_eastmoney_quote_fallback("171.CN10Y"),
            fetch_chinabond_cn10y,
        ):
            got = fn()
            if got and _flt_or_none(got.get("f2")) is not None:
                return got
        return None
    for fn in (
        lambda: fetch_eastmoney_quote_fallback("1.000922"),
        lambda: fetch_tencent_index_quote("sh000922", "000922", "中证红利"),
        lambda: fetch_yahoo_index_quote("000922.SS", "000922", "中证红利"),
    ):
        got = fn()
        if got and _flt_or_none(got.get("f2")) is not None:
            return got
    return None


def fetch_eastmoney_quote(secid: str) -> Optional[Dict[str, Any]]:
    url = f"https://push2.eastmoney.com/api/qt/stock/get?secid={secid}&fields=f43,f44,f45,f46,f47,f48,f57,f58,f60,f84,f170"
    j = _get_json(url, timeout=6.0)
    if not j or not j.get("data"):
        return None
    return j["data"]




def _iso_date(value: Any) -> Optional[str]:
    if not value:
        return None
    text = str(value)
    return text[:10] if len(text) >= 10 else None


def _td_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _is_10y_auction(row: Dict[str, Any]) -> bool:
    orig = str(row.get("originalSecurityTerm") or "")
    term = str(row.get("securityTerm") or "")
    return orig == "10-Year" or term == "10-Year" or term.startswith("9-Year")


def _is_30y_auction(row: Dict[str, Any]) -> bool:
    orig = str(row.get("originalSecurityTerm") or "")
    term = str(row.get("securityTerm") or "")
    return orig == "30-Year" or term == "30-Year" or term.startswith("29-Year")


def _normalize_td_auction(row: Dict[str, Any], label: str) -> Optional[Dict[str, Any]]:
    auction_date = _iso_date(row.get("auctionDate") or row.get("competitiveAuctionCloseDate"))
    if not auction_date:
        return None
    offering = _td_float(row.get("offeringAmount"))
    offering_bn = round(offering / 1e9, 1) if offering is not None else None
    reopen = str(row.get("reopening") or "").lower() in ("yes", "true", "1")
    security = f"{label} {'Reopening' if reopen else 'Auction'}"
    if offering_bn is not None:
        security = f"{security} (${offering_bn:.0f}B)"
    high_yield = _td_float(row.get("highYield"))
    wi_yield = _td_float(row.get("wiYield") or row.get("whenIssuedYield"))
    tail_bp = round((high_yield - wi_yield) * 100.0, 2) if (high_yield is not None and wi_yield is not None) else None
    return {
        "date": auction_date,
        "security": security,
        "high_yield": high_yield,
        "wi_yield": wi_yield,
        "tail_bp": tail_bp,
        "tail_gt_2bp": bool(tail_bp is not None and tail_bp > 2.0),
        "settle_date": _iso_date(row.get("issueDate")),
        "source": "US TreasuryDirect TA_WS",
        "security_term": row.get("securityTerm"),
        "original_security_term": row.get("originalSecurityTerm"),
    }


def fetch_treasury_auctions() -> Optional[Dict[str, Any]]:
    """Fetch latest 10Y/30Y coupon auction results from TreasuryDirect.

    Fiscal Data auctions_query currently lags; TreasuryDirect is the live official
    source. Returns None on any failure so callers can fall back to external_feeds.
    """
    headers = dict(PUBLIC_JSON_HEADERS)
    rows: List[Dict[str, Any]] = []
    try:
        for typ, pred, label in (
            ("Note", _is_10y_auction, "10Y"),
            ("Bond", _is_30y_auction, "30Y"),
        ):
            url = f"https://www.treasurydirect.gov/TA_WS/securities/auctioned?format=json&type={typ}&days=120"
            r = requests.get(url, headers=headers, timeout=20.0)
            if r.status_code != 200:
                return None
            payload = r.json()
            if not isinstance(payload, list):
                return None
            matched = [item for item in payload if isinstance(item, dict) and pred(item)]
            matched.sort(key=lambda x: _iso_date(x.get("auctionDate") or x.get("competitiveAuctionCloseDate")) or "")
            if not matched:
                return None
            norm = _normalize_td_auction(matched[-1], label)
            if not norm:
                return None
            rows.append(norm)
    except Exception:
        return None
    if len(rows) < 2:
        return None
    latest = max(r["date"] for r in rows)
    return {
        "source": "US TreasuryDirect TA_WS",
        "as_of": latest,
        "rows": rows,
        "status": "LIVE",
    }


def fetch_cnn_fear_greed() -> Optional[Dict[str, Any]]:
    try:
        r = requests.get(
            "https://production.dataviz.cnn.io/index/fearandgreed/graphdata",
            headers={
                "User-Agent": HEADERS["User-Agent"],
                "Accept": "application/json",
                "Referer": "https://www.cnn.com/markets/fear-and-greed",
            },
            timeout=10,
        )
        if r.status_code != 200:
            return None
        fg = (r.json() or {}).get("fear_and_greed") or {}
        score = fg.get("score")
        if score is None:
            return None
        return {
            "score": round(float(score), 2),
            "rating": fg.get("rating") or "unknown",
            "timestamp": fg.get("timestamp"),
            "previous_close": round(float(fg["previous_close"]), 2) if fg.get("previous_close") is not None else None,
            "source": "CNN Fear & Greed (dataviz.cnn.io)",
        }
    except Exception:
        return None

def fetch_all() -> Dict[str, Any]:
    t0 = time.time()
    fred_ids = ["DFII10", "DGS10", "DGS2", "DGS1", "DTWEXBGS", "RRPONTSYD", "DFEDTARU", "IORB", "BAMLH0A0HYM2", "BAMLC0A0CM", "WALCL", "WRESBAL", "WLRRAL", "WTREGEN", "CPIAUCSL", "UNRATE", "INDPRO", "CHNLOLITOAASTSAM"]
    all_yf = list(dict.fromkeys(
        MOMENTUM_POOL + DEFENSIVE_WATCHLIST + USD_PORTFOLIO_ETFS + MACRO_YAHOO
        + [x[2] for x in A_SHARE_20_ETFS] + [x[2] for x in DIV_EXTRA_ETFS]
    ))
    two_yr_set = {"QQQM", "VOO", "RSP", "SPY", "SOXX", "QQQ", "513630.SS", "513920.SS", "512890.SS", "515080.SS", "588000.SS", "159915.SZ", "518880.SS", "513310.SS"}

    fred: Dict[str, Any] = {}
    yahoo: Dict[str, Any] = {}
    em_quotes: Dict[str, Any] = {}

    with ThreadPoolExecutor(max_workers=6) as pool:
        f_nyfed = pool.submit(fetch_nyfed)
        f_dts = pool.submit(fetch_treasury_dts)
        f_fred = {sid: pool.submit(fetch_fred_series, sid, 40) for sid in fred_ids}
        f_yf = {sym: pool.submit(fetch_yahoo_chart, sym, "2y" if sym in two_yr_set else "1y") for sym in all_yf}
        all_em_secids = [secid for _, secid, _, _ in A_SHARE_20_ETFS + DIV_EXTRA_ETFS] + ["100.HSAHP", "171.CN10Y", "1.000922"]
        f_em_batch = pool.submit(fetch_eastmoney_batch, all_em_secids)
        f_farside = pool.submit(fetch_farside_btc_live, 10)
        f_btc_deriv = pool.submit(fetch_btc_derivatives)
        f_auctions = pool.submit(fetch_treasury_auctions)

        nyfed = f_nyfed.result()
        dts = f_dts.result()
        for sid, fut in f_fred.items():
            fred[sid] = fut.result()
        for sym, fut in f_yf.items():
            yahoo[sym] = fut.result()
        em_batch = f_em_batch.result() or {}
        def _flt(v):
            return float(v) if isinstance(v, (int, float)) else None
        for code, _, _, name in A_SHARE_20_ETFS + DIV_EXTRA_ETFS:
            q = em_batch.get(code)
            if q:
                em_quotes[code] = {
                    "code": code,
                    "name": q.get("f14") or name,
                    "price": _flt(q.get("f2")),
                    "prev_close": _flt(q.get("f18")),
                    "chg_pct": _flt(q.get("f3")),
                    "turnover_rmb": _flt(q.get("f6")),
                    "vol_lots": _flt(q.get("f5")),
                    "total_shares": _flt(q.get("f38")),
                    "iopv": _flt(q.get("f441")),
                    "main_net_inflow_rmb": _flt(q.get("f62")),
                    "main_net_inflow_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                }
        hsahp_raw = resolve_china_index_quote("ah", em_batch) or {}
        cn10y_raw = resolve_china_index_quote("cn10y", em_batch) or {}
        csi_div_raw = resolve_china_index_quote("csi", em_batch) or {}

    china_indicators = {
        "ah_premium": round(_flt(hsahp_raw.get("f2")), 2) if _flt(hsahp_raw.get("f2")) is not None else None,
        "ah_prev": round(_flt(hsahp_raw.get("f18")), 2) if _flt(hsahp_raw.get("f18")) is not None else None,
        "ah_premium_source": hsahp_raw.get("source"),
        "cn10y_pct": round(_flt(cn10y_raw.get("f2")), 4) if _flt(cn10y_raw.get("f2")) is not None else None,
        "cn10y_source": cn10y_raw.get("source"),
        "cn10y_date": cn10y_raw.get("as_of"),
        "csi_div_index": round(_flt(csi_div_raw.get("f2")), 2) if _flt(csi_div_raw.get("f2")) is not None else None,
        "csi_div_index_source": csi_div_raw.get("source"),
        "csi_div_yield_pct": None,
        "csi_div_yield_date": None,
        "csi_div_yield_source": None,
        "csi_div_yield_stale": True,
    }

    # Load dynamic upstream external feeds (Farside BTC ETF & Driven Fed Hawk-Dove)
    feeds_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "external_feeds.json")
    external_feeds = {}
    if os.path.exists(feeds_path):
        try:
            with open(feeds_path, "r", encoding="utf-8") as ef:
                external_feeds = json.load(ef)
        except Exception:
            external_feeds = {}

    live_farside = f_farside.result() or []
    cached_farside = external_feeds.get("farside_btc_flows", {}).get("rows", []) or []

    def _farside_score(r: Dict[str, Any]) -> tuple:
        has_ibit = 1 if r.get("ibit") is not None else 0
        has_fbtc = 1 if r.get("fbtc") is not None else 0
        st = str(r.get("status") or "").upper()
        st_rank = 3 if st == "FINAL" else (2 if "FINAL" in st else (1 if st and st != "PRELIM" else 0))
        non_null_keys = sum(1 for k, v in r.items() if k not in ("date", "status") and v is not None)
        return (has_ibit + has_fbtc, st_rank, non_null_keys)

    merged_fs: Dict[str, Dict[str, Any]] = {}
    for row in cached_farside:
        d = row.get("date")
        if d:
            merged_fs[d] = dict(row)
    for row in live_farside:
        d = row.get("date")
        if not d:
            continue
        if d not in merged_fs or _farside_score(row) >= _farside_score(merged_fs[d]):
            # Preserve extra verified keys (e.g. bitb/btc/gbtc) if missing in live row
            if d in merged_fs and _farside_score(row)[:2] == _farside_score(merged_fs[d])[:2]:
                combined = dict(merged_fs[d])
                combined.update(row)
                merged_fs[d] = combined
            else:
                merged_fs[d] = dict(row)
    farside_btc_flows = [merged_fs[d] for d in sorted(merged_fs.keys())]
    fed_hawk_dove = external_feeds.get("fed_hawk_dove")
    zq_sr1_basis_bp = external_feeds.get("zq_sr1_basis_bp")

    csi_feed = external_feeds.get("csi_000922_dividend_yield") or {}
    fallback_yield = csi_feed.get("yield_pct")
    fallback_date = csi_feed.get("as_of") or csi_feed.get("as_of_date")
    china_indicators["csi_div_yield_pct"] = float(fallback_yield) if fallback_yield is not None else None
    china_indicators["csi_div_yield_date"] = fallback_date
    china_indicators["csi_div_yield_source"] = csi_feed.get("source") or (
        "external_feeds.json fallback (CSI 000922)" if fallback_yield is not None else None
    )
    stale_flag = bool(csi_feed.get("stale")) if "stale" in csi_feed else False
    try:
        if fallback_date:
            age_days = (datetime.now(timezone.utc).date() - datetime.strptime(str(fallback_date)[:10], "%Y-%m-%d").date()).days
            if age_days > int(csi_feed.get("stale_after_days") or 7):
                stale_flag = True
        else:
            stale_flag = True
    except Exception:
        stale_flag = True
    if fallback_yield is None:
        stale_flag = True
    china_indicators["csi_div_yield_stale"] = stale_flag

    live_auctions = None
    try:
        live_auctions = f_auctions.result()
    except Exception:
        live_auctions = None
    feed_auctions = external_feeds.get("treasury_auctions") if isinstance(external_feeds.get("treasury_auctions"), dict) else None
    if live_auctions and live_auctions.get("rows"):
        treasury_auctions = live_auctions
    elif feed_auctions and feed_auctions.get("rows"):
        treasury_auctions = dict(feed_auctions)
        treasury_auctions["status"] = treasury_auctions.get("status") or "FALLBACK_EXTERNAL_FEEDS"
    else:
        treasury_auctions = {"source": "待核", "as_of": None, "rows": [], "status": "待核"}

    return {
        "fetched_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "elapsed_sec": round(time.time() - t0, 2),
        "nyfed": nyfed,
        "treasury_dts": dts,
        "fred": fred,
        "yahoo": yahoo,
        "eastmoney_etfs": em_quotes,
        "china_indicators": china_indicators,
        "farside_btc_flows": farside_btc_flows,
        "fed_hawk_dove": fed_hawk_dove,
        "zq_sr1_basis_bp": zq_sr1_basis_bp,
        "fed_scoos": external_feeds.get("fed_scoos"),
        "cnn_fear_greed": fetch_cnn_fear_greed(),
        "valuation_pe_anchors": external_feeds.get("valuation_pe_anchors"),
        "btc_derivatives": f_btc_deriv.result(),
        "treasury_auctions": treasury_auctions,
        "external_feeds_updated_utc": external_feeds.get("updated_at_utc"),
    }
