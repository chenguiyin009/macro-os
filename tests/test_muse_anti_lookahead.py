"""Anti-lookahead tests for Muse EXP-035 and EXP-040.

Prefix invariance: mutating OHLCV strictly after date T must leave signals and
positions for t <= T bit-for-bit unchanged.

No same-bar execution: a signal generated at close[t] must not capture the
open[t]->close[t] or close[t-1]->close[t] return of day t. Earnings begin at
open[t+1], and turnover pays a 5bp one-way fee.
"""
from __future__ import annotations

import copy
import math
import sys
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
MUSE_DIR = REPO_ROOT / "muse"
if str(MUSE_DIR) not in sys.path:
    sys.path.insert(0, str(MUSE_DIR))

import exp035_rate_peak_pivot as exp035  # noqa: E402
import exp040_four_lightweight_indicators as exp040  # noqa: E402

FEE = 0.0005


def _bdays(n: int, start: str = "2018-01-02") -> pd.DatetimeIndex:
    return pd.bdate_range(start, periods=n)


def _exp035_frames(n: int = 90, seed_px: float = 100.0):
    idx = _bdays(n)
    close = pd.DataFrame(index=idx)
    open_ = pd.DataFrame(index=idx)
    tickers = ["AAA", "BBB"]
    for j, col in enumerate(["TNX", "DXY", "BIL"] + tickers):
        base = seed_px + 10.0 * j
        closes = [base + 0.05 * i + (0.4 if i % 7 == 0 else 0.0) for i in range(n)]
        opens = [c - 0.15 for c in closes]
        close[col] = closes
        open_[col] = opens
    return close, open_, tickers


def _mutate_after(close: pd.DataFrame, open_: pd.DataFrame, t_idx: int, scale: float = 3.7):
    close_m = close.copy()
    open_m = open_.copy()
    close_m.iloc[t_idx + 1 :] = close_m.iloc[t_idx + 1 :] * scale + 11.0
    open_m.iloc[t_idx + 1 :] = open_m.iloc[t_idx + 1 :] * scale + 9.0
    return close_m, open_m


def _rows_from_path(opens, closes, start="2018-01-02"):
    idx = _bdays(len(opens), start=start)
    rows = []
    for i, dt in enumerate(idx):
        o = float(opens[i])
        c = float(closes[i])
        rows.append(
            {
                "date": dt.strftime("%Y-%m-%d"),
                "open": o,
                "high": max(o, c) + 0.2,
                "low": min(o, c) - 0.2,
                "close": c,
            }
        )
    return rows


def test_exp035_constants_match_repo_standard():
    assert exp035.FEE_ONEWAY == pytest.approx(0.0005)
    assert exp035.FEE_ONEWAY_BPS == 5
    assert exp035.EXECUTION_CONVENTION == "close[t] -> open[t+1]"


def test_exp035_prefix_invariance_targets_and_held():
    close, open_, tickers = _exp035_frames(90)
    t_idx = 70
    t_date = close.index[t_idx]
    base = exp035.backtest(
        close,
        tickers,
        mode="dual_and",
        start=str(close.index[0].date()),
        end=str(close.index[-1].date()),
        open_df=open_,
        return_path=True,
    )
    close_m, open_m = _mutate_after(close, open_, t_idx)
    mut = exp035.backtest(
        close_m,
        tickers,
        mode="dual_and",
        start=str(close.index[0].date()),
        end=str(close.index[-1].date()),
        open_df=open_m,
        return_path=True,
    )
    pd.testing.assert_frame_equal(
        base["targets"].loc[:t_date],
        mut["targets"].loc[:t_date],
        check_exact=True,
    )
    for i, dt in enumerate(base["dates"]):
        if dt > t_date:
            break
        assert base["held"][i] == mut["held"][i]


def test_exp035_signal_does_not_capture_same_bar_close_move():
    n = 80
    idx = _bdays(n)
    close = pd.DataFrame(index=idx)
    open_ = pd.DataFrame(index=idx)
    for col in ["TNX", "DXY", "BIL", "AAA"]:
        close[col] = 100.0
        open_[col] = 100.0
    t = 60
    # Same-bar explosion on the signal day: close jumps, open stays put.
    close.iloc[t, close.columns.get_loc("AAA")] = 250.0
    # Next opens stay flat so a causal fill cannot earn the day-t jump.
    start = str(idx[0].date())
    end = str(idx[-1].date())
    path = exp035.backtest(
        close,
        ["AAA"],
        mode="buy_hold",
        start=start,
        end=end,
        open_df=open_,
        return_path=True,
    )
    nav = path["nav"]
    # Day t NAV must not jump with close[t]/close[t-1] or open[t]->close[t].
    assert nav.iloc[t] == pytest.approx(nav.iloc[t - 1], rel=0, abs=1e-12)
    close_to_close = 250.0 / 100.0 - 1.0
    assert abs(nav.iloc[t] / nav.iloc[t - 1] - 1.0) < 0.5 * close_to_close


