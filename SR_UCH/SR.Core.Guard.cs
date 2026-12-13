// 拆分自 SR.Core.cs：Guard 转发（D10 单文件 ≤800 行，纯搬移不改逻辑）。
using System;
using System.Collections.Generic;
using System.Reflection;
using System.Text;
using BepInEx;
using BepInEx.Bootstrap;
using BepInEx.Configuration;
using HarmonyLib;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace SR_UCH.Tweaks {
public partial class SR {
// 分区：Guard（可观测性：统一带日志的 try / catch 包装）
// 实现在契约层 SRApi.Guard，这里只转发。
        public static class Guard {
            public static void Try(string what, Action action) { SRApi.Guard.Try(what, action); }
            public static T Try<T>(string what, Func<T> action, T fallback) { return SRApi.Guard.Try(what, action, fallback); }
            public static void Log(string what, Exception ex) { SRApi.Guard.Log(what, ex); }
            public static string LastWhat { get { return SRApi.Guard.LastWhat; } }
            public static string LastError { get { return SRApi.Guard.LastError; } }
            public static int WarnCount { get { return SRApi.Guard.WarnCount; } }
        }
}
}