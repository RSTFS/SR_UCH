// 拆分自 SR.Window.cs：ManagerUI 驱动入口（D10 单文件 ≤800 行，纯搬移不改逻辑）。
using System;
using System.Collections.Generic;
using BepInEx;
using BepInEx.Bootstrap;
using BepInEx.Configuration;
using HarmonyLib;
using UnityEngine;

namespace SR_UCH.Tweaks {
public partial class SR {
// 分区：MonoBehaviour（ManagerUI：Update/LateUpdate/OnGUI 驱动入口）

        private class ManagerUI : MonoBehaviour {
            // 失焦时取消键位录制：IMGUI 事件断流会让录制态一直挂着。
            private void OnApplicationFocus(bool focused) {
                try { if (!focused && SR.IsCapturingKey) SR.CancelCapture(); }
                catch (Exception __fx) { SR.Guard.Log("失焦取消按键录制", __fx); }
            }

            private bool _startup;

            private void OnEnable() {
                Camera.onPreCull += OnPreCullView;
            }

            private void OnDisable() {
                Camera.onPreCull -= OnPreCullView;
            }

            private static void OnPreCullView(Camera cam) {
                try {
                    if (cam == null) return;
                    // 应用功能注册的视图；相机选择由功能自判，无注册时零开销。
                    ApplyCameraViews(cam);
                } catch (Exception __ex) { Guard.Log("地图/取景 onPreCull", __ex); }
            }

            // 静态委托复用，避免每帧 new 闭包造成 GC 抖动。
            private static readonly System.Diagnostics.Stopwatch _perfSw = new System.Diagnostics.Stopwatch();
            private static void DoTick() {
                _perfSw.Restart();
                try { SR.Tick(); } finally {
                    float ms = (float)_perfSw.Elapsed.TotalMilliseconds;
                    SR.PerfTickAvgMs += (ms - SR.PerfTickAvgMs) * 0.1f;
                    if (ms > SR.PerfTickMaxMs) SR.PerfTickMaxMs = ms;
                }
            }
            private static void DoDrawGui() {
                _perfSw.Restart();
                try { SR.DrawGUI(); } finally {
                    float ms = (float)_perfSw.Elapsed.TotalMilliseconds;
                    SR.PerfGuiAvgMs += (ms - SR.PerfGuiAvgMs) * 0.1f;
                    if (ms > SR.PerfGuiMaxMs) SR.PerfGuiMaxMs = ms;
                }
            }
            private static readonly Action _actTick = DoTick;
            private static readonly Action _actOpenKey = SR.CheckOpenKey;
            private static readonly Action _actHotkeys = SR.CheckHotkeys;
            private static readonly Action _actDrawGui = DoDrawGui;
            private static readonly Action _actDrawStandalone = delegate { SR.DrawStandaloneWindows(); };
            private static readonly Action _actPostWheel = SR.PostGuiWheel;

            private void Update() {
                // 延迟到首帧扫描：其它 tweak 可能在 Initialize 之后才注册配置。
                if (!_startup) {
                    // 子步骤逐个 Guard.Try，最后才置 _startup，失败不跳过后续自检。
                    Guard.Try("启动扫描", () => EnsureScanned());
                    Guard.Try("应用禁用插件", () => ApplyDisabledPlugins());
                    Guard.Try("门控自检", () => GateAudit.Run());
                    Guard.Try("反射自检", () => RefAudit());
                    _startup = true;
                }
                // 视野 / 地图快捷键由功能用 SR.RegisterTick 注册；每帧调度做异常隔离，Guard.Try 自带 5 秒去重。
                Guard.Try("每帧 Tick", _actTick);
                Guard.Try("面板开关键", _actOpenKey);
                Guard.Try("自动快捷键", _actHotkeys);
            }

            private void OnGUI() {
                // 先记按键：界面吞输入时 ComboKeyDown 仍能命中。
                try { SR.RecordGuiKeyEvent(Event.current); } catch (Exception __gk) { SR.Guard.Log("OnGUI 记录按键", __gk); }
                // 分开包：DrawGUI 抛异常时滚轮收口仍要执行。
                Guard.Try("绘制面板", _actDrawGui);
                // 二类独立窗口（地图）：主面板关闭时也要能用。
                Guard.Try("绘制独立窗口", _actDrawStandalone);
                // 滚轮收口必须在 DrawGUI 之后，否则 Input 读轴缩放会抢滚轮。
                Guard.Try("滚轮收口", _actPostWheel);
                // 点在下拉框外即收起：判据是 MouseDown 帧无下拉框认领，不靠坐标；放在 DrawGUI 之后。
                Event __ce = Event.current;
                if (__ce != null && __ce.type == EventType.MouseDown && __ce.button == 0 && ComboSeenFrame != Time.frameCount) CloseOpenCombos();

            }
        }
}
}