// 主动自检 / 最近异常 / 支持包导出（自检页卡片）。
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using BepInEx;
using BepInEx.Configuration;
using UnityEngine;

namespace SR_UCH.Tweaks {
public partial class SR {

    // MainPlugin.Awake 记录的各启动阶段耗时（"A=12ms B=3ms …"），自检/诊断/日志共用。
    internal static string BootTimings;

    // 单个功能初始化超过阈值的名字与耗时（"巡逻 312ms, 联机 180ms"）；空串=没有慢功能。
    // 只用于定位 InitializeTweaks 里到底谁慢，不参与任何判定。
    internal static string SlowInit = "";

    // 慢初始化前 N 条，给自检页用（"sr.buildunlimiter 696ms / sr.roundhud 140ms"）；空串=没有。
    internal static string SlowInitTop(int n) {
        if (string.IsNullOrEmpty(SlowInit) || n <= 0) return "";
        string[] parts = SlowInit.Split(',');
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < parts.Length && i < n; i++) {
            string p = parts[i].Trim();
            if (p.Length == 0) continue;
            if (sb.Length > 0) sb.Append(" / ");
            sb.Append(p);
        }
        return sb.ToString();
    }


    private static List<string> _stResults;
    private static int _stPass, _stFail;

    private static void StCheck(string name, bool ok, string detail) {
        if (_stResults == null) _stResults = new List<string>();
        if (ok) _stPass++; else _stFail++;
        _stResults.Add((ok ? "✓ " : "✗ ") + name + (string.IsNullOrEmpty(detail) ? "" : "  ·  " + detail));
    }

    // 主动验证：通道注入 / 功能清单 / 补丁与反射 / 槽位往返 / 通知 / 配置 / 本地化 / 按键表。
    internal static void RunActiveSelfTest() {
        _stResults = new List<string>();
        _stPass = 0; _stFail = 0;
        try {
            string[] patchMiss; int patchTotal = SR.AuditPatches(out patchMiss);
            StCheck(Tid("f6777fc737", "补丁目标存在", "Patch targets exist"), patchMiss == null || patchMiss.Length == 0,
                patchMiss != null && patchMiss.Length > 0 ? string.Join(", ", patchMiss) : Tid("3f8e837a0a", "已校验 ", "checked ") + patchTotal);
            string[] unreg = SR.FindUnregisteredPatchTypes();
            StCheck(Tid("9551131e2c", "补丁已注册", "Patches registered"), unreg == null || unreg.Length == 0,
                unreg != null && unreg.Length > 0
                    ? Tid("a39b9b0473", "未注册（会静默失效）: ", "declared but never registered: ") + string.Join(", ", unreg)
                    : Tid("3bda7309f7", "已注册 ", "registered ") + SR.PatchedCount);
            string[] magicConf = SRApi.NetMagic.Conflicts();
            StCheck(Tid("23b73a5064", "网络魔数唯一", "Network magics unique"), magicConf == null || magicConf.Length == 0,
                magicConf != null && magicConf.Length > 0 ? string.Join("; ", magicConf) : Tid("4d997dfb6f", "已登记 ", "registered ") + SRApi.NetMagic.Registered);
            string[] missStates = SRApi.Sinks.MissingStates();
            StCheck(Tid("b27920494f", "API 状态通道", "API state channels"), missStates == null || missStates.Length == 0,
                missStates != null && missStates.Length > 0 ? string.Join(", ", missStates) : Tid("2122215623", "全部就绪", "all ready"));
            string[] miss = SRApi.MissingSinks();
            StCheck(Tid("f030a9af33", "API 通道注入", "API sinks injected"), miss == null || miss.Length == 0,
                miss != null && miss.Length > 0 ? (Tid("c7da26a8f1", "缺 ", "missing ") + miss.Length) : null);

            StCheck(Tid("5f53c3753c", "功能清单", "Feature manifest"), Features.Count > 0 && Features.ProblemCount == 0,
                Tid("8983021c38", "功能 ", "features ") + Features.Count + Tid("d62bec169b", " · 问题 ", " · problems ") + Features.ProblemCount);

            try { SR.ScanPatches(); } catch (Exception __sp) { Guard.Log("主动自检/重扫补丁", __sp); }
            StCheck(Tid("48f85b6636", "补丁与反射", "Patches & reflection"),
                SR.AuditPatchTotal > 0 && SR.AuditPatchOk == SR.AuditPatchTotal && SR.AuditRefOk == SR.AuditRefTotal,
                SR.AuditPatchOk + "/" + SR.AuditPatchTotal + Tid("eecf9f9e55", " 补丁 · ", " patches · ") + SR.AuditRefOk + "/" + SR.AuditRefTotal + Tid("78e04c70c4", " 反射", " members"));

            object token = new object();
            SrCaps.SelfTestToken = token;
            object got = SrCaps.SelfTestToken;
            SrCaps.SelfTestToken = null;
            StCheck(Tid("eca654677b", "能力容器往返", "Caps round-trip"),
                ReferenceEquals(token, got) && SrCaps.SelfTestToken == null, "ok");

            bool notifyOk = SRApi.SinkCount() > 0;
            try { SRApi.Notify(SRApi.Tid("81d671cdee", "自检：通知通道正常", "Self-test: notify path works")); }
            catch (Exception __nt) { notifyOk = false; Guard.Log("主动自检/通知", __nt); }
            StCheck(Tid("e7d8d3f609", "通知通道", "Notify path"), notifyOk, Tid("30ae7b62c4", "注入 ", "sinks ") + SRApi.SinkCount());

            int entries = 0;
            bool cfgOk = _internalConfig != null;
            if (cfgOk) {
                try { foreach (ConfigEntryBase __e in AllEntries(_internalConfig)) entries++; }
                catch (Exception __ae) { Guard.Log("主动自检/配置条目", __ae); }
            }
            StCheck(Tid("f8f9703779", "配置可读", "Config readable"), cfgOk && entries > 0, Tid("967e550f46", "条目 ", "entries ") + entries);

            string t = SRApi.Tid("7574c32255", "自检", "Self-test");
            StCheck(Tid("ccfcdc1ecd", "本地化回退", "Localization fallback"), !string.IsNullOrEmpty(t), t);

            StCheck(Tid("b518936aa5", "按键注册表", "Hotkey registry"), SR.HotkeyCount > 0,
                Tid("1d310c3c06", "快捷键 ", "hotkeys ") + SR.HotkeyCount);
        } catch (Exception __ex) {
            Guard.Log("主动自检", __ex);
            StCheck(Tid("0dce1ed2ef", "自检执行", "Self-test run"), false, __ex.GetType().Name);
        }
        SRApi.Notify(_stFail == 0
            ? SRApi.Tid("9231e3b7ad", "主动自检：全部通过", "Self-test: all passed")
            : SRApi.Tid("58d303690c", "主动自检：有失败项，见自检页", "Self-test: some checks failed, see self-check page"));
    }

