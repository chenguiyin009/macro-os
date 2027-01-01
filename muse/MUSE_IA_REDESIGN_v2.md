# MUSE // TERMINAL 信息架构重构设计文档（v2.0）

> 原则：**结论 → 归因 → 标的 → 档案** 四层渐进式呈现，默认首屏 10 秒定调；**严格零数据丢失、零策略权重改动**，保持 `USD v2.0`、`RMB v2.2 (EXP-034)` 及 `518880` 锁定 `13.0%` 永久黄金锚物理隔离。

## 1. 新旧映射表（Existing Tabs / Modules → 4-Layer IA）

| 新层级 | 分组导航名称 | 对应既有标签页 / 模块 | 核心职责与阅读方式 |
| :--- | :--- | :--- | :--- |
| **第 1 层** | **今日总览**（唯一默认首屏） | `#tab-overview`（新增顶部 Zone A/B/C 决策条 + 原 `module1_desk_data` / `day_over_day_diff`） | 10 秒看清姿态、双频流动性、双账本 100% 目标权重、高优先级盯盘节点与单一汇总异常条 |
| **第 2 层** | **市场环境与归因**（从慢到快） | `#tab-liquidity`（Liquidity v1.2 + **并排周频净流动性水位线** + **金油比锚点** + BTC 3 层）、`#tab-superboards`（TV 十板） | 区分「慢频背景水位线（4w/13w Δ）」与「快频融资警报（SRF/SOFR/ΔTGA）」；核对跨市场叙事与宏观时钟 |
| **第 3 层** | **执行观察台**（双账本物理隔离） | `#tab-usdledger`（USD v2.0 / QQQM 七档金字塔）、`#tab-usstocks`（美股 12 股 36 档 / `vol21` Top 3 / Trinity OS）、`#tab-rmbledger`（RMB v2.2 EXP-034 双腿开关 / AH 滞回 / `localStorage` 模拟器 / 20-ETF） | 分别在美股与 A 股独立账本内查看触发档位、门控与模拟配比，杜绝跨账本混仓 |
| **第 4 层** | **研究与审计**（实验室，默认收起） | `#tab-ratepeak2027`（EXP-035 拐点池 + **TradingView Lightweight Charts v5** + EXP-038 净值/回撤对比 + 金油比与水位线完整卡）、`#tab-companyv4`（EXP-026 + Aurelion 2027 三锚点 + `EXP-023..040` 审计台账摘要） | 承载长周期研究、交互图表与防过拟合审计（Lo/DSR/PBO），不抢首屏视线 |

## 2. 第 1 层「今日总览」三区结构（Zone A / B / C）

- **Zone A · 顶部 4 灯状态条**
  1. 宏观姿态（`desk_data`：`stance / mode / composite_cap / hardVeto`）
  2. 短期流动性（`Liquidity v1.2`：`RED/ORANGE/YELLOW/GREEN`、`SRF`、`SOFR-IORB`、`7d ΔTGA`）
  3. 中期水位线（`WALCL − WTREGEN − ON RRP`：当前 `$T` 与 `4 周 Δ` 方向）
  4. 趋势与广度（`NQ` 状态机、`VIX`、`DXY` 代理）
- **Zone B · 双账本 100% 物理隔离并排卡**
  - 左卡：**美股 USD 账本 v2.0**（Gate A + 四块目标权重，和 = `100.0%`）
  - 右卡：**A 股 RMB 账本 v2.2（EXP-034）**（`70%` 红利底仓 + `13% 518880` 永久黄金锚 + 双腿 `12%` 卫星 `6% 513310.XSHG / 6% 159915.XSHE` + `5% 511880` 现金底，和 = `100.0%`）
- **Zone C · 行动与盯盘条**
  - 最近高优先级日历事件（如 `2027-01-04` SRF 到期与 SOFR、`2027-01-28` 大厂 Capex 财报季）
  - `QQQM` 近触发提醒（`<=2.5%` 档位高亮）
  - **单一汇总异常条**：把所有 `stale / 待核 / DEGRADED` 数据源压缩为一行可扫描徽章

## 3. 视觉与文案规范（Copy Hygiene）

- **主标题可读优先**：技术标识（`EXP-034`、`EXP-035`、`EXP-038`、`EXP-040`、`module13` 等）统一退居卡片右上角微徽章。
- **一句白话阅读提示**：每个核心卡片顶部提供 1 句直白中文提示，说明「这张卡片怎么看」。
- **全局统一 4 态徽章**：
  - `实盘最新`（绿色）：`#22C55E` 语义色
  - `stale`（琥珀黄）：`#F59E0B` 语义色（超滞后阈值）
  - `待核`（中性灰）：`#94A3B8` 语义色（未公布或口径待确认）
  - `只读观察`（蓝灰）：`#38BDF8` 语义色（`override_hard_veto: false`）

## 4. 安全与回归验收清单

- [ ] `test_contracts.py` 通过 `4/4 PASS`
- [ ] `USD v2.0`、`RMB v2.2 (EXP-034)`、`518880` (`13.0%`) 权重未被修改
- [ ] 全部 8 个原 `data-tab` 面板与 `localStorage` 模拟器零丢失
- [ ] `TradingView Lightweight Charts v5`（`EXP-035` 与 `EXP-038`）在切入第 4 层时正常延迟挂载并自适应宽度（`ResizeObserver`）
- [ ] `MUSE_IA_REDESIGN_v2.md` 已打入 `muse_system.zip`
