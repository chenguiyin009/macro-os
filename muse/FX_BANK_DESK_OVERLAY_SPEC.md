# Muse 系统扩展设计文档：银行交易台与汇率先行校验层（FX_BANK_DESK_OVERLAY v1.1）

- **文档版本**：v1.1（2026-12-17；在 v1.0 基础上吸收 Macrosynergy 两篇量化宏观研究的可落地方法论）
- **适用系统**：Muse Investment & Trading Monitoring System（**仅限 USD 宏观与组合观察层**，物理隔离于 RMB 红利 v2.2 账本）
- **执行属性**：严格只读观察注解层（`READ_ONLY_PRECEDING_ANNOTATION`），**不连接券商、不输出买卖指令、不突破 `desk_data.composite_cap` 或 `hardVeto`**。

---

## 一、v1.0 → v1.1 升级动因（基于 Macrosynergy 实证吸收）

结合 Macrosynergy 2026 年两篇核心研究——*《Macro-quantamental FX carry》*（11-28）与 *《Hierarchical machine learning for global macro trading strategies》*（12-12）——针对 v1.0 存在的 3 个实盘薄弱点做免费数据源可落地的定向升级，同时**明确放弃**依赖付费点时库（JPMaQS）的 27 国面板与树模型以防数据修订偏差与过拟合：

| 升级模块 | v1.0 局限 | v1.1 改进方案 | 学术与实盘依据 |
| :--- | :--- | :--- | :--- |
| **U1. 汇率 5 日中位数滤波** | 用单日收盘价计算 5D 涨跌，易受央行单日头条或收盘尖刺误导 | 对 `DXY`、`EUR/USD`、`USD/JPY` 改用 **5 日滚动中位数（`med5_now` vs `med5_prev`）** 判定方向，并监测单日尖刺偏离（`spike_filtered`） | Macrosynergy《FX carry》使用 5 日滚动中位数平滑并缩尾，过滤单日流动性缺口与异常报价 |
| **U2. FX–SPY 60 日滚动 Beta / 相关性混淆检测** | 当美元回落与美股反弹同步发生时，难以区分「真银行扩表」还是「股市 Risk-On 情绪带动的 Beta 联动」 | 计算 `DXY`、`USD/JPY`、`EUR/USD` 相对 `SPY` 的 **60 日滚动相关性与 Beta**，输出 `HIGH / MODERATE / INDEPENDENT` 三档混淆等级 | Macrosynergy《FX carry》证明扣除市场风险 Beta 后才能提纯非方向性汇率信号；高相关性期汇率信号易受风险情绪污染 |
| **U3. 跨市场规则隔离 + 理论符号锁定** | 未在数据结构层显式约束因子理论方向与适用市场边界 | 写入不可变 `theory_sign_locks`（`DXY=-1`、`SOFR−IORB=-1`、`DFII10=-1`）与 `cross_market_scope = USD_LEDGER_ONLY`，严禁将发达市场映射外推至 A/H 股 | Macrosynergy《Hierarchical ML》要求所有因子施加**非负理论符号约束**，且实证发达市场与新兴市场同一宏观因子方向可完全相反 |

---

## 二、数据层与计算公式规格

### 2.1 U1：5 日滚动中位数去噪（`FX Lead`）
对任意外汇序列收盘价 $P_1, \dots, P_T$（要求 $T \ge 10$）：
- 当前 5 日中位数：$\text{Med5}_{\text{now}} = \text{median}(P_{T-4}, \dots, P_T)$
- 前 5 日中位数：$\text{Med5}_{\text{prev}} = \text{median}(P_{T-9}, \dots, P_{T-5})$
- 平滑 5D 变动率：$\Delta_{\text{med5}} = \frac{\text{Med5}_{\text{now}} - \text{Med5}_{\text{prev}}}{\text{Med5}_{\text{prev}}} \times 100\%$
- 相对 20 日均线偏离：$\Delta_{\text{ma20}} = \frac{\text{Med5}_{\text{now}} - \text{SMA}_{20}}{\text{SMA}_{20}} \times 100\%$
- **单日尖刺标记（`spike_filtered`）**：当原始点对点 5D 涨跌 $\Delta_{\text{raw5}}$ 与 $\Delta_{\text{med5}}$ 符号相反，或 $|\Delta_{\text{raw5}} - \Delta_{\text{med5}}| \ge 0.50\%$ 时，标记 `spike_filtered = true`。
- **方向判定**：
  - `USD_WEAKENING`：$\Delta_{\text{med5}}(\text{DXY}) \le -0.35\%$，或（$\Delta_{\text{ma20}} < -0.25\%$ 且 $\Delta_{\text{med5}} \le 0$）
  - `USD_STRENGTHENING`：$\Delta_{\text{med5}}(\text{DXY}) \ge +0.35\%$，或（$\Delta_{\text{ma20}} > +0.25\%$ 且 $\Delta_{\text{med5}} \ge 0$）
  - 其余为 `USD_RANGE`