    internal static void RenderActiveSelfTestCard() {
        try {
            int pass = _stPass, fail = _stFail;
            bool ran = _stResults != null && _stResults.Count > 0;
            string summary = !ran ? Tid("a7682a68f3", "未运行（点下面按钮）", "not run yet (use the button below)")
                : T("通过 " + pass + " / 失败 " + fail, pass + " passed / " + fail + " failed");
            summary += "  ·  Tick " + SR.PerfTickAvgMs.ToString("0.00") + "/" + SR.PerfTickMaxMs.ToString("0.00")
                     + " ms  ·  GUI " + SR.PerfGuiAvgMs.ToString("0.00") + "/" + SR.PerfGuiMaxMs.ToString("0.00") + " ms";
            Card(!ran || fail == 0, Tid("744e1b374f", "主动自检", "Active self-test"), summary, delegate {
                GUILayout.BeginHorizontal();
                if (GUILayout.Button(Tid("bd907c3a78", "运行自检", "Run self-test"), _btn, GUILayout.Width(Sc(110)), GUILayout.Height(Sc(24))))
                    RunActiveSelfTest();
                GUILayout.Space(Sc(6));
                if (GUILayout.Button(Tid("89ef250c83", "导出支持包", "Export support bundle"), _btn, GUILayout.Width(Sc(150)), GUILayout.Height(Sc(24))))
                    ExportSupportBundle();
                GUILayout.FlexibleSpace();
                GUILayout.EndHorizontal();
                GUILayout.Space(Sc(4));
                if (!ran) {
                    AuditLabel(T("说明：点「运行自检」会主动验证 API 注入、功能清单、补丁/反射、槽位往返、通知通道、"
                                 + "配置可读、本地化与按键注册表，结果列在这里。",
                                 "Runs active checks for API injection, feature manifest, patches/reflection, slot round-trip, "
                                 + "notify path, config readability, localization and the hotkey registry."));
                    return;
                }
                for (int i = 0; i < _stResults.Count; i++) {
                    string line = _stResults[i];
                    Color prev = GUI.color;
                    try {
                        if (line.StartsWith("✗")) GUI.color = new Color(1f, 0.72f, 0.35f);
                        else if (line.StartsWith("✓")) GUI.color = new Color(0.62f, 0.92f, 0.62f);
                        AuditLabel(line);
                    } finally { GUI.color = prev; }
                }
            });
        } catch (Exception __ex) { Guard.Log("自检/主动自检卡", __ex); }
    }

    internal static void RenderGuardRecentCard() {
        try {
            string[] recent = SRApi.Guard.Recent();
            int warns = Guard.WarnCount;
            string summary = warns == 0 ? Tid("afb5315ac5", "没有异常记录", "no errors recorded")
                : T("累计 " + warns + " 次（同来源 5 秒内已去重）", warns + " total (deduped per source for 5s)");
            Card(warns == 0, Tid("960926589b", "最近异常", "Recent errors"), summary, delegate {
                if (recent == null || recent.Length == 0) {
                    AuditLabel(Tid("d21c1af94f", "（无记录）", "(none)"));
                    return;
                }
                for (int i = 0; i < recent.Length; i++) AuditLabel("• " + recent[i]);
                GUILayout.Space(Sc(4));
                AuditLabel(T("说明：这里只保留最近 16 条；完整记录在 BepInEx\\LogOutput.log，" 
                             + "点「导出支持包」会带上日志尾部。",
                             "Only the latest 16 are kept; the full log is in BepInEx\\LogOutput.log, "
                             + "and the support bundle includes its tail."));
            });
        } catch (Exception __ex) { Guard.Log("自检/最近异常卡", __ex); }
    }

