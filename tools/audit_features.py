#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全量功能审查生成器：功能 × 8 维度骨架 + 静态信号。

只做“可自动核对的事实”，结论列留给人工审查：
  · 功能 ↔ 源码文件 ↔ [SrFeature] 声明
  · 入口盘点：RegisterTick / RegisterKey / RegisterPage / HarmonyPatch
  · 模式门控：FeatureAllowed(typeof(X)) 在该功能所有文件里的出现次数
  · 静态信号：无门控、全场景查找、每帧格式化、_orig 还原字段、主机判定缺失
输出：
  build/specs/audit/features.json
  artifacts/feature_audit.md
用法：python tools/audit_features.py [--write]
"""
import io, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = 'build/specs/features.spec.json'
OUT_JSON = 'build/specs/audit/features.json'
OUT_MD = '../artifacts/feature_audit.md'
MODES = ['Freeplay', 'Party', 'Creative', 'Challenge']
STATUSES = ('通过（静态）', '已修复', '已登记')

# 人工复核结论：键 = [SrFeature] 的英文名；fix 仅“已修复”必填。
REVIEW = {
    'BuildingPresets': ('通过（静态）', '导入/导出共用同一解析入口；场景切换使缓存失效；Tick 仅锁自愈；无网络副作用', None),
    'BuildingTools': ('通过（静态）', '补丁仅建造阶段 ReceiveEvent；两个热键先判 GateMaster+Enabled；关闭不残留', None),
    'BuildUnlimiter': ('通过（静态）', '只改 PieceLimit 上限；DismissHook/SceneHook 双路还原；无网络写入', None),
    'Chaos': ('通过（静态）', '仅权威端抽牌并广播；关闭广播 ClearAll；真回合计数；配置每次启动回默认（设计如此）', None),
    'Character': ('通过（静态）', '每房间只挑一次；已有角色不动；仅本地请求；场景复位；失败有日志', None),
    'Chat': ('通过（静态）', '过滤/历史上限均本地；发送前判 GateMaster；关闭清队列', None),
    'DestroyBlocks': ('通过（静态）', '房主权限+房客提示；每帧入口先判 GateMaster/Enabled/FeatureAllowed；场景清候选并注销监听', None),
    'Experiments': ('通过（静态）', '仅页面容器：无状态、无补丁、无网络副作用', None),
    'LevelBoundsUnlock': ('已修复', '关闭时相机控制器只还原 enabled 会让相机无人接管；改为清 isCameraConfigured 并重新启用', 'levelbounds-camera'),
    'FreeCam': ('已修复', '菜单里开启→进局后关闭会丢原 FOV；快照绑定相机、写入前重抓、还原后清绑定', 'freecam-fov'),
    'RemoveUI3': ('通过（静态）', '只动本地 UI 对象；Dismiss/Reset 双路还原；门控逐帧读', None),
    'SplashTools': ('通过（静态）', 'SkipBool 可逆；隐藏画面保留状态机；跳场景补丁不阻断原流程', None),
    'LobbyTools': ('通过（静态）', '仅房主/离线有效；树屋判定；不可用时给提示', None),
    'FreePlayGrid': ('通过（静态）', '补丁只在常显+GateMaster+FeatureAllowed 时生效；关闭走原逻辑', None),
    'SelfState': ('通过（静态）', '四开关均有关键+场景复位；模式门控统一；关闭恢复碰撞/重力', None),
    'FreePlay': ('通过（静态）', '仅三页容器：无状态、无补丁、无网络副作用', None),
    'HUD': ('通过（静态）', '只读游戏状态；关闭淡出；换 GameControl 重置；挑战/派对分支独立', None),
    'AutoPartyItem': ('已修复', '删除未接入的悬停挑选死代码；挑选仍走 NetworkpickedPiece+PiecePicked 同一条链路', 'autopartyitem-deadcode'),
    'PartyBomb': ('已登记', 'P2：全员炸弹集合按“本局累计”语义保留，跨回合不清；换场景/关模组会清，行为未改', None),
    'DropHeldPiece': ('通过（静态）', '仅房主；原生 Command 上行；无方块/光标缺失均有提示', None),
    'LevelPartyBox': ('已修复', '客机按刷新/关闭不再本地抑制自动道具；房主确认后才进入忙碌窗口', 'levelpartybox-busy'),
    'Level': ('通过（静态）', '仅两页容器+重载锁自愈；无独立持久状态', None),
    '通知中心': ('通过（静态）', '关闭清队列；上限 16；3 秒合并；悬停冻结；自建对象关机销毁', None),
    'Online': ('通过（静态）', '看门狗/自动进主菜单有超时；场景复位；仅本地 UI；失败可见', None),
    '品质光芒': ('已修复', '权重缓存改按预制体 ID；空盒/关闭/关机清空，避免实例 ID 复用错档', 'partyglow-cache'),
    'PlayerTracker': ('通过（静态）', '纯本地采样/绘制；关闭清轨迹；场景与关机注销', None),
    'QuickAdjust': ('通过（静态）', '房主判定；原值快照可还原；场景复位；保持逻辑有节流', None),
    '视觉辅助': ('通过（静态）', '纯本地 alpha；CamHog 冲突让位；场景/关机还原；距离与死亡门控', None),
    '配置快照': ('通过（静态）', '只复制配置文本；默认不自动写盘；仅清理本功能前缀的旧快照；无网络/无玩法副作用', None),
}


def rd(p):
    return io.open(p, encoding='utf-8-sig').read().replace('\r\n', '\n')


def feature_meta():
    spec = json.loads(rd(SPEC))
    feats = {f['name']: f for f in spec['features']}
    groups = {}
    for g in spec['groups']:
        for fid in g['feature_ids']:
            groups[fid] = g['id']
    return feats, groups


def sources():
    """扫描 Features/ 与 SR_UCH/，按 [SrFeature] 切段收集 (name, file, 段文本)。"""
    out = []
    for d in ('Features', 'SR_UCH'):
        for f in sorted(os.listdir(d)):
            if not f.endswith('.cs'):
                continue
            text = rd(os.path.join(d, f))
            ms = list(re.finditer(r'\[SrFeature\("([^"]+)",\s*"([^"]+)"', text))
            for i, m in enumerate(ms):
                end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
                out.append((m.group(1), m.group(2), os.path.join(d, f).replace('\\', '/'), text[m.start():end]))
    return out


def modes_of(mask):
    if mask in ('all', '', None):
        return MODES[:]
    found = [m for m in MODES if ('ModeMask.' + m) in mask]
    return found or MODES[:]


def count_entry(text, api):
    return len(re.findall(r'SRApi\.' + api + r'\s*\(', text))


def static_flags(text, mask, feat):
    flags = []
    gate = len(re.findall(r'FeatureAllowed\(\s*typeof\(\s*' + re.escape(feat) + r'\s*\)', text))
    if mask != 'all' and gate == 0:
        flags.append('无模式门控')
    if 'Camera.main' in text and 'Camera.main' not in [l for l in text.splitlines() if '_cam' in l or 'cache' in l.lower()]:
        flags.append('Camera.main')
    if re.search(r'\.ToString\(\s*"', text) and 'string.Format' in text:
        flags.append('格式化热点待核')
    if re.search(r'FindObjectsOfType|FindObjectOfType', text):
        flags.append('全场景查找')
    if 'IsHost' not in text and ('Host' in text or '联机' in text):
        flags.append('主机判定未见')
    if re.search(r'(?m)^\s*private\s+static\s+\w+\s+_\w*[Oo]rig', text):
        flags.append('含原值还原字段')
    return flags, gate


def main():
    feats, groups = feature_meta()
    src = sources()
    rows = []
    by_name = {}
    for sid, name, path, text in src:
        f = feats.get(name)
        if not f:
            continue
        mask = f.get('modes', 'all')
        flags, gate = static_flags(text, mask, name)
        review = REVIEW.get(name, ('待人工复核', '', None))
        if review[0] not in STATUSES and review[0] != '待人工复核':
            raise SystemExit('REVIEW 状态非法: %s -> %s' % (name, review[0]))
        row = {
            'id': sid, 'name': name, 'group': groups.get(f['id'], ''),
            'file': path, 'modes': modes_of(mask),
            'ticks': count_entry(text, 'RegisterTick'),
            'keys': count_entry(text, 'RegisterKey'),
            'pages': count_entry(text, 'RegisterPage'),
            'patches': len(re.findall(r'\[(?:HarmonyLib\.)?HarmonyPatch', text)),
            'gate_calls': gate, 'flags': flags,
            'status': review[0], 'note': review[1],
            'fix': review[2],
            'conclusion': review[0],
        }
        if name in by_name:              # 同一功能跨多文件：合并
            old = by_name[name]
            for k in ('ticks', 'keys', 'pages', 'patches', 'gate_calls'):
                old[k] += row[k]
            old['flags'] += [x for x in flags if x not in old['flags']]
            old['file'] += ' + ' + path
        else:
            by_name[name] = row
            rows.append(row)
    missing = [n for n in feats if n not in by_name]
    counts = {st: sum(1 for r in rows if r['status'] == st) for st in STATUSES}
    data = {'schema': 'sr.audit.features/1', 'feature_count': len(rows),
            'expected': len(feats), 'missing': missing, 'status_counts': counts,
            'pending': sum(1 for r in rows if r['status'] == '待人工复核'),
            'rows': rows}
    body = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    if '--write' in sys.argv:
        os.makedirs('build/specs/audit', exist_ok=True)
        io.open(OUT_JSON, 'wb').write(body.encode('utf-8'))
        lines = ['# 全量功能逻辑审查表', '',
                 '## 范围与方法', '',
                 '覆盖 %d 组 / %d 个功能。每条按 8 个维度核对：开关可逆、模式门控、状态机、幂等、场景生命周期、主机/客机、失效可见、性能。' % (len(set(groups.values())), len(feats)),
                 '结论分三档：`通过（静态）` = 源码核对未见 P0/P1；`已修复` = 本轮修掉 P1 并由 `AUDIT-001` 锁契约；`已登记` = P2，只记录不改行为。',
                 '', '生成：`python tools/audit_features.py --write`；结论齐备后由 `AUDIT-001` 校验。',
                 '', '## 结论总表', '',
                 '结论：%s。' % ' / '.join('%s %d' % (st, counts[st]) for st in STATUSES),
                 '', '| 功能 | 组 | 源码 | 模式 | Tick/键/页/补丁 | 门控 | 结论 | 复核要点 |',
                 '|---|---|---|---|---|---|---|---|']
        for r in rows:
            lines.append('| %s | %s | `%s` | %s | %d/%d/%d/%d | %d | %s | %s |' % (
                r['name'], r['group'], r['file'], '/'.join(r['modes']),
                r['ticks'], r['keys'], r['pages'], r['patches'], r['gate_calls'],
                r['status'], r['note']))
        lines += ['', '共 %d / %d 个功能；缺 %s；待复核 %d。' % (
            len(rows), len(feats), missing or '无', data['pending']),
            '', '## 本轮修复（均有可失败断言）', '',
            '| fix | 功能 | 问题 | 修复 | 断言 |',
            '|---|---|---|---|---|',
            '| `freecam-fov` | FreeCam | 菜单里开启→进局后关闭，原 FOV 已被菜单分支清空，局内永远还原不回 | 快照绑定具体相机；首次写入前重抓；还原后清绑定 | `AUDIT-001` 检查 `_fovCam` 与写入前重抓 |',
            '| `levelbounds-camera` | LevelBoundsUnlock | 关闭时只按旧 `enabled` 还原，`FixCameraToBoundaries` 保持 `isCameraConfigured` 且不再接管 | 清 `isCameraConfigured` 并确保组件启用，与 `SuppressFixCamera(false)` 同语义 | `AUDIT-001` 检查 `isCameraConfigured = false` |',
            '| `autopartyitem-deadcode` | AutoPartyItem | 悬停挑选链路未接入 Tick，约 90 行死代码且注释误导 | 整段删除，保留已验证的 `NetworkpickedPiece + PiecePicked` 链路 | `AUDIT-001` 禁止 `TickHoverPick`/`StartPickCoroutine` 回归 |',
            '| `levelpartybox-busy` | LevelPartyBox | 客机按刷新/关闭会先写 `BoxBusyUntil`，本地无动作却抑制自动道具 1.2s | 先判 `CanDoHost`，房主确认后才开忙碌窗口 | `AUDIT-001` 检查 `BoxBusyUntil` 在 `CanDoHost` 之后 |',
            '| `partyglow-cache` | 品质光芒 | 权重缓存按道具实例 ID，实例销毁复用可能错档 | 改按 `placeablePrefab` 实例键；空盒/关闭/关机清空 | `AUDIT-001` 检查预制体键与空盒清理 |',
            '', '## P2 登记（不改行为）', '',
            '- `PartyBomb`：`_bombSent` 按“本局累计”语义保留，跨回合不清；换场景 / 关模组会清。',
            '', '## 实机回归', '',
            'R1–R8 当前 `BLOCKED`（主桌面控制授权失败/被取消，未启动游戏；R6–R8 为新增取证用例），详见 `runtime_regression.md`；未把未执行写成 PASS。',
            '', '## 复核命令', '',
            '```',
            'cd D:\\RS_TFS\\CC; .\\build.ps1 -Verify',
            'cd SR_UCH; python tools\\uch.py verify --strict',
            'cd SR_UCH\\tests; dotnet run --project SR_UCH.Pure.Tests.csproj',
            '```',
            '']
        io.open(OUT_MD, 'wb').write('\n'.join(lines).encode('utf-8'))
        print('[audit] %d 行 → %s / %s（缺 %s；待复核 %d）' % (
            len(rows), OUT_MD, OUT_JSON, missing or '无', data['pending']))
        return 0 if not missing and data['pending'] == 0 else 1
    print(body)
    return 0


if __name__ == '__main__':
    sys.exit(main())
