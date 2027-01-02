"""
Muse Research & Verification Module (P1 modular split + SSOT).
Dynamically reads research_ledger.json as Single Source of Truth for EXP-024 / EXP-025
and loads company_research_v4.json for EXP-026 (read-only, physically isolated).
"""
import json
import math
import os
from typing import Any, Dict, List

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _calc_metrics(prices: List[float]) -> Dict[str, float]:
    rets = [(prices[i] / prices[i - 1] - 1.0) for i in range(1, len(prices))]
    n = len(rets)
    cagr = (prices[-1] / prices[0]) ** (252.0 / n) - 1.0 if n > 0 else 0.0
    mean = sum(rets) / n if n > 0 else 0.0
    var = sum((r - mean) ** 2 for r in rets) / max(n - 1, 1)
    vol = math.sqrt(var) * math.sqrt(252.0)
    sharpe = (mean * 252.0 - 0.04) / vol if vol > 0 else 0.0
    peak, mdd = prices[0], 0.0
    for p in prices:
        peak = max(peak, p)
        mdd = max(mdd, 1.0 - p / peak)
    calmar = cagr / mdd if mdd > 0 else 0.0
    return {
        "total_pct": round((prices[-1] / prices[0] - 1.0) * 100.0, 2),
        "cagr_pct": round(cagr * 100.0, 2),
        "sharpe": round(sharpe, 2),
        "calmar": round(calmar, 2),
        "max_dd_pct": round(mdd * 100.0, 2),
    }


def _load_research_ledger() -> Dict[str, Any]:
    p = os.path.join(BASE_DIR, "research_ledger.json")
    if not os.path.exists(p):
        return {"policy": "MISSING", "entries": [], "experiments": []}
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


_REJECTED_STATUSES = {"REJECTED", "FAILED_FORWARD"}


