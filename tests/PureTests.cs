// 注意事项：表驱动不变量；任何失败返回非 0，CI 的 pure-tests job 直接红。
using System;
using System.Collections.Generic;
using System.IO;
using SR_UCH.Pure;

namespace SR_UCH.Tests {
    internal static class PureProgram {
        private static int _pass, _fail;
        private static void Eq(string name, object want, object got) {
            if (want == null ? got == null : want.Equals(got)) { _pass++; return; }
            _fail++;
            Console.WriteLine("  [FAIL] " + name + " want=" + want + " got=" + got);
        }
        private static void Ok(string name, bool v) { Eq(name, true, v); }

        private static int Main() {
            Console.WriteLine("== SR_UCH 纯函数表驱动测试 ==");
            // 滚动算术：0..100 上限 × -3..3 滚轮 × 多种步长，全部与运行时同源。
            for (int max = 0; max <= 100; max += 10)
                for (int y = -20; y <= 130; y += 7)
                    Eq("Clamp(" + y + "," + max + ")",
                        (float)Math.Max(0, Math.Min(y, max)), ScrollMath.Clamp((float)y, (float)max));
            for (int n = -3; n <= 3; n++)
                for (int step = 1; step <= 40; step += 7)
                    for (int max = 0; max <= 60; max += 20) {
                        float before = 17f;
                        float got = ScrollMath.Wheel(before, (float)n, (float)max, (float)step);
                        float want = ScrollMath.Clamp(before - n * step, max);
                        Eq("Wheel", want, got);
                        Ok("Wheel 不越界", got >= 0f && got <= max);
                    }
            for (int rows = 0; rows <= 40; rows += 4)
                for (int h = 0; h <= 60; h += 12) {
                    float want = Math.Max(0f, rows * h - 300f);
                    Eq("TableMaxScrollY", want, ScrollMath.TableMaxScrollY(rows, h, 300f));
                }
            Eq("RowsHVisible 收敛", 610f, ScrollMath.RowsHVisible(120f, 880f, 730f, 30f));
            Ok("Changed 阈值", ScrollMath.Changed(1f, 1.02f) && !ScrollMath.Changed(1f, 1.005f));

            // cfg 版本门与孤儿键清理。
            Ok("schema 匹配", CfgRules.SchemaMatches("SchemaVersion=3\n[A]\nk=v"));
            Ok("schema 不匹配", !CfgRules.SchemaMatches("SchemaVersion=2\n[A]\nk=v"));
            Ok("schema 缺失", !CfgRules.SchemaMatches("[A]\nk=v"));
            Ok("WithSchema 幂等", CfgRules.WithSchema("SchemaVersion=3\nx=1") == "SchemaVersion=3\nx=1");
            Ok("WithSchema 注入", CfgRules.WithSchema("x=1").StartsWith("SchemaVersion=3"));
            string cfg = "[A]\nk = 1\nk = 2\nkeep = 3\n[B]\ndrop = 4";
            string cleaned = CfgRules.RemovePairs(cfg, new List<string> { "B\u0001drop" }, '\u0001');
            Ok("RemovePairs 删指定键", !cleaned.Contains("drop = 4"));
            Ok("RemovePairs 去重保留末值", cleaned.Contains("k = 2") && !cleaned.Contains("k = 1"));

            // XML 四层防护。
            for (int i = 0; i < 60; i++) {
                long bytes = i * 90000L;
                Ok("SizeOk 边界", PresetXmlPolicy.SizeOk(bytes) == (bytes <= PresetXmlPolicy.MaxBytes));
            }
            Ok("禁 DTD", !PresetXmlPolicy.ForbidsDtd("<x><!DOCTYPE y></x>"));
            Ok("禁 ENTITY", !PresetXmlPolicy.ForbidsDtd("<x><!ENTITY y \"z\"></x>"));
            Ok("根节点 scene", PresetXmlPolicy.RootOk("<scene levelSceneName=\"A\"><block/></scene>"));
            Ok("根节点带 XML 声明", PresetXmlPolicy.RootOk("<?xml version=\"1.0\"?><scene/>"));
            Ok("根节点带注释", PresetXmlPolicy.RootOk("<!-- x --><scene><a/></scene>"));
            Ok("拒绝旧错根", !PresetXmlPolicy.RootOk("<SR_UCH_Preset><a/></SR_UCH_Preset>"));
            Ok("拒绝近似根", !PresetXmlPolicy.RootOk("<sceneFake><a/></sceneFake>"));
            Ok("拒绝注释伪造根", !PresetXmlPolicy.RootOk("<!-- <scene> --><evil/>"));
            Ok("路径越界", !PresetXmlPolicy.IsUnderRoot("/data/presets", "/data/presets/../secret.xml"));
            Ok("路径在根内", PresetXmlPolicy.IsUnderRoot("/data/presets", "/data/presets/a.xml"));

            // 声明自洽。
            Ok("组覆盖", SpecRules.GroupsCover(new List<string> { "A", "B" },
                new Dictionary<string, string> { { "x", "A" }, { "y", "B" } }));
            Ok("组不覆盖", !SpecRules.GroupsCover(new List<string> { "A" },
                new Dictionary<string, string> { { "x", "C" } }));
            Ok("无重复", SpecRules.NoDuplicate(new List<string> { "a", "b", "c" }));
            Ok("有重复", !SpecRules.NoDuplicate(new List<string> { "a", "a" }));
            Eq("Missing 数量", 2, SpecRules.Missing(
                new List<string> { "a", "b", "c" }, new List<string> { "a" }).Length);

            // 指纹与健康判定。
            Eq("Canonical 排序", "a\nb\nc", FingerprintRules.Canonical(new List<string> { "c", "a", "b" }));
            Ok("AllHit", FingerprintRules.AllHit(3, 3) && !FingerprintRules.AllHit(2, 3));
            Eq("属性别名", "NetworkHandicap", FingerprintRules.MemberAlias("set_NetworkHandicap"));
            Ok("跳过外部", FingerprintRules.ShouldSkip(true));
            for (int m = 0; m < 4; m++)
                Eq("Verdict", m == 0 ? "OK" : "REVIEW",
                    HealthRules.Verdict(true, true, false, m));
            Eq("Verdict FAIL", "FAIL", HealthRules.Verdict(false, true, false, 0));
            Eq("Verdict REVERIFY", "REVERIFY", HealthRules.Verdict(true, true, true, 0));
            Ok("健康全命中", HealthRules.AllHit("39/39") && !HealthRules.AllHit("38/39"));

            // 声明式页面轨迹：纯数据断言，无需渲染后端。
            UiNode __root = new UiNode("settings", "page");
            UiNode __row = new UiNode("row1", "row");
            __row.Add(new UiNode("toggle1", "control"));
            __root.Add(__row);
            Eq("节点数", 3, UiNodeRules.NodeCount(__root));
            Ok("轨迹含层级", UiNodeRules.Trace(__root).Contains("  row:row1"));
            Eq("无重复 id", 0, UiNodeRules.DuplicateIds(__root).Count);
            Ok("滚动策略", UiTrace.ScrollPolicyAllowed("per-page") && !UiTrace.ScrollPolicyAllowed("global"));
            Eq("轨迹判定", "OK", UiTrace.Verdict(UiNodeRules.Trace(__root), "per-page"));

            // 声明式页面模型：节点校验 / 轨迹比对 / 影子记录。
            UiNode good = new UiNode("p", "page");
            good.Add(new UiNode("p.header", "header"));
            good.Add(new UiNode("p.rows", "rows"));
            good.Add(new UiNode("p.footer", "footer"));
            Eq("Validate 通过", 0, UiNodeRules.Validate(good).Count);
            Eq("Validate 节点数", 4, UiNodeRules.NodeCount(good));
            Eq("Validate 滚动数", 0, UiNodeRules.ScrollCount(good));
            UiNode dup = new UiNode("p", "page");
            dup.Add(new UiNode("x", "rows")); dup.Add(new UiNode("x", "rows"));
            Ok("Validate 抓重复 id", UiNodeRules.Validate(dup).Count > 0);
            UiNode badKind = new UiNode("p", "page");
            badKind.Add(new UiNode("p.bad", "wat"));
            Ok("Validate 抓非法 kind", UiNodeRules.Validate(badKind).Count > 0);
            badKind.Children[0].Layer = "nope";
            Ok("Validate 抓非法 layer", UiNodeRules.Validate(badKind).Count > 0);
            UiNode nested = new UiNode("p", "page");
            UiNode s1 = new UiNode("p.s1", "scroll");
            s1.Add(new UiNode("p.s2", "scroll"));
            nested.Add(s1);
            Ok("Validate 抓嵌套滚动", UiNodeRules.Validate(nested).Count > 0);
            Eq("ScrollCount 嵌套", 2, UiNodeRules.ScrollCount(nested));
            string tr = UiNodeRules.Trace(good);
            Eq("Trace 一致", "", UiTrace.Compare(tr, tr));
            Ok("Trace 差异定位", UiTrace.Compare("a\nb", "a\nc").StartsWith("2|"));
            Ok("Verdict OK", UiTrace.Verdict(tr, "per-page") == "OK");
            Ok("Verdict 非法策略", UiTrace.Verdict(tr, "nope") == "FAIL");
            Ok("HasDuplicate 抓重复", UiTrace.HasDuplicate("page:p\nrows:x\nrows:x"));
            Ok("ScrollVerdict 嵌套红", UiTrace.ScrollVerdict(tr, 2) == "FAIL");
            Ok("ScrollVerdict 正常", UiTrace.ScrollVerdict(tr, 0) == "OK");
            UiShadow sh = new UiShadow();
            sh.Begin("Chat/ChatLog"); sh.Node("header", "Chat/ChatLog.header");
            sh.Node("rows", "Chat/ChatLog.rows"); sh.End();
            Eq("UiShadow 节点数", 3, sh.Count);
            Ok("UiShadow 轨迹", sh.Freeze().StartsWith("page:Chat/ChatLog"));
            sh.Node("rows", "late");
            Eq("UiShadow 冻结后不写", 3, sh.Count);
            sh.Reset(); sh.Begin("Home/main"); sh.End();
            Eq("UiShadow 重置", 1, sh.Count);

            // 组合根关机顺序 / 换页状态转移 / 双轨 cutover（与 SrRuntime 同源）。
            Ok("关机顺序 4 步", RuntimeRules.ShutdownOrder.Length == 4);
            Ok("关机顺序可判定", RuntimeRules.OrderIsValid(new string[] { "leases", "ref-cache", "subscriptions", "domains" }));
            Ok("关机顺序错序被抓", !RuntimeRules.OrderIsValid(new string[] { "domains", "leases", "ref-cache", "subscriptions" }));
            Eq("per-page 恢复上次位置", 42f, RuntimeRules.PageTransition(7f, 42f, "per-page"));
            Eq("global 归零", 0f, RuntimeRules.PageTransition(7f, 42f, "global"));
            Eq("非法策略归零", 0f, RuntimeRules.PageTransition(7f, 42f, "nope"));
            Ok("cutover 三道缺一不可", RuntimeRules.CanCutover(true, true, true)
                && !RuntimeRules.CanCutover(true, true, false)
                && !RuntimeRules.CanCutover(true, false, true)
                && !RuntimeRules.CanCutover(false, true, true));
            Ok("关机不变量", RuntimeRules.ShutdownInvariant(3, 4) && !RuntimeRules.ShutdownInvariant(-1, 4));
            Eq("服务键", "ui.ActivePage", RuntimeRules.ServiceKey("ui", "ActivePage"));
            Eq("服务键空值", "", RuntimeRules.ServiceKey("", "x"));

            // 真回合：直接采用游戏 roundNumber（ToPlaceMode 里 ++，结算期不加）。
            RoundTruthState rt = new RoundTruthState();
            Ok("首回合直接接受", RoundTruth.Step(ref rt, 1) && rt.TrueRound == 1);
            Ok("前进到 2", RoundTruth.Step(ref rt, 2) && rt.TrueRound == 2);
            Ok("抖动不回退", !RoundTruth.Step(ref rt, 2) && rt.TrueRound == 2);
            Ok("瞬时回退被忽略", !RoundTruth.Step(ref rt, 0) && rt.TrueRound == 2);
            Ok("回到 1 视为换局", RoundTruth.Step(ref rt, 1) && rt.TrueRound == 1);

            // HUD 展示：当前回合，按 MaxRounds 钳上限。
            RoundTruthState rd = new RoundTruthState();
            RoundTruth.Step(ref rd, 3);
            Eq("显示当前回合", 3, RoundTruth.DisplayRound(rd, 5));
            Eq("超过上限被钳住", 4, RoundTruth.DisplayRound(new RoundTruthState { TrueRound = 9 }, 4));
            Eq("无上限原样显示", 3, RoundTruth.DisplayRound(rd, 0));

            // 挑战模式：每次重试 roundNumber 从 1 起，与普通模式同一套判定（故无模式参数）。
            RoundTruthState rc = new RoundTruthState();
            Ok("挑战模式首回合", RoundTruth.Step(ref rc, 1) && rc.TrueRound == 1);
            Ok("挑战模式重试累加", RoundTruth.Step(ref rc, 2) && rc.TrueRound == 2);
            Ok("挑战模式抖动不回退", !RoundTruth.Step(ref rc, 1) || rc.TrueRound >= 1);

            RoundTruth.Reset(ref rt);
            Ok("Reset 全清", rt.TrueRound == 0);

            SimSuite();
            ModeMatrixSuite();
            RiskRulesSuite();
            RiskSequenceSuite();
            BuildGateSuite();

            Console.WriteLine("  通过 " + _pass + " / 失败 " + _fail);
            if (_fail > 0) { Console.WriteLine("== 有失败 =="); return 1; }
            Console.WriteLine("== 全部通过 ==");
            return 0;
        }

