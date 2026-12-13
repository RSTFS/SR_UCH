// 联机回家看门狗的纯规则：三级时限保持单调，deadline=0 表示未武装。
namespace SR_UCH.Pure {
    internal static class JoinDeadline {
        internal const float AbortAfter = 1.5f;   // 放出被等待的遮罩
        internal const float ForceAfter = 4.0f;   // 自行收尾 + 强制加载主界面
        internal const float SoftAfter = 8.0f;    // 房主解散后的软兜底
        internal const float HardAfter = 2.0f;    // 强制加载后再硬切场景

        internal static bool Due(float deadline, float now) {
            return deadline > 0f && now >= deadline;
        }
    }
}
