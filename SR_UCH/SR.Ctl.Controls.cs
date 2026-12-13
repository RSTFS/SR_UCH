// 拆分自 SR.Ctl.cs：通用控件（Controls 分区）（D10 单文件 ≤800 行，纯搬移不改逻辑）。
using System;
using System.Collections.Generic;
using System.Globalization;
using BepInEx.Configuration;
using UnityEngine;
using BepInEx;
using BepInEx.Bootstrap;

namespace SR_UCH.Tweaks {
public partial class SR {
// 分区：Controls（通用控件：按键录制 / 右键绑键 / 开关按钮 + 首页）

        // 按钮矩形登记（右键绑键用），命中检测须在同一 GUI 组内。

        private static string RecText() {
            if (_recSeq.Count == 0) return Tid("510fee023b", "请按键...", "press keys...");
            string s = "";
            foreach (KeyCode k in _recSeq) s += (s.Length > 0 ? " -> " : "") + KeyDisplayName(k);
            return s;
        }


        
        private static void RegisterRowHotkey(ConfigEntry<KeyCode> entry) {
            if (entry == null) return;
            if (Event.current == null) return;
            Rect r = GUILayoutUtility.GetLastRect();
            r.width += Sc(44);
            TryBindByRightClick(entry, r);
        }

        // 右键绑键当场判定：跨帧存矩形会因布局浮动而绑错按钮。
        private static void TryBindByRightClick(ConfigEntry<KeyCode> entry, Rect rect) {
            if (entry == null) return;
            if (_capturing != null) return;
            if (_rmbConsumedFrame == Time.frameCount) return; //一次右键只认一个按钮
            Event ev = Event.current;
            if (ev == null) return;
            bool down = (ev.type == EventType.MouseDown && ev.button == 1) || Input.GetMouseButtonDown(1);
            if (!down) return;
            if (!rect.Contains(ev.mousePosition)) return;
            _rmbConsumedFrame = Time.frameCount;
            HandleHotkeyRightClick(entry, false);
            
        }

        // 自身状态开关按钮：左键切换并显示绑定键；bindable 时支持右键绑键。
        private static bool SelfToggleButton(string label, string tooltip, bool on, ConfigEntry<KeyCode> keyEntry, float width = 0f, bool bindable = false) {
            bool capturing = keyEntry != null && _capturing == keyEntry;
            
            string text = label + (on ? Tid("3afb327a3e", "开", "ON") : Tid("525ff1a6ae", "关", "OFF")) + SR.KeySuffix(keyEntry);
            float w = width > 0f ? width : Sc(150);
            Event e = Event.current;
            int evBtn = e != null ? e.button : 0;
            bool clicked = GUILayout.Button(new GUIContent(text, tooltip), capturing ? _capture : _btn,
                GUILayout.Width(w), GUILayout.Height(Sc(30))); // 控件统一 30px
            
            if (clicked && evBtn != 0) clicked = false;
            if (bindable && keyEntry != null && e != null) {
                TryBindByRightClick(keyEntry, GUILayoutUtility.GetLastRect()); //当帧判定（不跨帧存矩形）
            }
            return clicked && !capturing; //左键（非捕捉）触发切换
        }

        // 快捷键文本放进悬浮提示，避免绑定后按钮被截断。
        private static string KeyTip(ConfigEntry<KeyCode> key) {
            try {
                if (key == null || key.Value == KeyCode.None) return "";
                return "\n" + Tid("5cd9e67d82", "按键：", "Key: ") + SR.KeySuffix(key).Trim().Trim('[', ']');
            } catch { return ""; }
        }

        // 操作按钮：左键触发，bindable 时支持右键绑键。
        private static bool HotkeyActionButton(string label, string tooltip, ConfigEntry<KeyCode> keyEntry, float width = 0f, bool bindable = false) {
            bool capturing = keyEntry != null && _capturing == keyEntry;
            string text = label;
            if (keyEntry != null) {
                string actTip = string.IsNullOrEmpty(tooltip) ? label : label + "\n" + tooltip;
                actTip += KeyTip(keyEntry);
                
                if (bindable) {
                    string hintTxt = Tid("c576c0e119", "右键：绑定/删除快捷键", "Right-click: bind/remove hotkey");
                    tooltip = string.IsNullOrEmpty(actTip) ? hintTxt : actTip + "\n" + hintTxt;
                } else {
                    tooltip = actTip;
                }
                tooltip = SRApi.Ctl.CleanTip(tooltip);
            }
            float w = width > 0f ? width : Sc(150);
            Event e = Event.current;
            int evBtn = e != null ? e.button : 0;
            bool clicked = GUILayout.Button(new GUIContent(text, tooltip), capturing ? _capture : _btn,
                GUILayout.Width(w), GUILayout.Height(Sc(30))); // 控件统一 30px
            // 左键执行动作，绑定用右键。
            if (clicked && keyEntry != null && !capturing && false) {
                EnterCapture(keyEntry);
                clicked = false;
            }
            if (clicked && evBtn != 0) clicked = false;
            if (bindable && keyEntry != null && e != null) {
                TryBindByRightClick(keyEntry, GUILayoutUtility.GetLastRect()); //当帧判定（不跨帧存矩形）
            }
            return clicked && !capturing; //左键（非捕捉）触发操作
        }