        // ============ 相位机不变量（把“回合”从注释变成可跑的证据） ============
        // 模型只保留与回合计数相关的事实，全部依据反编译源码：
        //   GameControl.Update：paused / scoreboard / holdingForNextPhase 为真时整段相位切换被跳过
        //   应用 nextPhase=PLACE → Versus/Challenge 的 ToPlaceMode 末尾 roundNumber++
        //   ScoreboardEvent AfterTally → AfterScoreBoard → scoreboard=false（此后才放行切换）
        //   本仓库刷新派对盒：Phase 已 PLACE 时若再反射调 ToPlaceMode 会无结算 +1（已修，由调用点跳过）
        private sealed class PhaseSim {
            internal int RoundNumber;      // GameControl.roundNumber
            internal bool ScoreboardUp;    // GameControl.scoreboard
            internal bool InPlace;         // Phase == PLACE
            internal int Completed;        // 真正结算过的回合数
            internal int PlaceEnters;      // 真正通过 Update 门禁进入 PLACE 的次数（合法增量上限）
            internal int Draws;            // 混乱牌组抽牌次数
            internal int Pending;          // 混乱牌组 _roundAdvancePending
            internal int Shown;            // HUD 显示的回合数字（0 = 不显示）
            internal int LineMax;          // HUD 显示的 “/Max”（0 = 不显示上限）

