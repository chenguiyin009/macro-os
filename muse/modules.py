"""
Muse Investment & Trading Monitoring System (2026-12-16 Spec - Calibrated)
Modules 1-11 Core Engine facade.

Public symbols are re-exported from focused submodules so existing callers
(`run_snapshot.py`, `test_contracts.py`, `test_scoos_regression.py`) keep working.
"""
from mod_common import (  # noqa: F401
    _as_float,
    _biz_days_lag,
    _calendar_age_days,
    _ema,
    _field_audit_entry,
    _fmt_pct_or_pending,
    _fred_yoy_pct,
    _live_ashare_iopv_session,
    _load_json_file,
    _ma55_trend_state,
    _md_label,
    _median,
    _monthly_fresh,
    _on_rrp_footnote,
    _parse_utc,
    _pct,
    _quadrant_from_scores,
    _realized_vol_21d,
    _resolve_treasury_auctions,
    _rolling_corr_beta,
    _series_delta,
    _shanghai_now,
    _sma,
    _trend_leg_from_yahoo,
    _wilder_rsi,
    _yahoo_last_date,
    build_field_dates,
    derive_nq_leg,
)
from mod_desk import (  # noqa: F401
    compute_btc_3layer,
    compute_day_over_day_diff,
    compute_desk_data,
    compute_fed_treasury_brief,
    compute_merrill_clock,
    compute_us_stocks,
)
from mod_fx import compute_fx_bank_desk_overlay  # noqa: F401
from mod_liquidity import (  # noqa: F401
    _compute_calendar_blind_window,
    _compute_chip_vs_broad_rs,
    _compute_credit_growth_check,
    _compute_h41_readonly_backdrop,
    _compute_persistence_gate,
    _compute_scoos_backdrop,
    _compute_sentiment_valuation_panel,
    compute_liquidity_v12,
    compute_plumbing_credit_divergence,
)
from mod_rmb import compute_ashare_dividend_v22, compute_ashare_etf_dashboard  # noqa: F401
from mod_tv import compute_tv_superboards  # noqa: F401
from mod_usd import compute_usd_portfolio_v2  # noqa: F401
from modules_research import (  # noqa: F401
    compute_backtest_verification,
    compute_company_research_v4,
    compute_rate_peak_pivot_2027,
)

# Compatibility alias: v2.1 callers resolve to the locked v2.2 engine.
compute_ashare_dividend_v21 = compute_ashare_dividend_v22

__all__ = [
    "build_field_dates",
    "compute_ashare_dividend_v21",
    "compute_ashare_dividend_v22",
    "compute_ashare_etf_dashboard",
    "compute_backtest_verification",
    "compute_btc_3layer",
    "compute_company_research_v4",
    "compute_day_over_day_diff",
    "compute_desk_data",
    "compute_fed_treasury_brief",
    "compute_fx_bank_desk_overlay",
    "compute_liquidity_v12",
    "compute_merrill_clock",
    "compute_plumbing_credit_divergence",
    "compute_rate_peak_pivot_2027",
    "compute_tv_superboards",
    "compute_us_stocks",
    "compute_usd_portfolio_v2",
    "derive_nq_leg",
]
