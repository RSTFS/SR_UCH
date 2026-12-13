// 方块破坏：列出现场方块、按玩家归属筛选、远程销毁。
// 对外能力：SrCaps.AttributeToHost（快照方块归属房主）。
using System;
using System.Collections.Generic;
using BepInEx.Configuration;
using GameEvent;
using HarmonyLib;
using SR_UCH.Pure;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.UI;

namespace SR_UCH.Tweaks {
    [SrFeature("sr.destroyblocks", "DestroyBlocks", "1.0",
        Modes = (int)(SRApi.ModeMask.Party | SRApi.ModeMask.Creative | SRApi.ModeMask.Freeplay))]
    public class DestroyBlocks : ITweak {
        private static IFeatureHost _mp; // 仅用于读 Config（契约类型）
        private static int _index;
        private static int _wheelFrame = -1;   // 上一帧吃掉滚轮的帧号（防同帧多次加）
        // 滚轮选中项按**引用**保存（不按下标）：列表每次重建/按距离重排后下标含义会变，
        // 只有引用才能保证"切到那个就一直选它"，直到下一次触发才重新开始。
        private static Placeable _wheelPicked;
        private static List<Placeable> Blocks = new List<Placeable>();
        private static bool _altDown;
        private static Placeable _selected;
        private static GameObject _infoTag;
        private static Text _infoText;
        private static Placeable _infoTarget;
        private static bool _infoTagTried;
        private static Placeable _tintedBlock; // 当前高亮方块
        private static readonly List<Placeable> _tintedGroup = new List<Placeable>();

        // 主体与全部子件一起高亮（多部件道具经 ParentPiece/ChildPieces 关联）。
        private static void TintGroup(Placeable root) {
            CollectTint(root, 0);
        }

        private static void CollectTint(Placeable p, int depth) {
            if (p == null || depth > 8) return;
            try { p.AddBombTint(new Color(1f, 1f, 1f, 1f)); _tintedGroup.Add(p); }
            catch (Exception __ex) { SRApi.Guard.Log("方块破坏/高亮子件", __ex); }
            try {
                List<Placeable> kids = p.ChildPieces;
                if (kids != null) for (int i = 0; i < kids.Count; i++) CollectTint(kids[i], depth + 1);
            } catch (Exception __ex) { SRApi.Guard.Log("方块破坏/遍历子件", __ex); }
        }

        private static void ClearTintGroup() {
            for (int i = 0; i < _tintedGroup.Count; i++) {
                Placeable p = _tintedGroup[i];
                if (p == null) continue;
                try { p.RemoveBombTint(); p.Tint(); }
                catch (Exception __ex) { SRApi.Guard.Log("方块破坏/清除高亮", __ex); }
            }
            _tintedGroup.Clear();
        }
        private static ConfigEntry<KeyCode> _toggleKey;
        private static ConfigEntry<KeyCode> _deleteKey;
        private static ConfigEntry<SelectMode> _selectMode;
        private static ConfigEntry<ListMode> _listMode;
        private static ConfigEntry<bool> _useSmoke;   // 破坏动画（传给 DestroySelf 的 useSmoke）
        private static ConfigEntry<TrackMode> _trackMode;
        private static ConfigEntry<RefreshMode> _refreshMode;


        public enum SelectMode {
            Placement,
            Distance
        }

        // 列表模式：普通=只列玩家放置的方块；进阶=全部方块。
        public enum ListMode {
            Normal,
            Advanced
        }

        // 追踪玩家：不追踪=全部；#1-#4=只列该玩家号的方块。
        public enum TrackMode {
            NoTrack,
            P1,
            P2,
            P3,
            P4
        }

        // 列表刷新：实时=持续更新，别人刚放/刚删即时可见；暂存=按下时只重建一次。
        public enum RefreshMode {
            Realtime,
            Snapshot
        }

        private const float RealtimeFallbackInterval = 0.2f; // 事件漏掉的场景变化兜底
        private static bool _listDirty; // 有变化待刷新（由放置/销毁事件置位）
        private static float _lastListRebuildAt = -999f; // 上次全量重建的时刻
        private static int _lastPlaceableCount = -1;    // 上次重建时 AllPlaceables 的数量（零成本变化检测）

        public static bool TrackPlayerVisible { get { return _listMode == null || _listMode.Value == ListMode.Normal; } }
        private static PlacementListener _listener;
        private static NetworkPlacementListener _netListener;