        // 捕获开始时刻：录制卡住时超时自动放弃，否则所有快捷键轮询会直接 return。
        internal static float CaptureStartedAt;
        
        internal static bool IsCapturingKey { get { return _capturing != null; } }
        internal const float CaptureTimeoutSeconds = 5f;

        /// 超时 / 异常时兜底取消：清状态并丢弃未提交的序列。
        internal static void CancelCapture() {
            try {
                _capturing = null;
                _recSeq.Clear();
                _recHeld.Clear();
                _dirty = true;
            } catch (Exception __ex) { Guard.Log("取消按键录制", __ex); }
        }

        // 进入录制（左键未绑定与右键都走它）。
        internal static void EnterCaptureInternal(ConfigEntry<KeyCode> key) { EnterCapture(key); }

        private static void EnterCapture(ConfigEntry<KeyCode> key) {
            if (key == null) return;
            _prevBoxed = key.BoxedValue;
            _capturing = key;
            _captureStartFrame = Time.frameCount;
            SR.CaptureStartedAt = Time.unscaledTime;
            _recSeq.Clear();
            _recHeld.Clear();
        }

        // 右键：进入捕捉；捕捉中再右键删除快捷键。
        private static void HandleHotkeyRightClick(ConfigEntry<KeyCode> keyEntry, bool capturing) {
            if (keyEntry == null) return;
            if (capturing) {
                try { keyEntry.BoxedValue = KeyCode.None; } catch (Exception __ex) { Guard.Log("清空按键绑定", __ex); }
                SR.MarkKeyChanged();   //清空键位：让序列监听的 watch 列表失效
                _capturing = null;
                _dirty = true;
            } else {
                _prevBoxed = keyEntry.BoxedValue;
                _capturing = keyEntry;
                _captureStartFrame = Time.frameCount; //右键进入捕捉：本次 MouseDown 不能被"按下即取消"清掉
                CaptureStartedAt = Time.unscaledTime;  // 超时自愈用（见 SR.Window 捕获分支）
                _recSeq.Clear();
                _recHeld.Clear();
            }
        }

        // 登记 action -> 画按钮 -> 右键绑键 -> 返回左键点击。
        public static bool HotkeyButton(string id, string label, string tooltip, Action action, float width = 0f, float height = 0f) {
            SR.HotkeyAction(id, label, action);
            ConfigEntry<KeyCode> key = SR.Hotkey(id);
            bool capturing = key != null && _capturing == key;
            // 快捷键框只显示按键；动作名进提示，提示不能以换行开头。
            string tip = tooltip ?? "";
            string hint = Tid("c576c0e119", "右键：绑定/删除快捷键", "Right-click: bind/remove hotkey");
            tip = tip.Length > 0 ? tip + "\n" + hint : hint;
            tip = SRApi.Ctl.CleanTip(tip);
            Event e = Event.current;
            int evBtn = e != null ? e.button : 0;
            float bw = width > 0f ? width : Sc(150);
            float bh = height > 0f ? height : Sc(30);
            bool clicked = GUILayout.Button(new GUIContent(label, tip + KeyTip(key)),
                capturing ? _capture : _btn, GUILayout.Width(bw), GUILayout.Height(bh));
            
            if (clicked && evBtn != 0) clicked = false; //右键绝不触发左键动作
            if (key != null && e != null) TryBindByRightClick(key, GUILayoutUtility.GetLastRect());
            return clicked && !capturing;
        }


        // 可折叠分区。
        private static readonly HashSet<string> _secClosed = new HashSet<string>();

        internal static bool SectionBegin(string id, string title, string tip) {
            GUILayout.BeginVertical(GUI.skin.box);
            bool open = !_secClosed.Contains(id);
            GUIContent c = string.IsNullOrEmpty(tip) ? new GUIContent((open ? "\u25BC " : "\u25B6 ") + title)
                                                      : new GUIContent((open ? "\u25BC " : "\u25B6 ") + title, tip);
            if (GUILayout.Button(c, SR.Ctl.Btn, GUILayout.Height(Sc(24)))) {
                if (open) _secClosed.Add(id); else _secClosed.Remove(id);
                open = !open;
            }
            return open;
        }

        internal static void SectionEnd() { GUILayout.EndVertical(); }



