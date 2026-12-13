// 高风险功能的离线事件序列模型：不引用 Unity，只验证“开关 / 场景 / 主客机 / 时限”的顺序不变量。
namespace SR_UCH.Pure {
    internal enum RiskEvent {
        FreeCamToggle = 0,
        FreeCamCameraChanged,
        FreeCamReset,
        PartyBoxRefresh,
        PartyBoxClose,
        PartyBoxAdvance,
        PartyBoxSetClient,
        PartyBoxSetHost,
        BoundsToggle,
        BoundsRestore,
        BoundsSceneReset,
        DestroySetHost,
        DestroySetClient,
        DestroyAllow,
        DestroyDeny,
        DestroyAttempt,
        OnlineJoin,
        OnlineTick,
        OnlineReset,
        Count
    }

    internal sealed class RiskSequenceModel {
        internal const float BaseFov = 60f;
        internal const float DesiredFov = 30f;
        internal const float PartyBusySeconds = 1.2f;
        internal const float OnlineStepSeconds = 0.25f;

        // 自由相机：快照只对当前相机有效；关闭后必须回到 BaseFov 并清空快照。
        internal float CameraFov = BaseFov;
        internal float SavedFov = FovSnapshotRules.NoValue;
        internal bool FreeCamOn;

        // 派对盒：客机永远不写本地忙碌窗口。
        internal bool PartyHost = true;
        internal float PartyNow;
        internal float PartyBusyUntil;

        // 关卡边界：关闭时相机必须交回，且 FixCamera 重新启用。
        internal bool BoundsOn;
        internal bool BoundsConfigured;
        internal bool BoundsFixEnabled = true;

        // 方块破坏：只有本地控制或显式放行才能增加销毁计数。
        internal bool LocalControl = true;
        internal bool AllowClients;
        internal int Destroyed;
        internal int DeniedAttempts;
        internal bool EverAllowed;

        // 联机：deadline=0 表示未武装；阶段只向前，不回头。
        internal bool OnlineArmed;
        internal int OnlinePhase;      // 0 idle / 1 wait / 2 abort / 3 force / 4 soft
        internal float OnlineNow;
        internal float OnlineDeadline;

        internal static int Run(int seed, int steps) {
            var model = new RiskSequenceModel();
            var rng = new System.Random(seed);
            int bad = 0;
            for (int i = 0; i < steps; i++) {
                model.Step((RiskEvent)rng.Next((int)RiskEvent.Count));
                if (!model.FreeCamOk()) bad |= 1;
                if (!model.PartyBoxOk()) bad |= 2;
                if (!model.BoundsOk()) bad |= 4;
                if (!model.DestroyOk()) bad |= 8;
                if (!model.OnlineOk()) bad |= 16;
            }
            return bad;
        }

        // 负向对照：人为构造 5 种坏状态，证明每个不变量都能真的报错，而不是恒真。
        internal static int NegativeControl() {
            int bad = 0;
            var f = new RiskSequenceModel { FreeCamOn = true, SavedFov = FovSnapshotRules.NoValue, CameraFov = BaseFov };
            if (!f.FreeCamOk()) bad |= 1;
            var p = new RiskSequenceModel { PartyHost = false, PartyBusyUntil = 1f };
            if (!p.PartyBoxOk()) bad |= 2;
            var b = new RiskSequenceModel { BoundsOn = false, BoundsConfigured = true, BoundsFixEnabled = true };
            if (!b.BoundsOk()) bad |= 4;
            var d = new RiskSequenceModel { Destroyed = 1, EverAllowed = false };
            if (!d.DestroyOk()) bad |= 8;
            var o = new RiskSequenceModel { OnlineArmed = false, OnlinePhase = 1, OnlineDeadline = 1f };
            if (!o.OnlineOk()) bad |= 16;
            return bad;
        }

