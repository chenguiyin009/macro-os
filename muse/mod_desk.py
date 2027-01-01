"""Desk posture, Fed/Treasury brief, Merrill clock, BTC, US stocks, day-over-day diff."""
import json
import math
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from mod_common import (
    _biz_days_lag,
    _clip_score,
    _fred_yoy_pct,
    _monthly_fresh,
    _on_rrp_footnote,
    _pct,
    _quadrant_from_scores,
    _realized_vol_21d,
    _sma,
    build_field_dates,
    derive_nq_leg,
)
from mod_liquidity import (
    _compute_chip_vs_broad_rs,
    _compute_credit_growth_check,
    _compute_sentiment_valuation_panel,
    _upcoming_watch_labels,
    compute_plumbing_credit_divergence,
)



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
