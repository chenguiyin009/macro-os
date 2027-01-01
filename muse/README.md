# Muse dashboard publish

Muse 看板是静态页。发布目录始终是仓库里的 `muse-dashboard/`，宿主继续提供 `index.html`。

本目录与 Macro OS 主程序隔离，只保存重建看板所需的快照、模板和构建脚本。不要把密钥写进这里。

## 一键重建

在仓库根目录执行：

```bash
python3 muse/build_dashboard.py
```

它会读取 `muse/snapshot_latest.json` 和 `muse/dashboard_template.html`，写入 `muse-dashboard/index.html`。

只核对、不改文件：

```bash
python3 muse/build_dashboard.py --check
```

本地预览：

```bash
python3 -m http.server 8766 --bind 127.0.0.1 --directory muse-dashboard
```

然后打开 `http://127.0.0.1:8766/`。

## 发布清单

1. 确认 `muse/snapshot_latest.json` 含 `gold_oil_ratio_card.ratio` 和 `fed_net_liquidity_card.net_liq_t`，且这两个关键字段有值。构建脚本只检查卡片和字段是否存在，不锁定具体数字。
2. 运行 `python3 muse/build_dashboard.py`。
3. 确认 `muse-dashboard/index.html` 含 `MUSE // TERMINAL` 和上述两张卡。本次快照的核对值是金油比 `44.06`、净流动性 `5.851`。
4. 如需更新线上应用，只发布 `muse-dashboard` 目录，slug 保持 `muse-terminal`。

## 不要做的事

- 不要运行 `run_snapshot.py` 来准备这次发布。当前快照里的两张观察卡还没有被快照脚本写回；重跑会把它们从看板里拿掉。
- 不要改组合权重或快照数据，除非用户明确要求更新内容。
- 不要把 Muse 源码混进 `core/`、`runtime/`、`scripts/` 或测试目录。

## 以后更新快照

把新的、且仍带这两张卡及关键字段的 `snapshot_latest.json` 放到 `muse/`，再跑同一条构建命令。金油比和净流动性的具体数值可以随新快照变化。模板有改动时，同步更新 `muse/dashboard_template.html`。
