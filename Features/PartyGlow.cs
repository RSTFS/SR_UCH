// 派对盒道具「品质光芒」：按 GetItemFilterWeight 的抽取权重加径向柔光团；纯本地视觉，不碰网络。
// 注意：概率越低 = 越稀有 = 品质越高；柔光是道具子对象，随道具销毁。

using System;
using System.Collections.Generic;
using BepInEx.Configuration;
using UnityEngine;

namespace SR_UCH.Tweaks {
    [SrFeature("sr.partyglow", "品质光芒", "1.0")]
    public class PartyGlow : ITweak {
        private const string Sec = "品质光芒";
        private const string GlowName = "SR_UCH_RarityGlow";
        private const float ScanInterval = 0.05f;   // 道具出现后光晕尽快跟上
        private const float IdleScanInterval = 0.25f; // 盒外无道具时降频，避免每 50ms 全场景扫一遍

        // 6 档：0 泛滥 / 1 普通 / 2 精良 / 3 稀有 / 4 史诗 / 5 传说；-1 = 禁用（不出现）
        private static readonly string[] TierZh = { "泛滥", "普通", "精良", "稀有", "史诗", "传说" };
        private static readonly string[] TierEn = { "Flood", "Common", "Fine", "Rare", "Epic", "Legendary" };
        private static readonly Color[] TierColorDefault = {
            new Color(0.60f, 0.64f, 0.70f),   // 泛滥 · 灰
            new Color(0.91f, 0.94f, 0.98f),   // 普通 · 白
            new Color(0.42f, 0.88f, 0.54f),   // 精良 · 绿
            new Color(0.36f, 0.72f, 1.00f),   // 稀有 · 蓝
            new Color(0.71f, 0.48f, 1.00f),   // 史诗 · 紫
            new Color(1.00f, 0.83f, 0.36f),   // 传说 · 金
        };
        // 实际生效的颜色（配置优先，缺省回退默认表）。
        private static readonly Color[] TierColor = new Color[6];
        private static readonly float[] TierAlpha = { 0.22f, 0.36f, 0.52f, 0.68f, 0.84f, 1.00f };
        private static readonly int[] TierMaxWeight = { int.MaxValue, 2000, 1000, 700, 500, 200 };

        private static ConfigEntry<bool> _enabled, _breathe;
        private static ConfigEntry<string>[] _tierColors;   // 六档自定义颜色（十六进制）
        private static ConfigEntry<int> _strength, _size;
        private static Sprite _glowSprite;          // 柔光（六档共用一张）
        private static Material[] _addMats;         // 六档各一份加色材质（共享同一份时颜色会被最后一件覆盖）
        private static bool _addShaderTried;
        private static Shader _addShader;
        private static float _nextScan;
        private static int _wMin = int.MaxValue, _wMax = 0;   // 本盒出现过的权重范围（相对分档用）
        private static int[] _wCache = new int[0];            // 本轮扫描每件道具的权重（两遍扫描共用）
        private static readonly PickableBlock[] EmptyBlocks = new PickableBlock[0];   // 稳态零分配：空结果复用
        // 权重按预制体缓存：同一预制体的抽取权重相同；不随道具实例销毁/复用时 ID 漂移。
        private static readonly System.Collections.Generic.Dictionary<int, int> _wById = new System.Collections.Generic.Dictionary<int, int>();
        // 我们创建过的光晕 Transform 弱登记：只用于清理，不参与分级/查询。
        private static readonly List<Transform> _made = new List<Transform>();


        private static bool _uiReg;