        // 与 HotkeyButton 相同，但提示里不追加绑键说明。
        public static bool HotkeyButtonNoHint(string id, string label, string tooltip, Action action, float width = 0f, float height = 0f) {
            SR.HotkeyAction(id, label, action);
            ConfigEntry<KeyCode> key = SR.Hotkey(id);
            bool capturing = key != null && _capturing == key;
            string tip = SRApi.Ctl.CleanTip(tooltip ?? "");
            Event e = Event.current;
            int evBtn = e != null ? e.button : 0;
            float bw = width > 0f ? width : Sc(150);
            float bh = height > 0f ? height : Sc(30);
            bool clicked = GUILayout.Button(new GUIContent(label, tip + KeyTip(key)),
                capturing ? _capture : _btn, GUILayout.Width(bw), GUILayout.Height(bh));
            if (clicked && evBtn != 0) clicked = false;
            if (key != null && e != null) TryBindByRightClick(key, GUILayoutUtility.GetLastRect());
            return clicked && !capturing;
        }

        private static void RenderHomePage() {
            GUILayout.Label(Tid("8d020282f8", "- 欢迎使用 SR＿UCH -", "- Welcome to SR＿UCH -"), _secHeader);
            // 自检发现问题时在首页提示；详细清单在 设置 -> 自检。
            if (SR.AuditHasIssues) {
                Color __pc = GUI.color;
                try {
                    GUI.color = new Color(1f, 0.78f, 0.35f, 1f);
                    WrapLabelTight(T(" 有 " + SR.AuditIssueCount + " 项按名绑定的目标失效，对应功能不会生效 - 详见 设置 -> 自检。",
                        " " + SR.AuditIssueCount + " name-bound target(s) are broken; those features will not work - see Settings > Self-check."));
                } finally { GUI.color = __pc; }
                GUILayout.Space(Sc(2));
            }
            WrapLabel(Tid("b831730f4d", "Ultimate Chicken Horse 模组整合增强包。", "An enhancement pack for Ultimate Chicken Horse."));
            WrapLabel(Tid("d4163ecbb7", "本 mod 参考了 BetterFreeplay，BuildingPlus，BuildUnlimiter，UCH Freeplay Spawn Setter，UCH Tweaks，UCH-PlayerTracker-Mod，UltimateBuilder，向这些 mod 的制作者表示感谢。", "This mod references BetterFreeplay, BuildingPlus, BuildUnlimiter, UCH Freeplay Spawn Setter, UCH Tweaks, UCH-PlayerTracker-Mod and UltimateBuilder. Thanks to their authors."));
            GUILayout.Space(Sc(2));

            GUILayout.Label(Tid("22110495d9", "- 开源地址 -", "- Source -"), _secHeader);
            GUILayout.BeginHorizontal();
            if (GUILayout.Button("https://github.com/RSTFS/SR_UCH", _btn, GUILayout.Height(Sc(30)))) {
                try { Application.OpenURL("https://github.com/RSTFS/SR_UCH"); } catch (Exception __ex) { Guard.Log("打开开源地址", __ex); }
            }
            GUILayout.FlexibleSpace();
            GUILayout.EndHorizontal();
            GUILayout.Space(Sc(2));

            GUILayout.Space(Sc(8));
            GUILayout.Label(Tid("1683900adb", "- 操作提示 -", "- Tips -"), _secHeader);
            WrapLabelTight(Tid("15df328c78", "表格：拖分隔线调列宽，拖表头换列序，右键表头隐藏列；Shift+右键表格 = 还原。", "Tables: drag a separator to resize, drag a header to reorder, right-click a header to hide a column; Shift+right-click the table to reset."));
            WrapLabelTight(Tid("6e144384c2", "滚轮：Shift+滚轮横向滚动；下拉框/滑块上滚轮只调值，不滚页面。", "Wheel: Shift+wheel scrolls horizontally; over a dropdown/slider the wheel changes its value instead of scrolling."));
            WrapLabelTight(Tid("44bc0664f8", "按键：点键位框后按键录制，支持组合键与 9->0 序列；Esc 清空，Shift+Esc 恢复原值。", "Keys: click the key box and press keys to record; combos and sequences like 9->0 work; Esc clears, Shift+Esc restores the previous value."));
            WrapLabelTight(Tid("10f224ef75", "条目：点名称恢复默认值，右键名称绑定快捷键。", "Entries: click a name to restore its default, right-click a name to bind a hotkey."));
            WrapLabelTight(Tid("6d26da5a02", "侧栏：在设置页的自定义栏目里拖动列头，即可调整栏目顺序。", "Sidebar: reorder sections by dragging a header under Settings - Custom sections."));

            GUILayout.Label(Tid("ffc11e305b", "- 请共同维护游戏体验 -", "- Keep the game fun for everyone -"), _secHeader);
            WrapLabel(Tid("db080771f9", "请不要使用本模组破坏别人的游戏体验。", "Please do not use this mod to ruin other players' experience."));
            GUILayout.Space(Sc(2));

            GUILayout.FlexibleSpace();
            GUILayout.Space(Sc(2));
        }
}
}