        // 以 Placeable 为键：对象未走 DestroyPieceEvent 销毁时会永久留表，需周期修剪。
        private static Dictionary<Placeable, PlacementInfo> _placements = new Dictionary<Placeable, PlacementInfo>();
        private static float _placementsPrunedAt = -999f;
        private const float PlacementsPruneInterval = 30f;
        // 把快照方块登记为房主（1 号）放置；由关卡经槽位调用。
        public static void AttributeToHost(List<Placeable> blocks) {
            try {
                if (blocks == null || blocks.Count == 0) return;
                string hostName = null;
                // 必须一并填 color：漏填会让名牌文字全透明。
                Color hostColor = Color.white;
                try {
                    LobbyManager lm = LobbyManager.instance;
                    if (lm != null) {
                        LobbyPlayer lp = lm.GetLobbyPlayer(1);
                        if (lp != null) {
                            hostName = lp.playerName;
                            hostColor = lp.NetworkPlayerColor;
                        }
                    }
                } catch { /* 静默：非关键路径，失败可直接忽略 */ }
                if (string.IsNullOrEmpty(hostName)) hostName = "Host";
                for (int i = 0; i < blocks.Count; i++) {
                    Placeable p = blocks[i];
                    if (p == null) continue;
                    PlacementInfo info = new PlacementInfo();
                    info.playerNumber = 1;
                    info.playerName = hostName;
                    info.color = hostColor;
                    _placements[p] = info;
                }
                _listDirty = true;
            } catch (Exception __ex) { SRApi.Guard.Log("构建对象归属房主", __ex); }
        }

        public static bool Enabled = true;

        public class PlacementInfo {
            public int playerNumber;
            public string playerName;
            public Color color;
        }

        // 炸弹等自爆道具记成玩家放置会留下幽灵项；PlayerNumber <= 0 为非玩家放置。
        private static readonly string[] _tmpPieces = new string[] { "Bomb Mini", "3x3 Bomb", "Bomb Mega" };

        private static bool IsPlayerPlacement(Placeable p, int playerNumber) {
            if (p == null || playerNumber <= 0) return false;
            string n = p.Name;
            if (string.IsNullOrEmpty(n)) return true;
            for (int i = 0; i < _tmpPieces.Length; i++) {
                if (n == _tmpPieces[i]) return false;
            }
            return true;
        }

        private static void RenderNormalPage() {
            SRApi.RenderSectionEntries("Destroy Blocks");
        }


        // 方块破坏的唯一实现；DestroySelf 自带网络同步与收尾，不要再显式广播或补 OnDestroy。
        private static void DestroyBlockNative(int index) {
            try {
                if (index < 0 || index >= Blocks.Count) return;
                Placeable target = Blocks[index];
                if (target == null) return;
                bool __smoke = _useSmoke == null || _useSmoke.Value;
                target.DestroySelf(false, __smoke, true);
                _placements.Remove(target); // 本路径不发 DestroyPieceEvent，必须自己清记录，避免强引用已销毁对象
            } catch (Exception __ex) { SRApi.Guard.Log("方块破坏.原生销毁", __ex); }
        }


        // 多部件道具：只有主体发 PiecePlacedEvent，子件需沿 ParentPiece 上溯归属。
        private static PlacementInfo ResolveInfo(Placeable p) {
            if (p == null) return null;
            PlacementInfo info;
            if (_placements.TryGetValue(p, out info)) return info;
            try {
                Placeable cur = p;
                for (int i = 0; i < 8; i++) {
                    Placeable up = cur.ParentPiece;
                    if (up == null || up == cur) break;
                    if (_placements.TryGetValue(up, out info)) return info;
                    cur = up;
                }
            } catch (Exception __ex) { SRApi.Guard.Log("解析子元件归属", __ex); }
            return null;
        }

        public class PlacementListener : GameEvent.IGameEventListener {
            public void handleEvent(GameEvent.GameEvent e) {
                try {
                    GameEvent.PiecePlacedEvent ppe = e as GameEvent.PiecePlacedEvent;
                    if (ppe != null) {
                        if (!IsPlayerPlacement(ppe.PlacedBlock, ppe.PlayerNumber)) return;
                        PlacementInfo info = new PlacementInfo();
                        info.playerNumber = ppe.PlayerNumber;
                        LobbyManager lm = LobbyManager.instance;
                        if (lm != null) {
                            LobbyPlayer lp = lm.GetLobbyPlayer(ppe.PlayerNumber);
                            if (lp != null) {
                                info.playerName = lp.playerName;
                                info.color = lp.NetworkPlayerColor;
                            }
                        }
                        if (string.IsNullOrEmpty(info.playerName)) info.playerName = "Player " + info.playerNumber;
                        _placements[ppe.PlacedBlock] = info;
                        _listDirty = true; // 实时列表：候选表待刷新
                        return;
                    }
                    GameEvent.DestroyPieceEvent dpe = e as GameEvent.DestroyPieceEvent;
                    if (dpe != null && dpe.Piece != null) {
                        _placements.Remove(dpe.Piece);
                        _listDirty = true; // 方块没了，候选表要跟着变
                    }
                } catch (Exception __ex) { SRApi.Guard.Log("记录方块放置者(本地)", __ex); }
            }
        }

