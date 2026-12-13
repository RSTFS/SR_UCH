// 拆分自 SR.Settings.cs：下拉框/控件状态字段（D10 单文件 ≤800 行，纯搬移不改逻辑）。
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Reflection;
using BepInEx;
using BepInEx.Bootstrap;
using BepInEx.Configuration;
using UnityEngine;

namespace SR_UCH.Tweaks {
public partial class SR {
        // 下拉框（全 mod 唯一实现）：按钮与列表同一纵向组；展开当帧不绘制列表（无 Layout 记录）。
    internal static readonly Dictionary<ConfigEntryBase, int> _comboSkipFrame = new Dictionary<ConfigEntryBase, int>();

    internal static readonly Dictionary<ConfigEntryBase, int> _comboScroll = new Dictionary<ConfigEntryBase, int>();
        // 编辑框自身提交配置的帧号（该帧不清 _editText，避免吃掉小数点）
    internal static int _editSelfFrame = -1;
    internal static int EditSelfFrame { get { return _editSelfFrame; } set { _editSelfFrame = value; } }
        // 点外面关闭：不靠坐标，MouseDown 帧无下拉框认领则帧尾全部收起。
        internal static int _comboSeenFrame = -1;
        internal static int ComboSeenFrame { get { return _comboSeenFrame; } set { _comboSeenFrame = value; } }



        // 滚轮所有权与 hover 裁决：一帧内只有第一个判定通过的控件算 hovered；滚动容器先于控件提交，故读上一帧。
        //控件高度（设计像素）：0 = 默认 26；功能可覆盖自己页面的控件高度
        public static float ControlHeight;
        //内容区原点偏移，供事件坐标与内容坐标换算
        internal static Vector2 AreaOffset;
        internal static bool WheelShieldHit;








        // 本帧内 ComboBox 的调用序号（每帧第一趟从 0 开始）。
    internal static int _comboSeqFrame = -1;
    internal static int ComboSeqFrame { get { return _comboSeqFrame; } set { _comboSeqFrame = value; } }
    internal static int _comboSeq ;
    internal static int ComboSeq { get { return _comboSeq; } set { _comboSeq = value; } }
}
}