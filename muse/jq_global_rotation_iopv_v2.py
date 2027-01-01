# -*- coding: utf-8 -*-
"""
JoinQuant (聚宽) 验证脚本 v2.1：全球资产轮动（QDII 专属 IOPV 门控 + 低摩擦 + 100 份保护）
区间建议：
  - 全周期对照：2019-01-01 ~ 2026-12-24（按各 ETF 实际上市日动态入池，杜绝回溯拼接）
  - 纯近六年对照：2021-01-01 ~ 2026-12-24

v2.1 修复（针对 v2 真实回测日志暴露的 2 个 bug 与 1 个警告噪音）：
  1. 溢价代理门控严格限定仅对 QDII ETF（513100/513520/513180/513730/513030/513500）生效，
     豁免境内权益/黄金/国债 ETF（159915/510500/518880/511090），避免把日内暴涨误判为高溢价而误杀。
  2. 新增 _safe_order_target_value() 100 份最小成交保护，修复 511090（百元级债 ETF）拒单报错。
  3. _pos_value() 改为先判 `code in context.portfolio.positions`，清除空仓 WARNING 刷屏。
  4. 将 DEBOUNCE_EXIT_RANK / DEBOUNCE_CONFIRM_DAYS 提至顶部参数区，默认保持 4 / 3 以便与 v2 做干净对照。

使用方式：
  直接复制替换聚宽策略运行即可。
个人记录，不构成投资建议。
"""

from jqdata import *
import numpy as np
import pandas as pd

# ==============================================================================
# 0. A/B 对照开关（每次回测仅改这里，其余保持一致）
# ==============================================================================
# 模式开关：BASELINE_RAW | REAL_ETF_IOPV_GATE | REAL_ETF_IOPV_DEBOUNCE
RUN_MODE = "REAL_ETF_IOPV_DEBOUNCE"

# 标的池预设：
#   "POOL_ORIG_510050"       : 原版 7 只（对照基线）
#   "POOL_510500"            : 上证50 -> 中证500（推荐单变量替换）
#   "POOL_510300"            : 上证50 -> 沪深300
#   "POOL_512100"            : 上证50 -> 中证1000
#   "POOL_ALL_WEATHER"       : 推荐升级：510500 + 剔除 513030 + 加入黄金 518880 与 30年国债 511090
#   "POOL_ALL_WEATHER_SP500" : 全天候变体：纳指 513100 -> 标普500 513500
POOL_PRESET = "POOL_ALL_WEATHER"

# 动量打分口径：
#   "RAW_RET"  : 裸 N 日涨跌幅（复刻原版）
#   "RISK_ADJ" : N 日收益 / N 日年化波动率（推荐，抑制高波追高 whipsaw）
#   "SLOPE_R2" : 回归对数斜率 × R²（稳健趋势质量打分）
MOM_MODE = "RISK_ADJ"  # 锁定 v2.1 胜出基准（270.59% / Sharpe 0.82 / Alpha 0.15）

# ==============================================================================
# 1. 策略与风控参数
# ==============================================================================
MOM_DAYS = 20               # 动量窗口（交易日；SLOPE_R2 模式建议 >=20）
MA_DAYS = 25                # 均线过滤窗口（交易日）
TOP_N = 2                   # 最大持仓只数（每只目标权重 1 / TOP_N）
DEBOUNCE_EXIT_RANK = 4      # DEBOUNCE 模式：跌出前 N 名才卖（默认 4）
DEBOUNCE_CONFIRM_DAYS = 3   # 回退锁定 v2.1 胜出参数（CONFIRM=2 已证伪淘汰）
MIN_LISTED_DAYS = 60        # 上市满 N 个交易日后才纳入候选池
MIN_AVG_MONEY = 5e6         # 近 5 日日均成交额下限（500 万元）
REBALANCE_DEADBAND = 0.05   # 保留持仓再平衡死区（相对目标仓位偏差 <=5% 不调仓）
MIN_CASH_TRADE = 1000.0     # 511880 最小调整金额（元），过滤碎股噪音
MIN_LOT_SIZE = 100          # 场内 ETF 最小买入/调整份额（1 手 = 100 份）
CASH_BUFFER = 0.995         # 买回 511880 时预留 0.5% 手续费/滑点缓冲

# 溢价门控参数（仅对 QDII_ETFS 集合内标的生效！）
PREM_BUY_MAX = 0.025        # 新开仓溢价上限：+2.5%
PREM_BLOCK = 0.050          # 极端高溢价红线：+5.0%
FORCE_TRIM_HIGH_PREM = True # 持仓 QDII 溢价超过 PREM_BLOCK 时主动退出