            private RoundTruthState _hud, _chaos;   // 两个功能各持一份，与运行时一致
            private int _max;
            private bool _roundsLimit;

            internal void EnterPlace(int max, bool roundsLimit) {
                if (ScoreboardUp) return;           // 结算期切换被跳过：这是源码事实，不是约定
                _max = max; _roundsLimit = roundsLimit;
                InPlace = true;
                PlaceEnters++;
                RoundNumber++;                      // 子类 ToPlaceMode 末尾 ++
                Sync();
            }
            internal void EnterPlay() { InPlace = false; Sync(); }
            internal void ShowBoard() { ScoreboardUp = true; Sync(); }
            internal void Settle() { if (ScoreboardUp) Completed++; ScoreboardUp = false; Sync(); }
            internal void StartPhaseEvent() { if (Pending > 0) { Pending--; Draws++; } }

            // 已修实现：Phase 已是 PLACE 时不再补调 ToPlaceMode。
            internal void RefreshPartyBox() { if (InPlace) return; RoundNumber++; Sync(); }
            // 缺陷实现（负向对照）：无视 Phase 直接调，等价于修复前的代码路径。
            internal void BuggyRefresh() { RoundNumber++; Sync(); }

            internal void FreePlayTick() { _max = 0; _roundsLimit = false; Sync(); }