        internal void Step(RiskEvent e) {
            switch (e) {
                case RiskEvent.FreeCamToggle:
                    if (FreeCamOn) {
                        CameraFov = SavedFov > 0f ? SavedFov : BaseFov;
                        SavedFov = FovSnapshotRules.NoValue;
                        FreeCamOn = false;
                    } else {
                        if (FovSnapshotRules.NeedsCapture(true, SavedFov))
                            SavedFov = FovSnapshotRules.Capture(CameraFov);
                        FreeCamOn = true;
                        CameraFov = DesiredFov;
                    }
                    break;
                case RiskEvent.FreeCamCameraChanged:
                    CameraFov = BaseFov;
                    if (FreeCamOn) {
                        SavedFov = FovSnapshotRules.Capture(CameraFov);
                        CameraFov = DesiredFov;
                    } else {
                        SavedFov = FovSnapshotRules.NoValue;
                    }
                    break;
                case RiskEvent.FreeCamReset:
                    CameraFov = BaseFov;
                    SavedFov = FovSnapshotRules.NoValue;
                    FreeCamOn = false;
                    break;

                case RiskEvent.PartyBoxRefresh:
                    if (PartyBoxGate.CanArmBusy(PartyHost, true, true))
                        PartyBusyUntil = PartyNow + PartyBusySeconds;
                    break;
                case RiskEvent.PartyBoxClose:
                    PartyBusyUntil = 0f;
                    break;
                case RiskEvent.PartyBoxAdvance:
                    PartyNow += OnlineStepSeconds;
                    if (PartyBusyUntil > 0f && PartyNow >= PartyBusyUntil) PartyBusyUntil = 0f;
                    break;
                case RiskEvent.PartyBoxSetClient:
                    PartyHost = false;
                    PartyBusyUntil = 0f;
                    break;
                case RiskEvent.PartyBoxSetHost:
                    PartyHost = true;
                    break;

                case RiskEvent.BoundsToggle:
                    if (BoundsOn) {
                        BoundsOn = false;
                        BoundsConfigured = false;
                        BoundsFixEnabled = true;
                    } else {
                        BoundsOn = true;
                        BoundsConfigured = true;
                        BoundsFixEnabled = false;
                    }
                    break;
                case RiskEvent.BoundsRestore:
                case RiskEvent.BoundsSceneReset:
                    BoundsOn = false;
                    BoundsConfigured = false;
                    BoundsFixEnabled = true;
                    break;

                case RiskEvent.DestroySetHost:
                    LocalControl = true;
                    break;
                case RiskEvent.DestroySetClient:
                    LocalControl = false;
                    break;
                case RiskEvent.DestroyAllow:
                    AllowClients = true;
                    break;
                case RiskEvent.DestroyDeny:
                    AllowClients = false;
                    break;
                case RiskEvent.DestroyAttempt:
                    if (DestroyAuth.CanDestroy(LocalControl, AllowClients)) {
                        Destroyed++;
                        EverAllowed = true;
                    } else {
                        DeniedAttempts++;
                    }
                    break;

                case RiskEvent.OnlineJoin:
                    OnlineArmed = true;
                    OnlinePhase = 1;
                    OnlineDeadline = OnlineNow + JoinDeadline.AbortAfter;
                    break;
                case RiskEvent.OnlineTick:
                    OnlineNow += OnlineStepSeconds;
                    if (!OnlineArmed) break;
                    if (OnlinePhase == 1 && JoinDeadline.Due(OnlineDeadline, OnlineNow)) {
                        OnlinePhase = 2;
                        OnlineDeadline = OnlineNow + JoinDeadline.HardAfter;
                    } else if (OnlinePhase == 2 && JoinDeadline.Due(OnlineDeadline, OnlineNow)) {
                        OnlinePhase = 3;
                        OnlineDeadline = OnlineNow + JoinDeadline.ForceAfter;
                    } else if (OnlinePhase == 3 && JoinDeadline.Due(OnlineDeadline, OnlineNow)) {
                        OnlinePhase = 4;
                        OnlineDeadline = OnlineNow + JoinDeadline.SoftAfter;
                    }
                    break;
                case RiskEvent.OnlineReset:
                    OnlineArmed = false;
                    OnlinePhase = 0;
                    OnlineDeadline = 0f;
                    break;
            }
        }

        internal bool FreeCamOk() {
            if (FreeCamOn)
                return SavedFov > 0f && Nearly(SavedFov, BaseFov) && Nearly(CameraFov, DesiredFov);
            return SavedFov == FovSnapshotRules.NoValue && Nearly(CameraFov, BaseFov);
        }

        internal bool PartyBoxOk() {
            return PartyHost || PartyBusyUntil <= 0f;
        }

        internal bool BoundsOk() {
            return BoundsOn
                ? BoundsConfigured && !BoundsFixEnabled
                : !BoundsConfigured && BoundsFixEnabled;
        }

        internal bool DestroyOk() {
            // 销毁计数只能来自曾经获准的尝试；被拒绝的尝试单独计数，不能混入销毁。
            return Destroyed == 0 || EverAllowed;
        }

        internal bool OnlineOk() {
            if (!OnlineArmed) return OnlinePhase == 0 && OnlineDeadline == 0f;
            return OnlineDeadline > 0f && OnlinePhase >= 1 && OnlinePhase <= 4;
        }

        private static bool Nearly(float a, float b) {
            return System.Math.Abs(a - b) < 0.01f;
        }
    }
}
