// 构建识别：把"当前这个游戏构建有没有被适配过"算成一个可断言的三态。
// 只产出判定，不自己动手拦截——拦不拦由调用方（SR.Gate / 自检页 / 日志）决定。
namespace SR_UCH.Pure {
    internal enum BuildKind {
        Known = 0,    // 版本在适配表内
        Unknown = 1,  // 版本未登记，但成员一个不少（或审计还没跑）：照常运行，只在日志标出来
        Broken = 2    // 版本未登记且成员有缺：对应功能自己会降级，别当成正常构建
    }

    internal static class BuildGate {
        // 版本串必须整串相等才算命中："1.9.03" 与 "1.9.3" 不是同一个构建。
        internal static bool IsKnown(string build, string[] known) {
            if (string.IsNullOrEmpty(build) || known == null) return false;
            for (int i = 0; i < known.Length; i++) {
                if (!string.IsNullOrEmpty(known[i]) && string.Equals(known[i], build, System.StringComparison.Ordinal))
                    return true;
            }
            return false;
        }

        // auditReady=false 时一律 Unknown（fail-open）：启动早期还没跑反射审计，
        // 此时判 Broken 会把正常构建冤枉成坏的。
        internal static BuildKind Classify(string build, string[] known, bool auditReady, int refOk, int refTotal) {
            if (IsKnown(build, known)) return BuildKind.Known;
            if (!auditReady) return BuildKind.Unknown;
            if (refTotal > 0 && refOk < refTotal) return BuildKind.Broken;
            return BuildKind.Unknown;
        }

        // 只有 Broken 才表示"别当正常构建用"；Unknown 不拦。
        internal static bool Usable(BuildKind kind) { return kind != BuildKind.Broken; }

        // 归属串拆解："重载关卡 / 布局预设" → 两个名字。RefOverride 里多个功能共用
        // 同一反射成员时就是这么拼的，拆不开就没法按功能归属。
        internal static string[] Attribution(string attr) {
            if (string.IsNullOrEmpty(attr)) return new string[0];
            string[] raw = attr.Split('/');
            int n = 0;
            string[] tmp = new string[raw.Length];
            for (int i = 0; i < raw.Length; i++) {
                string t = raw[i].Trim();
                if (t.Length > 0) tmp[n++] = t;
            }
            if (n == raw.Length) return tmp;
            string[] outp = new string[n];
            for (int i = 0; i < n; i++) outp[i] = tmp[i];
            return outp;
        }

        // 日志与页面共用的短标签，保持全小写、无空格，方便 grep。
        internal static string Label(BuildKind kind) {
            if (kind == BuildKind.Known) return "known";
            if (kind == BuildKind.Broken) return "broken";
            return "unknown";
        }
    }
}
