<!-- generated:uch.py docs -->
# SR_UCH 报告（矩阵 / 阈值 / 证据）

由 `python3 tools/uch.py docs` 生成，三节都来自 JSON，勿手改。

## 1. 页面 × 模式矩阵

口径：`可用` = 该页所属功能在本模式生效；`禁用·有提示` = 模式限制且页内有提示（不存在“按了没反应”）。
数据源 `build/specs/ui.modes.json`（30 页 × 4 模式 = 120 格），重算对账由 `tools/check_uimodel.py --modes` 做。

| 页面 | Freeplay | Party | Creative | Challenge |
|---|---|---|---|---|
| Building Presets/save | 可用 | 可用 | 可用 | 可用 |
| Building Presets/list | 可用 | 可用 | 可用 | 可用 |
| Character/auto | 可用 | 可用 | 可用 | 可用 |
| Character/outfit | 可用 | 可用 | 可用 | 可用 |
| Chat/ChatWindow | 可用 | 可用 | 可用 | 可用 |
| Chat/ChatLog | 可用 | 可用 | 可用 | 可用 |
| Destroy Blocks/Normal | 可用 | 可用 | 可用 | 禁用·有提示 |
| Experiments/p3 | 可用 | 禁用·有提示 | 禁用·有提示 | 禁用·有提示 |
| Experiments/p1 | 可用 | 禁用·有提示 | 禁用·有提示 | 禁用·有提示 |
| Experiments/p2 | 可用 | 禁用·有提示 | 禁用·有提示 | 禁用·有提示 |
| HUD/hud | 可用 | 可用 | 可用 | 可用 |
| HUD/content | 可用 | 可用 | 可用 | 可用 |
| Home/main | 可用 | 可用 | 可用 | 可用 |
| Level/partybox | 可用 | 可用 | 可用 | 可用 |
| Level/tools | 可用 | 可用 | 可用 | 可用 |
| Online/main | 可用 | 可用 | 可用 | 可用 |
| Player Tracker/main | 可用 | 可用 | 可用 | 可用 |
| Quick Adjust/qa | 可用 | 可用 | 可用 | 可用 |
| Quick Adjust/challenge | 可用 | 可用 | 可用 | 可用 |
| Self-check/Audit | 可用 | 可用 | 可用 | 可用 |
| build/main | 可用 | 可用 | 可用 | 可用 |
| 品质光芒/Glow | 可用 | 可用 | 可用 | 可用 |
| 混乱牌组/Deck | 禁用·有提示 | 可用 | 可用 | 禁用·有提示 |
| 混乱牌组/Pool | 禁用·有提示 | 可用 | 可用 | 禁用·有提示 |
| 自由模式/main | 可用 | 禁用·有提示 | 禁用·有提示 | 禁用·有提示 |
| 自由模式/map | 可用 | 禁用·有提示 | 禁用·有提示 | 禁用·有提示 |
| 自由模式/spawn | 可用 | 禁用·有提示 | 禁用·有提示 | 禁用·有提示 |
| 视觉辅助/Main | 可用 | 可用 | 可用 | 可用 |
| 通知中心/HubOptions | 可用 | 可用 | 可用 | 可用 |
| 配置快照/Main | 可用 | 可用 | 可用 | 可用 |

统计：可用 97 / 禁用 23 / 无提示 0。

## 2. 性能阈值与预算

唯一声明是 `build/specs/perf/thresholds.json`；`tools/check_perf.py` 把它与 `SR.Hooks.cs` 常量逐值对账（`PERF-004`）。
改阈值必须同时改声明和代码，否则门禁判红。

| 常量 | 值 | 含义 |
|---|---|---|
| `TickBudgetMs` | 1.0 | 每帧软预算（ms） |
| `Tier1Factor` | 1.5 | 压力 > 1.5 倍 → 非输入钩子降到 30Hz |
| `Tier2Factor` | 2.0 | 压力 > 2.0 倍 → 降到 10Hz |
| `UpgradeFactor` | 0.8 | 压力 < 0.8 倍才回升（防抖） |
| `TierSwitchFrames` | 20 | 两次换档最小间隔（帧） |
| `TickWarnMs` | 0.3 | 单次耗时超此值告警（每钩 10 秒最多一条，仅 ≥30Hz 钩子） |
| `TickBadMs` | 1.0 | 摘要里标 !! 的不可接受线 |

## 3. 运行时证据 R1–R8

状态：**0 / 8 PASS**。`AUDIT-002` 只认有日志、截图、检查项且绑定当前发布哈希的 `PASS`；`BLOCKED` 不会被推断成通过。采集与收口用 `python tools/release_evidence.py evidence --help`。

| 用例 | 功能 | 通过条件 | 当前 |
|---|---|---|---|
| R1 | FreeCam | 关闭后 FOV 回到游戏默认值，不残留上一次快照。 | BLOCKED |
| R2 | LevelBoundsUnlock | 关闭后 isCameraConfigured 被清空，FixCameraToBoundaries 重新接管。 | BLOCKED |
| R3 | LevelPartyBox | 只有房主操作才写 BoxBusyUntil。 | BLOCKED |
| R4 | AutoPartyItem | 一次开箱只产生一次拾取。 | BLOCKED |
| R5 | Chaos | 关闭后本局累计清零，无快照回滚。 | BLOCKED |
| R6 | DestroyBlocks | 房主可删。 | BLOCKED |
| R7 | Online | deadline=0 不触发超时。 | BLOCKED |
| R8 | 品质光芒 | 空盒清空缓存。 | BLOCKED |

详细步骤见 `build/specs/release/evidence_plan.json`；`python tools/release_evidence.py evidence --list` 可逐条打印。
