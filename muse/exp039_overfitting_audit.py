"""
EXP-039: Read-Only Backtest Overfitting Audit Toolkit (The Quant Papers Part 8)
=============================================================================
Implements three classic statistical tests with zero external dependencies:
  1. Lo (2002): Autocorrelation-adjusted Sharpe ratio (Bartlett / Newey-West lag 1..q)
  2. Bailey & López de Prado (2014): Deflated Sharpe Ratio (DSR)
     - Reports both N_local (within-experiment grid size) and N_global (conservative
       cumulative ledger trials)
  3. Bailey, Borwein, López de Prado & Zhu (2017): PBO via CSCV
     (Combinatorially Symmetric Cross-Validation, S=10 or S=8 chronological blocks)

Strictly READ_ONLY_OBSERVATION & physically isolated:
  - Does NOT modify USD v2.0, RMB v2.2 (EXP-034), or locked 13% 518880 Gold anchor.
  - Reuses existing read-only simulation functions from exp036/exp037/exp038.
  - Fails closed ("待核") when daily return matrices are unavailable (e.g., JoinQuant EXP-034).
"""
import itertools
import json
import math
import os
import random
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

EULER_GAMMA = 0.5772156649015329
N_GLOBAL_DEFAULT = 100  # Conservative cumulative ledger trials across EXP-023..EXP-038