        // PiecePlacedEvent 只在放置者本地触发，故从全端都收的 PiecePlaced 网络消息补记录。
        public class NetworkPlacementListener : GameEvent.IGameEventListener {
            public void handleEvent(GameEvent.GameEvent e) {
                try {
                    GameEvent.NetworkMessageReceivedEvent nm = e as GameEvent.NetworkMessageReceivedEvent;
                    if (nm == null || nm.Message == null) return;
                    if (nm.Message.msgType != NetMsgTypes.PiecePlaced) return;
                    MsgPiecePlaced msg = nm.ReadMessage as MsgPiecePlaced;
                    if (msg == null || msg.PieceID == 0) return;
                    Placeable p = FindPlaceableByID(msg.PieceID);
                    if (p == null) return;
                    if (!IsPlayerPlacement(p, msg.PlayerNumber)) return;
                    PlacementInfo info = new PlacementInfo();
                    info.playerNumber = msg.PlayerNumber;
                    LobbyManager lm = LobbyManager.instance;
                    if (lm != null) {
                        LobbyPlayer lp = lm.GetLobbyPlayer(msg.PlayerNumber);
                        if (lp != null) {
                            info.playerName = lp.playerName;
                            info.color = lp.NetworkPlayerColor;
                        }
                    }
                    if (string.IsNullOrEmpty(info.playerName)) info.playerName = "Player " + info.playerNumber;
                    _placements[p] = info;
                    _listDirty = true; // 别人放的方块：实时列表要立刻看到
                } catch (Exception __ex) { SRApi.Guard.Log("记录方块放置者", __ex); }
            }

        private static Placeable FindPlaceableByID(int id) {
                foreach (Placeable p in Placeable.AllPlaceables) {
                    // 必须过滤 MarkedForDestruction：销毁后的对象仍在 AllPlaceables。
                    if (p != null && !p.MarkedForDestruction && p.ID == id) return p;
                }
                return null;
            }
        }

        private static void SelfReg() {
            SRApi.RowFilters.Add(TrackPlayerRowVisible); // 通用条目行扩展点
            SRApi.LocSec("Destroy Blocks", "方块破坏", null);
            SRApi.Nav("Destroy Blocks", 80); // 侧栏栏目顺序
            TweakCfg.Entry("Destroy Blocks", "Toggle Key", "切换键", null,
                "删除模式按键\n按住高亮候选方块（房客同样可用）\n可改绑，支持组合键", "Delete-mode key\nhold to highlight candidates (guests can use it too)\nrebindable, combos supported");
            TweakCfg.Entry("Destroy Blocks", "Delete Key", "删除键", null,
                "删除按键\n删除当前选中的方块（仅房主）\n房客按下只提示，不做删除；滚轮换目标", "Delete key\ndeletes the selected block (host only)\nguests only get a hint; the wheel cycles targets");
            TweakCfg.Entry("Destroy Blocks", "Enabled", "方块破坏", null,
                "方块破坏总开关\n开启后本页功能才生效\n默认仅房主可删；房客可高亮标记", "Block breaking master switch\nthe page works only while this is on\nhost-only by default; guests can highlight");
            TweakCfg.Entry("Destroy Blocks", "Select Mode", "选择模式", null,
                "候选排序方式\n距离＝离你近的优先；放置顺序＝新放的优先\n只影响选择顺序", "Candidate ordering\ndistance = nearest first; placement = newest first\nselection order only");
            TweakCfg.Entry("Destroy Blocks", "List Mode", "列表模式", null,
                "列表模式\n普通＝只列玩家放置的方块；进阶＝场上所有方块\n普通模式排除炸弹等临时物件",
                "List mode\nnormal = player-placed blocks only; advanced = every block\nnormal excludes temporary items such as bombs");
            TweakCfg.Entry("Destroy Blocks", "Track Player", "追踪玩家", null,
                "按玩家号过滤\n不追踪＝全部；1-4＝只看该玩家\n只影响列表，需配合列表模式", "Player filter\nno-track = everyone; 1-4 = that player only\nlist only; works with list mode");
            SRApi.LocEnum("Realtime", "实时");
            SRApi.LocEnum("Snapshot", "暂存");
            TweakCfg.Entry("Destroy Blocks", "Refresh Mode", "列表刷新", null,
                "候选列表刷新方式\n实时＝按住时持续更新；暂存＝按下时重建一次\n实时已节流，只在按住时有开销",
                "Candidate refresh\nrealtime = updates while held; snapshot = built once on press\nrealtime is throttled and only costs while held");
            TweakCfg.Entry("Destroy Blocks", "Use Smoke", "破坏动画", null,
                "破坏动画\n删除方块时播放烟雾与破碎效果\n关闭后方块直接消失", "Break effect\nplays the smoke and shatter effect when a piece is removed\nwhen off the piece just disappears");
        }