    // 支持包：单个 txt（诊断报告 + 主动自检 + 最近异常 + 插件清单 + 配置键名 + 日志尾部）。
    // 不含配置值（可能有玩家名字/预设 XML），只列 section/key。
    internal static bool ExportSupportBundle() {
        try {
            string root = null;
            try { root = BepInEx.Paths.BepInExRootPath; } catch (Exception __pr) { Guard.Log("支持包/取 BepInEx 根目录", __pr); }
            if (string.IsNullOrEmpty(root)) root = Application.persistentDataPath;
            string dir = Path.Combine(root, "SR_UCH_support");
            Directory.CreateDirectory(dir);
            string file = Path.Combine(dir, "SR_UCH_support_" + DateTime.Now.ToString("yyyyMMdd_HHmmss") + ".txt");

            StringBuilder sb = new StringBuilder();
            sb.AppendLine("=== SR_UCH 支持包 ===");
            sb.AppendLine("生成时间: " + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss"));
            sb.AppendLine("游戏版本: " + Application.version);
            string dllVer = "?";
            try { System.Version v = typeof(MainPlugin).Assembly.GetName().Version; if (v != null) dllVer = v.ToString(); }
            catch (Exception __av) { Guard.Log("支持包/版本", __av); }
            sb.AppendLine("插件版本: " + dllVer + "  契约: v" + SRContract.Version);
            sb.AppendLine("启动耗时: " + (BootTimings ?? "(未记录)"));
            sb.AppendLine("第三方插件: " + CompatSummary());
            sb.AppendLine();
            sb.AppendLine(BuildDiagnosticReport());
            sb.AppendLine("== 主动自检 ==");
            if (_stResults == null || _stResults.Count == 0) sb.AppendLine("(本次会话尚未运行)");
            else for (int i = 0; i < _stResults.Count; i++) sb.AppendLine(_stResults[i]);
            sb.AppendLine();
            sb.AppendLine("== 最近异常 ==");
            string[] recent = SRApi.Guard.Recent();
            if (recent == null || recent.Length == 0) sb.AppendLine("(无)");
            else for (int i = 0; i < recent.Length; i++) sb.AppendLine("• " + recent[i]);
            sb.AppendLine();
            sb.AppendLine("== 配置条目（仅 section / key，不含值）==");
            try {
                if (_internalConfig != null) {
                    foreach (ConfigEntryBase __e in AllEntries(_internalConfig))
                        sb.AppendLine(__e.Definition.Section + " / " + __e.Definition.Key);
                }
            } catch (Exception __ce) { sb.AppendLine("(读取失败: " + __ce.GetType().Name + ")"); Guard.Log("支持包/配置条目", __ce); }
            sb.AppendLine();
            sb.AppendLine("== 日志尾部（最后 200 行）==");
            try {
                string log = Path.Combine(root, "LogOutput.log");
                if (File.Exists(log)) {
                    string[] lines = File.ReadAllLines(log);
                    int from = Math.Max(0, lines.Length - 200);
                    for (int i = from; i < lines.Length; i++) sb.AppendLine(lines[i]);
                } else sb.AppendLine("(找不到 " + log + ")");
            } catch (Exception __le) { sb.AppendLine("(日志读取失败: " + __le.GetType().Name + ")"); Guard.Log("支持包/日志", __le); }

            // 结构化健康快照：与诊断报告同源，供 CI / issue 直接读，不必再解析文本。
            string healthFile = Path.Combine(dir, "SR_UCH_health_" + DateTime.Now.ToString("yyyyMMdd_HHmmss") + ".json");
            try {
                File.WriteAllText(healthFile, Health.DiagnosticJson(Application.version), new UTF8Encoding(false));
                sb.AppendLine("健康快照(JSON): " + healthFile);
            } catch (Exception __hj) { Guard.Log("支持包/健康快照", __hj); }
            File.WriteAllText(file, sb.ToString(), new UTF8Encoding(false));
            try { GUIUtility.systemCopyBuffer = file; } catch (Exception __cb) { Guard.Log("支持包/复制路径", __cb); }
            try { SR.LogInfo("[SR.Support] 已导出支持包: " + file); } catch (Exception __lg) { Guard.Log("支持包/写日志", __lg); }
            SRApi.Notify(SRApi.Tid("5a205fe118", "支持包已导出（路径已复制到剪贴板）", "Support bundle exported (path copied to clipboard)"));
            return true;
        } catch (Exception __ex) {
            Guard.Log("导出支持包", __ex);
            SRApi.Notify(SRApi.Tid("c858e48893", "支持包导出失败，详见日志", "Support bundle export failed; see log"));
            return false;
        }
    }
}
}
