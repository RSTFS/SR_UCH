<!-- generated:uch.py docs -->
# SR_UCH 维护手册

本文件是唯一文档入口，由 `python3 tools/uch.py docs` 生成。
数值来自 `build/specs/generated/facts.generated.json`。

<!-- generated:status:begin -->
## 项目事实（自动生成）

| 项 | 值 |
|---|---|
| groups | 17 |
| features | 29 |
| core_features | 0 |
| ci_jobs | 3 |
| loc_ids | 509 |
| rsp_sources | 134 |
| reflection_unique | 33 |
| fingerprint_reflection_entries | 104 |
| pure_files | 15 |
| scenes | 2 |
| net_magics | 4 |
| health_fields | 21 |
| fingerprint_hash | 88e2695cb4ae9b4da8e548d4c30d60b2c71fd8861bded265f303b90cd96e7c27 |
<!-- generated:status:end -->

## 结构：一个入口 / 一个引擎 / 一份规则

```
  MainPlugin / Features/*        功能实现（只经 SRApi 碰游戏）
        │ 只依赖
  SR_UCH/Contracts/*            契约层：SRApi、页面模型、健康快照
        │ 只依赖
  Pure/*                        纯函数层：判定、门控、构建三态（无 Unity、可断言）
```

依赖只能向下。`tools/check_architecture.py` 逐文件核方向，反向引用即红（ARCH-001）。

- 唯一声明：`build/specs/features.spec.json`（schema 3，旧版直接拒绝）
- 唯一入口：`tools/uch.py`（verify / gen / doctor / smoke / add / remove / docs …）
- 维护入口：`tools/maintain.py`（status / verify / release / evidence）
- 唯一引擎：`tools/spec_engine.py`（从 spec + 磁盘源码派生全部生成物）
- 唯一规则：`tools/uch_rules.py`（33 条机械守卫，`uch.py rules --suite all`）
- 独立守卫：`tools/check_architecture.py`（分层）、`tools/check_uimodel.py`（页面）
- 语义手册：`docs/SEMANTICS.md`（`tools/build_anchors.py render` 生成；绑定 × 源码锚点 × 语义契约 × 失效降级）
- 性能阈值：`docs/REPORTS.md` 第 2 节（声明 `build/specs/perf/thresholds.json`；`tools/check_perf.py` 逐值对账）
- 页面矩阵：`docs/REPORTS.md` 第 1 节（30 页 × 4 模式 = 120 格；`tools/check_uimodel.py --modes` 重算对账）
- 运行时证据：`docs/REPORTS.md` 第 3 节（R1–R8 日志/截图/检查项；`AUDIT-002` 逐哈希校验）
- 构建：`build/build.ps1`（rsp 单链）、`build/run-tests.ps1`（真实程序集测试）
- 派生物：`build/rsp/`、`build/specs/generated/`、`*.g.cs` 由 `uch.py gen` 重算，勿手改

## 日常命令

```
python3 tools/uch.py verify --strict   # 统一回归（固定 CHK + 单一基线）
python3 tools/uch.py doctor            # 环境诊断与下一步
python3 tools/uch.py gen               # 改了声明/源码后重算派生物
python3 tools/uch.py analyze          # 装载顺序 / SRApi 门面注入前置离线对账
```

加功能：`uch.py add <Name>`（生成骨架并打印声明片段）；
删功能：`uch.py remove <Name>`（列出残渣清单）→ 手工删除后 `gen` + `verify`。

## 口径（既定，不再改动）

- 单 DLL 构建；split 需求已移除；EX 与独立插件在各自项目构建
- 关闭混乱牌组 → 所有人的修改器清空（无快照回滚）
- 派对盒炸弹不处理；不加搜索框；README 描述文案人工维护
- 不兼容旧版本：Tid 只认 @id，cfg schema 门 == 3

## 诊断与游戏更新

- 游戏更新后跑 `uch.py fingerprint --dump <反编译.cs>`：重比签名，红哪条改哪个功能
- 运行时健康状态由 `[SR.SelfTest]` / 诊断报告 / 结构化事件码给出
- 双轨 UI 仍并跑：`uch.py trace-gate --enforce` 校验声明完整；
  旧 IMGUI 路径的退役需实机 A/B 证据，未达标不请求 cutover

## 验证边界

- CI（3 个 job）：统一回归 / 契约层与纯函数层真实编译 / 构建图与全源码 IL
- 编译输入（rsp / compile.targets / references.props）已入库，fresh clone 直接 `dotnet build` 只需 `UCH_MANAGED_DIR`
- 报告与基线：`build/specs/generated/verify.manifest.json`（固定 CHK ID）