        private static bool RealtimeListOn { get { return _refreshMode == null || _refreshMode.Value == RefreshMode.Realtime; } }

        private static bool TrackPlayerRowVisible(ConfigEntryBase e) {
            if (e.Definition.Section != "Destroy Blocks" || e.Definition.Key != "Track Player") return true;
            return TrackPlayerVisible;
        }

        public void Initialize(IFeatureHost plugin) {
            SelfReg();
            _mp = plugin;
            ConfigEntry<bool> enabled = _mp.Config.Bind("Destroy Blocks", "Enabled", false, "方块破坏功能总开关（仅房主可用）");
            // 模式受限时把该行置灰（否则挑战模式里勾了没反应）：门控与 FeatureAllowed 同源。
            SRApi.Ctl.RegisterRowGate(enabled, delegate { return SRApi.FeatureAllowed(typeof(DestroyBlocks)); });
            Enabled = enabled.Value;
            System.EventHandler __h_enabled_1 = (s, e) => Enabled = enabled.Value;
            enabled.SettingChanged += __h_enabled_1;
            Sub.Revoke(() => enabled.SettingChanged -= __h_enabled_1);
            _toggleKey = _mp.Config.Bind(
                "Destroy Blocks",
                "Toggle Key",
                KeyCode.LeftAlt,
                "Keybind for holding to enter destroy mode (also highlights the block to delete)");
            _deleteKey = _mp.Config.Bind(
                "Destroy Blocks",
                "Delete Key",
                KeyCode.Backspace,
                "Keybind for deleting the currently selected block");
            SRApi.RegisterKey("方块破坏-切换", _toggleKey, "hold", null, typeof(DestroyBlocks));
            SRApi.RegisterKey("方块破坏-删除", _deleteKey, "press", null, typeof(DestroyBlocks));
            SRApi.RegisterPage("Destroy Blocks", "Normal", "普通", "Normal", 10, RenderNormalPage);
            _selectMode = _mp.Config.Bind(
                "Destroy Blocks",
                "Select Mode",
                SelectMode.Placement,
                "选择模式：放置顺序（默认）= 最后放的先选，依次往回；距离 = 按离自己的距离排序，初始选最近的。");
            _listMode = _mp.Config.Bind(
                "Destroy Blocks",
                "List Mode",
                ListMode.Normal,
                "列表模式：普通 = 只列出玩家确切放置过的方块（关卡初始布局/系统方块不出现）；进阶 = 所有方块单独列出，不在乎有没有玩家号。");
            // 该行可见性取决于列表模式，条目缓存只按绑定版本失效，故切换时须主动失效。
            System.EventHandler __h__listMode_2 = (s, e) => SRApi.Ctl.NoteEntryBound();
            _listMode.SettingChanged += __h__listMode_2;
            Sub.Revoke(() => _listMode.SettingChanged -= __h__listMode_2);
            _trackMode = _mp.Config.Bind(
                "Destroy Blocks",
                "Track Player",
                TrackMode.NoTrack,
                "追踪玩家：不追踪 = 找所有玩家的方块；#1-#4 = 只找对应玩家号的方块。");
            _refreshMode = _mp.Config.Bind(
                "Destroy Blocks",
                "Refresh Mode",
                RefreshMode.Realtime,
                "列表刷新：实时 = 按住切换键期间候选表持续保持最新（已节流，只在按住时有开销）；暂存 = 只在按下切换键那一刻重建一次。");
            _useSmoke = _mp.Config.Bind("Destroy Blocks", "Use Smoke", true,
                "破坏动画：删除方块时播放烟雾与破碎效果；关闭后方块直接消失。");

            System.EventHandler __h__listMode_3 = (s, e) => _listDirty = true;

            _listMode.SettingChanged += __h__listMode_3;

            Sub.Revoke(() => _listMode.SettingChanged -= __h__listMode_3);
            System.EventHandler __h__trackMode_4 = (s, e) => _listDirty = true;
            _trackMode.SettingChanged += __h__trackMode_4;
            Sub.Revoke(() => _trackMode.SettingChanged -= __h__trackMode_4);

            // 补丁注册失败不能连带跳过后面的 Listener 注册与场景订阅。
            try { SRApi.RegisterPatch(typeof(DestroyBlocks)); } catch (Exception e) { SRApi.LogError("方块破坏 补丁注册失败: " + e.Message); }
            PlacementListener listener = new PlacementListener();
            GameEventManager.ChangeListener<GameEvent.PiecePlacedEvent>(listener, true);
            GameEventManager.ChangeListener<GameEvent.DestroyPieceEvent>(listener, true);
            // 补记非本端放置的方块归属，供追踪模式按玩家号筛选。
            NetworkPlacementListener netListener = new NetworkPlacementListener();
            GameEventManager.ChangeListener<GameEvent.NetworkMessageReceivedEvent>(netListener, true);
            UnityEngine.Events.UnityAction<UnityEngine.SceneManagement.Scene, UnityEngine.SceneManagement.Scene> __h_SceneManager_5 = OnSceneChanged;
            SceneManager.activeSceneChanged += __h_SceneManager_5;
            Sub.Revoke(() => SceneManager.activeSceneChanged -= __h_SceneManager_5);
            _listener = listener;
            _netListener = netListener;

            // 归属能力直接写契约层容器；单 DLL 已无跨程序集编译限制。
            Action<List<Placeable>> __ath = AttributeToHost;
            SrCaps.AttributeToHost = __ath;
            // 供外部模块（EX 清场）取"玩家放置的方块清单"。
            Func<List<Placeable>> __ppb = PlayerPlacedBlocks;
            SrCaps.PlayerPlacedBlocks = __ppb;
            // 关机时摘掉自己提供的槽位，否则宿主仍能 Require 到失效实现。
            SRApi.OnShutdown("方块破坏/槽位", delegate {
                try {
                    // 事件与场景订阅一并注销：模组重载后不留第二份闭包。
                    try {
                        if (_listener != null) {
                            GameEventManager.ChangeListener<GameEvent.PiecePlacedEvent>(_listener, false);
                            GameEventManager.ChangeListener<GameEvent.DestroyPieceEvent>(_listener, false);
                            _listener = null;
                        }
                        if (_netListener != null) {
                            GameEventManager.ChangeListener<GameEvent.NetworkMessageReceivedEvent>(_netListener, false);
                            _netListener = null;
                        }
                        SceneManager.activeSceneChanged -= OnSceneChanged;
                    } catch (Exception __ul) { SRApi.Guard.Log("方块破坏/注销监听", __ul); }
                    SrCaps.AttributeToHost = null;
                    SRApi.LogInfo("[方块破坏] 已注销对外能力");
                } catch (Exception __rt) { SRApi.Guard.Log("方块破坏/注销槽位", __rt); }
            });
        }