        // 本页配置行的显示名与悬浮说明：缺 LocKey 时中文界面回退英文键名。
        private static void RegUi() {
            TweakCfg.Entry(Sec, "Enabled", "启用品质光芒", "Enable rarity glow",
                "启用品质光芒\n按当前概率给派对盒道具加径向柔光团；纯本地视觉，联机各端各画各的。",
                "Enable rarity glow\nAdds a soft radial glow behind party-box items based on their current draw probability. Local only.");
            TweakCfg.Entry(Sec, "Strength", "光芒强度", "Glow strength",
                "光芒强度\n光晕不透明度百分比（20-150）。", "Glow strength\nGlow opacity in percent. Range 20-150.");
            TweakCfg.Entry(Sec, "Size", "光芒尺寸", "Glow size",
                "光芒尺寸\n光晕相对道具包围盒的尺寸百分比（100-300）。", "Glow size\nGlow size relative to the item bounds in percent. Range 100-300.");
            TweakCfg.Entry(Sec, "Breathe", "呼吸脉动", "Breathe",
                "呼吸脉动\n用缩放时间驱动的轻微脉动", "Breathe\nGentle pulse driven by scaled time");
            if (!_uiReg) { _uiReg = true; SRApi.RowSliders.Add(UiSlider); }
        }

        // 数值条目改由滑块渲染：范围与 Bind 的 AcceptableValueRange 一致。
        private static bool UiSlider(ConfigEntryBase e, out float min, out float max, out string fmt) {
            min = 0f; max = 0f; fmt = "0";
            try {
                if (e == null || e.Definition.Section != Sec) return false;
                switch (e.Definition.Key) {
                    case "Strength": min = 20.0f; max = 150.0f; return true;
                    case "Size": min = 100.0f; max = 300.0f; return true;
                }
            } catch (Exception __ex) { SRApi.Guard.Log("数值滑块范围", __ex); }
            return false;
        }

        public void Initialize(IFeatureHost plugin) {
            _enabled = plugin.Config.Bind(Sec, "Enabled", false, "按当前概率给派对盒道具加径向柔光团；纯本地视觉，联机各端各画各的。");
            _strength = plugin.Config.Bind(Sec, "Strength", 80, new ConfigDescription("光晕不透明度百分比（20-150）。", new AcceptableValueRange<int>(20, 150)));
            _tierColors = new ConfigEntry<string>[6];
            for (int i = 0; i < 6; i++) {
                int ti = i;
                _tierColors[i] = plugin.Config.Bind(Sec, "Tier Color " + i, "#" + ColorUtility.ToHtmlStringRGB(TierColorDefault[i]),
                    "第 " + (i + 1) + " 档（" + TierZh[i] + "）的光晕颜色，十六进制 #RRGGBB。");
                TierColor[i] = ParseColor(_tierColors[i].Value, TierColorDefault[i]);
                System.EventHandler __h__tierColors_i__1 = (s2, e2) => { TierColor[ti] = ParseColor(_tierColors[ti].Value, TierColorDefault[ti]); };
                _tierColors[i].SettingChanged += __h__tierColors_i__1;
                Sub.Revoke(() => _tierColors[ti].SettingChanged -= __h__tierColors_i__1);
                TweakCfg.Entry(Sec, "Tier Color " + i, TierZh[i] + "颜色", TierEn[i] + " color",
                    TierZh[i] + "的颜色\n品质光芒按档位取这里的前景色\n十六进制格式（#RRGGBB）",
                    TierEn[i] + " color\nthe glow uses this colour for that tier\nhex format (#RRGGBB)");
            }
            _size = plugin.Config.Bind(Sec, "Size", 180, new ConfigDescription("光晕相对道具包围盒的尺寸百分比（100-300）。", new AcceptableValueRange<int>(100, 300)));
            _breathe = plugin.Config.Bind(Sec, "Breathe", false, "轻微呼吸脉动，用缩放时间驱动。");

            SRApi.LocSec(Sec, "品质光芒", "Rarity Glow");

            RegUi();
            SRApi.Nav(Sec, 120);                 // 实验(100) 之后
            SRApi.RegisterPage(Sec, "Glow", "品质光芒", "Rarity Glow", 10, RenderPage);
            SRApi.RegisterTick("品质光芒-扫描", Tick);
            SRApi.OnShutdown("品质光芒", Shutdown);
            System.EventHandler __h__enabled_2 = (s, e) => { if (!_enabled.Value) RemoveAll(); };
            _enabled.SettingChanged += __h__enabled_2;
            Sub.Revoke(() => _enabled.SettingChanged -= __h__enabled_2);
        }