# 仅对 QDII 标的启用 T-1 净值溢价代理门控（境内 A 股/黄金/国债 ETF 豁免，防日内暴涨误杀）
QDII_ETFS = {
    "513100.XSHG",  # 纳指100
    "513500.XSHG",  # 标普500
    "513520.XSHG",  # 日经225
    "513030.XSHG",  # 德国DAX
    "513180.XSHG",  # 恒生科技
    "513730.XSHG",  # 泛东南亚科技
}

# 现金停泊标的（置为 None 则纯现金停泊）
CASH_ETF = "511880.XSHG"    # 银华日利 ETF

# 预设标的池字典
POOL_DICT = {
    "POOL_ORIG_510050": [
        "510050.XSHG",  # 华夏上证50ETF        (A股大盘价值)
        "159915.XSHE",  # 易方达创业板ETF      (A股成长)
        "513180.XSHG",  # 华夏恒生科技ETF      (港股科技；2021-05 上市)
        "513100.XSHG",  # 国泰纳斯达克100ETF   (美股科技 QDII)
        "513520.XSHG",  # 华夏野村日经225ETF   (日本 QDII)
        "513030.XSHG",  # 华安德国DAX ETF      (德国 QDII)
        "513730.XSHG",  # 华泰柏瑞泛东南亚科技 (东南亚 QDII；2023-12 上市)
    ],
    "POOL_510500": [
        "510500.XSHG",  # 南方中证500ETF       (A股中盘均衡)
        "159915.XSHE",  # 易方达创业板ETF      (A股成长)
        "513180.XSHG",  # 华夏恒生科技ETF
        "513100.XSHG",  # 国泰纳斯达克100ETF
        "513520.XSHG",  # 华夏野村日经225ETF
        "513030.XSHG",  # 华安德国DAX ETF
        "513730.XSHG",  # 华泰柏瑞泛东南亚科技
    ],
    "POOL_510300": [
        "510300.XSHG",  # 华泰柏瑞沪深300ETF   (A股大盘核心)
        "159915.XSHE",  # 易方达创业板ETF
        "513180.XSHG",  # 华夏恒生科技ETF
        "513100.XSHG",  # 国泰纳斯达克100ETF
        "513520.XSHG",  # 华夏野村日经225ETF
        "513030.XSHG",  # 华安德国DAX ETF
        "513730.XSHG",  # 华泰柏瑞泛东南亚科技
    ],
    "POOL_512100": [
        "512100.XSHG",  # 南方中证1000ETF      (A股小盘高弹)
        "159915.XSHE",  # 易方达创业板ETF
        "513180.XSHG",  # 华夏恒生科技ETF
        "513100.XSHG",  # 国泰纳斯达克100ETF
        "513520.XSHG",  # 华夏野村日经225ETF
        "513030.XSHG",  # 华安德国DAX ETF
        "513730.XSHG",  # 华泰柏瑞泛东南亚科技
    ],
    "POOL_ALL_WEATHER": [
        "510500.XSHG",  # 南方中证500ETF       (A股中盘均衡)
        "159915.XSHE",  # 易方达创业板ETF      (A股成长)
        "513180.XSHG",  # 华夏恒生科技ETF      (港股科技)
        "513100.XSHG",  # 国泰纳斯达克100ETF   (美股科技 QDII)
        "513520.XSHG",  # 华夏野村日经225ETF   (日本 QDII)
        "513730.XSHG",  # 华泰柏瑞泛东南亚科技 (东南亚 QDII)
        "518880.XSHG",  # 华安黄金ETF          (商品/抗通胀低相关)
        "511090.XSHG",  # 鹏扬30年国债ETF      (长久期利率债防御；2023-05 上市)
    ],
    "POOL_ALL_WEATHER_SP500": [
        "510500.XSHG",  # 南方中证500ETF
        "159915.XSHE",  # 易方达创业板ETF
        "513180.XSHG",  # 华夏恒生科技ETF
        "513500.XSHG",  # 博时标普500ETF       (美股大盘稳健替代纳指)
        "513520.XSHG",  # 华夏野村日经225ETF
        "513730.XSHG",  # 华泰柏瑞泛东南亚科技
        "518880.XSHG",  # 华安黄金ETF
        "511090.XSHG",  # 鹏扬30年国债ETF
    ],
}

if POOL_PRESET not in POOL_DICT:
    raise ValueError(f"未知 POOL_PRESET={POOL_PRESET}，可选：{list(POOL_DICT.keys())}")
ETF_POOL = POOL_DICT[POOL_PRESET]


