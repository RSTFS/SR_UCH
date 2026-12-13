// 拆分自 SR.ColorPicker.cs：绘制原语与聚焦判定（D10 单文件 ≤800 行，纯搬移不改逻辑）。
using System;
using System.Collections.Generic;
using System.Globalization;
using BepInEx.Configuration;
using UnityEngine;

namespace SR_UCH.Tweaks {
public partial class SR {
    internal static partial class ColorPicker {
        private static bool IsRgbName(string name) {
            if (name == null) return false;
            for (int i = 0; i < RgbFields.Length; i++) if (RgbFields[i] == name) return true;
            return false;
        }

        private static bool IsRgbFocused() {
            for (int i = 0; i < RgbFields.Length; i++) if (IsFocused(RgbFields[i])) return true;
            return false;
        }

        private static bool IsFocused(string name) {
            try { return !string.IsNullOrEmpty(name) && GUI.GetNameOfFocusedControl() == name; }
            catch { return false; }
        }

        // ------------------------- 绘制原语 -------------------------

        // 1px 描边（白贴图着色），多处共用。
        private static void Ring(Rect r, Color c) {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            DrawFill(new Rect(r.x, r.y, r.width, 1f), c);
            DrawFill(new Rect(r.x, r.yMax - 1f, r.width, 1f), c);
            DrawFill(new Rect(r.x, r.y, 1f, r.height), c);
            DrawFill(new Rect(r.xMax - 1f, r.y, 1f, r.height), c);
        }

        private static void PreviewBox(Rect r, Color c) {
            DrawFill(r, c);
            Ring(r, new Color(0f, 0f, 0f, 0.9f));
            Ring(new Rect(r.x + 1f, r.y + 1f, Mathf.Max(1f, r.width - 2f), Mathf.Max(1f, r.height - 2f)), new Color(1f, 1f, 1f, 0.85f));
        }
    }
}
}