        public void Shutdown() {
            RemoveAll();
            try { _glowById.Clear(); } catch (Exception __gl) { SRApi.Guard.Log("品质光芒/光晕缓存", __gl); }
            _wById.Clear();
            if (_glowSprite != null) {
                try { UnityEngine.Object.Destroy(_glowSprite); }
                catch (Exception ex) { SRApi.Guard.Log("品质光芒/释放贴图", ex); }
                _glowSprite = null;
            }
        }

        // ============ 每帧扫描（按帧对象缓存 + 0.05s 节流） ============

        private static void Tick() {
            if (!_enabled.Value || Time.unscaledTime < _nextScan) return;
            _nextScan = Time.unscaledTime + ScanInterval;
            try {
                _wMin = int.MaxValue; _wMax = 0;
                bool anyInBox = false;

                PickableBlock[] all = SRApi.FrameObjects<PickableBlock>();
                if (all == null) all = EmptyBlocks;   // 拿不到也要走清理，避免光晕残留
                if (_wCache.Length < all.Length) _wCache = new int[all.Length];
                // 第一遍：先统计全盒权重范围并缓存每件权重，第二遍不再重算。
                for (int i = 0; i < all.Length; i++) {
                    PickableBlock pb0 = all[i];
                    _wCache[i] = -1;
                    if (pb0 == null || !pb0.InPartybox) continue;
                    try {
                        Placeable __pl = pb0.placeablePrefab;
                        if (__pl != null) {
                            int __id = __pl.GetInstanceID();
                            int __w;
                            if (!_wById.TryGetValue(__id, out __w)) {
                                __w = BlockGroup.GetItemFilterWeight(__pl, 1);
                                if (_wById.Count > Mathf.Max(64, all.Length * 4)) _wById.Clear();
                                _wById[__id] = __w;
                            }
                            _wCache[i] = __w;
                            anyInBox = true;
                            if (__w > 0) { if (__w < _wMin) _wMin = __w; if (__w > _wMax) _wMax = __w; }
                        }
                    } catch (Exception __ww) { SRApi.Guard.Log("品质光芒/权重范围", __ww); }
                }
                // 第二遍：按完整范围分级并上光（权重用第一遍缓存）。
                for (int i = 0; i < all.Length; i++) {
                    PickableBlock pb = all[i];
                    if (pb == null || !pb.InPartybox) continue;      // 只处理派对盒里的，场上已放置的不碰
                    int tier = TierOf(pb, _wCache[i]);
                    if (tier < 0) { HideGlow(pb); continue; }
                    ApplyGlow(pb, tier);
                }
                // 当前盒子已空：本轮结束，清掉按预制体积累的权重表，下一盒重新建。
                if (!anyInBox && _wById.Count > 0) _wById.Clear();
                if (!anyInBox) _nextScan = Time.unscaledTime + IdleScanInterval;   // 盒外降频，不空转
                // 被拿走的道具已不在 FrameObjects 结果里：按缓存反查，把残留光晕关掉。
                SyncRemovedGlows(all);
                if (_made.Count > 64) PruneMade();   // 跨局累积的已销毁条目
            } catch (Exception ex) { SRApi.Guard.Log("品质光芒/扫描", ex); }
        }

        /// <summary>派对盒实际抽取权重 → 品质档（w 为缓存的权重，-1 = 没有 prefab 权重）。</summary>
        private static int TierOf(PickableBlock pb, int w) {
            try {
                if (w < 0 && pb.blockSerializeIndex >= 0) {
                    int step = GameSettings.GetInstance().GetBlockFrequency(pb.blockSerializeIndex);
                    w = TabletBlockList.GetWeightFromStepValue(step);
                }
            } catch (Exception ex) { SRApi.Guard.Log("品质光芒/读概率", ex); }
            if (w <= 0) return -1;                       // 0 = 该道具不会出现在派对盒
            // 相对分档：权重是"每多少件出一件"的绝对值，同一盒常全落在同一绝对阈值里。
            // 改为按本盒出现过的权重做对数插值：权重越小（越稀有）档位越高。
            if (_wMax > _wMin && _wMin > 0) {
                float lo = Mathf.Log(_wMin), hi = Mathf.Log(_wMax);
                // 权重 = "每多少件出一件"：越小越稀有 → 高档位。pos 按稀有度取反。
                float pos = hi > lo ? (Mathf.Log(w) - lo) / (hi - lo) : 1f;
                return Mathf.Clamp(Mathf.RoundToInt((1f - pos) * 5f), 0, 5);
            }
            for (int t = 5; t >= 0; t--) if (w <= TierMaxWeight[t]) return t;
            return 0;
        }