def initialize(context):
    set_benchmark("000300.XSHG")
    set_option("use_real_price", True)
    set_option("avoid_future_data", True)
    log.set_level("order", "error")

    if RUN_MODE == "BASELINE_RAW":
        set_order_cost(
            OrderCost(open_tax=0, close_tax=0, open_commission=0.0003,
                      close_commission=0.0003, min_commission=5),
            type="fund",
        )
        set_slippage(FixedSlippage(0.0))
        g.use_iopv_gate = False
        g.use_liquidity_filter = False
        g.exit_rank = TOP_N
        g.confirm_days = 1
    else:
        # 实盘保守口径：佣金万一 + 单边 10bp 滑点
        set_order_cost(
            OrderCost(open_tax=0, close_tax=0, open_commission=0.0001,
                      close_commission=0.0001, min_commission=5),
            type="fund",
        )
        set_slippage(PriceRelatedSlippage(0.001))
        g.use_iopv_gate = True
        g.use_liquidity_filter = True
        if RUN_MODE == "REAL_ETF_IOPV_DEBOUNCE":
            g.exit_rank = DEBOUNCE_EXIT_RANK
            g.confirm_days = DEBOUNCE_CONFIRM_DAYS
        else:
            g.exit_rank = TOP_N
            g.confirm_days = 1

    # 统计计数器
    g.blocked_buy_by_prem = 0
    g.trimmed_by_prem = 0
    g.blocked_by_liq = 0
    g.rebalance_count = 0
    g.skipped_deadband_orders = 0
    g.skipped_min_lot_orders = 0
    g.cash_etf_trades = 0
    g.below_ma_streak = {c: 0 for c in ETF_POOL}

    # 收盘前 20 分钟执行，避开开盘集合竞价 QDII 畸高溢价
    run_daily(rebalance, time="14:40")
    log.info(
        f"[INIT v2.1] RUN_MODE={RUN_MODE} | POOL={POOL_PRESET} ({len(ETF_POOL)}只) | "
        f"MOM_MODE={MOM_MODE} | MOM={MOM_DAYS} | MA={MA_DAYS} | "
        f"EXIT_RANK={g.exit_rank} | CONFIRM={g.confirm_days} | "
        f"DEADBAND={REBALANCE_DEADBAND:.0%} | IOPV_GATE={g.use_iopv_gate} (QDII_ONLY)"
    )


def get_active_pool(context):
    """仅纳入已上市满 MIN_LISTED_DAYS 且今日未停牌的 ETF。"""
    curr_dt = context.current_dt.date()
    cd = get_current_data()
    active = []
    for code in ETF_POOL:
        info = get_security_info(code)
        if info is None or info.start_date is None:
            continue
        if (curr_dt - info.start_date).days < MIN_LISTED_DAYS:
            continue
        if cd[code].paused:
            continue
        active.append(code)
    return active


def get_premium_proxy(code, prev_date, curr_price):
    """
    无未来函数溢价代理：
      - 非 QDII 标的（境内权益/黄金/国债 ETF）直接豁免返回 0.0，避免日内大涨误杀。
      - QDII 标的：当前价 / T-1 官方单位净值 - 1（缺失返回 None，Fail-Closed）。
    """
    if code not in QDII_ETFS:
        return 0.0
    try:
        nav_df = get_extras("unit_net_value", code, end_date=prev_date, count=1, df=True)
        if nav_df is None or nav_df.empty:
            return None
        val = nav_df.iloc[-1, 0]
        if val is None or np.isnan(val) or val <= 0:
            return None
        return float(curr_price / val - 1.0)
    except Exception:
        return None


def calc_mom_score(closes):
    """根据 MOM_MODE 计算动量打分，返回 (raw_ret, score)。"""
    raw_ret = float(closes[-1] / closes[-(MOM_DAYS + 1)] - 1.0)

    if MOM_MODE == "RAW_RET":
        return raw_ret, raw_ret

    window = closes[-(MOM_DAYS + 1):]
    if MOM_MODE == "RISK_ADJ":
        rets = np.diff(window) / window[:-1]
        vol = float(np.std(rets, ddof=1)) * np.sqrt(252.0)
        if np.isnan(vol) or vol < 1e-6:
            return raw_ret, 0.0
        # 温和化除数，避免极低波动率债券 ETF 得分爆炸
        adj_vol = max(vol, 0.05)
        return raw_ret, float(raw_ret / adj_vol)

    if MOM_MODE == "SLOPE_R2":
        y = np.log(np.maximum(window, 1e-9))
        x = np.arange(len(y), dtype=float)
        slope, intercept = np.polyfit(x, y, 1)
        y_hat = slope * x + intercept
        ss_tot = np.sum((y - np.mean(y)) ** 2)
        r2 = 1.0 - np.sum((y - y_hat) ** 2) / ss_tot if ss_tot > 1e-12 else 0.0
        ann_slope = np.exp(slope * 252.0) - 1.0
        return raw_ret, float(ann_slope * max(r2, 0.0))

    raise ValueError(f"未知 MOM_MODE={MOM_MODE}")