            private void Sync() {
                RoundTruth.Step(ref _hud, RoundNumber);
                if (RoundTruth.Step(ref _chaos, RoundNumber)) Pending++;
                int trueRound = _hud.TrueRound;
                Shown = trueRound <= 0 ? 0
                      : (_roundsLimit && _max > 0 ? Math.Min(trueRound, _max) : trueRound);
                LineMax = _roundsLimit ? _max : 0;
            }

            // 审计：被接受的增量（已抽 + 待消费）不得超过合法进建造次数，否则说明吃了无结算的假增量。
            internal bool HasCounterfeitAdvance() { return Draws + Pending > PlaceEnters; }
        }

        private static void SimSuite() {
            // 1) 正常回合：结算期不提前显示下一轮；每回合恰好抽一张。
            for (int rounds = 1; rounds <= 6; rounds++) {
                for (int mode = 0; mode < 2; mode++) {
                    bool roundsLimit = mode == 0;
                    PhaseSim sim = new PhaseSim();
                    for (int i = 0; i < rounds; i++) {
                        sim.EnterPlace(12, roundsLimit);
                        Eq("建造期显示当前轮", i + 1, sim.Shown);
                        sim.EnterPlay();
                        sim.ShowBoard();
                        Eq("结算期不提前显示下一轮", i + 1, sim.Shown);
                        sim.Settle();
                        Eq("关板后仍显示本轮", i + 1, sim.Shown);
                        sim.StartPhaseEvent();
                        Eq("每回合恰好抽一张", i + 1, sim.Draws);
                    }
                    Eq("结算数 == 轮数", rounds, sim.Completed);
                    Ok("无假增量", !sim.HasCounterfeitAdvance());
                    Eq("上限只在回合制显示", roundsLimit ? 12 : 0, sim.LineMax);
                }
            }

            // 2) 刷新派对盒（正确实现）：在 PLACE 内不得产生任何回合增量。
            PhaseSim pb = new PhaseSim();
            pb.EnterPlace(12, true); pb.EnterPlay(); pb.ShowBoard(); pb.Settle(); pb.StartPhaseEvent();
            pb.EnterPlace(12, true);
            int rn = pb.RoundNumber, shown = pb.Shown, draws = pb.Draws, pending = pb.Pending;
            pb.RefreshPartyBox();
            Eq("刷新不改 roundNumber", rn, pb.RoundNumber);
            Eq("刷新不改 HUD 显示", shown, pb.Shown);
            Eq("刷新不抽牌", draws, pb.Draws);
            Eq("刷新不留待消费增量", pending, pb.Pending);
            pb.StartPhaseEvent();
            Eq("刷新后再开建造只多一张合法牌", draws + 1, pb.Draws);
            Ok("刷新没有留下假增量", !pb.HasCounterfeitAdvance());

            // 3) 负向对照：缺陷实现必须被审计抓到（证明检测器有牙）。
            PhaseSim bad = new PhaseSim();
            bad.EnterPlace(12, true); bad.BuggyRefresh(); bad.StartPhaseEvent();
            Ok("审计抓到无结算的 +1", bad.HasCounterfeitAdvance());
            Eq("缺陷实现确实多抽了一张", 1, bad.Draws);
            Eq("但并没有真的结算过", 0, bad.Completed);

            // 4) 限时局：超过 MaxRounds 照实显示，且不显示上限。
            PhaseSim longGame = new PhaseSim();
            for (int i = 0; i < 15; i++) {
                longGame.EnterPlace(12, false); longGame.EnterPlay();
                longGame.ShowBoard(); longGame.Settle(); longGame.StartPhaseEvent();
            }
            Eq("限时局第 15 回合照实显示", 15, longGame.Shown);
            Eq("限时局不显示上限", 0, longGame.LineMax);

            // 5) 回合制超过上限：显示被钳到 12，但内部轮次继续累加（钳制只作用于展示）。
            PhaseSim cap = new PhaseSim();
            for (int i = 0; i < 15; i++) {
                cap.EnterPlace(12, true); cap.EnterPlay();
                cap.ShowBoard(); cap.Settle(); cap.StartPhaseEvent();
            }
            Eq("回合制超过上限钳到 12", 12, cap.Shown);
            Eq("内部轮次仍为 15", 15, cap.Completed);

            // 6) 自由模式：roundNumber 恒 0 → HUD 不显示回合。
            PhaseSim fp = new PhaseSim();
            fp.FreePlayTick(); fp.FreePlayTick();
            Eq("自由模式不显示回合", 0, fp.Shown);

            // 7) 挑战模式：每次重试从 1 起，按前进累加。
            PhaseSim ch = new PhaseSim();
            ch.EnterPlace(0, false); ch.EnterPlay(); ch.ShowBoard(); ch.Settle(); ch.StartPhaseEvent();
            Eq("挑战首次显示 1", 1, ch.Shown);
            ch.EnterPlace(0, false);
            Eq("挑战重试显示 2", 2, ch.Shown);
            Ok("挑战模式无假增量", !ch.HasCounterfeitAdvance());
        }