        // 光晕对象按道具实例缓存：避免每次扫描都 Transform.Find + GetComponent。
        private static readonly Dictionary<int, Transform> _glowById = new Dictionary<int, Transform>();

        private static Transform GlowOf(PickableBlock pb) {
            try {
                Transform g;
                if (_glowById.TryGetValue(pb.GetInstanceID(), out g) && g != null) return g;
            } catch (Exception __gl) { SRApi.Guard.Log("品质光芒/光晕缓存", __gl); }
            Transform found = null;
            try { found = Holder(pb).Find(GlowName); } catch (Exception __gl) { SRApi.Guard.Log("品质光芒/光晕缓存", __gl); }
            if (found != null) { try { _glowById[pb.GetInstanceID()] = found; } catch (Exception __gl) { SRApi.Guard.Log("品质光芒/光晕缓存", __gl); } }
            return found;
        }

        // 本轮"仍在派对盒里"的道具实例 ID（每次扫描重建，仅用于差集比较）。
        private static readonly HashSet<int> _aliveIds = new HashSet<int>();

        // 光晕 → 道具 反查表（道具实例 ID），用于发现"道具已被拿走/销毁但光晕还在"。
        private static readonly System.Collections.Generic.Dictionary<int, int> _glowOwner =
            new System.Collections.Generic.Dictionary<int, int>();

        // 遍历本帧所有仍在派对盒里的道具，其余缓存条目一律隐藏光晕并清缓存。
        private static void SyncRemovedGlows(PickableBlock[] alive) {
            try {
                if (_glowById.Count == 0) return;
                // 先用一次遍历把"仍在派对盒里的道具实例 ID"建成集合，避免 光晕数 × 道具数 的嵌套扫描。
                _aliveIds.Clear();
                for (int i = 0; i < alive.Length; i++) {
                    PickableBlock pb = alive[i];
                    if (pb == null || !pb.InPartybox || !pb.gameObject.activeInHierarchy) continue;
                    _aliveIds.Add(pb.GetInstanceID());
                }
                System.Collections.Generic.List<int> dead = null;
                foreach (System.Collections.Generic.KeyValuePair<int, Transform> kv in _glowById) {
                    bool still = false;
                    if (kv.Value == null) still = false;
                    else {
                        // 光晕仍有效 = 父链完好 且 该道具还在派对盒里。
                        Transform __parent = kv.Value.parent;
                        still = __parent != null && __parent.gameObject.activeInHierarchy && _aliveIds.Contains(kv.Key);
                    }
                    if (still) continue;
                    try {
                        if (kv.Value != null) {
                            SpriteRenderer sr = kv.Value.GetComponent<SpriteRenderer>();
                            if (sr != null) sr.enabled = false;
                            _made.Remove(kv.Value);
                            UnityEngine.Object.Destroy(kv.Value.gameObject);
                        }
                    } catch (Exception __gd) { SRApi.Guard.Log("品质光芒/清理已拿走", __gd); }
                    if (dead == null) dead = new System.Collections.Generic.List<int>();
                    dead.Add(kv.Key);
                }
                if (dead != null) for (int i = 0; i < dead.Count; i++) _glowById.Remove(dead[i]);
            } catch (Exception __ex) { SRApi.Guard.Log("品质光芒/同步已拿走", __ex); }
        }

        private static Transform Holder(PickableBlock pb) {
            return pb.ArtHolderTransform != null ? pb.ArtHolderTransform : pb.transform;
        }

        private static void HideGlow(PickableBlock pb) {
            Transform g = GlowOf(pb);
            if (g != null) {
                SpriteRenderer sr = g.GetComponent<SpriteRenderer>();
                if (sr != null) sr.enabled = false;
            }
        }