def ledger_variant_rows(ld: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Deduplicated Carver K universe: `entries` plus `experiments`, first id wins."""
    rows: List[Dict[str, Any]] = []
    seen = set()
    for bucket in ("entries", "experiments"):
        for item in ld.get(bucket) or []:
            if not isinstance(item, dict):
                continue
            vid = item.get("id")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            rows.append(item)
    return rows


def ledger_rejected_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rejected = []
    for item in rows:
        status = str(item.get("status") or "")
        if status in _REJECTED_STATUSES or status.startswith("REJECTED"):
            rejected.append(
                {
                    "id": item.get("id"),
                    "status": status,
                    "variant": item.get("variant") or item.get("title") or item.get("ledger"),
                    "ledger": item.get("ledger"),
                }
            )
    return rejected


def compute_company_research_v4() -> Dict[str, Any]:
    """Load strictly read-only, physically isolated Company Research Framework v4 (EXP-026)."""
    p = os.path.join(BASE_DIR, "company_research_v4.json")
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


def compute_backtest_verification(raw: Dict[str, Any]) -> Dict[str, Any]:
    y = raw.get("yahoo", {})
    qqqm, voo, bil = y.get("QQQM"), y.get("VOO"), y.get("BIL")
    usd_eval: Dict[str, Any] = {"status": "待核"}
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
                "strategy_proxy": pm,
                "benchmark_qqqm": bm,
                "pass_sharpe": pm["sharpe"] > bm["sharpe"],
                "pass_calmar": pm["calmar"] > bm["calmar"],
                "pass_mdd": pm["max_dd_pct"] < bm["max_dd_pct"],
                "all_3_passed": (pm["sharpe"] > bm["sharpe"]) and (pm["calmar"] > bm["calmar"]) and (pm["max_dd_pct"] < bm["max_dd_pct"]),
            }

    ld = _load_research_ledger()
    entries = ld.get("entries", [])
    variants = ledger_variant_rows(ld)
    rejected_rows = ledger_rejected_rows(variants)
    exps_by_id = {e.get("id"): e for e in ld.get("experiments", []) if isinstance(e, dict)}
    exp24 = exps_by_id.get("EXP-024", {})
    exp25 = exps_by_id.get("EXP-025", {})

    # SSOT: derive EXP-025 monitor directly from research_ledger.json with fail-closed defaults
    ab_rejected = [
        {"name": x.get("variant", "").split(" (")[0], "total_return_pct": x.get("total_return_pct"), "sharpe": x.get("sharpe"), "max_dd_pct": x.get("max_dd_pct")}
        for x in exp25.get("ab_matrix", [])
        if x.get("status") == "REJECTED"
    ]
    global_rot_monitor = {
        "id": exp25.get("id", "EXP-025"),
        "ledger": exp25.get("ledger", "GLOBAL_ROTATION_V2_1"),
        "status": exp25.get("status", "待核"),
        "mode": exp25.get("mode", "READ_ONLY_CHALLENGER_MONITOR"),
        "isolated": True,
        "isolated_note": "物理隔离于 USD v2.0 与 RMB v2.2 (EXP-024)，只读观察不混算权重",
        "script": "jq_global_rotation_iopv_v2.py",
        "pool_preset": "POOL_ALL_WEATHER",
        "pool_etfs": ["510500.XSHG", "159915.XSHE", "513180.XSHG", "513100.XSHG", "513520.XSHG", "513730.XSHG", "518880.XSHG", "511090.XSHG"],
        "cash_sweep": "511880.XSHG",
        "rules": "RISK_ADJ (20d/vol) · MA25 · TOP2 (50%/槽) · ExitRank 4 · Confirm 3d · Deadband ±5% · QDII_ONLY IOPV (<2.5%买/>5%截) · 14:40调仓",
        "window": exp25.get("window", "待核"),
        "total_return_pct": exp25.get("total_return_pct"),
        "benchmark_000300_pct": exp25.get("benchmark_000300_pct"),
        "alpha": exp25.get("alpha"),
        "beta": exp25.get("beta"),
        "sharpe": exp25.get("sharpe"),
        "max_dd_pct": exp25.get("max_dd_pct"),
        "carver_05x_sharpe": exp25.get("carver_05x_sharpe"),
        "rebalances": exp25.get("rebalances"),
        "cash_sweep_511880_trades": exp25.get("cash_sweep_511880_trades"),
        "cash_sweep_reduction_vs_v1_pct": -67.4,
        "rejected_variants": ab_rejected,
    }

    exp27 = exps_by_id.get("EXP-027", {})
    exp27b = exps_by_id.get("EXP-027B", {})
    r27_latest = exp27b.get("as_of_readings_2026_12_24", {})
    r27_gates = exp27b.get("gate_results", {})
    regime_2_to_3_monitor = {
        "ids": [exp27.get("id", "EXP-027"), exp27b.get("id", "EXP-027B")],
        "status": exp27b.get("status", "DESCRIPTIVE_ONLY"),
        "mode": exp27b.get("mode", "READ_ONLY_OBSERVATION"),
        "isolated": True,
        "override_hard_veto": False,
        "as_of_date": r27_latest.get("date", "待核"),
        "combo_pct": r27_latest.get("combo_pct"),
        "combo_bucket": r27_latest.get("combo_bucket", "待核"),
        "denom_pct": r27_latest.get("denom_pct"),
        "num_pct": r27_latest.get("num_pct"),
        "corr_60d_dxy_soxx": r27_latest.get("corr_60d_dxy_soxx"),
        "corr_60d_dgs5_qqq": r27_latest.get("corr_60d_dgs5_qqq"),
        "both_full_and_oos_passed": r27_gates.get("both_full_and_oos_passed", 0),
        "strategies_tested": r27_gates.get("strategies_tested", 11),
        "usage_rule": exp27b.get("usage_rule", "仅作只读逆向观察，禁止用作机械减仓触发器"),
        "pending_gaps": exp27b.get("pending_gaps", ["免费日频前瞻 EPS 修正广度", "AI 专属企业债 OAS", "日内 1m/5m DXY-SPX 相关性"]),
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
            "exp024_ssot": {
                "total_return_pct": exp24.get("total_return_pct"),
                "cagr_pct": exp24.get("cagr_pct"),
                "sharpe": exp24.get("sharpe"),
                "max_dd_pct": exp24.get("max_dd_pct"),
                "win_rate": exp24.get("win_rate"),
            },
        },
        "research_ledger": {
            "policy": ld.get("policy", "MISSING"),
            "entries_sha256_16": ld.get("entries_sha256_16"),
            "entries_count": len(entries),
            "experiments_count": len([e for e in (ld.get("experiments") or []) if isinstance(e, dict)]),
            "total_variants_k": len(variants),
            "variant_ids": [e.get("id") for e in variants],
            "active_count": sum(1 for e in variants if e.get("status") == "ACTIVE"),
            "rejected_or_failed_count": len(rejected_rows),
            "rejected_or_failed": rejected_rows,
            "carver_haircut_multiplier": 0.5,
            "rmb_v22_backtest_sharpe_95y": 0.643,
            "rmb_v22_carver_expected_live_sharpe": round(0.643 * 0.5, 3),
            "usd_v2_carver_expected_live_sharpe": round(0.91 * 0.5, 3),
            "ma_blend_test_verdict": "MA55_3D 胜出 (9.47年 Sharpe 0.643 / MaxDD 17.73% vs MA20/55/120混合 0.620 / 18.22%，保留现行 MA55_3D，失败试验永久留档)",
            "overfitting_note": f"已永久记录 K={len(variants)} 个试验变体（entries+experiments 去重，含跑输/前向失败）；按 Carver 0.5× 经验折减及 Vertox 有效独立试验数 N(Σ)<K 口径，实盘预期夏普须按回测约 50% 评估，严禁按回测最大回撤盲目加杠杆。",
            "recent_entries": entries[-5:],
            "recent_variants": variants[-5:],
        },
        "global_rotation_v21_monitor": global_rot_monitor,
        "regime_2_to_3_monitor": regime_2_to_3_monitor,
        "disclosures": [
            "样本选择偏差披露：12只动量池标的(NVDA/MSFT/META等)为当前市值与主题龙头，存在后视幸存者偏差。",
            "代理口径披露：USD组合回测使用静态50% QQQM + 20% VOO + 30% BIL作为v2.0简化代理，未含盘中滑点与动态Gate A切换成本。",
        ],
    }


def compute_rate_peak_pivot_2027() -> Dict[str, Any]:
    """Load strictly read-only, physically isolated 2027 Rate-Peak Pivot Monitor (EXP-035)."""
    p = os.path.join(BASE_DIR, "exp035_results.json")
    data: Dict[str, Any] = {}
    if os.path.exists(p):
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    ld = _load_research_ledger()
    exp35 = next((e for e in ld.get("experiments", []) if e.get("id") == "EXP-035"), {})
    if not data:
        return {
            "id": "EXP-035",
            "ledger": "RATE_PEAK_PIVOT_2027_MONITOR",
            "status": "MISSING",
            "mode": "READ_ONLY_OBSERVATION",
            "isolated": True,
            "isolated_from_trading_weights": True,
            "override_hard_veto": False,
            "macro_thermometer": {"macro_pivot_state": "GRAY_PENDING"},
            "assets": [],
            "variants": [],
            "bil_benchmark": {},
        }
    return {
        "id": data.get("id", "EXP-035"),
        "ledger": exp35.get("ledger", "RATE_PEAK_PIVOT_2027_MONITOR"),
        "status": exp35.get("status", "MONITOR_ONLY"),
        "mode": "READ_ONLY_OBSERVATION",
        "isolated": True,
        "isolated_from_trading_weights": True,
        "override_hard_veto": False,
        "isolated_note": "物理隔离于 USD v2.0 与 RMB v2.2 (EXP-034)，只读观察不混算权重，禁止覆盖 hardVeto",
        "as_of": data.get("as_of", "待核"),
        "window": data.get("window", "2018-06-01 ~ 2026-12-30"),
        "execution": data.get("execution", "close[t] -> open[t+1]"),
        "fee_oneway_bps": data.get("fee_oneway_bps", 5),
        "sample_size_n": data.get("sample_size_n"),
        "macro_thermometer": data.get("macro_thermometer", {"macro_pivot_state": "GRAY_PENDING"}),
        "assets": data.get("assets", []),
        "variants": data.get("variants", []),
        "bil_benchmark": data.get("bil_benchmark", {}),
        "summary": exp35.get("summary", "双门控（10Y&DXY<MA55 AND 资产>MA55）显著压低回撤并提升卡玛比率，当前处于 RED_HIKING 状态。"),
    }