        // 房客删除放行：外部 DLL 可直接给 SrCaps.AllowClientsOn 赋值，true = 房客也可真正删除。
        // 每次调用都读：放行方可能比本功能初始化更晚。
        private static bool AllowClientsOn {
            get {
                try {
                    Func<bool> f = SrCaps.AllowClientsOn;
                    return f != null && f();
                } catch (Exception __ac) { SRApi.Guard.Log("方块破坏/读取房客放行槽位", __ac); return false; }
            }
        }

        private static void OnSceneChanged(Scene a, Scene b) {
            _placements.Clear();
            // 候选表与选中态跨场景作废：旧场景 Placeable 已销毁，留着会被当有效项。
            Blocks.Clear();
            _selected = null;
            _tintedBlock = null;
            _index = 0;
            _listDirty = false;
            _lastListRebuildAt = -999f; // 新场景：下次按住切换键时无条件重建一次
            DestroyInfoTag();
        }

        [HarmonyPatch(typeof(GameControl), "Update")]
        [HarmonyPrefix]
        static void Controls(GameControl __instance) {
            try { PrunePlacementsIfDue(); } catch (Exception __pp) { SRApi.Guard.Log("方块破坏/归属表修剪", __pp); }
            if (!SRApi.GateMaster) return;
            if (!Enabled) return;
            if (SRApi.Typing) return; 
            // 仅派对 / 创意 / 自由建造模式；模式掩码由 FeatureAllowed 统一判定。
            if (!SRApi.FeatureAllowed(typeof(DestroyBlocks))) return;
            // 权限：仅房主可删除；房客可高亮、换目标、看信息条，按删除键给提示。
            bool canDestroy = DestroyAuth.CanDestroy(SRApi.CanControlLocally, AllowClientsOn);
            if (SRApi.ComboKeyDown(_toggleKey)) {
                _altDown = true;
                _wheelPicked = null;   // 新的一次触发：清掉滚轮选中项，回到默认选中
                RebuildList();
                _lastListRebuildAt = Time.unscaledTime;
                _listDirty = false;
                if (Blocks.Count <= 0) return;
                if (_selectMode != null && _selectMode.Value == SelectMode.Distance) {
                    SortByDistance(); // 距离模式：近 -> 远
                    _index = 0;
                } else {
                    _index = Blocks.Count - 1;
                }
                _selected = Blocks[_index];
            }
            if (SRApi.ComboKeyHeld(_toggleKey)) 
            {
                if (RealtimeListOn) TickRealtimeList();

                if (Blocks.Count <= 0) return;
                // 选中项统一以**引用**为准：滚轮选过就用滚轮那个，否则用上一帧的选中项；
                // 每帧都按引用重新定位下标，列表重排（距离模式）也不会让选中项漂移。
                Placeable __keep = _wheelPicked != null ? _wheelPicked : _selected;
                if (__keep != null) {
                    int __at = -1;
                    for (int i = 0; i < Blocks.Count; i++) { if (Blocks[i] == __keep) { __at = i; break; } }
                    if (__at >= 0) _index = __at;
                }
                // 删除键只对房主生效；ComboKeyDown 是边沿触发，必须只调一次。
                if (SRApi.ComboKeyDown(_deleteKey)) {
                    if (!canDestroy) {
                        SRApi.NotifyT("仅房主可破坏方块：", "Only the host can destroy blocks: ",
                            SRApi.Tid("365b7628ec", "房客只能高亮标记", "guests can only highlight"));
                    } else {
                        Placeable target = Blocks[_index];
                        if (target == null || target.MarkedForDestruction) {
                            Blocks.RemoveAt(_index);
                            if (_index >= Blocks.Count) _index = Blocks.Count - 1;
                            _tintedBlock = null;
                            _wheelPicked = null;   // 目标已失效：别让旧引用把选中项拽回头部
                            return;
                        }

                        // DestroySelf 自身会发 MsgPieceDestroyed，再广播会重复（接收端报 already marked）。
                        DestroyBlockNative(_index);
                        Blocks.RemoveAt(_index);
                        _index--;
                        if (_index < 0) _index = 0;
                        _selected = null;
                        _tintedBlock = null;
                        _wheelPicked = null;   // 同上：删完后按新下标重新定位，不吃旧引用
                        if (Blocks.Count <= 0) return;
                    }
                }
                // 滚轮量必须取 SRApi.TakeWheelEvent()（Input.GetAxis 恒为 0），且每帧只吃一次，连加会来回跳。
                if (_wheelFrame != Time.frameCount) {
                    float wheel = SRApi.TakeWheelEvent();
                    if (wheel != 0f) {
                        _wheelFrame = Time.frameCount;
                        _index += wheel > 0f ? 1 : -1;
                        SRApi.MarkWheelUsed(); // 滚轮已被选块器吃掉，地图/自由相机让路
                    }
                }
                if (_index >= Blocks.Count) _index = 0;
                if (_index < 0) _index = Blocks.Count - 1;
                _selected = Blocks[_index];
                // 本帧结束后把"当前选中"固化成引用：之后列表怎么重排都跟着这个方块。
                _wheelPicked = _selected;
                if (_selected != _tintedBlock) {
                    ClearTintGroup();
                    TintGroup(_selected);
                    _tintedBlock = _selected;
                }
                try { _selected.Tint(); } catch (Exception __ex) { SRApi.Guard.Log("DestroyBlocks.AddBombTint", __ex); } // 每帧应用高亮色（bombTints > 0 -> 白色）
                try { UpdateInfoTag(_selected); } catch (Exception __ex) { SRApi.Guard.Log("DestroyBlocks.UpdateInfoTag", __ex); }
            } 
            else if(_altDown)
            {
                _altDown = false;
                _wheelPicked = null;
                if (_tintedBlock != null) {
                    ClearTintGroup();   // 整组清除（含子件）
                }
                _tintedBlock = null;
                _selected = null;
                DestroyInfoTag();
                RebuildList();
                if (Blocks.Count <= 0) return;
                if (_index < 0 || _index >= Blocks.Count) _index = Blocks.Count - 1;
                try { Blocks[_index].Tint(); } catch (Exception __ex) { SRApi.Guard.Log("DestroyBlocks.松开重选高亮", __ex); }
            }
        }