        private static void ApplyGlow(PickableBlock pb, int tier) {
            Transform holder = Holder(pb);
            Transform g = GlowOf(pb);
            SpriteRenderer sr;
            if (g == null) {
                GameObject go = new GameObject(GlowName);
                go.layer = 5;                                  // 与 PartyBox 布置一致
                go.transform.SetParent(holder, false);
                sr = go.AddComponent<SpriteRenderer>();
                sr.sprite = EnsureSoft();
                // 跟道具同一排序层，但排在它后面，绝不遮住本体
                SpriteRenderer refSr = FirstArt(pb);
                sr.sortingLayerName = refSr != null ? refSr.sortingLayerName : "Background 2";
                sr.sortingOrder = (refSr != null ? refSr.sortingOrder : 0) - 100;
                g = go.transform;
                _made.Add(g);
                try { _glowById[pb.GetInstanceID()] = g; } catch (Exception __gl) { SRApi.Guard.Log("品质光芒/光晕缓存", __gl); }
            } else {
                sr = g.GetComponent<SpriteRenderer>();
                if (sr == null) return;
            }
            sr.enabled = true;
            sr.sprite = EnsureSoft();
            Material __mat = AddMat(tier);
            if (__mat != null) sr.sharedMaterial = __mat;

            Vector3 worldCenter = pb.transform.position;
            float worldSize = 1.6f;
            Bounds b = default(Bounds); bool has = false;
            SpriteRenderer[] arts = pb.ArtSprites;
            if (arts != null) {
                for (int i = 0; i < arts.Length; i++) {
                    if (arts[i] == null || !arts[i].enabled) continue;
                    if (!has) { b = arts[i].bounds; has = true; }
                    else b.Encapsulate(arts[i].bounds);
                }
                if (has) { worldCenter = b.center; worldSize = Mathf.Max(b.size.x, b.size.y); }
            }
            float scaleX = Mathf.Max(0.01f, holder.lossyScale.x);
            // 柔光比包围盒大 1.6~2.2 倍（随档位递增）：光要散出去，不贴着道具画边。
            float tierSpread = 1.6f + 0.12f * Mathf.Clamp(tier, 0, 5);
            float localSize = worldSize * tierSpread * (_size.Value / 100f) / scaleX;
            g.localPosition = holder.InverseTransformPoint(worldCenter);
            g.localScale = new Vector3(localSize, localSize, 1f);

            float a = TierAlpha[tier] * (_strength.Value / 100f);
            if (_breathe.Value) a *= 0.86f + 0.14f * Mathf.Sin(Time.time * 2.2f + pb.GetInstanceID() * 0.37f);
            // 只写顶点色：Additive shader 是 i.color × _TintColor × tex，写两遍颜色会被平方。
            Color c = TierColor[tier];
            sr.color = new Color(c.r, c.g, c.b, Mathf.Clamp01(a));
        }

            // 每档一份材质：共用一份时同帧各件互相改写，最终全变成最后一件的颜色。
        private static Material AddMat(int tier) {
            int t = Mathf.Clamp(tier, 0, 5);
            if (_addMats == null) _addMats = new Material[6];
            if (_addMats[t] != null) return _addMats[t];
            if (!_addShaderTried) {
                _addShaderTried = true;
                try { _addShader = Shader.Find("Particles/Additive"); } catch (Exception __sh) { SRApi.Guard.Log("品质光芒/着色器", __sh); }
            }
            if (_addShader == null) return null;                 // 构建裁剪时退回默认 Sprite 材质
            Material m = new Material(_addShader);
            m.hideFlags = HideFlags.HideAndDontSave;
            _addMats[t] = m;
            return m;
        }

        private static Color ParseColor(string hex, Color fallback) {
            Color c;
            if (!string.IsNullOrEmpty(hex) && ColorUtility.TryParseHtmlString(hex.Trim(), out c)) return c;
            return fallback;
        }

        private static SpriteRenderer FirstArt(PickableBlock pb) {
            SpriteRenderer[] a = pb.ArtSprites;
            if (a != null) for (int i = 0; i < a.Length; i++) if (a[i] != null) return a[i];
            return null;
        }

