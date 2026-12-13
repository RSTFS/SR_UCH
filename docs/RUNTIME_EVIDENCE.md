# 运行时证据包 R1–R8

状态：**0 / 8 PASS**（未执行实机；全部 `BLOCKED`）

这组证据只用于发布判定，不替代实机回归。`AUDIT-002` 只认有日志、截图、检查项且绑定当前发布哈希的 `PASS`；`BLOCKED` 不会被推断成通过，`FAIL` 会直接让门禁变红。

日常汇总用 `python tools/maintain.py status`（会标出上次 verify 时间和源码更新）；全量校验用 `python tools/maintain.py verify --build`（85 门禁 + 1845 PureTests）；只验证不部署用 `python tools/maintain.py release --dry-run`；证据状态用 `python tools/maintain.py evidence --status`。

## 用例清单

| 用例 | 功能 | 通过条件 | 必需产物 |
|---|---|---|---|
| R1 | FreeCam | 关闭后 FOV 回默认；换相机后写入前重抓；无空引用 | 日志 + 截图 + 检查项 |
| R2 | LevelBoundsUnlock | 关闭后 `isCameraConfigured` 清空、相机交回；再开仍可越界 | 日志 + 截图 + 检查项 |
| R3 | LevelPartyBox | 只有房主写 `BoxBusyUntil`；客机不抑制自动道具 | 日志 + 截图 + 检查项 |
| R4 | AutoPartyItem | 一次开箱只拾取一件；无悬停死代码异常 | 日志 + 截图 + 检查项 |
| R5 | Chaos | 关闭清零；重开从零累计；不影响其他牌组 | 日志 + 截图 + 检查项 |
| R6 | DestroyBlocks | 房主可删；客机默认不可；显式允许后可删 | 日志 + 截图 + 检查项 |
| R7 | Online | `deadline=0` 不触发；1.5/4/8 单调；硬切 2 秒 | 日志 + 截图 + 检查项 |
| R8 | 品质光芒 | 空盒/关闭/关机清缓存；按 prefab ID 不串档 | 日志 + 截图 + 检查项 |

详细步骤与期望见 `build/specs/release/evidence_plan.json`，也可以直接打印：

```powershell
cd D:\RS_TFS\CC\SR_UCH
python tools\release_evidence.py evidence --list
```

## 采集

每次只记录一个用例。默认日志是游戏目录下的 `BepInEx\LogOutput.log`；截图至少一张。

```powershell
python tools\release_evidence.py evidence --case R1 --result PASS `
  --check "关闭 FreeCam 后 FOV 回到默认，再进局未残留" `
  --check "换相机后写入前重新抓取快照" `
  --shot D:\shots\r1-fov.png

python tools\release_evidence.py evidence --status
```

失败也要留证，不能删掉：

```powershell
python tools\release_evidence.py evidence --case R1 --result FAIL `
  --check "关闭后 FOV 仍锁在旧值" --note "复现步骤见日志"
```

`FAIL` 会让 `AUDIT-002` 变红；修完后用同一用例重采，不能把旧 FAIL 改成 PASS。

## 收口

```powershell
python tools\release_evidence.py evidence --finalize
python tools\release_evidence.py readiness --write
python tools\uch.py verify --strict
```

`--finalize` 要求 R1–R8 全部有记录，并逐条校验：

- `evidence.json` 是 `sr.release.evidence/1`；
- `PASS` 的检查项全部为 `true`；
- 日志存在且 SHA-256 与记录一致；
- 至少一张图片截图存在且 SHA-256 与记录一致；
- 发布 ID（`SR_UCH` 后的构建哈希）和 DLL 哈希与当前 `SR_UCH.version.txt` / `SR_UCH.dll` 一致；
- `runtime_regression.json` 与证据包没有 PASS/BLOCKED 冲突。

只有 8 条全部 PASS，且 `AUDIT-002` 通过，`release_evidence.py readiness` 才会从 `HOLD` 翻成 `GO`。任何 `BLOCKED` / `FAIL` / `UNVERIFIED` 都保持 `HOLD`。