def test_exp035_earns_open_to_open_after_t_plus_1_and_charges_5bp():
    n = 80
    idx = _bdays(n)
    close = pd.DataFrame(index=idx)
    open_ = pd.DataFrame(index=idx)
    for col in ["TNX", "DXY", "BIL", "AAA"]:
        close[col] = 100.0
        open_[col] = 100.0
    # MA55 is undefined until bar 54, so the first causal buy-hold signal is close[54].
    # Fill happens at open[55]; first earned bar is open[55] -> open[56].
    fill_i = 55
    earn_i = 56
    open_.iloc[earn_i, open_.columns.get_loc("AAA")] = 110.0
    close.iloc[earn_i, close.columns.get_loc("AAA")] = 110.0
    path = exp035.backtest(
        close,
        ["AAA"],
        mode="buy_hold",
        start=str(idx[0].date()),
        end=str(idx[-1].date()),
        open_df=open_,
        return_path=True,
    )
    nav = path["nav"]
    # Signal-day close[54] must not fill on the same bar.
    assert path["held"][54].get("AAA", 0.0) == pytest.approx(0.0)
    assert nav.iloc[54] == pytest.approx(1.0)
    # Day 55: fill 100% BIL -> 100% AAA at open[55]; L1 turnover = 2; fee = 2 * 5bp.
    expected_after_fee = 1.0 * (1.0 - 2.0 * FEE)
    assert path["held"][fill_i].get("AAA", 0.0) == pytest.approx(1.0)
    assert nav.iloc[fill_i] == pytest.approx(expected_after_fee)
    # Day 56: earn open[55]->open[56] = +10% on AAA.
    assert nav.iloc[earn_i] == pytest.approx(expected_after_fee * 1.10)
    # Old 10bp one-way (0.001 * 2 on half-turnover) would have charged more.
    old_fee_nav = 1.0 * (1.0 - 2.0 * 0.001)
    assert nav.iloc[fill_i] != pytest.approx(old_fee_nav)


def test_exp040_constants_match_repo_standard():
    assert exp040.FEE_ONEWAY == pytest.approx(0.0005)
    assert exp040.FEE_ONEWAY_BPS == 5
    assert exp040.EXECUTION_CONVENTION == "close[t] -> open[t+1]"


def test_exp040_fwd_open_return_uses_t_plus_1_open_not_close():
    opens = [10.0, 11.0, 12.0, 13.0, 20.0]
    # Signal at i=1 fills at open[2]=12, horizon 2 exits open[4]=20.
    r = exp040.fwd_open_return(opens, 1, 2)
    assert r == pytest.approx(20.0 / 12.0 - 1.0)
    # Must not equal close-style horizons even if someone passed closes as opens.
    closes = [10.0, 50.0, 12.0, 13.0, 20.0]
    assert exp040.fwd_open_return(opens, 1, 2) != pytest.approx(closes[3] / closes[1] - 1.0)


def test_exp040_eval_daily_strategy_no_same_bar_and_5bp_fee():
    n = 12
    opens = [100.0] * n
    closes = [100.0] * n
    # Signal turns on at close[4]; day-4 close spikes. Open[4] is unchanged.
    closes[4] = 180.0
    # First earned bar after fill at open[5] is open[5]->open[6].
    opens[6] = 110.0
    closes[6] = 110.0
    rows = _rows_from_path(opens, closes)
    signals = [0] * n
    for i in range(4, n):
        signals[i] = 1
    path = exp040.eval_daily_strategy(rows, signals, cost_bps=5.0, return_path=True)
    rets = path["rets"]
    held = path["held"]
    # rets[i] is the return earned from signal at i: fill open[i+1], earn to open[i+2].
    # Signal at i=3 is still 0, so day-4 close spike is irrelevant.
    assert held[3] == 0
    assert rets[3] == pytest.approx(0.0)
    # Signal at i=4 turns on; fill at open[5]=100; earn open[5]->open[6]=+10%; fee 5bp.
    assert held[4] == 1
    assert rets[4] == pytest.approx(0.10 - FEE)
    # Same-bar day-4 close/open move is not in rets[4] (opens[5] and opens[6] only).
    assert rets[4] != pytest.approx(closes[4] / closes[3] - 1.0)
    assert rets[4] != pytest.approx(closes[4] / opens[4] - 1.0)