        /// <summary>六档共用一张径向柔光；档位差异靠颜色、尺寸与亮度体现。</summary>
        private static Sprite EnsureSoft() {
            if (_glowSprite != null) return _glowSprite;
            const int N = 128;
            Texture2D tex = new Texture2D(N, N, TextureFormat.RGBA32, false);
            tex.name = "SR_UCH_RarityGlowTex";
            tex.hideFlags = HideFlags.HideAndDontSave;
            tex.wrapMode = TextureWrapMode.Clamp;
            tex.filterMode = FilterMode.Bilinear;
            Color32[] px = new Color32[N * N];
            float c = (N - 1) * 0.5f;
            for (int y = 0; y < N; y++) {
                for (int x = 0; x < N; x++) {
                    float dx = (x - c) / c, dy = (y - c) / c;
                    float d = Mathf.Sqrt(dx * dx + dy * dy);
                    float t = Mathf.Clamp01(1f - d);
                    t = Mathf.Pow(t, 2.6f);
                    px[y * N + x] = new Color32(255, 255, 255, (byte)(t * 255f));
                }
            }
            tex.SetPixels32(px);
            tex.Apply(false, true);
            _glowSprite = Sprite.Create(tex, new Rect(0f, 0f, N, N), new Vector2(0.5f, 0.5f), N / 2f);
            _glowSprite.name = "SR_UCH_RarityGlowSprite";
            _glowSprite.hideFlags = HideFlags.HideAndDontSave;
            return _glowSprite;
        }

        private static void RemoveAll() {
            try { _glowById.Clear(); _glowOwner.Clear(); } catch (Exception __rc) { SRApi.Guard.Log("品质光芒/清缓存", __rc); }
            // 首选弱登记：帧对象缓存为空（关功能瞬间/道具重建前）时也能清干净。
            try {
                for (int i = _made.Count - 1; i >= 0; i--) {
                    Transform g = _made[i];
                    if (g != null) UnityEngine.Object.Destroy(g.gameObject);
                }
            } catch (Exception ex) { SRApi.Guard.Log("品质光芒/清理登记表", ex); }
            _made.Clear();
            try {
                PickableBlock[] all = SRApi.FrameObjects<PickableBlock>();
                if (all == null) all = new PickableBlock[0];   // 拿不到也要走清理，避免光晕残留
                for (int i = 0; i < all.Length; i++) {
                    if (all[i] == null) continue;
                    Transform g = Holder(all[i]).Find(GlowName);
                    if (g != null) UnityEngine.Object.Destroy(g.gameObject);
                }
            } catch (Exception ex) { SRApi.Guard.Log("品质光芒/清理", ex); }
        }

        // 道具被销毁后亮着的 Transform 会变成 null，定期从登记表里剔除，避免跨局累积。
        private static void PruneMade() {
            for (int i = _made.Count - 1; i >= 0; i--) if (_made[i] == null) _made.RemoveAt(i);
        }

        // ============ 页面 ============

        private static GUIContent[] _tierLabels;   // 每档标签缓存：只为避免每帧新建 6 个 GUIContent

        private void RenderPage() {
            TweakCfg.Row(_enabled);
            TweakCfg.Row(_strength);
            TweakCfg.Row(_size);
            TweakCfg.Row(_breathe);
            // 六档颜色走核心取色器；改完立即重建颜色表。
            if (_tierColors != null) {
                if (_tierLabels == null) {
                    _tierLabels = new GUIContent[6];
                    for (int i = 0; i < 6; i++) _tierLabels[i] = new GUIContent(SRApi.T(TierZh[i], TierEn[i]));
                }
                for (int i = 0; i < _tierColors.Length; i++) {
                    if (SRApi.Ctl.ColorEdit(_tierLabels[i], _tierColors[i], SRApi.Ctl.Sc(200f), SRApi.Ctl.Sc(24f)))
                        TierColor[i] = ParseColor(_tierColors[i].Value, TierColorDefault[i]);
                }
            }

        }
    }
}