        private static void SortByDistance() {
            try {
                Vector3 me = LocalPlayerPos();
                Blocks.Sort((a, b) => {
                    float da = (a.transform.position - me).sqrMagnitude;
                    float db = (b.transform.position - me).sqrMagnitude;
                    return da.CompareTo(db);
                });
            } catch (Exception __ex) { SRApi.Guard.Log("按距离排序方块", __ex); }
        }

        // 本地角色位置按帧缓存：距离模式重建要排序，不宜反复全场景遍历。
        private static int _localPosFrame = -1;
        private static Vector3 _localPosCache = Vector3.zero;

        private static Vector3 LocalPlayerPos() {
            if (_localPosFrame == Time.frameCount) return _localPosCache;
            _localPosFrame = Time.frameCount;
            _localPosCache = Vector3.zero;
            try {
                foreach (Character c in SRApi.FrameObjects<Character>()) {
                    if (c != null && c.hasAuthority) { _localPosCache = c.transform.position; break; }
                }
            } catch (Exception __ex) { SRApi.Guard.Log("获取本地角色位置", __ex); }
            return _localPosCache;
        }

        // 本方法跑在 Update 链路上（按住 Alt 最坏每秒 10 次），扫描期间 Object.Destroy 会抛异常，须兜住。
        private static void RebuildList() {
          try {
            Blocks.Clear();
            bool normalOnly = _listMode == null || _listMode.Value == ListMode.Normal;
            bool trackOn = _trackMode != null && _trackMode.Value != TrackMode.NoTrack;
            // 不追踪模式用不到放置者信息；ResolveInfo 最坏上溯 8 层，是扫描最大开销。
            bool needInfo = normalOnly || trackOn;
            foreach (Placeable p in Placeable.AllPlaceables) {
                if (p == null) continue;
                // DestroySelf 只隐藏渲染器、不移出 AllPlaceables，须用 MarkedForDestruction 判活。
                if (p.MarkedForDestruction) continue;
                if (!p.gameObject.activeSelf) continue;
                string name = p.Name;
                if (name == null) name = "";
                if (name.Contains("SetPiece")) continue;
                if (name.Contains("Goal Block")) continue;
                if (name.Contains("Start Plank")) continue;
                if (p.isSetPiece) continue;
                PlacementInfo pi = needInfo ? ResolveInfo(p) : null; // 自身记录，或沿 ParentPiece 找到主体记录
                if (normalOnly && pi == null) continue;
                if (trackOn) {
                    if (pi == null || pi.playerNumber != (int)_trackMode.Value) continue;
                }
                Blocks.Add(p);
            }
          } catch (Exception __ex) { SRApi.Guard.Log("DestroyBlocks.RebuildList", __ex); }
        }