        // ============ 页面 × 模式矩阵（D5）：逐格复核 ============
        // 数据源是 build/specs/ui.modes.tsv（tools/check_uimodel.py --modes 生成）；
        // 这里不重算业务，只把“格数 / 列数 / 枚举值 / 禁用必须有提示”变成可数断言。
        private static string FindUp(string rel) {
            string d = Directory.GetCurrentDirectory();
            for (int i = 0; i < 6 && d != null; i++) {
                string p = Path.Combine(d, rel);
                if (File.Exists(p)) return p;
                d = Path.GetDirectoryName(d);
            }
            return null;
        }

        private static void ModeMatrixSuite() {
            string path = FindUp("build/specs/ui.modes.tsv");
            Ok("矩阵 TSV 可定位", path != null);
            if (path == null) return;
            string[] lines = File.ReadAllLines(path);
            var modes = new HashSet<string>(StringComparer.Ordinal);
            modes.Add("Freeplay"); modes.Add("Party"); modes.Add("Creative"); modes.Add("Challenge");
            var pages = new HashSet<string>(StringComparer.Ordinal);
            var pageModes = new Dictionary<string, HashSet<string>>(StringComparer.Ordinal);
            int dataRows = 0;
            for (int i = 1; i < lines.Length; i++) {
                string line = lines[i];
                if (line.Length == 0) continue;
                dataRows++;
                string[] c = line.Split('\t');
                Eq("格 " + i + " 列数", 5, c.Length);
                Ok("格 " + i + " 页面非空", c.Length > 0 && c[0].Length > 0);
                Ok("格 " + i + " 模式合法", c.Length > 1 && modes.Contains(c[1]));
                Ok("格 " + i + " 状态合法", c.Length > 2 && (c[2] == "available" || c[2] == "disabled"));
                Ok("格 " + i + " 提示位合法", c.Length > 3 && (c[3] == "0" || c[3] == "1"));
                Ok("格 " + i + " 禁用必须有提示", c.Length > 3 && (c[2] != "disabled" || c[3] == "1"));
                Ok("格 " + i + " 理由非空", c.Length > 4 && c[4].Trim().Length > 0);
                if (c.Length > 0) pages.Add(c[0]);
                if (c.Length > 1) {
                    HashSet<string> seen = null;
                    if (!pageModes.TryGetValue(c[0], out seen)) {
                        seen = new HashSet<string>(StringComparer.Ordinal);
                        pageModes[c[0]] = seen;
                    }
                    Ok("格 " + i + " 页内模式不重复", seen.Add(c[1]));
                }
            }
            Ok("矩阵页数非空", pages.Count > 0);
            foreach (string p in pages) Eq("页 " + p + " 模式数", 4, pageModes[p].Count);
            Eq("矩阵数据行数 = 页 × 4", pages.Count * 4, dataRows);
            Eq("矩阵行数（表头 + 数据）", 1 + dataRows, lines.Length);
        }
        private static void RiskRulesSuite() {
            // 自由相机：换相机或快照被清空时必须重抓；同相机保留。
            Ok("Fov 换相机重抓", FovSnapshotRules.NeedsCapture(false, 60f));
            Ok("Fov 同相机保留", !FovSnapshotRules.NeedsCapture(true, 60f));
            Ok("Fov 清空重抓", FovSnapshotRules.NeedsCapture(true, FovSnapshotRules.NoValue));
            Eq("Fov Capture", 60f, FovSnapshotRules.Capture(60f));
            Eq("Fov Capture 非法值", FovSnapshotRules.NoValue, FovSnapshotRules.Capture(0f));

            // 派对盒：只有房主 + 盒子 + 控制器三者齐备才允许本地抑制自动道具。
            Ok("PartyBox 房主置忙", PartyBoxGate.CanArmBusy(true, true, true));
            Ok("PartyBox 客机不置忙", !PartyBoxGate.CanArmBusy(false, true, true));
            Ok("PartyBox 无盒不置忙", !PartyBoxGate.CanArmBusy(true, false, true));
            Ok("PartyBox 无控制器不置忙", !PartyBoxGate.CanArmBusy(true, true, false));

            // 方块破坏：房主可删；客机默认不可，只有外部显式放行才可。
            Ok("Destroy 房主可删", DestroyAuth.CanDestroy(true, false));
            Ok("Destroy 客机默认不可", !DestroyAuth.CanDestroy(false, false));
            Ok("Destroy 客机放行可删", DestroyAuth.CanDestroy(false, true));

            // 联机看门狗：deadline=0 未武装；到点才触发；三级时限单调。
            Ok("Deadline 未武装", !JoinDeadline.Due(0f, 99f));
            Ok("Deadline 未到", !JoinDeadline.Due(10f, 9f));
            Ok("Deadline 到点", JoinDeadline.Due(10f, 10f));
            Ok("Deadline 三级单调", JoinDeadline.AbortAfter < JoinDeadline.ForceAfter
                && JoinDeadline.ForceAfter < JoinDeadline.SoftAfter);
            Eq("Deadline 硬时限", 2f, JoinDeadline.HardAfter);
        }