# ---------------------------------------------------------------------------
# Normal distribution helpers (pure stdlib)
# ---------------------------------------------------------------------------
def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def norm_ppf(p: float) -> float:
    """Acklam's rational approximation to the inverse standard normal CDF."""
    if p <= 0.0:
        return -1e9
    if p >= 1.0:
        return 1e9
    a = [
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    ]
    b = [
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    ]
    c = [
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    ]
    d = [
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    ]
    plow = 0.02425
    phigh = 1.0 - plow
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (
            (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
            / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        )
    if p <= phigh:
        q = p - 0.5
        r = q * q
        return (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
            / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        )
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(
        (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
        / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    )


# ---------------------------------------------------------------------------
# Basic moments
# ---------------------------------------------------------------------------
def mean_std_skew_kurt(rets: Sequence[float]) -> Tuple[float, float, float, float]:
    """Returns (mean, sample_std, skewness, kurtosis [non-excess, normal=3])."""
    n = len(rets)
    if n < 3:
        return 0.0, 0.0, 0.0, 3.0
    mu = sum(rets) / n
    diffs = [r - mu for r in rets]
    m2 = sum(x * x for x in diffs) / n
    var_s = sum(x * x for x in diffs) / (n - 1)
    sd = math.sqrt(var_s) if var_s > 0 else 0.0
    if m2 <= 1e-24:
        return mu, sd, 0.0, 3.0
    m3 = sum(x * x * x for x in diffs) / n
    m4 = sum(x * x * x * x for x in diffs) / n
    skew = m3 / (m2 ** 1.5)
    kurt = m4 / (m2 * m2)
    return mu, sd, skew, kurt


def daily_sharpe(rets: Sequence[float]) -> float:
    n = len(rets)
    if n < 2:
        return 0.0
    mu = sum(rets) / n
    var = sum((r - mu) ** 2 for r in rets) / (n - 1)
    if var <= 1e-24:
        return 0.0
    return mu / math.sqrt(var)


# ---------------------------------------------------------------------------
# 1. Lo (2002) Autocorrelation-Adjusted Sharpe Ratio
# ---------------------------------------------------------------------------
def lo_2002_sharpe(
    rets: Sequence[float], ann_days: int = 252, q: int = 10
) -> Dict[str, Any]:
    """
    Computes naive annualized Sharpe and Lo (2002) Bartlett-weighted
    autocorrelation-adjusted Sharpe ratio over lags 1..q.
    """
    n = len(rets)
    if n < max(q + 5, 20):
        return {"status": "待核(样本过短)", "n_obs": n}
    mu = sum(rets) / n
    diffs = [r - mu for r in rets]
    denom = sum(x * x for x in diffs)
    if denom <= 1e-24:
        return {
            "n_obs": n,
            "q": q,
            "sr_naive_ann": 0.0,
            "sr_lo_ann": 0.0,
            "eta_factor": 1.0,
            "inflation_pct": 0.0,
            "autocorr_lag1": 0.0,
            "autocorrs": [],
        }

    sr_d = mu / math.sqrt(denom / (n - 1))
    sr_naive_ann = sr_d * math.sqrt(ann_days)

    rhos = []
    for k in range(1, q + 1):
        num = sum(diffs[t] * diffs[t - k] for t in range(k, n))
        rhos.append(num / denom)

    # Bartlett-weighted Newey-West adjustment (Lo 2002 Eq. 23/66 analog)
    eta_raw = 1.0 + 2.0 * sum((1.0 - k / (q + 1.0)) * rhos[k - 1] for k in range(1, q + 1))
    eta = max(eta_raw, 0.05)  # floor to prevent divide-by-zero on extreme negative AC
    sr_lo_ann = sr_naive_ann / math.sqrt(eta)
    inflation_pct = ((sr_naive_ann / sr_lo_ann) - 1.0) * 100.0 if abs(sr_lo_ann) > 1e-12 else 0.0

    return {
        "n_obs": n,
        "q": q,
        "sr_naive_ann": round(sr_naive_ann, 3),
        "sr_lo_ann": round(sr_lo_ann, 3),
        "eta_factor": round(eta, 4),
        "eta_raw": round(eta_raw, 4),
        "inflation_pct": round(inflation_pct, 2),
        "autocorr_lag1": round(rhos[0], 4),
        "autocorrs_1_5": [round(x, 4) for x in rhos[:5]],
    }


# ---------------------------------------------------------------------------
# 2. Bailey & López de Prado (2014) Deflated Sharpe Ratio (DSR)
# ---------------------------------------------------------------------------
def dsr_label(prob: float) -> str:
    if prob > 0.95:
        return "SIGNIFICANT (>0.95)"
    if prob >= 0.50:
        return "MARGINAL (0.50-0.95)"
    return "HIGH_NOISE (<0.50)"


def bailey_lopez_dsr_from_stats(
    sr_daily: float,
    n_obs: int,
    skew: float,
    kurt: float,
    n_trials: int,
    var_sr_daily: Optional[float] = None,
) -> Dict[str, Any]:
    """Computes DSR using Bailey & López de Prado (2014) Eq. (8) & (14)."""
    if n_obs < 10:
        return {"status": "待核(样本过短)"}

    n_eff = max(int(n_trials), 1)
    used_var_approx = var_sr_daily is None or var_sr_daily <= 0.0
    v_sr = (1.0 / (n_obs - 1)) if used_var_approx else var_sr_daily

    if n_eff == 1:
        sr0_daily = 0.0
    else:
        z1 = norm_ppf(1.0 - 1.0 / n_eff)
        z2 = norm_ppf(1.0 - 1.0 / (n_eff * math.e))
        sr0_daily = math.sqrt(v_sr) * ((1.0 - EULER_GAMMA) * z1 + EULER_GAMMA * z2)

    denom_sq = 1.0 - skew * sr_daily + ((kurt - 1.0) / 4.0) * (sr_daily ** 2)
    denom = math.sqrt(max(denom_sq, 1e-12))
    z_stat = (sr_daily - sr0_daily) * math.sqrt(n_obs - 1) / denom
    dsr_prob = norm_cdf(z_stat)

    return {
        "n_trials": n_eff,
        "sr0_daily": round(sr0_daily, 6),
        "var_sr_daily": round(v_sr, 8),
        "var_sr_is_approx": used_var_approx,
        "z_stat": round(z_stat, 3),
        "dsr": round(dsr_prob, 4),
        "label": dsr_label(dsr_prob),
    }


def bailey_lopez_dsr(
    rets: Sequence[float],
    n_local: int,
    n_global: int = N_GLOBAL_DEFAULT,
    var_sr_daily: Optional[float] = None,
    ann_days: int = 252,
) -> Dict[str, Any]:
    mu, sd, skew, kurt = mean_std_skew_kurt(rets)
    sr_d = (mu / sd) if sd > 1e-12 else 0.0
    return {
        "n_obs": len(rets),
        "sr_daily": round(sr_d, 5),
        "sr_ann": round(sr_d * math.sqrt(ann_days), 3),
        "skew": round(skew, 3),
        "kurt": round(kurt, 3),
        "dsr_local": bailey_lopez_dsr_from_stats(
            sr_d, len(rets), skew, kurt, n_local, var_sr_daily=var_sr_daily
        ),
        "dsr_global": bailey_lopez_dsr_from_stats(
            sr_d, len(rets), skew, kurt, n_global, var_sr_daily=var_sr_daily
        ),
    }


# ---------------------------------------------------------------------------
# 3. Bailey et al. (2017) PBO / CSCV
# ---------------------------------------------------------------------------
def _ranks_asc(values: Sequence[float]) -> List[float]:
    """1-based average ranks (ascending: lowest=1, highest=K)."""
    k = len(values)
    order = sorted(range(k), key=lambda i: values[i])
    ranks = [0.0] * k
    i = 0
    while i < k:
        j = i
        while j + 1 < k and abs(values[order[j + 1]] - values[order[i]]) <= 1e-15:
            j += 1
        avg_r = 0.5 * (i + j) + 1.0
        for idx in range(i, j + 1):
            ranks[order[idx]] = avg_r
        i = j + 1
    return ranks


def cscv_pbo(
    strategy_names: Sequence[str],
    ret_matrix: Sequence[Sequence[float]],
    n_blocks: int = 10,
) -> Dict[str, Any]:
    """
    ret_matrix: list of K strategies, each a list of T aligned daily returns.
    Computes PBO (Probability of Backtest Overfitting) via CSCV.
    """
    k = len(strategy_names)
    if k < 2:
        return {"status": "待核(候选策略<2)"}
    t_len = len(ret_matrix[0])
    if any(len(r) != t_len for r in ret_matrix):
        raise ValueError("All strategy return series must have equal aligned length")
    if t_len < n_blocks * 10:
        if t_len >= 8 * 10:
            n_blocks = 8
        elif t_len >= 6 * 10:
            n_blocks = 6
        else:
            return {"status": f"待核(样本T={t_len}不足以切分CSCV)"}
    if n_blocks % 2 != 0:
        raise ValueError("n_blocks must be even")

    usable_t = (t_len // n_blocks) * n_blocks
    block_sz = usable_t // n_blocks
    half = n_blocks // 2

    # Precompute block sum and sum-of-squares for O(1) Sharpe per split
    b_sum = [[0.0] * n_blocks for _ in range(k)]
    b_sq = [[0.0] * n_blocks for _ in range(k)]
    for s in range(k):
        series = ret_matrix[s]
        for b in range(n_blocks):
            st = b * block_sz
            seg = series[st : st + block_sz]
            sm = sum(seg)
            sq = sum(x * x for x in seg)
            b_sum[s][b] = sm
            b_sq[s][b] = sq

    n_is = half * block_sz
    n_oos = half * block_sz
    all_b = set(range(n_blocks))

    def _sr_from_blocks(s_idx: int, blocks: Tuple[int, ...], n_cnt: int) -> float:
        sm = sum(b_sum[s_idx][b] for b in blocks)
        sq = sum(b_sq[s_idx][b] for b in blocks)
        mu = sm / n_cnt
        var = (sq - n_cnt * mu * mu) / max(n_cnt - 1, 1)
        if var <= 1e-24:
            return 0.0
        return mu / math.sqrt(var)

    logits: List[float] = []
    underperf_cnt = 0
    oos_neg_cnt = 0
    winner_counts: Dict[str, int] = {nm: 0 for nm in strategy_names}
    total_splits = 0

    for is_blocks in itertools.combinations(range(n_blocks), half):
        oos_blocks = tuple(sorted(all_b - set(is_blocks)))
        sr_is = [_sr_from_blocks(s, is_blocks, n_is) for s in range(k)]
        sr_oos = [_sr_from_blocks(s, oos_blocks, n_oos) for s in range(k)]

        best_i = max(range(k), key=lambda i: sr_is[i])
        winner_counts[strategy_names[best_i]] += 1

        oos_ranks = _ranks_asc(sr_oos)
        w = oos_ranks[best_i] / (k + 1.0)
        w = min(max(w, 1e-6), 1.0 - 1e-6)
        lam = math.log(w / (1.0 - w))
        logits.append(lam)
        if lam <= 0.0:
            underperf_cnt += 1
        if sr_oos[best_i] < 0.0:
            oos_neg_cnt += 1
        total_splits += 1

    logits_sorted = sorted(logits)
    mid = total_splits // 2
    med_logit = logits_sorted[mid] if total_splits % 2 == 1 else 0.5 * (logits_sorted[mid - 1] + logits_sorted[mid])
    pbo = underperf_cnt / total_splits
    top_winners = sorted(winner_counts.items(), key=lambda kv: -kv[1])[:3]

    return {
        "n_strategies": k,
        "n_obs_used": usable_t,
        "n_blocks": n_blocks,
        "n_splits": total_splits,
        "pbo": round(pbo, 4),
        "pbo_pct": round(pbo * 100.0, 2),
        "median_logit": round(med_logit, 3),
        "prob_oos_sr_neg": round(oos_neg_cnt / total_splits, 4),
        "top_is_winners": [{"name": nm, "wins": cnt, "pct": round(cnt / total_splits * 100.0, 1)} for nm, cnt in top_winners],
    }


def cross_sectional_sr_var(ret_matrix: Sequence[Sequence[float]]) -> float:
    srs = [daily_sharpe(r) for r in ret_matrix]
    k = len(srs)
    if k < 2:
        return 0.0
    mu = sum(srs) / k
    return sum((x - mu) ** 2 for x in srs) / (k - 1)


def audit_matrix(
    label: str,
    strategy_names: Sequence[str],
    ret_matrix: Sequence[Sequence[float]],
    primary_name: str,
    ann_days: int = 252,
    n_global: int = N_GLOBAL_DEFAULT,
    n_blocks: int = 10,
) -> Dict[str, Any]:
    idx = strategy_names.index(primary_name)
    primary_rets = ret_matrix[idx]
    var_sr = cross_sectional_sr_var(ret_matrix)
    n_local = len(strategy_names)
    return {
        "label": label,
        "primary_strategy": primary_name,
        "n_local": n_local,
        "n_global": n_global,
        "ann_days": ann_days,
        "n_obs": len(primary_rets),
        "lo_2002": lo_2002_sharpe(primary_rets, ann_days=ann_days, q=10),
        "dsr": bailey_lopez_dsr(
            primary_rets,
            n_local=n_local,
            n_global=n_global,
            var_sr_daily=var_sr,
            ann_days=ann_days,
        ),
        "pbo_cscv": cscv_pbo(strategy_names, ret_matrix, n_blocks=n_blocks),
        "all_strategy_sharpes": {
            nm: round(daily_sharpe(r) * math.sqrt(ann_days), 3)
            for nm, r in zip(strategy_names, ret_matrix)
        },
    }


# ---------------------------------------------------------------------------
# Unit tests / self-check
# ---------------------------------------------------------------------------
def run_self_tests() -> Dict[str, Any]:
    rng = random.Random(42)

    # 1. Lo(2002): IID vs positively autocorrelated AR(1)
    iid = [rng.gauss(0.0005, 0.01) for _ in range(1500)]
    lo_iid = lo_2002_sharpe(iid, ann_days=252, q=10)
    assert 0.7 < lo_iid["eta_factor"] < 1.3, f"Unexpected IID eta={lo_iid['eta_factor']}"

    ar = []
    prev = 0.0
    for _ in range(1500):
        prev = 0.45 * prev + rng.gauss(0.0005, 0.01)
        ar.append(prev)
    lo_ar = lo_2002_sharpe(ar, ann_days=252, q=10)
    assert lo_ar["sr_lo_ann"] < lo_ar["sr_naive_ann"] and lo_ar["inflation_pct"] > 15.0, (
        f"Expected Lo(2002) deflation on AR(1), got {lo_ar}"
    )

    # 2. DSR monotonicity with N and high-signal vs noise
    sig = [rng.gauss(0.003, 0.01) for _ in range(1000)]
    noise = [rng.gauss(0.0, 0.01) for _ in range(1000)]
    dsr_sig = bailey_lopez_dsr(sig, n_local=5, n_global=100)
    dsr_noise = bailey_lopez_dsr(noise, n_local=5, n_global=100)
    assert dsr_sig["dsr_local"]["dsr"] > 0.95, f"Strong signal DSR should be >0.95: {dsr_sig}"
    assert dsr_sig["dsr_global"]["dsr"] <= dsr_sig["dsr_local"]["dsr"]
    assert dsr_noise["dsr_global"]["dsr"] < 0.50, f"Noise DSR should be <0.50: {dsr_noise}"

    # 3. PBO / CSCV: pure noise (~0.5) vs planted alpha (<0.15)
    noise_mat = [[rng.gauss(0.0, 0.01) for _ in range(600)] for _ in range(8)]
    pbo_noise = cscv_pbo([f"S{i}" for i in range(8)], noise_mat, n_blocks=8)
    assert 0.2 <= pbo_noise["pbo"] <= 0.85, f"Unexpected noise PBO: {pbo_noise}"

    alpha_mat = [[rng.gauss(0.0, 0.01) for _ in range(600)] for _ in range(7)]
    alpha_mat.append([rng.gauss(0.0035, 0.01) for _ in range(600)])
    pbo_alpha = cscv_pbo([f"N{i}" for i in range(7)] + ["ALPHA"], alpha_mat, n_blocks=8)
    assert pbo_alpha["pbo"] < 0.10, f"Expected low PBO on planted alpha: {pbo_alpha}"

    return {
        "status": "PASS",
        "lo_iid_eta": lo_iid["eta_factor"],
        "lo_ar1_inflation_pct": lo_ar["inflation_pct"],
        "dsr_signal_local": dsr_sig["dsr_local"]["dsr"],
        "dsr_noise_global": dsr_noise["dsr_global"]["dsr"],
        "pbo_noise": pbo_noise["pbo"],
        "pbo_planted_alpha": pbo_alpha["pbo"],
    }


# ---------------------------------------------------------------------------
# Audit runners for EXP-038, EXP-037, EXP-036, EXP-034
# ---------------------------------------------------------------------------
def audit_exp038() -> Dict[str, Any]:
    import exp038_risk_parity_spy_gld as e38

    spy = {r["date"]: r for r in e38.fetch_yahoo_ohlc("SPY", start_ts=1072915200)}
    qqq = {r["date"]: r for r in e38.fetch_yahoo_ohlc("QQQ", start_ts=1072915200)}
    gld = {r["date"]: r for r in e38.fetch_yahoo_ohlc("GLD", start_ts=1072915200)}
    irx = {r["date"]: r["close"] for r in e38.fetch_yahoo_ohlc("^IRX", start_ts=1072915200)}

    modes = [
        "RP_1x",
        "RP_15vol_0cost",
        "RP_15vol_realcost_cash0",
        "RP_15vol_realcost_rf",
        "FIX_100_0",
        "FIX_70_30",
        "FIX_50_50",
    ]
    orig_calc = e38.calc_metrics
    captured: Dict[str, Any] = {}

    def _capture(dates, rets, rf_series, turnover, avg_lev):
        captured["dates"] = list(dates)
        captured["rets"] = list(rets)
        return orig_calc(dates, rets, rf_series, turnover, avg_lev)

    e38.calc_metrics = _capture
    out: Dict[str, Any] = {}
    try:
        for pair_name, eq_map in [("SPY_GLD", spy), ("QQQ_GLD", qqq)]:
            common = sorted(set(eq_map) & set(gld))
            out[pair_name] = {}
            for win_name, wstart in [("2017_2026", "2017-01-01"), ("2004_2026", "2004-11-18")]:
                names, mat = [], []
                for m in modes:
                    captured.clear()
                    e38.simulate_pair(common, eq_map, gld, irx, m, wstart, cost_bps=5.0, borrow_spread=0.005)
                    names.append(m)
                    mat.append(captured["rets"])
                out[pair_name][win_name] = audit_matrix(
                    f"EXP-038 {pair_name} {win_name}",
                    names,
                    mat,
                    primary_name="RP_1x",
                    ann_days=252,
                    n_global=N_GLOBAL_DEFAULT,
                    n_blocks=10,
                )
    finally:
        e38.calc_metrics = orig_calc
    return out


def audit_exp037() -> Dict[str, Any]:
    import exp037_supertrend_squeeze as e37

    assets = [
        ("BTC-USD", 365),
        ("QQQ", 252),
        ("513310.SS", 252),
        ("518880.SS", 252),
    ]
    grid = [(a, m) for a in (7, 10, 14) for m in (2.0, 3.0, 3.5)]
    out: Dict[str, Any] = {}
    for sym, ann_days in assets:
        rows = e37.fetch_yahoo_ohlc(sym, start_ts=946684800)
        closes = [r["close"] for r in rows]
        names: List[str] = []
        mat: List[List[float]] = []

        for atr_len, mult in grid:
            st_dir = e37.compute_supertrend_dir(rows, atr_len=atr_len, mult=mult)
            sig = [None if d is None else (d == 1) for d in st_dir]
            _, rets, _, _, _ = e37.run_signal_bt(rows, sig, cost_bps=5.0, delay=1, start_idx=60)
            names.append(f"ST_{atr_len}_{mult}")
            mat.append(rets)

        sig_ma55 = e37.make_ma55_signals(closes, confirm_exit=1)
        _, r_ma55, _, _, _ = e37.run_signal_bt(rows, sig_ma55, cost_bps=5.0, delay=1, start_idx=60)
        names.append("MA55_1d")
        mat.append(r_ma55)

        sig_ma55_3d = e37.make_ma55_signals(closes, confirm_exit=3)
        _, r_ma55_3d, _, _, _ = e37.run_signal_bt(rows, sig_ma55_3d, cost_bps=5.0, delay=1, start_idx=60)
        names.append("MA55_3d")
        mat.append(r_ma55_3d)

        out[sym] = audit_matrix(
            f"EXP-037 {sym} (9 ST + 2 MA55)",
            names,
            mat,
            primary_name="ST_10_3.0",
            ann_days=ann_days,
            n_global=N_GLOBAL_DEFAULT,
            n_blocks=10,
        )
    return out


def audit_exp036() -> Dict[str, Any]:
    import exp036_gold_btc_trend as e36

    assets = [
        ("GC=F", 252),
        ("GLD", 252),
        ("518880.SS", 252),
        ("BTC-USD", 365),
    ]
    ema_grid = [None, 5, 10, 20, 30, 45, 60]
    out: Dict[str, Any] = {}
    for sym, ann_days in assets:
        rows = e36.fetch_yahoo_ohlc(sym, start_ts=946684800)
        names: List[str] = []
        mat: List[List[float]] = []

        for ep in ema_grid:
            _, rets, _, _, _ = e36.backtest_singha(rows, ema_period=ep, cost_bps_oneway=5.0, delay=1)
            names.append("Singha_NoEMA" if ep is None else f"Singha_EMA{ep}")
            mat.append(rets)

        _, r_ma55, _, _ = e36.backtest_ma55(rows, cost_bps_oneway=5.0, delay=1)
        names.append("MA55")
        mat.append(r_ma55)

        out[sym] = audit_matrix(
            f"EXP-036 {sym} (Singha + EMA6 + MA55)",
            names,
            mat,
            primary_name="Singha_NoEMA",
            ann_days=ann_days,
            n_global=N_GLOBAL_DEFAULT,
            n_blocks=10,
        )
    return out


def audit_exp034_summary() -> Dict[str, Any]:
    """
    EXP-034 (RMB v2.2 v5 dual_6_6_hk_cyb) runs on JoinQuant; local repo stores
    only summary metrics (no JoinQuant daily return matrix). Fail-closed: compute
    only normal-approximation DSR reference and clearly mark Lo(2002) & PBO as 待核.
    """
    with open(os.path.join(BASE_DIR, "research_ledger.json"), "r", encoding="utf-8") as f:
        ld = json.load(f)
    exp34 = next((e for e in ld.get("experiments", []) if e.get("id") == "EXP-034"), None)
    if not exp34:
        return {"status": "待核(台账缺EXP-034)"}

    jq = exp34.get("joinquant_verified", {})
    out: Dict[str, Any] = {
        "data_availability": "PARTIAL_SUMMARY_ONLY",
        "limitation": "本地仅保存 JoinQuant 汇总指标，缺少逐日收益序列/多策略日收益矩阵；Lo(2002) 自相关修正与 PBO/CSCV 严格标记为待核。",
        "lo_2002": "待核（缺 JoinQuant 逐日收益序列）",
        "pbo_cscv": "待核（缺 JoinQuant 多策略日收益矩阵）",
        "windows": {},
    }
    win_specs = [
        ("common_window_2024_2026", "dual_6_6_hk_cyb", 726, 4),
        ("full_8y_2018_2026", "dual_6_6_hk_cyb", 1940, 4),
    ]
    for w_key, strat_key, t_approx, n_local in win_specs:
        w = jq.get(w_key, {})
        st = w.get(strat_key)
        if not st:
            continue
        sh_ann = float(st.get("sharpe", 0.0))
        sr_d = sh_ann / math.sqrt(252.0)
        # Approximate normal-assumption DSR (skew=0, kurt=3) with var_sr ≈ 1/(T-1)
        out["windows"][w_key] = {
            "window": w.get("window"),
            "reported_sharpe_ann": sh_ann,
            "approx_t_days": t_approx,
            "normal_approx_assumption": "skew=0, kurt=3, var_sr≈1/(T-1)（仅供参考，待 JoinQuant 逐日序列核实）",
            "dsr_local_approx": bailey_lopez_dsr_from_stats(sr_d, t_approx, 0.0, 3.0, n_local, None),
            "dsr_global_approx": bailey_lopez_dsr_from_stats(sr_d, t_approx, 0.0, 3.0, N_GLOBAL_DEFAULT, None),
        }
    return out


def main():
    print("Running EXP-039 unit self-tests ...")
    self_test = run_self_tests()
    print("SELF_TEST:", self_test)

    print("Auditing EXP-038 (SPY+GLD, QQQ+GLD) ...")
    r38 = audit_exp038()
    print("Auditing EXP-037 (SuperTrend 9-grid + MA55) ...")
    r37 = audit_exp037()
    print("Auditing EXP-036 (Singha + EMA6 + MA55) ...")
    r36 = audit_exp036()
    print("Auditing EXP-034 (summary-only fail-closed check) ...")
    r34 = audit_exp034_summary()

    results = {
        "id": "EXP-039",
        "title": "Read-Only Backtest Overfitting Audit (Lo 2002 / DSR 2014 / PBO-CSCV 2017)",
        "mode": "READ_ONLY_OBSERVATION",
        "status": "DESCRIPTIVE_ONLY / AUDIT_TOOL",
        "isolated": True,
        "isolated_from_trading_weights": True,
        "override_hard_veto": False,
        "references": [
            "Lo (2002): The Statistics of Sharpe Ratios",
            "Bailey & López de Prado (2014): The Deflated Sharpe Ratio",
            "Bailey, Borwein, López de Prado & Zhu (2017): The Probability of Backtest Overfitting (CSCV)",
        ],
        "n_global_note": f"保守累计独立试验次数 N_global={N_GLOBAL_DEFAULT}（基于研究台账 EXP-023..EXP-038 跨实验参数与标的尝试数估记）",
        "self_tests": self_test,
        "audits": {
            "EXP-038": r38,
            "EXP-037": r37,
            "EXP-036": r36,
            "EXP-034": r34,
        },
    }

    out_path = os.path.join(BASE_DIR, "exp039_results.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"WROTE {out_path}")

    # Compact console summary
    for exp_id in ("EXP-038", "EXP-037", "EXP-036"):
        print(f"\n=== {exp_id} ===")
        blob = results["audits"][exp_id]
        if exp_id == "EXP-038":
            for p, ws in blob.items():
                for w, d in ws.items():
                    lo = d["lo_2002"]
                    ds = d["dsr"]
                    pb = d["pbo_cscv"]
                    print(
                        f"  {p} {w} [{d['primary_strategy']}] | Sh={lo['sr_naive_ann']}→Lo={lo['sr_lo_ann']} ({lo['inflation_pct']:+.1f}%) | "
                        f"DSR(loc={d['n_local']})={ds['dsr_local']['dsr']} / DSR(glb={d['n_global']})={ds['dsr_global']['dsr']} | "
                        f"PBO={pb['pbo_pct']}% (S={pb['n_blocks']})"
                    )
        else:
            for sym, d in blob.items():
                lo = d["lo_2002"]
                ds = d["dsr"]
                pb = d["pbo_cscv"]
                print(
                    f"  {sym} [{d['primary_strategy']}] | Sh={lo['sr_naive_ann']}→Lo={lo['sr_lo_ann']} ({lo['inflation_pct']:+.1f}%) | "
                    f"DSR(loc={d['n_local']})={ds['dsr_local']['dsr']} / DSR(glb={d['n_global']})={ds['dsr_global']['dsr']} | "
                    f"PBO={pb['pbo_pct']}% (S={pb['n_blocks']})"
                )

    print("\n=== EXP-034 ===")
    for wk, d in results["audits"]["EXP-034"].get("windows", {}).items():
        print(
            f"  {wk} | Reported Sh={d['reported_sharpe_ann']} | "
            f"DSR_approx(loc=4)={d['dsr_local_approx']['dsr']} / DSR_approx(glb=100)={d['dsr_global_approx']['dsr']} | Lo/PBO=待核"
        )


if __name__ == "__main__":
    main()