### 2.2 U2：FX–SPY 60 日滚动相关性与 Beta 混淆检测
按共同交易日对齐外汇与 `SPY` 的近 60 个日对数收益率（$r^{\text{FX}}_t, r^{\text{SPY}}_t$，至少 30 个重叠样本，否则标 `待核`）：
- $\rho_{60} = \text{Corr}(r^{\text{FX}}, r^{\text{SPY}})$
- $\beta_{60} = \frac{\text{Cov}(r^{\text{FX}}, r^{\text{SPY}})}{\text{Var}(r^{\text{SPY}})}$
- **风险 Beta 混淆分级（以 `DXY` 对 `SPY` 的 $|\rho_{60}|$ 为主）**：
  - `HIGH_RISK_BETA_CONTAMINATION`（高混淆）：$|\rho_{60}(\text{DXY}, \text{SPY})| \ge 0.55$ → 提示汇率与美股风险情绪高度绑定，**若触发 `FORWARD_LIQUIDITY_BID` 须附加 `beta_caution = true` 警示**。
  - `MODERATE_COUPLING`（中度联动）：$0.30 \le |\rho_{60}| < 0.55$ → 常规跨市场联动，需结合 `SOFR−IORB` 交叉核验。
  - `INDEPENDENT_FX_SIGNAL`（独立汇率信号）：$|\rho_{60}| < 0.30$ → 外汇定价较少受美股风险情绪污染，汇率先行信号纯度最高。

### 2.3 U3：理论符号锁定与跨市场边界（`Governance & Guardrails`）
在输出 JSON 与自动化单元测试中硬编码以下不变式：
- `theory_sign_locks`：
  - `DXY_to_USD_liquidity = -1`（美元走强永远代表美元流动性收紧，禁止自动反向拟合）
  - `SOFR_IORB_to_USD_liquidity = -1`（融资利差走阔永远代表准备金偏紧）
  - `DFII10_to_equity_valuation = -1`（实际利率走高永远压制长久期分母）
- `cross_market_scope`：`USD_LEDGER_ONLY`（仅作用于 USD 账本观察；A/H 红利 v2.2 账本独立运行，禁止直接外推发达市场宏观系数）。
- `override_cap = false`、`override_hard_veto = false`：永不突破 `desk_data` 风控上限。

---

## 三、完整状态机与前瞻日历（继承并强化 v1.0）

| 优先级 | 状态码 | 中文标签 | 触发条件（v1.1 平滑口径） |
| :---: | :--- | :--- | :--- |
| **R0** | `GRAY_PENDING` | 灰灯·数据待核 | `DXY`、`DGS10`、`SPY 5D` 或 `SOFR−IORB` 缺失（Fail-Closed） |
| **P1** | `TRUE_EASING` | 共振宽松 | `DFII10 5D <= -3bp` 且 `USD_WEAKENING(Med5)` 且 `SOFR−IORB <= 0` |
| **P2** | `FORWARD_LIQUIDITY_BID` | 抢跑扩表 | `SPY 5D >= +0.3%` 且债跌/高位 且 `USD_WEAKENING(Med5)` 且（`2Y <= -3bp` 或前瞻日历 `EASING`）；若 Beta 高混淆则附 `beta_caution` |
| **P3** | `UNCONFIRMED_RALLY` | 假反弹·汇率未确认 | `SPY 5D >= +0.3%` 且（`USD_STRENGTHENING(Med5)` 或 `DXY >= 105 且 SOFR−IORB > 0`） |
| **P4** | `BALANCE_SHEET_CONTRACTION` | 缩表防御 | `SPY 5D <= -0.3%` 且（`USD_STRENGTHENING(Med5)` 或 `SOFR−IORB > 0`） |
| **P5** | `MIXED_TRANSITION` | 观望过渡 | 其他所有组合（完备兜底） |

- **前瞻 14 天资金日历（`T+0 → T+14`）**：继续同步扫描 `GSE 15–25 日回流窗`、`企业税截止日`、`季末/年末 G-SIB 缩表窗口`、`月末结算`，输出净偏向（含 `MIXED_TWO_WAY`）。
- **不可观测披露**：`fx_forward_hedging` 与 `xccy_basis_3m` 维持永久 `灰灯 / 免费源不可直接观测`。

---

## 四、自动化测试与仪表盘落点

1. **`modules.py`**：升级 `compute_fx_bank_desk_overlay()` 至 `v1.1`（新增 `_y_med5_stats`、`_rolling_corr_beta_60d`、`theory_sign_locks`、`cross_market_scope`）。
2. **`run_snapshot.py`**：新增校验 `version == "v1.1"`、`fx_equity_beta` 结构、`theory_sign_locks` 符号锁定、R0 `GRAY_PENDING` Fail-Closed 及 `override_cap is False`。
3. **`build_dashboard.py`**：
   - **Tab 1（总览）**：`汇率先行校验` 摘要条新增 `v1.1` 版本标与 `Beta 混淆度` 胶囊。
   - **Tab 2（流动性 v1.2）**：4 格卡片升级为：① 5D 中位数汇率先行灯（含单日尖刺标记）｜② 股债交叉与 60D FX–SPY Beta/相关性混淆仪表｜③ 未来 14 天已知资金日历｜④ 理论符号锁定、跨市场隔离与不可观测披露。

个人记录，不构成投资建议。