        // 实时列表：按住期间按“计数变化/事件脏标记”重建，异常不能外泄。
        private static void TickRealtimeList() {
          try {
            float now = Time.unscaledTime;
            // 计数变化是最廉价的信号：事件可能丢（房主端尤其），计数一定变。
            try {
                int cnt = Placeable.AllPlaceables != null ? Placeable.AllPlaceables.Count : -1;
                if (cnt != _lastPlaceableCount) { _lastPlaceableCount = cnt; _listDirty = true; }
            } catch (Exception __ct) { SRApi.Guard.Log("DestroyBlocks/计数变化检测", __ct); }
            // 兜底：事件未覆盖的变化（重载关卡、快照重建）靠固定间隔兜住；不做额外节流。
            bool stale = (now - _lastListRebuildAt) >= RealtimeFallbackInterval;
            if (!_listDirty && !stale) return;
            _lastListRebuildAt = now;
            _listDirty = false;
            RefreshListKeepSelection();
          } catch (Exception __ex) { SRApi.Guard.Log("DestroyBlocks.TickRealtimeList", __ex); }
        }

        // 重建候选表并按引用找回选中项：否则高亮会乱跳；异常须兜住。
        private static void RefreshListKeepSelection() {
          try {
            // 优先跟随滚轮选中项（按引用），其次上一帧选中项；列表重建后按引用重新定位下标。
            Placeable prev = _wheelPicked != null ? _wheelPicked : (_selected != null ? _selected : _tintedBlock);
            // 选中项已被标记销毁时不可再高亮（AddBombTint 对已销毁对象会抛异常）
            if (prev != null && prev.MarkedForDestruction) prev = null;
            RebuildList();
            if (_selectMode != null && _selectMode.Value == SelectMode.Distance) SortByDistance();
            if (Blocks.Count <= 0) {
                _index = 0;
                _selected = null;
                // 列表清空时必须一并清掉滚轮选中项的引用：否则它指向已不在列表里的对象，
                // 下一帧重定位失败 → 回落到 _index(=0) → 表现成"滚轮选好又被拉回第一个"。
                _wheelPicked = null;
                if (_tintedBlock != null) {
                    ClearTintGroup();   // 整组清除（含子件）
                    _tintedBlock = null;
                }
                return;
            }
            if (prev != null) {
                for (int i = 0; i < Blocks.Count; i++) {
                    if (Blocks[i] == prev) { _index = i; _selected = Blocks[i]; return; }
                }
                // 引用确实消失了（被删/被过滤）：连同滚轮引用一起作废，改由下标兜底，
                // 不再让一个失效引用反复把选中项拽回列表头部。
                _wheelPicked = null;
            }
            // 选中项已不在列表：就地钳制同一下标，跳到头/尾会让选中项乱飞。
            if (_index >= Blocks.Count) _index = Blocks.Count - 1;
            if (_index < 0) _index = 0;
            _selected = Blocks[_index];
          } catch (Exception __ex) { SRApi.Guard.Log("DestroyBlocks.RefreshListKeepSelection", __ex); }
        }



