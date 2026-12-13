// 方块破坏权限的纯规则：房主/本地控制可删；房客仅当外部显式放行才可删。
namespace SR_UCH.Pure {
    internal static class DestroyAuth {
        internal static bool CanDestroy(bool canControlLocally, bool allowClients) {
            return canControlLocally || allowClients;
        }
    }
}
