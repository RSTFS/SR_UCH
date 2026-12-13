// 配置快照：把当前配置文件复制到独立目录，手工回滚配置时不用翻聊天记录。
// 注意事项：
// 1) 只复制配置文本，不解析、不改写；不碰游戏状态与网络。
// 2) 默认不自动备份；玩家可在页面上手动备份，或显式开启“启动时自动备份”。
// 3) 只清理本功能自己生成的 SR_UCH_config_*.cfg，不删目录里的其他文件。
// 4) 快照可能包含玩家名/预设名，目录固定在本机 BepInEx/config 下，不上传。

using System;
using System.Collections.Generic;
using System.IO;
using BepInEx;
using BepInEx.Configuration;
using UnityEngine;

namespace SR_UCH.Tweaks {
    [SrFeature("sr.configsnap", "配置快照", "1.0")]
    public class ConfigSnap : ITweak {
        private const string Sec = "配置快照";
        private const string Prefix = "SR_UCH_config_";

        private static ConfigEntry<bool> _auto;
        private static ConfigEntry<int> _keep;
        private static string _cfgPath;
        private static string _lastDir;
        private static bool _uiReg;

        private static void SelfReg() {
            SRApi.LocSec(Sec, "配置快照", "Config snapshots");
            SRApi.Nav(Sec, 150);
            SRApi.RegisterPage(Sec, "Main", "快照", "Snapshots", 10, RenderPage);

            TweakCfg.Entry(Sec, "Auto", "启动时自动备份", "Back up on start",
                "启动时自动备份\n每次启动把当前配置文件复制一份到快照目录\n默认关闭，避免无意义地写盘",
                "Back up on start\nCopies the current config once at startup\noff by default to avoid pointless writes");
            TweakCfg.Entry(Sec, "Keep", "保留份数", "Snapshots to keep",
                "保留份数\n只保留最近的 N 份快照，超出的旧文件会被清理\n范围 1-20",
                "Snapshots to keep\nKeeps the newest N snapshots and removes older ones\nrange 1-20");

            if (!_uiReg) { _uiReg = true; SRApi.RowSliders.Add(UiSlider); }
        }

        private static bool UiSlider(ConfigEntryBase e, out float min, out float max, out string fmt) {
            min = 1f; max = 20f; fmt = "0";
            try {
                if (e == null || e.Definition.Section != Sec) return false;
                return e.Definition.Key == "Keep";
            } catch (Exception __ex) { SRApi.Guard.Log("配置快照/滑块范围", __ex); }
            return false;
        }

        public void Initialize(IFeatureHost plugin) {
            try {
                SelfReg();
                _auto = plugin.Config.Bind(Sec, "Auto", false,
                    "启动时自动备份当前配置文件；默认关闭。");
                _keep = plugin.Config.Bind(Sec, "Keep", 5,
                    new ConfigDescription("保留最近 N 份配置快照（1-20）。",
                        new AcceptableValueRange<int>(1, 20)));
                _cfgPath = plugin.Config.ConfigFilePath;

                if (_auto != null && _auto.Value && Backup(false)) {
                    SRApi.LogInfo("[配置快照] 启动备份完成: " + _lastDir);
                }
            } catch (Exception __ex) { SRApi.Guard.Log("配置快照/初始化", __ex); }
        }

        private static void RenderPage() {
            SRApi.Ctl.SectionTitle(SRApi.T("本机配置备份", "Local config backup"),
                SRApi.T("把 BepInEx 配置复制到独立目录，改坏配置或迁移失败时可手工回滚。只复制文本，不解析、不改写、不上传。",
                        "Copies the BepInEx config into a separate folder so a bad edit or migration can be rolled back by hand. Text copy only; no parsing, rewriting or upload."));
            TweakCfg.Row(_auto);
            TweakCfg.Row(_keep);
            GUILayout.Space(SRApi.Ctl.Sc(4f));
            if (GUILayout.Button(SRApi.T("立即备份", "Back up now"),
                    GUILayout.Width(SRApi.Ctl.Sc(140f)), GUILayout.Height(SRApi.Ctl.Sc(26f)))) {
                Backup(true);
            }
            if (!string.IsNullOrEmpty(_lastDir)) {
                GUILayout.Space(SRApi.Ctl.Sc(4f));
                GUILayout.Label(SRApi.T("快照目录：" + _lastDir, "Snapshot folder: " + _lastDir),
                    SRApi.Ctl.LabelWrap);
                if (GUILayout.Button(SRApi.T("复制目录路径", "Copy folder path"),
                        GUILayout.Width(SRApi.Ctl.Sc(140f)), GUILayout.Height(SRApi.Ctl.Sc(24f)))) {
                    try { GUIUtility.systemCopyBuffer = _lastDir; } catch (Exception __cb) { SRApi.Guard.Log("配置快照/复制路径", __cb); }
                }
            }
        }

        private static string SnapshotDir() {
            try {
                string root = Paths.ConfigPath;
                if (!string.IsNullOrEmpty(root)) return Path.Combine(root, "SR_UCH", "snapshots");
            } catch (Exception __pc) { SRApi.Guard.Log("配置快照/取配置目录", __pc); }
            return Path.Combine(Application.persistentDataPath, "SR_UCH", "snapshots");
        }

        internal static bool Backup(bool notify) {
            try {
                if (string.IsNullOrEmpty(_cfgPath) || !File.Exists(_cfgPath)) {
                    if (notify) SRApi.Notify(SRApi.T("配置快照：还没有可备份的配置文件", "Config snapshot: no config file yet"));
                    return false;
                }
                string dir = SnapshotDir();
                Directory.CreateDirectory(dir);
                string stem = Prefix + DateTime.Now.ToString("yyyyMMdd_HHmmss");
                string dest = Path.Combine(dir, stem + ".cfg");
                int n = 1;
                while (File.Exists(dest) && n < 1000) {
                    dest = Path.Combine(dir, stem + "_" + n.ToString() + ".cfg");
                    n++;
                }
                File.Copy(_cfgPath, dest, false);
                Prune(dir, _keep != null ? _keep.Value : 5);
                _lastDir = dir;
                if (notify) {
                    SRApi.Notify(SRApi.T("配置快照已保存：" + Path.GetFileName(dest),
                        "Config snapshot saved: " + Path.GetFileName(dest)));
                }
                return true;
            } catch (Exception __ex) {
                SRApi.Guard.Log("配置快照/备份", __ex);
                if (notify) SRApi.Notify(SRApi.T("配置快照保存失败，详见日志", "Config snapshot failed; see log"));
                return false;
            }
        }

        private static void Prune(string dir, int keepCount) {
            try {
                int keep = Mathf.Clamp(keepCount, 1, 20);
                List<string> files = new List<string>(Directory.GetFiles(dir, Prefix + "*.cfg"));
                files.Sort(StringComparer.OrdinalIgnoreCase);
                int remove = files.Count - keep;
                for (int i = 0; i < remove; i++) {
                    try { File.Delete(files[i]); }
                    catch (Exception __del) { SRApi.Guard.Log("配置快照/清理旧文件", __del); }
                }
            } catch (Exception __ex) { SRApi.Guard.Log("配置快照/清理", __ex); }
        }
    }
}