def calc_signals(context, active_pool):
    """计算动量打分排名、MA25 状态、流动性及 QDII 溢价率代理。"""
    prev_date = context.previous_date
    cd = get_current_data()
    need_bars = max(MOM_DAYS + 1, MA_DAYS + 1)

    rows = []
    for code in active_pool:
        hist = attribute_history(code, need_bars, "1d", ["close", "money"], skip_paused=True, fq="pre")
        if hist is None or len(hist) < need_bars:
            continue

        last_price = cd[code].last_price
        if last_price is None or np.isnan(last_price) or last_price <= 0:
            continue

        closes = np.append(hist["close"].values, last_price)
        raw_ret, score = calc_mom_score(closes)
        ma_val = float(np.mean(closes[-MA_DAYS:]))
        above_ma = bool(last_price > ma_val)

        if above_ma:
            g.below_ma_streak[code] = 0
        else:
            g.below_ma_streak[code] = g.below_ma_streak.get(code, 0) + 1

        avg_money_5d = float(np.mean(hist["money"].values[-5:]))
        liq_ok = (avg_money_5d >= MIN_AVG_MONEY) if g.use_liquidity_filter else True
        prem = get_premium_proxy(code, prev_date, last_price) if g.use_iopv_gate else 0.0

        rows.append({
            "code": code,
            "price": float(last_price),
            "raw_ret": raw_ret,
            "score": score,
            "ma": ma_val,
            "above_ma": above_ma,
            "below_streak": g.below_ma_streak[code],
            "avg_money_5d": avg_money_5d,
            "liq_ok": liq_ok,
            "prem": prem,
        })

    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows).sort_values("score", ascending=False).reset_index(drop=True)
    df["rank"] = df.index + 1
    return df


def _pos_value(context, code):
    """安全获取持仓市值，避免聚宽空仓 WARNING 刷屏。"""
    if code not in context.portfolio.positions:
        return 0.0
    pos = context.portfolio.positions[code]
    return float(pos.value) if pos.total_amount > 0 else 0.0


def _safe_order_target_value(context, code, target_val, last_price=None):
    """
    安全下单封装：
      - 目标为 0（清仓）直接执行；
      - 非清仓调整时检查差额是否 >= MIN_LOT_SIZE * 现价，避免 511090 等百元级 ETF 报 '开仓数量不能小于 100'。
    返回 bool 表示是否真正发单。
    """
    target_val = max(0.0, float(target_val))
    if target_val == 0.0:
        if _pos_value(context, code) <= 0.0:
            return False
        order_target_value(code, 0)
        return True

    curr_val = _pos_value(context, code)
    if last_price is None or np.isnan(last_price) or last_price <= 0:
        cd = get_current_data()
        last_price = cd[code].last_price if code in cd else 0.0

    min_trade_val = MIN_LOT_SIZE * float(last_price) if (last_price and last_price > 0) else 0.0
    if abs(target_val - curr_val) < min_trade_val:
        g.skipped_min_lot_orders += 1
        return False

    order_target_value(code, target_val)
    return True


def _adjust_cash_etf_to(context, target_val):
    """仅按净差额调整 CASH_ETF，严禁清零后同 bar 买回。"""
    if not CASH_ETF:
        return
    curr_val = _pos_value(context, CASH_ETF)
    target_val = max(0.0, float(target_val))
    if abs(target_val - curr_val) < MIN_CASH_TRADE:
        return
    if _safe_order_target_value(context, CASH_ETF, target_val):
        g.cash_etf_trades += 1


