# 性能阈值与预算（PERF）

> 本表是机器可读的阈值来源：`tools/check_perf.py` 逐行解析下表，与 `SR_UCH/SR_UCH/SR.Hooks.cs` 的常量逐项对账。
> 改阈值必须同时改这里和代码，否则 `PERF-004` 判红。

## 1. 帧钩子预算

| 常量 | 值 | 含义 |
|---|---|---|
| `TickBudgetMs` | 1.0 | 每帧软预算（ms） |
| `Tier1Factor` | 1.5 | 压力 > 1.5 倍 → 非输入钩子降到 30Hz |
| `Tier2Factor` | 2.0 | 压力 > 2.0 倍 → 降到 10Hz |
| `UpgradeFactor` | 0.8 | 压力 < 0.8 倍才回升（防抖） |
| `TierSwitchFrames` | 20 | 两次换档最小间隔（帧） |

## 2. 单次告警阈值

| 常量 | 值 | 含义 |
|---|---|---|
| `TickWarnMs` | 0.30 | 单次耗时超此值告警（每钩 10 秒最多一条，仅 ≥30Hz 钩子） |
| `TickBadMs` | 1.00 | 摘要里标 `!!` 的“不可接受”线 |

## 3. 验收目标（整机稳态）

| 指标 | 目标 | 口径 |
|---|---|---|
| 每帧均耗（稳态） | ≤ 0.35 ms | `[性能] 每帧均耗` 序列后 60% 的均值 |
| P99 | ≤ 1.00 ms | 同序列 99 分位 |
| 回归容忍 | +15% | 与 `build/specs/perf/baseline.json` 比 |

## 4. 采集方法

1. cfg 打开 `Settings / Tick Profiling`（默认关，避免常态噪音）。
2. 实机跑：主菜单 30s → 一局对战 → 自由模式 30s。
3. `python tools/check_perf.py report --write-baseline` 建立基线；之后 `--diff` 比对。

## 5. 热路径纪律（PERF-003 扫描口径）

帧钩子（`RegisterTick` / `RegisterFrameEnd` 注册的 handler）体内禁止：

- `new `（对象/数组/委托分配）
- `string.Format` / `string.Concat` 拼接
- `ToString("...")` 格式化（数字转字符串）
- LINQ（`Enumerable` / `.Select(` / `.Where(`）
- `Camera.main`、`GameObject.Find`、未缓存的 `GetComponent`

允许的例外必须写入 `build/specs/perf/allow.json`，字段：`file`、`name`、`reason`，并在代码注释里写明为什么必须每帧分配。

## 6. 本机基线（2026-11-24 实测）

| 指标 | 实测 | 目标 |
|---|---|---|
| 样本 | 166 条（0.5s/条） | ≥10 |
| 稳态 | 0.06 ms | ≤0.35 ms |
| P50 / P95 / P99 | 0.06 / 0.23 / 0.48 ms | P99 ≤1.00 ms |
| 峰值 | 1.02 ms | — |
| 帧钩子 | 22 个 / 24 个注册项 | — |

数据由 `python tools/check_perf.py report --write-baseline` 写入 `build/specs/perf/{report,baseline}.json`；
采集后 cfg 已恢复 `Tick Profiling = false`（避免常态开销）。

帧钩子（`RegisterTick` / `RegisterFrameEnd` 注册的 handler）体内禁止：

- `new `（对象/数组/委托分配）
- `string.Format` / `string.Concat` 拼接
- `ToString("...")` 格式化（数字转字符串）
- LINQ（`Enumerable` / `.Select(` / `.Where(`）
- `Camera.main`、`GameObject.Find`、未缓存的 `GetComponent`

允许的例外必须写入 `build/specs/perf/allow.json`，字段：`file`、`name`、`reason`，并在代码注释里写明为什么必须每帧分配。

