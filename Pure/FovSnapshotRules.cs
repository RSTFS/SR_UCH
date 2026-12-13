// 自由相机 FOV 快照的纯规则：不引用 Unity，便于表驱动测试。
namespace SR_UCH.Pure {
    internal static class FovSnapshotRules {
        internal const float NoValue = -1f;

        // 换了相机，或快照已被还原逻辑清空，就必须在写入前重新抓取。
        internal static bool NeedsCapture(bool sameCamera, float saved) {
            return !sameCamera || saved <= 0f;
        }

        internal static float Capture(float current) {
            return current > 0f ? current : NoValue;
        }
    }
}