def rebalance(context):
    active_pool = get_active_pool(context)
    if not active_pool:
        return

    df = calc_signals(context, active_pool)
    if df.empty:
        return

    held_etfs = [c for c, pos in context.portfolio.positions.items()
                 if pos.total_amount > 0 and c in ETF_POOL]
    row_map = {r["code"]: r for _, r in df.iterrows()}

    keep_list = []
    sell_list = []

    # 1) 评估现有非现金持仓是否需要卖出
    for code in held_etfs:
        r = row_map.get(code)
        if r is None:
            sell_list.append(code)
            continue

        rank_exit = r["rank"] > g.exit_rank
        ma_exit = r["below_streak"] >= g.confirm_days
        prem_exit = (
            g.use_iopv_gate
            and FORCE_TRIM_HIGH_PREM
            and code in QDII_ETFS
            and r["prem"] is not None
            and r["prem"] > PREM_BLOCK
        )

        if prem_exit:
            g.trimmed_by_prem += 1
            log.info(f"[PREM_TRIM] {context.current_dt.date()} {code} 溢价={r['prem']:.2%} > {PREM_BLOCK:.1%}")
            sell_list.append(code)
        elif rank_exit or ma_exit:
            sell_list.append(code)
        else:
            keep_list.append(code)

    # 2) 从候选池挑选新买入标的（最多补足至 TOP_N）
    target_list = list(keep_list)
    if len(target_list) < TOP_N:
        for _, r in df.iterrows():
            code = r["code"]
            if code in target_list or code in sell_list:
                continue
            if r["rank"] > TOP_N:
                break
            if not r["above_ma"]:
                continue
            if not r["liq_ok"]:
                g.blocked_by_liq += 1
                continue
            if g.use_iopv_gate and code in QDII_ETFS:
                if r["prem"] is None:
                    g.blocked_buy_by_prem += 1
                    continue
                if r["prem"] > PREM_BUY_MAX:
                    g.blocked_buy_by_prem += 1
                    log.info(f"[PREM_BLOCK] {context.current_dt.date()} {code} 溢价={r['prem']:.2%} > {PREM_BUY_MAX:.1%}")
                    continue
            target_list.append(code)
            if len(target_list) >= TOP_N:
                break

    # 若目标持仓集合未变，直接跳过（避免无效摩擦）
    if set(target_list) == set(held_etfs):
        return

    g.rebalance_count += 1
    total_val = float(context.portfolio.total_value)
    per_slot_val = total_val / TOP_N

    # 3) 先执行退出卖出
    for code in sell_list:
        _safe_order_target_value(context, code, 0.0)

    # 4) 计算本次买入/调仓所需总资金，仅按【净差额】动用 CASH_ETF
    planned_orders = []
    for code in target_list:
        curr_val = _pos_value(context, code)
        if code in keep_list and abs(curr_val - per_slot_val) <= per_slot_val * REBALANCE_DEADBAND:
            g.skipped_deadband_orders += 1
            continue
        p = row_map[code]["price"] if code in row_map else None
        planned_orders.append((code, per_slot_val, per_slot_val - curr_val, p))

    empty_slots = max(0, TOP_N - len(target_list))
    desired_cash_etf = per_slot_val * empty_slots * CASH_BUFFER if CASH_ETF else 0.0

    # 如果买入需求需要减少现金 ETF，先按差额赎回 511880；不要清零后再买回！
    if CASH_ETF:
        curr_cash_etf = _pos_value(context, CASH_ETF)
        if curr_cash_etf > desired_cash_etf + MIN_CASH_TRADE:
            _adjust_cash_etf_to(context, desired_cash_etf)

    # 5) 执行目标权益/商品/债 ETF 调仓（先减后增以保障资金充足）
    planned_orders.sort(key=lambda x: x[2])
    for code, tgt_val, _, p in planned_orders:
        _safe_order_target_value(context, code, tgt_val, last_price=p)

    # 6) 若卖出释放了多余空舱位资金，按差额补买 CASH_ETF
    if CASH_ETF:
        curr_cash_etf = _pos_value(context, CASH_ETF)
        if desired_cash_etf > curr_cash_etf + MIN_CASH_TRADE:
            _adjust_cash_etf_to(context, desired_cash_etf)


def on_strategy_end(context):
    log.info("=" * 64)
    log.info(f"[SUMMARY v2.1] RUN_MODE={RUN_MODE} | POOL={POOL_PRESET} | MOM_MODE={MOM_MODE}")
    log.info(f"  总调仓次数             : {g.rebalance_count}")
    log.info(f"  511880 差额调整次数    : {g.cash_etf_trades}")
    log.info(f"  死区跳过微小调仓次数   : {g.skipped_deadband_orders}")
    log.info(f"  不足1手跳过调整次数    : {g.skipped_min_lot_orders}")
    log.info(f"  QDII溢价拦截开仓次数   : {g.blocked_buy_by_prem}")
    log.info(f"  QDII高溢价主动止盈次数 : {g.trimmed_by_prem}")
    log.info(f"  流动性过滤次数         : {g.blocked_by_liq}")
    log.info("  个人记录，不构成投资建议。")
    log.info("=" * 64)