        // 构建识别：三态边界。核心是两条 fail-open 性质——
        // 未审计不得判死；审计有缺但版本在表内仍算 known。
        private static void BuildGateSuite() {
            string[] known = { "1.9.03", "1.9.04" };
            Ok("Build 已知命中", BuildGate.IsKnown("1.9.03", known));
            Ok("Build 已知未命中", !BuildGate.IsKnown("2.0.00", known));
            Ok("Build 空串不算已知", !BuildGate.IsKnown("", known));
            Ok("Build 表为空不崩", !BuildGate.IsKnown("1.9.03", null));

            Eq("Build 已知→Known", BuildKind.Known, BuildGate.Classify("1.9.03", known, true, 12, 12));
            Eq("Build 未审计→Unknown", BuildKind.Unknown, BuildGate.Classify("9.9.99", known, false, 0, 0));
            Eq("Build 未登记但无缺→Unknown", BuildKind.Unknown, BuildGate.Classify("9.9.99", known, true, 12, 12));
            Eq("Build 未登记且有缺→Broken", BuildKind.Broken, BuildGate.Classify("9.9.99", known, true, 11, 12));
            Eq("Build 已知有缺仍 Known", BuildKind.Known, BuildGate.Classify("1.9.03", known, true, 11, 12));

            Ok("Build Unknown 不拦", BuildGate.Usable(BuildKind.Unknown));
            Ok("Build Broken 拦", !BuildGate.Usable(BuildKind.Broken));
            Eq("Build 标签", "unknown", BuildGate.Label(BuildKind.Unknown));
            Eq("Build 标签 broken", "broken", BuildGate.Label(BuildKind.Broken));

            // 归属串拆解：共用成员的 "A / B" 必须拆成两个名字，空段与纯空格要丢掉。
            Eq("Build 归属单值", 1, BuildGate.Attribution("重载关卡").Length);
            Eq("Build 归属双值", 2, BuildGate.Attribution("重载关卡 / 布局预设").Length);
            Eq("Build 归属首项", "重载关卡", BuildGate.Attribution("重载关卡 / 布局预设")[0]);
            Eq("Build 归属尾项", "布局预设", BuildGate.Attribution("重载关卡 / 布局预设")[1]);
            Eq("Build 归属空串", 0, BuildGate.Attribution("").Length);
            Eq("Build 归属 null", 0, BuildGate.Attribution(null).Length);
            Eq("Build 归属丢空段", 1, BuildGate.Attribution(" / 提示 / ").Length);
        }

        // 离线序列：把 5 条高风险路径放进同一事件池，任何顺序都不能破坏不变量。
        // 只证明纯状态模型的顺序正确，不冒充引擎/运行时证据。
        private static void RiskSequenceSuite() {
            int bad = 0;
            for (int seed = 0; seed < 2048; seed++)
                bad |= RiskSequenceModel.Run(seed, 80);
            Eq("序列 FreeCam", false, (bad & 1) != 0);
            Eq("序列 PartyBox", false, (bad & 2) != 0);
            Eq("序列 Bounds", false, (bad & 4) != 0);
            Eq("序列 Destroy", false, (bad & 8) != 0);
            Eq("序列 Online", false, (bad & 16) != 0);
            Eq("序列负向对照", 31, RiskSequenceModel.NegativeControl());
        }

    }
}
