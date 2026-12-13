# SR_UCH 语义手册（SEMANTICS）

> 本文件由 `tools/build_anchors.py render` 从 `build/specs/semantics/anchors.json` 生成，请勿手改。
> 生成时间：2026-11-26 22:39

## 这份文件回答什么

每条 SR 依赖的游戏事实，都要能回答三个问题：

1. **钉在哪一行**：`Assembly-CSharp.decompiled.cs` 的具体行与语句（行号可漂移，语句哈希不可变）。
2. **语义是什么**：这条事实对玩法意味着什么（取自注册表 / 补丁点注释 / 文件头说明，全是作者原文）。
3. **失效怎么办**：绑定消失时功能如何降级，保证不会半残运行。

## 守卫的三种结论

| 结论 | 触发条件 | 处理 |
|---|---|---|
| 绿 PASS | 记录行逐字一致且 sha256 一致 | 无 |
| 黄 WARN | 语句仍在同一文件邻近区，只是行号漂移 | 不阻断，重跑 `tools/build_anchors.py` 更新行号 |
| 红 FAIL | 语句整份源码都找不到 / 覆盖率缺口 / sha256 不自洽 | 阻断，必须人工重审语义 |

## 绑定契约全表（107 条，覆盖 94 条唯一绑定）

| 锚点 | 功能 | 绑定 | 源码行 | 语义契约 | 失效降级 | 语义出处 |
|---|---|---|---|---|---|---|
| A001 | — | `ChaosCard.772` | SR_UCH/Contracts/NetMsgId.cs L10 | net_magic 绑定：ChaosCard.772（签名 772） | ChaosCard.772 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| A002 | — | `ChaosHello.773` | SR_UCH/Contracts/NetMsgId.cs L11 | net_magic 绑定：ChaosHello.773（签名 773） | ChaosHello.773 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| A003 | — | `ChaosKill.774` | SR_UCH/Contracts/NetMsgId.cs L12 | net_magic 绑定：ChaosKill.774（签名 774） | ChaosKill.774 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| A004 | — | `ChaosRule.771` | SR_UCH/Contracts/NetMsgId.cs L9 | net_magic 绑定：ChaosRule.771（签名 771） | ChaosRule.771 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| A005 | sr.quickadjust | `Character.AttemptRespawn` | Assembly-CSharp.decompiled.cs L61564 | 重生延迟：游戏每次自动重走 Character.AttemptRespawn，延迟窗口内抑制它，窗口过后放行。 | sr.quickadjust 的自检项 Character.AttemptRespawn 报 miss → sr.quickadjust 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A006 | sr.quickadjust | `Character.Enable` | Assembly-CSharp.decompiled.cs L59919 | 出生无敌：挂无敌计时（挑战/自由模式）。 | sr.quickadjust 的自检项 Character.Enable 报 miss → sr.quickadjust 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A007 | sr.freeplay.self | `Character.FixedUpdate` | Assembly-CSharp.decompiled.cs L57847 | 飞天与无敌续期合并到一个 FixedUpdate 后缀，减少每物理帧 Harmony 调用。 | sr.freeplay.self 的自检项 Character.FixedUpdate 报 miss → sr.freeplay.self 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A008 | sr.freeplay.self | `Character.KillCharacter` | Assembly-CSharp.decompiled.cs L59681 | 角色死亡唯一入口（含强制致死）；SR 的击杀统计只能挂这里 | sr.freeplay.self 的自检项 Character.KillCharacter 报 miss → sr.freeplay.self 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 手写 |
| A009 | QuickAdjust.Respawn | `Character.Update` | Assembly-CSharp.decompiled.cs L57713 | 每帧补丁：异常须就地兜住，否则 Harmony 每帧记日志且功能静默失效。 | QuickAdjust.Respawn 的自检项 Character.Update 报 miss → QuickAdjust.Respawn 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A010 | QuickAdjust.QuickSwitch | `Character.UpdateHoldBIndicator` | Assembly-CSharp.decompiled.cs L57562 | UpdateHoldBIndicator 是设 SuicideTime 处，Postfix 覆盖为配置值并同步 SwitchTime。 | QuickAdjust.QuickSwitch 的自检项 Character.UpdateHoldBIndicator 报 miss → QuickAdjust.QuickSwitch 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A011 | QuickAdjust.QuickSwitch | `Character.UpdateSuicidalState` | Assembly-CSharp.decompiled.cs L58025 | 挑战模式后置：本地角色死亡（Dead/Dying/LocallyDead 且未成功）后按阈值补发重试，避免卡死局；非挑战/非本地角色直接放行 | QuickAdjust.QuickSwitch 的自检项 Character.UpdateSuicidalState 报 miss → QuickAdjust.QuickSwitch 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 逐条手写 |
| A012 | sr.freeplay.self | `Character.invincibleTimer` | Assembly-CSharp.decompiled.cs L56056 | 自身状态：无敌计时器 | sr.freeplay.self 的自检项 Character.invincibleTimer 报 miss → sr.freeplay.self 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A013 | sr.character | `Character.picked` | Assembly-CSharp.decompiled.cs L55699 | 角色/自动选择（复位卡住的已选标记） | sr.character 的自检项 Character.picked 报 miss → sr.character 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A014 | sr.freeplay.self | `Character.setupDeath` | Assembly-CSharp.decompiled.cs L61244 | 死亡后处理（冷冻/归因）；cause 语义在此归一 | sr.freeplay.self 的自检项 Character.setupDeath 报 miss → sr.freeplay.self 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 手写 |
| A015 | sr.visualaid | `CharacterOpacityController.Update` | Assembly-CSharp.decompiled.cs L66148 | 游戏的透明度控制器每帧用自己的 currentOpacity 刷新 sprite，这里再写一次防被盖掉。 | sr.visualaid 的自检项 CharacterOpacityController.Update 报 miss → sr.visualaid 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A016 | sr.chat | `ChatDisplay.DisplayNewMessage` | Assembly-CSharp.decompiled.cs L84107 | Harmony 补丁不在页面 try/catch 内，异常会穿到游戏网络消息接收路径，故整段兜住。 | sr.chat 的自检项 ChatDisplay.DisplayNewMessage 报 miss → sr.chat 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A017 | Chat.Window | `ChatDisplay.Update` | Assembly-CSharp.decompiled.cs L84032 | 总开关关闭时把改过的字号/尺寸/缩放/像素对齐/位置偏移一次性还原，之后不再介入。 | Chat.Window 的自检项 ChatDisplay.Update 报 miss → Chat.Window 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A018 | Chat.Window | `ChatDisplay.VisibilityTimer` | Assembly-CSharp.decompiled.cs L83980 | 聊天窗口（可见计时器：保持显示但不自己写 alpha，淡入淡出交给游戏） | Chat.Window 的自检项 ChatDisplay.VisibilityTimer 报 miss → Chat.Window 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A019 | SR.Input | `Cursor.checkCameraToggle` | Assembly-CSharp.decompiled.cs L67821 | 开面板/地图时屏蔽镜头切换：滚轮或 LT+RT 会触发 checkCameraToggle 弹窗。 | SR.Input 的自检项 Cursor.checkCameraToggle 报 miss → SR.Input 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A020 | SR.Window | `EmoteSystem.ReceiveEvent` | Assembly-CSharp.decompiled.cs L84944 | 录键期间屏蔽表情系统：中/侧键会被 EmoteSystem 一并接收；独立嵌套类注册，游戏改名时不影响其它补丁。 | SR.Window 的自检项 EmoteSystem.ReceiveEvent 报 miss → SR.Window 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A021 | sr.destroyblocks | `GameControl.Update` | Assembly-CSharp.decompiled.cs L125110 | 相位推进调用点：只有走到这里才会进入建造阶段 | sr.destroyblocks 的自检项 GameControl.Update 报 miss → sr.destroyblocks 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 手写 |
| A022 | HUD.State | `GameControl.handleEvent` | Assembly-CSharp.decompiled.cs L126198 | 只重置补分保护、不置补分标志：否则外部工具发起的重载会再补一份导致翻倍。 | HUD.State 的自检项 GameControl.handleEvent 报 miss → HUD.State 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A023 | sr.levelpartybox | `GameControl.nextPhase` | Assembly-CSharp.decompiled.cs L124652 | 关卡派对盒：结束放置阶段 | sr.levelpartybox 的自检项 GameControl.nextPhase 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A024 | QuickAdjust.Score | `GamePlayer.OnDeserialize` | Assembly-CSharp.decompiled.cs L34523 | 房客端 SyncVar 反序列化直接写字段，不走 set_NetworkHandicap，须在此补刷。 | QuickAdjust.Score 的自检项 GamePlayer.OnDeserialize 报 miss → QuickAdjust.Score 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A025 | QuickAdjust.Score | `GamePlayer.set_NetworkHandicap` | Assembly-CSharp.decompiled.cs L33460 | 房客端 SyncVar 反序列化直接写字段，不走 set_NetworkHandicap，须在此补刷。 | QuickAdjust.Score 的自检项 GamePlayer.set_NetworkHandicap 报 miss → QuickAdjust.Score 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A026 | sr.quickadjust | `GraphScoreBoard.scorelineRelation` | Assembly-CSharp.decompiled.cs L82910 | 评分折扣（分数条位置） | sr.quickadjust 的自检项 GraphScoreBoard.scorelineRelation 报 miss → sr.quickadjust 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A027 | sr.freeplay.grid | `Graphpaper.disableGrid` | Assembly-CSharp.decompiled.cs L21743 | 网格开关的唯一切换点；UI 模型据此判定格子可见性 | sr.freeplay.grid 的自检项 Graphpaper.disableGrid 报 miss → sr.freeplay.grid 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 手写 |
| A028 | SR.Input | `KeyboardInput.Update` | Assembly-CSharp.decompiled.cs L23923 | 开面板/地图时跳过 KeyboardInput，否则滚轮会被转成旋转事件。 | SR.Input 的自检项 KeyboardInput.Update 报 miss → SR.Input 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A029 | Level.Snapshot | `LoadingInterstitialSplash.FadeOut` | Assembly-CSharp.decompiled.cs L86583 | 分区：Reload（重载保分补分 / 折扣保留 / 加载完成收尾） | Level.Snapshot 的自检项 LoadingInterstitialSplash.FadeOut 报 miss → Level.Snapshot 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A030 | Level.Reload | `LobbyManager.DisconnectBrokenClients` | Assembly-CSharp.decompiled.cs L40150 | 保分：重载前备份各玩家分块，重载后房主按类型逐个重放 PointAwarded；playerTotal 不恢复。 | Level.Reload 的自检项 LobbyManager.DisconnectBrokenClients 报 miss → Level.Reload 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A031 | Level.Reload | `LobbyManager.ReloadScene` | Assembly-CSharp.decompiled.cs L40133 | 重载开始时把断连宽限延长 20 秒（前缀只写 _reloadGraceUntil）；宽限期内 DisconnectBrokenClients 前缀返回 false 跳过断连检查，保分快照依赖此窗口 | Level.Reload 的自检项 LobbyManager.ReloadScene 报 miss → Level.Reload 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 逐条手写 |
| A032 | BuildingPresets.Mods | `Modifiers.GetOnOffValueString` | Assembly-CSharp.decompiled.cs L139621 | 布局预设：修改器布尔项文案 | BuildingPresets.Mods 的自检项 Modifiers.GetOnOffValueString 报 miss → BuildingPresets.Mods 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A033 | sr.partybomb | `PartyBox.pieces` | Assembly-CSharp.decompiled.cs L87053 | 派对盒自动道具（候选列表） | sr.partybomb 的自检项 PartyBox.pieces 报 miss → sr.partybomb 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A034 | sr.buildingtools | `PartyCursor.FixedUpdate` | Assembly-CSharp.decompiled.cs L70628 | 自由放置（派生光标） | sr.buildingtools 的自检项 PartyCursor.FixedUpdate 报 miss → sr.buildingtools 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A035 | sr.autopartyitem | `PartyPickCursor.hoveredPick` | Assembly-CSharp.decompiled.cs L70790 | 关卡 · 自动道具（AutoPartyItem）：派对盒开启后自动挑一个道具。（补丁点 PartyPickCursor.hoveredPick） | sr.autopartyitem 的自检项 PartyPickCursor.hoveredPick 报 miss → sr.autopartyitem 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 文件头说明 |
| A036 | sr.autopartyitem | `PartyPickCursor.tryPickPiece` | Assembly-CSharp.decompiled.cs L70779 | 关卡 · 自动道具（AutoPartyItem）：派对盒开启后自动挑一个道具。（补丁点 PartyPickCursor.tryPickPiece） | sr.autopartyitem 的自检项 PartyPickCursor.tryPickPiece 报 miss → sr.autopartyitem 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 文件头说明 |
| A037 | sr.buildingtools | `PiecePlacementCursor.FixedUpdate` | Assembly-CSharp.decompiled.cs L71952 | 自由放置（补丁目标） | sr.buildingtools 的自检项 PiecePlacementCursor.FixedUpdate 报 miss → sr.buildingtools 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A038 | sr.buildingtools | `PiecePlacementCursor.ReceiveEvent` | Assembly-CSharp.decompiled.cs L72664 | Harmony 会吞掉补丁异常，故统一兜住并经 Guard.Log（按调用点去重）留痕。 | sr.buildingtools 的自检项 PiecePlacementCursor.ReceiveEvent 报 miss → sr.buildingtools 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A039 | sr.buildingtools | `PiecePlacementCursor.SetPiece` | Assembly-CSharp.decompiled.cs L71750 | 自由放置（改写放置结果） | sr.buildingtools 的自检项 PiecePlacementCursor.SetPiece 报 miss → sr.buildingtools 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A040 | SR.Input | `PiecePlacementCursor.Update` | Assembly-CSharp.decompiled.cs L71844 | 不跳过 GameControl.Update：它是相位与倒计时状态机，跳过会让回合开始/结算停住。 | SR.Input 的自检项 PiecePlacementCursor.Update 报 miss → SR.Input 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A041 | sr.buildingtools | `PiecePlacementCursor.heldPositionOffset` | Assembly-CSharp.decompiled.cs L71644 | 自由放置（关闭网格吸附） | sr.buildingtools 的自检项 PiecePlacementCursor.heldPositionOffset 报 miss → sr.buildingtools 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A042 | Level.Snapshot | `QuickSaver.LoadSnapshotFromXmlDocument` | Assembly-CSharp.decompiled.cs L141095 | 快照加载后收尾（仅 SR 发起的快照）：补阶段事件、放置计数与着色、方块归属房主。 | Level.Snapshot 的自检项 QuickSaver.LoadSnapshotFromXmlDocument 报 miss → Level.Snapshot 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A043 | sr.level | `QuickSaver.initialLevelPlaceables` | Assembly-CSharp.decompiled.cs L140372 | 快照加载后的初始方块集合（关卡自带件） | sr.level 的自检项 QuickSaver.initialLevelPlaceables 报 miss → sr.level 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A044 | sr.splashtools | `SceneManagerWrapper.LoadScene` | Assembly-CSharp.decompiled.cs L120233 | Prefix 返回 false = 抑制原版；Start true = 已接管，false = 未接管须放行。 | sr.splashtools 的自检项 SceneManagerWrapper.LoadScene 报 miss → sr.splashtools 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A045 | sr.splashtools | `SceneManagerWrapper.LoadSceneAsync` | Assembly-CSharp.decompiled.cs L120238 | 异步加载前缀：开启温柔加载且非 MainMenu 时抑制原版并由 SR 接管；MainMenu 必须让路（走 AbortGameInProgress 特例），异常一律放行返回 true | sr.splashtools 的自检项 SceneManagerWrapper.LoadSceneAsync 报 miss → sr.splashtools 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 逐条手写 |
| A046 | Level.Tool | `ScoreKeeper.ClearNewPointBlocks` | Assembly-CSharp.decompiled.cs L143055 | 补分重放后跳过清除；正常结算只缓存外部加分分块，原生未 tally 的不缓存以免多计分。 | Level.Tool 的自检项 ScoreKeeper.ClearNewPointBlocks 报 miss → Level.Tool 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A047 | Level.Tool | `ScoreKeeper.Setup` | Assembly-CSharp.decompiled.cs L142951 | 下次结算跳过清除；超时未消费的保分标志按普通开局处理，避免补回陈旧分块。 | Level.Tool 的自检项 ScoreKeeper.Setup 报 miss → Level.Tool 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A048 | Level.Tool | `ScoreKeeper.TallyPointBlockAllPlayers` | Assembly-CSharp.decompiled.cs L143000 | tally 后清标志与外部加分标记，恢复正常清除。 | Level.Tool 的自检项 ScoreKeeper.TallyPointBlockAllPlayers 报 miss → Level.Tool 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A049 | Level.Tool | `ScoreKeeper.handleEvent` | Assembly-CSharp.decompiled.cs L143231 | 标记外部加分分块：AlwaysAward=true 的加分来自外部模块或补分重放。 | Level.Tool 的自检项 ScoreKeeper.handleEvent 报 miss → Level.Tool 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A050 | sr.level | `ScoreKeeper.historyPointBlocks` | Assembly-CSharp.decompiled.cs L142923 | 重载保分（历史分块） | sr.level 的自检项 ScoreKeeper.historyPointBlocks 报 miss → sr.level 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A051 | sr.splashtools | `UISplashScreen.SkipBool` | Assembly-CSharp.decompiled.cs L116853 | 关闭跳过加载动画需清此标志 | sr.splashtools 的自检项 UISplashScreen.SkipBool 报 miss → sr.splashtools 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A052 | sr.levelpartybox | `VersusControl.IsSecondBox` | Assembly-CSharp.decompiled.cs L143929 | 关卡派对盒：第二次开箱 | sr.levelpartybox 的自检项 VersusControl.IsSecondBox 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A053 | sr.levelpartybox | `VersusControl.SetupPlacementCursors` | Assembly-CSharp.decompiled.cs L146717 | 关卡派对盒：同步放置光标 | sr.levelpartybox 的自检项 VersusControl.SetupPlacementCursors 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A054 | sr.levelpartybox | `VersusControl.ToPlaceMode` | Assembly-CSharp.decompiled.cs L144488 | 对战模式自增 roundNumber，是合法增量的另一处 | sr.levelpartybox 的自检项 VersusControl.ToPlaceMode 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 手写 |
| A055 | sr.quickadjust | `VersusControl.graphScoreBoardInstance` | Assembly-CSharp.decompiled.cs L143933 | 评分折扣（取计分板实例） | sr.quickadjust 的自检项 VersusControl.graphScoreBoardInstance 报 miss → sr.quickadjust 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A056 | sr.levelpartybox | `VersusControl.placementTimer` | Assembly-CSharp.decompiled.cs L143899 | HUD（建造阶段剩余时间） | sr.levelpartybox 的自检项 VersusControl.placementTimer 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A057 | sr.levelpartybox | `VersusControl.showPartyBox` | Assembly-CSharp.decompiled.cs L144776 | 关卡派对盒：完整流程 | sr.levelpartybox 的自检项 VersusControl.showPartyBox 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A058 | sr.levelpartybox | `VersusControl.showingPlacementWarning` | Assembly-CSharp.decompiled.cs L143907 | 派对盒：建造阶段警告判定 | sr.levelpartybox 的自检项 VersusControl.showingPlacementWarning 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A059 | FreePlay.Map | `ZoomCamera.Update` | Assembly-CSharp.decompiled.cs L149444 | 游戏在 ZoomCamera.Update 里改相机；后置补丁在其后再摆一次，覆盖才稳定。 | FreePlay.Map 的自检项 ZoomCamera.Update 报 miss → FreePlay.Map 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 补丁点注释 |
| A060 | sr.buildingtools | `FreePlacementPatch.FreePlacementPatch` | Features/BuildingTools.cs L163 | 动态补丁集：对 PiecePlacementCursor.SetPiece / FixedUpdate 与 PartyCursor.FixedUpdate 后置，GridOverride 开时改写落点为 0.01 格；逐个判空再 yield，任一取不到只跳过不拖垮整体 | sr.buildingtools 的自检项 FreePlacementPatch.FreePlacementPatch 报 miss → sr.buildingtools 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 逐条手写 |
| A061 | SR.Settings | `AcceptableValueRange`1.Max` | Assembly-CSharp.decompiled.cs L6319 | 悬浮条目：显示数值范围 | SR.Settings 的自检项 AcceptableValueRange`1.Max 报 miss → SR.Settings 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A062 | SR.Settings | `AcceptableValueRange`1.Min` | Assembly-CSharp.decompiled.cs L2188 | 悬浮条目：显示数值范围 | SR.Settings 的自检项 AcceptableValueRange`1.Min 报 miss → SR.Settings 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A063 | sr.roundhud | `ChallengeControl.runStarted` | Assembly-CSharp.decompiled.cs L121893 | HUD（挑战是否已开始） | sr.roundhud 的自检项 ChallengeControl.runStarted 报 miss → sr.roundhud 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A064 | sr.roundhud | `ChallengeControl.runTime` | Assembly-CSharp.decompiled.cs L121889 | HUD（挑战计时） | sr.roundhud 的自检项 ChallengeControl.runTime 报 miss → sr.roundhud 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A065 | sr.freeplay.self | `Character.KillCharacter` | Assembly-CSharp.decompiled.cs L59681 | 角色死亡唯一入口（含强制致死）；SR 的击杀统计只能挂这里 | sr.freeplay.self 的自检项 Character.KillCharacter 报 miss → sr.freeplay.self 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 手写 |
| A066 | sr.freeplay.self | `Character.crouchingDown` | Assembly-CSharp.decompiled.cs L56046 | 自身状态：蹲移 | sr.freeplay.self 的自检项 Character.crouchingDown 报 miss → sr.freeplay.self 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A067 | sr.freeplay.self | `Character.invincibleTimer` | Assembly-CSharp.decompiled.cs L56056 | 自身状态：无敌计时器 | sr.freeplay.self 的自检项 Character.invincibleTimer 报 miss → sr.freeplay.self 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A068 | sr.freeplay.self | `Character.setupDeath` | Assembly-CSharp.decompiled.cs L61244 | 死亡后处理（冷冻/归因）；cause 语义在此归一 | sr.freeplay.self 的自检项 Character.setupDeath 报 miss → sr.freeplay.self 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 手写 |
| A069 | Chat.Window | `ChatDisplay.VisibilityTimer` | Assembly-CSharp.decompiled.cs L83980 | 聊天窗口（可见计时器：保持显示但不自己写 alpha，淡入淡出交给游戏） | Chat.Window 的自检项 ChatDisplay.VisibilityTimer 报 miss → Chat.Window 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A070 | sr.levelboundsunlock | `Cursor.boundary` | Assembly-CSharp.decompiled.cs L66650 | 解除关卡边界：放置光标边界快照 | sr.levelboundsunlock 的自检项 Cursor.boundary 报 miss → sr.levelboundsunlock 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A071 | sr.levelpartybox | `GameControl.nextPhase` | Assembly-CSharp.decompiled.cs L124652 | 关卡派对盒：结束放置阶段 | sr.levelpartybox 的自检项 GameControl.nextPhase 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A072 | sr.quickadjust | `GraphScoreBoard.scorelineRelation` | Assembly-CSharp.decompiled.cs L82910 | 评分折扣（分数条位置） | sr.quickadjust 的自检项 GraphScoreBoard.scorelineRelation 报 miss → sr.quickadjust 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A073 | sr.online | `LevelSelectController.FadeOut` | Assembly-CSharp.decompiled.cs L133703 | 联机：强制返回主界面（放出加载遮罩） | sr.online 的自检项 LevelSelectController.FadeOut 报 miss → sr.online 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A074 | BuildingPresets.Mods | `Modifiers.GetOnOffValueString` | Assembly-CSharp.decompiled.cs L139621 | 布局预设：修改器布尔项文案 | BuildingPresets.Mods 的自检项 Modifiers.GetOnOffValueString 报 miss → BuildingPresets.Mods 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A075 | sr.partybomb | `PartyBox.pieces` | Assembly-CSharp.decompiled.cs L87053 | 派对盒自动道具（候选列表） | sr.partybomb 的自检项 PartyBox.pieces 报 miss → sr.partybomb 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A076 | sr.buildingtools | `PiecePlacementCursor.FixedUpdate` | Assembly-CSharp.decompiled.cs L71952 | 自由放置（补丁目标） | sr.buildingtools 的自检项 PiecePlacementCursor.FixedUpdate 报 miss → sr.buildingtools 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A077 | sr.buildingtools | `PiecePlacementCursor.SetPiece` | Assembly-CSharp.decompiled.cs L71750 | 自由放置（改写放置结果） | sr.buildingtools 的自检项 PiecePlacementCursor.SetPiece 报 miss → sr.buildingtools 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A078 | sr.buildingtools | `PiecePlacementCursor.heldPositionOffset` | Assembly-CSharp.decompiled.cs L71644 | 自由放置（关闭网格吸附） | sr.buildingtools 的自检项 PiecePlacementCursor.heldPositionOffset 报 miss → sr.buildingtools 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A079 | sr.level | `QuickSaver.initialLevelPlaceables` | Assembly-CSharp.decompiled.cs L140372 | 快照加载后的初始方块集合（关卡自带件） | sr.level 的自检项 QuickSaver.initialLevelPlaceables 报 miss → sr.level 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A080 | sr.level | `ScoreKeeper.historyPointBlocks` | Assembly-CSharp.decompiled.cs L142923 | 重载保分（历史分块） | sr.level 的自检项 ScoreKeeper.historyPointBlocks 报 miss → sr.level 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A081 | sr.online | `SteamMatchmaker.JoinSteamLobby` | Assembly-CSharp.decompiled.cs L48220 | 联机：按 Steam 房间号加入 | sr.online 的自检项 SteamMatchmaker.JoinSteamLobby 报 miss → sr.online 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A082 | sr.splashtools | `UISplashScreen.SkipBool` | Assembly-CSharp.decompiled.cs L116853 | 关闭跳过加载动画需清此标志 | sr.splashtools 的自检项 UISplashScreen.SkipBool 报 miss → sr.splashtools 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A083 | sr.online | `UnityMatchmaker.inPlatformLobbyNoRelay` | Assembly-CSharp.decompiled.cs L48891 | 联机：判断是否在平台房间里 | sr.online 的自检项 UnityMatchmaker.inPlatformLobbyNoRelay 报 miss → sr.online 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A084 | sr.levelpartybox | `VersusControl.IsSecondBox` | Assembly-CSharp.decompiled.cs L143929 | 关卡派对盒：第二次开箱 | sr.levelpartybox 的自检项 VersusControl.IsSecondBox 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A085 | sr.levelpartybox | `VersusControl.SetupPlacementCursors` | Assembly-CSharp.decompiled.cs L146717 | 关卡派对盒：同步放置光标 | sr.levelpartybox 的自检项 VersusControl.SetupPlacementCursors 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A086 | sr.levelpartybox | `VersusControl.ToPlaceMode` | Assembly-CSharp.decompiled.cs L144488 | 对战模式自增 roundNumber，是合法增量的另一处 | sr.levelpartybox 的自检项 VersusControl.ToPlaceMode 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 手写 |
| A087 | sr.roundhud | `VersusControl.countdownTimer` | Assembly-CSharp.decompiled.cs L143895 | HUD（决胜倒计时） | sr.roundhud 的自检项 VersusControl.countdownTimer 报 miss → sr.roundhud 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A088 | sr.quickadjust | `VersusControl.graphScoreBoardInstance` | Assembly-CSharp.decompiled.cs L143933 | 评分折扣（取计分板实例） | sr.quickadjust 的自检项 VersusControl.graphScoreBoardInstance 报 miss → sr.quickadjust 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A089 | sr.roundhud | `VersusControl.levelTimer` | Assembly-CSharp.decompiled.cs L143893 | HUD（对局已用时间） | sr.roundhud 的自检项 VersusControl.levelTimer 报 miss → sr.roundhud 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A090 | sr.levelpartybox | `VersusControl.placementTimer` | Assembly-CSharp.decompiled.cs L143899 | HUD（建造阶段剩余时间） | sr.levelpartybox 的自检项 VersusControl.placementTimer 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A091 | sr.levelpartybox | `VersusControl.showPartyBox` | Assembly-CSharp.decompiled.cs L144776 | 关卡派对盒：完整流程 | sr.levelpartybox 的自检项 VersusControl.showPartyBox 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A092 | sr.levelpartybox | `VersusControl.showingPlacementWarning` | Assembly-CSharp.decompiled.cs L143907 | 派对盒：建造阶段警告判定 | sr.levelpartybox 的自检项 VersusControl.showingPlacementWarning 报 miss → sr.levelpartybox 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A093 | sr.levelboundsunlock | `ZoomCamera.frame` | Assembly-CSharp.decompiled.cs L149309 | 解除关卡边界：相机取景框 | sr.levelboundsunlock 的自检项 ZoomCamera.frame 报 miss → sr.levelboundsunlock 停用、入口隐藏/灰显；玩家侧不出现半残行为，不静默带着错误绑定继续跑。 | 注册表 |
| A094 | — | `（无类型）.MainMenu` | Assembly-CSharp.decompiled.cs L40515 | scene 绑定：.MainMenu（签名 MainMenu） | .MainMenu 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| C01 | — | `GameControl.roundNumber` | Assembly-CSharp.decompiled.cs L124658 | 回合号的唯一真源字段；SR 只读不写，任何自增都必须能在本字段上观察到 | GameControl.roundNumber 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| C02 | — | `GameControl.RoundNumber` | Assembly-CSharp.decompiled.cs L124768 | 对外只读属性；HUD/Chaos 的回合显示必须取自它，不得自算 | GameControl.RoundNumber 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| C05 | — | `GameControl.ToPlaceMode` | Assembly-CSharp.decompiled.cs L125654 | 基类实现不自增回合号；子类覆盖才自增，是回合语义的分水岭 | GameControl.ToPlaceMode 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| C07 | — | `ChallengeControl.ToPlaceMode` | Assembly-CSharp.decompiled.cs L122107 | 挑战模式自增 roundNumber，是合法增量的两处之一 | ChallengeControl.ToPlaceMode 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| C09 | — | `FreePlayControl.ToPlaceMode` | Assembly-CSharp.decompiled.cs L124253 | 自由模式只调 base，不自增；自由模式回合号恒为 0 | FreePlayControl.ToPlaceMode 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| C10 | — | `GameControl.AfterScoreBoardCoroutine` | Assembly-CSharp.decompiled.cs L146348 | 结算协程入口：结算期对局冻结，期间不许出现相位变化 | GameControl.AfterScoreBoardCoroutine 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| C12 | — | `VersusControl.UpdateIntensity` | Assembly-CSharp.decompiled.cs L144625 | 强度随 roundNumber 推进，间接依赖回合号正确性 | VersusControl.UpdateIntensity 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| C13 | — | `GameSettings.MaxRounds` | Assembly-CSharp.decompiled.cs L127769 | 回合上限默认值；限时局不得用它显示 N/12 | GameSettings.MaxRounds 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| C14 | — | `GameSettings.numLastRounds` | Assembly-CSharp.decompiled.cs L128804 | 末轮数量；回合上限展示需与局型匹配 | GameSettings.numLastRounds 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| C15 | — | `GameControl.GameMode` | Assembly-CSharp.decompiled.cs L129930 | 四种局型的枚举定义；SR 的 ModeMask 必须与之一一映射 | GameControl.GameMode 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| C16 | — | `Level.GetSpawnPosition` | Assembly-CSharp.decompiled.cs L131647 | 默认重生点入口；自由模式重生点必须走它，不得自造坐标 | Level.GetSpawnPosition 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| C17 | — | `ZoomCamera.ZoomCamera` | Assembly-CSharp.decompiled.cs L149186 | 自由模式地图用的相机类型；SR 在其 Update 后置做缩放着色 | ZoomCamera.ZoomCamera 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |
| C19 | — | `VersusControl.isSecondBox` | Assembly-CSharp.decompiled.cs L144858 | 派对盒刷新必须区分第一盒/第二盒，否则会重复进建造阶段 | VersusControl.isSecondBox 缺失 → 自检 miss 并关闸，不半残运行 | 手写 |

## 怎么重跑

```
python tools/build_anchors.py seed      # 手写语义 → anchors.semantic.json
python tools/build_anchors.py describe  # 注册表/注释 → anchors.contracts.json
python tools/build_anchors.py build     # 指纹 → 行号 → anchors.json
python tools/check_semantics.py         # 覆盖率 + 哈希 + 漂移三态
python tools/build_anchors.py render    # 重建本文件
```

改游戏版本后：先跑守卫看黄/红，黄则重建锚点，红则逐条复查语义再改 `anchors.semantic.json`。
