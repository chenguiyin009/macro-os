# Muse dashboard publish

Muse 看板是静态页。发布目录始终是仓库里的 `muse-dashboard/`，宿主继续提供 `index.html`。

本目录与 Macro OS 主程序隔离。这里保存每日抓取、快照、观察卡写回和看板重建所需的源码与数据。不要把密钥写进这里。页面是只读观察，不构成投资建议，也不下单。美元账本和人民币账本保持隔离。

## 可重复命令

只从现有快照重建看板，不抓取：

```bash
python3 muse/build_dashboard.py
python3 muse/build_dashboard.py --check
```

每日更新（抓取 → 快照 → 写回两张观察卡 → 重建看板）：

```bash
python3 muse/daily_update.py
python3 muse/daily_update.py --as-of 2027-01-01
```

`daily_update.py` 会把本次成功抓到的 Farside BTC ETF 行按日期合并进 `external_feeds.json`：补上新交易日，并把 `PRELIM` / `FINAL_EX_TBIT` 升级为更完整的状态。抓取失败、空表或无效行时不改该文件。`external_feeds.json` 纳入失败回滚，失败的一次更新不会留下半写入的 feeds。

契约测试：

```bash
python3 muse/test_contracts.py
```

本地预览：

```bash
python3 -m http.server 8766 --bind 127.0.0.1 --directory muse-dashboard
```

## 观察卡

`run_snapshot.py` 会把 `gold_oil_ratio_card` 和 `fed_net_liquidity_card` 写回 `snapshot_latest.json`。

- 金油比：Yahoo `GC=F` 与 FRED `DCOILWTICO` 的共同交易日比值、分位和 63 日变动。
- 净流动性：FRED `WALCL - WTREGEN - RRPONTSYD` 的周三同日口径。
- 实时重算失败时，沿用 `gold_oil_ratio_latest.json` / `fed_net_liquidity_latest.json`，并标明过期。
- 两张卡都没有可用关键字段时，拒绝覆盖现有快照和看板。
- `DFII10`、`DGS10`、`WALCL`、`WTREGEN`、`RRPONTSYD` 任一缺失时，也拒绝覆盖现有快照，避免用残缺抓取结果改掉看板数字。
- FRED 抓取使用 `https://fred.stlouisfed.org/graph/fredgraph.csv?id=...`，请求头为 `MuseDashboard/1.0`，超时 30 秒并重试。只有拿到真实 CSV 才写入快照。
- 纽约联储和美国财政部 Fiscal Data 对原来的 Google-Agent 请求头返回 403。JSON 抓取改用同一 `MuseDashboard/1.0` 请求头，并在拿到真实响应后才使用。

本次入库快照的核对值是金油比 `44.06`、净流动性 `5.851`。以后的新快照可以有新数值。

## 人工维护数据

鹰鸽指数、ZQ−SR1、估值锚、SCOOS、部分 TradingView 看板没有新来源时，保留 `external_feeds.json` 和 `tv_superboards.json` 里的现有值，并标明过期或待核。不要编造。

可用 `python3 muse/update_feeds.py --help` 手工写入新的人工数据。

## 这个环境里跑不了的部分

- `jq_global_rotation_iopv_v2.py` 依赖 JoinQuant 的 `jqdata`，本环境没有该运行时。
- `exp035_rate_peak_pivot.py` 需要 pandas；默认把结果写到脚本目录下的 `exp035_results.json`，可用 `--output` 与 `--as-of YYYY-MM-DD`。每日快照默认读取已保存文件。`python3 muse/daily_update.py --refresh-exp035` 可尝试刷新；失败时保留上一份有效结果并打警告，不改交易权重或 hardVeto。
- `exp039_overfitting_audit.py` 和 `exp040_four_lightweight_indicators.py` 是研究脚本，不是每日发布步骤。JoinQuant 数字只作为历史回测对照，本环境不能执行 JoinQuant。
- 本环境不能挂真正的每日定时，也不能在无人确认时自动重新发布 private 应用 `macro-helm`（`https://macro-helm.apps.grok.bot`）。每日更新要人工执行上面的命令，再单独发布 `muse-dashboard/`。

## 发布清单

1. 运行 `python3 muse/daily_update.py`，或在不抓取时只运行 `python3 muse/build_dashboard.py`。
2. 确认 `muse-dashboard/index.html` 含 `宏观舵`、`gold_oil_ratio_card` 和 `fed_net_liquidity_card`。
3. 如需更新线上应用，只发布 `muse-dashboard/` 目录，slug 保持 `macro-helm`（private，`https://macro-helm.apps.grok.bot`）。

## 不要做的事

- 不要在观察卡写回之前重跑旧版快照流程。
- 不要改组合权重，不要下单。
- 不要把 Muse 源码混进 `core/`、`runtime/`、`scripts/` 或测试目录。
- 不要把研究结果写成投资建议。