        // 选中方块上方的名牌：显示 (玩家号) 名字 + 玩家颜色。
        private static void UpdateInfoTag(Placeable p) {
            if (p == _infoTarget) {
                if (_infoTag != null) _infoTag.transform.position = p.transform.position + new Vector3(0f, 1.5f, 0f);
                return;
            }
            _infoTarget = p;
            if (!EnsureInfoTag()) return;
            PlacementInfo info = ResolveInfo(p);
            string label = info != null ? "(" + info.playerNumber + ") " + info.playerName : "?";
            if (_infoText != null) {
                _infoText.text = label;
                if (info != null) _infoText.color = info.color;
            }
            if (_infoTag != null) _infoTag.transform.position = p.transform.position + new Vector3(0f, 1.5f, 0f);
        }

        private static bool EnsureInfoTag() {
            if (_infoTag != null) return true;
            if (_infoTagTried) return false;
            foreach (Character c in SRApi.FrameObjects<Character>()) {
                if (c == null) continue;
                GamePlayer gp = c.AssociatedGamePlayer;
                if (gp == null || gp.CursorInstance == null || gp.CursorInstance.nameTag == null) continue;
                GameObject go = (GameObject)UnityEngine.Object.Instantiate(gp.CursorInstance.nameTag.gameObject);
                NameTag nt = go.GetComponent<NameTag>();
                if (nt != null) {
                    nt.currentAlpha = 1f;
                    if (nt.nameCanvasGroup != null) nt.nameCanvasGroup.alpha = 1f;
                    if (nt.canvas != null) nt.canvas.sortingOrder = 32767;
                }
                go.transform.SetParent(null);
                _infoText = go.GetComponentInChildren<Text>();
                _infoTag = go;
                _infoTagTried = true;
                return true;
            }
            _infoTagTried = true;
            return false;
        }

        private static void DestroyInfoTag() {
            if (_infoTag != null) { UnityEngine.Object.Destroy(_infoTag); _infoTag = null; }
            _infoText = null;
            _infoTarget = null;
            _infoTagTried = false;
        }
        // 周期修剪归属表：30 秒一次、仅在非空时遍历，避开按住删除热路径。
        private static void PrunePlacementsIfDue() {
            float now = Time.unscaledTime;
            if (now - _placementsPrunedAt < PlacementsPruneInterval) return;
            _placementsPrunedAt = now;
            if (_placements.Count == 0) return;
            List<Placeable> dead = null;
            foreach (KeyValuePair<Placeable, PlacementInfo> kv in _placements) {
                Placeable k = kv.Key;
                bool gone = false;
                try { gone = k == null || k.MarkedForDestruction; } catch { gone = true; }
                if (!gone) continue;
                if (dead == null) dead = new List<Placeable>();
                dead.Add(kv.Key);
            }
            if (dead == null) return;
            for (int i = 0; i < dead.Count; i++) {
                try { _placements.Remove(dead[i]); } catch (Exception __rm) { SRApi.Guard.Log("方块破坏/修剪归属键", __rm); }
            }
            try { SRApi.LogInfo("[方块破坏] 归属表修剪 " + dead.Count + " 条（当前 " + _placements.Count + " 条）"); }
            catch (Exception __lg) { SRApi.Guard.Log("方块破坏/修剪日志", __lg); }
        }

        // 玩家放置的方块清单（不销毁），供清场功能使用。
        public static List<Placeable> PlayerPlacedBlocks() {
            List<Placeable> list = new List<Placeable>();
            try {
                foreach (Placeable p in Placeable.AllPlaceables) {
                    if (p == null) continue;
                    if (p.MarkedForDestruction) { _placements.Remove(p); continue; }
                    if (ResolveInfo(p) == null) continue;
                    list.Add(p);
                }
            } catch (Exception __ex) { SRApi.Guard.Log("收集玩家放置方块", __ex); }
            return list;
        }
    }
}


