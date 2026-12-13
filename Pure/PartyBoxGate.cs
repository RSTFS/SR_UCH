// 派对盒忙碌窗口的纯规则：先确认房主与目标都存在，才允许本地抑制自动道具。
namespace SR_UCH.Pure {
    internal static class PartyBoxGate {
        internal static bool CanArmBusy(bool canHost, bool hasBox, bool hasController) {
            return canHost && hasBox && hasController;
        }
    }
}