def test_exp040_study3_prefix_invariance():
    n = 90
    opens = [100.0 + 0.1 * i for i in range(n)]
    closes = [o + 0.3 for o in opens]
    rows = _rows_from_path(opens, closes)
    t = 70
    base = exp040.study3_signals(rows)
    mut_rows = copy.deepcopy(rows)
    for i in range(t + 1, n):
        mut_rows[i]["open"] *= 2.5
        mut_rows[i]["high"] *= 2.5
        mut_rows[i]["low"] *= 2.5
        mut_rows[i]["close"] *= 2.5
    mut = exp040.study3_signals(mut_rows)
    for key in ("sig_bh", "sig_ma55", "sig_brk", "sig_fade_cap", "bucket_at"):
        assert base[key][: t + 1] == mut[key][: t + 1]


def test_exp040_study4_prefix_invariance_and_open_forward():
    n = 320
    dates = [d.strftime("%Y-%m-%d") for d in _bdays(n, start="2010-01-04")]
    gc = {d: 1000.0 + i for i, d in enumerate(dates)}
    oil = {d: 50.0 + 0.01 * i for i, d in enumerate(dates)}
    ratios = [gc[d] / oil[d] for d in dates]
    lb = 252
    base = exp040.gold_oil_regimes(dates, ratios, gc, oil, lb)
    t = 280
    gc_m = dict(gc)
    oil_m = dict(oil)
    for d in dates[t + 1 :]:
        gc_m[d] *= 4.0
        oil_m[d] *= 0.2
    ratios_m = [gc_m[d] / oil_m[d] for d in dates]
    mut = exp040.gold_oil_regimes(dates, ratios_m, gc_m, oil_m, lb)
    for name in ("LOW_LT20", "MID_20_80", "HIGH_GT80", "HIGH_GOLD_UP_LED", "HIGH_OIL_DN_LED"):
        assert [i for i in base[name] if i <= t] == [i for i in mut[name] if i <= t]

    opens = [100.0 + 0.05 * i for i in range(n)]
    # Close-style leak would use opens[i] as a stand-in for close[i]; execution uses i+1.
    i = 260
    h = 21
    got = exp040.fwd_open_return(opens, i, h)
    assert got == pytest.approx(opens[i + 1 + h] / opens[i + 1] - 1.0)
    assert got != pytest.approx(opens[i + h] / opens[i] - 1.0)
    buckets = exp040.study4_forward_buckets([i], opens, horizons=(21,))
    assert buckets["fwd_21d"]["n"] == 1
    assert buckets["fwd_21d"]["avg_pct"] == pytest.approx(round(got * 100.0, 3))


def test_exp040_breadth_prefix_invariance():
    n = 60
    dates = [d.strftime("%Y-%m-%d") for d in _bdays(n)]
    spy_c = [100.0 + 0.2 * i for i in range(n)]
    syms = ["S1", "S2", "S3"]
    sec_maps = {s: {dates[i]: 50.0 + j + 0.1 * i for i in range(n)} for j, s in enumerate(syms)}
    t = 40
    _b, labels, _h, _l = exp040.breadth_states(dates, spy_c, sec_maps, syms)
    spy_m = list(spy_c)
    sec_m = copy.deepcopy(sec_maps)
    for i in range(t + 1, n):
        spy_m[i] *= 3.0
        for s in syms:
            sec_m[s][dates[i]] *= 3.0
    _b2, labels2, _h2, _l2 = exp040.breadth_states(dates, spy_m, sec_m, syms)
    assert labels[: t + 1] == labels2[: t + 1]


def test_exp040_study3_strategy_does_not_use_signal_day_close_return():
    n = 80
    opens = [100.0] * n
    closes = [100.0] * n
    rows = _rows_from_path(opens, closes)
    computed = exp040.study3_signals(rows)
    # Force a late MA55 long after warmup; keep opens flat through the signal day.
    t = 60
    rows[t]["close"] = 140.0
    rows[t]["high"] = 140.2
    computed = exp040.study3_signals(rows)
    assert computed["sig_ma55"][t] == 1
    sub_rows = rows[55:]
    sig = computed["sig_ma55"][55:]
    path = exp040.eval_daily_strategy(sub_rows, sig, cost_bps=5.0, return_path=True)
    # Map global t to sub index.
    sub_i = t - 55
    # Return attributed to signal at sub_i uses opens after t, which are still 100.
    assert path["rets"][sub_i] == pytest.approx(-FEE) or path["rets"][sub_i] == pytest.approx(0.0)
    # Must not embed the signal-day close jump.
    assert abs(path["rets"][sub_i]) < 0.05
    jump = 140.0 / 100.0 - 1.0
    assert abs(path["rets"][sub_i] - jump) > 0.2
