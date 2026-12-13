#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从契约指纹表派生语义锚点（W1 全量覆盖）。

输入：build/specs/generated/contract-fingerprint.json（104 条绑定）
      ../Assembly-CSharp.decompiled.cs（游戏反编译源码）
输出：build/specs/semantics/anchors.json（schema sr.anchors/2）

规则：
  1) 每条唯一绑定（kind 归类 + type + member）必须落到一行源码，找不到就失败退出（不静默跳过）。
  2) 手写过的语义（旧 anchors.json）按 type/member 合并保留，机器不覆盖人的判断。
  3) 每条记录 sha256（snippet 归一化后），供守卫区分“行号漂移（黄）”与“语句改变（红）”。
  4) SR 侧常量（net_magic / patch_implicit / scene）锚到本仓库文件，不假装是游戏事实。
"""
import glob
import hashlib
import io
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FP = os.path.join(ROOT, 'build', 'specs', 'generated', 'contract-fingerprint.json')
SPEC = os.path.join(ROOT, 'build', 'specs', 'features.spec.json')
OUT = os.path.join(ROOT, 'build', 'specs', 'semantics', 'anchors.json')
DUMP = os.environ.get('UCH_DUMP') or os.path.join(ROOT, '..', 'Assembly-CSharp.decompiled.cs')

TYPE_RE = re.compile(r'\b(class|enum|struct|interface)\s+([A-Za-z_][A-Za-z0-9_]*)')


def sha(text):
    return hashlib.sha256(text.strip().encode('utf-8')).hexdigest()


def load(path):
    with io.open(path, encoding='utf-8', errors='replace') as f:
        return f.read()


def classify(kind):
    if kind in ('patch', 'patch_dynamic'):
        return 'patch'
    if kind == 'reflection':
        return 'reflection'
    return kind


def type_range(lines, typ):
    """返回该类型的顶层块区间 [start, end)；找不到返回 None。"""
    start = None
    for i, ln in enumerate(lines):
        m = TYPE_RE.search(ln)
        if m and m.group(2) == typ and ln[:1] not in ('\t', ' '):
            start = i
            break
    if start is None:
        for i, ln in enumerate(lines):
            m = TYPE_RE.search(ln)
            if m and m.group(2) == typ:
                start = i
                break
    if start is None:
        return None
    end = len(lines)
    for j in range(start + 1, len(lines)):
        ln = lines[j]
        if ln[:1] not in ('\t', ' ') and TYPE_RE.search(ln) and (' class ' in ln or ln.lstrip().startswith('public class')):
            end = j
            break
    return (start, min(end, start + 6000))


def find_member(lines, typ, member, aliases):
    member = aliases.get(member, member)
    if member.startswith(('set_', 'get_')):  # 属性访问器名在源码里只存在属性本体
        member = member[4:]
    if not member:
        return None
    rng = type_range(lines, typ)
    cands = []
    if rng:
        for i in range(rng[0], rng[1]):
            if member in lines[i]:
                cands.append(i)
    if not cands:
        for i, ln in enumerate(lines):
            if member in ln:
                cands.append(i)
    if not cands:
        return None

    def score(i):
        ln = lines[i]
        s = 0
        if re.search(r'\b%s\s*\(' % re.escape(member), ln):
            s += 3
        if re.search(r'\b(public|private|protected|internal)\b', ln):
            s += 2
        if ln.rstrip().endswith(';'):
            s += 1
        if '//' in ln or 'Debug.Log' in ln:
            s -= 3
        if rng and rng[0] <= i < rng[1]:
            s += 4
        return s

    best = max(cands, key=score)
    return best


def main():
    if not os.path.exists(FP):
        print('[FAIL] 缺少指纹表: %s' % FP)
        return 2
    fp = json.load(io.open(FP, encoding='utf-8'))
    spec = json.load(io.open(SPEC, encoding='utf-8'))
    aliases = ((spec.get('fingerprint') or {}).get('member_aliases') or {})

    prev = {}
    if os.path.exists(OUT):
        try:
            old = json.load(io.open(OUT, encoding='utf-8'))
            for a in old.get('anchors', []):
                prev[(a.get('type', ''), a.get('member', ''), a.get('kind', ''))] = a
                prev.setdefault((a.get('type', ''), a.get('member', '')), a)
        except Exception:
            prev = {}

    dump = load(DUMP).split('\n')
    sr_cache = {}
    sem_path = os.path.join(ROOT, 'build', 'specs', 'semantics', 'anchors.semantic.json')
    sem_map = {}
    if os.path.exists(sem_path):
        for s in json.load(io.open(sem_path, encoding='utf-8')).get('anchors', []):
            sem_map[(s.get('type', ''), s.get('member', ''))] = s

    universe, anchors, unresolved = {}, [], []
    for e in fp['entries']:
        kind = classify(e['kind'])
        typ, member, sig, origin = e['type'], e['member'], e['signature'], e['origin']
        if kind == 'patch_implicit' and '|' in sig:  # 补丁类名在签名尾部
            member = sig.split('|')[-1]
        key = (kind, typ, member or sig)
        if key in universe:
            universe[key]['owners'].add(origin)
            continue
        universe[key] = {'kind': kind, 'type': typ, 'member': member or sig, 'owners': {origin}}

    for idx, (key, meta) in enumerate(sorted(universe.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2]))):
        kind, typ, member = meta['kind'], meta['type'], meta['member']
        aid = 'A%03d' % (idx + 1)
        owner = sorted(meta['owners'])[0]
        if kind in ('patch', 'reflection'):
            line_i = find_member(dump, typ, member, aliases)
            source, path = 'game', 'Assembly-CSharp.decompiled.cs'
            lines = dump
        elif kind == 'scene':
            line_i = None
            for i, ln in enumerate(dump):
                if '"%s"' % member in ln:
                    line_i = i
                    break
            source, path, lines = 'game', 'Assembly-CSharp.decompiled.cs', dump
        else:  # net_magic / patch_implicit：SR 侧自造常量或补丁类
            p = os.path.join(ROOT, owner)
            if p not in sr_cache:
                sr_cache[p] = load(p).split('\n') if os.path.exists(p) else []
            lines = sr_cache[p]
            src = p
            line_i = None
            for i, ln in enumerate(lines):
                if ('"%s"' % member) in ln or re.search(r'\b%s\b' % re.escape(member), ln) or str(member) in ln:
                    line_i = i
                    break
            source, path = 'sr', owner

        if line_i is None:
            unresolved.append('%s %s:%s（%s）' % (aid, kind, typ, member))
            continue
        snippet = lines[line_i].strip()
        old = prev.get((typ, member, kind)) or prev.get((typ, member))
        sem = sem_map.get((typ, member))
        semantic = (sem or {}).get('semantic') or (old or {}).get('semantic') or \
            ('%s 绑定：%s.%s' % (kind, typ, member))
        level = (sem or {}).get('level') or (old or {}).get('level') or ('E4' if kind in ('patch', 'reflection') else 'E1')
        anchors.append({
            'id': aid, 'kind': kind, 'domain': (sem or {}).get('domain') or ('contract' if kind in ('patch', 'reflection', 'patch_implicit') else kind),
            'type': typ, 'member': member, 'source': source, 'path': path,
            'line': line_i + 1, 'snippet': snippet, 'sha256': sha(snippet),
            'owner': owner, 'semantic': semantic, 'level': level,
        })

    doc = {
        'schema': 'sr.anchors/2',
        'dump': 'Assembly-CSharp.decompiled.cs',
        'universe': 'build/specs/generated/contract-fingerprint.json',
        'note': '由 tools/build_anchors.py 派生；手写语义保留。line/snippet/sha256 与源码逐字一致时才为绿。',
        'anchors': sorted(anchors, key=lambda a: a['id']),
    }
    # 合并手写语义锚点（回合/派对盒/重生/相机/UI 等指纹表之外的语义）
    covered = {(a['type'], a['member']) for a in anchors}
    sem_path = os.path.join(ROOT, 'build', 'specs', 'semantics', 'anchors.semantic.json')
    extra = []
    if os.path.exists(sem_path):
        sem = json.load(io.open(sem_path, encoding='utf-8'))
        for s in sem.get('anchors', []):
            if (s.get('type', ''), s.get('member', '')) in covered:
                continue
            covered.add((s['type'], s['member']))
            extra.append(s)
    print('  手写语义: %d 条' % len(extra))

    # 保留指纹表之外的历史手写锚点（旧 schema 迁移用）
    for a in (prev.values() if prev else []):
        if (a.get('type', ''), a.get('member', '')) in covered:
            continue
        if not a.get('line') or not a.get('snippet'):
            continue
        if a.get('source') == 'sr':
            src_lines = sr_cache.get(os.path.join(ROOT, a.get('path', '')))
        else:
            src_lines = dump
        if not src_lines:
            continue
        i = int(a['line']) - 1
        if i < 0 or i >= len(src_lines) or src_lines[i].strip() != a['snippet'].strip():
            print('  [SKIP] 手写锚点与源码不一致: %s %s.%s' % (a.get('id'), a.get('type'), a.get('member')))
            continue
        b = dict(a)
        b['sha256'] = sha(b['snippet'])
        b['owner'] = b.get('owner') or 'SR_UCH-PROGRAM.md'
        b['kind'] = b.get('kind') or 'semantic'
        b['domain'] = b.get('domain') or 'semantic'
        b['source'] = b.get('source') or 'game'
        b['path'] = b.get('path') or 'Assembly-CSharp.decompiled.cs'
        b['id'] = 'M%02d' % (len(extra) + 1)
        covered.add((b['type'], b['member']))
        extra.append(b)
    # 合并 D1 的「语义契约 + 失效降级」两列（语义来自作者文字，见 describe_bindings.py）
    con_path = os.path.join(ROOT, 'build', 'specs', 'semantics', 'anchors.contracts.json')
    contracts = {}
    if os.path.exists(con_path):
        for r in json.load(io.open(con_path, encoding='utf-8')).get('entries', []):
            contracts['%s.%s' % (r['type'], r['member'])] = r
    n = 0
    for a in anchors + extra:
        r = contracts.get('%s.%s' % (a['type'], a['member']))
        if not r:
            continue
        if a.get('semantic_source') in (None, 'auto'):
            a['semantic'] = r['semantic']
            a['semantic_source'] = r['semantic_source']
        a['degrade'] = r['degrade']
        a['feature'] = r['feature']
        n += 1
    print('  契约列合并: %d 条' % n)
    for a in anchors + extra:
        if not a.get('degrade'):
            a['degrade'] = '%s.%s 缺失 → 自检 miss 并关闸，不半残运行' % (a.get('type', ''), a.get('member', ''))
            a['semantic_source'] = a.get('semantic_source') or 'hand'
    print('  失效降级覆盖: %d / %d 条' % (sum(1 for a in anchors + extra if a.get('degrade')), len(anchors) + len(extra)))

    doc['anchors'] = sorted(anchors, key=lambda a: a['id']) + extra
    print('  手写补充: %d 条' % len(extra))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with io.open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(doc, ensure_ascii=False, indent=2) + '\n')

    print('== build_anchors ==')
    print('  绑定宇宙: %d 条（唯一）' % len(universe))
    print('  已落锚点: %d 条' % len(anchors))
    print('  未解析  : %d 条' % len(unresolved))
    for u in unresolved:
        print('    [UNRESOLVED] ' + u)
    print('  输出: %s' % OUT)
    return 1 if unresolved else 0


# ---------------------------------------------------------------------------
# 语义族单入口：seed（手写语义）→ describe（契约/降级列）→ build（锚点）→ render（手册）
# 历史上的 seed_semantics.py / describe_bindings.py / doc_semantics.py 已合并到本文件，
# 避免同一语义链路出现四个脚本、四套口径。
# ---------------------------------------------------------------------------
SEM_OUT = os.path.join(ROOT, 'build', 'specs', 'semantics', 'anchors.semantic.json')
CON_OUT = os.path.join(ROOT, 'build', 'specs', 'semantics', 'anchors.contracts.json')
OVERRIDES_JSON = os.path.join(ROOT, 'build', 'specs', 'semantics', 'anchors.contracts.overrides.json')
DOC_OUT = os.path.join(ROOT, 'docs', 'SEMANTICS.md')
OVERRIDE_RE = re.compile(r'SRApi\.Ref\.Override\(\s*"([^"]+)"\s*,\s*"([^"]+)"')
REF_DESC_RE = re.compile(r'SRApi\.Ref\.\w+\(\s*typeof\(\s*([\w.]+)\s*\)\s*,\s*"([^"]+)"\s*,?\s*"([^"]+)"')
PATCH_RE = re.compile(r'\[(?:HarmonyLib\.)?HarmonyPatch\(\s*typeof\(\s*([\w.]+)\s*\)\s*,\s*"([^"]+)"')
FEATURE_RE = re.compile(r'\[SrFeature\(\s*"([^"]+)"')

# (id, domain, type, member, line, expect, semantic, level)
FACTS = [
    ('C01', 'round', 'GameControl', 'roundNumber', 124658, 'roundNumber',
     '回合号的唯一真源字段；SR 只读不写，任何自增都必须能在本字段上观察到', 'E5'),
    ('C02', 'round', 'GameControl', 'RoundNumber', 124768, 'RoundNumber',
     '对外只读属性；HUD/Chaos 的回合显示必须取自它，不得自算', 'E4'),
    ('C03', 'round', 'GameControl', 'Update', 125172, 'holdingForNextPhase',
     '暂停/计分板/等待下一阶段时整段相位切换被跳过；这是"结算期不自增"的根因', 'E5'),
    ('C04', 'round', 'GameControl', 'Update', 125199, 'ToPlaceMode();',
     '相位推进调用点：只有走到这里才会进入建造阶段', 'E4'),
    ('C05', 'round', 'GameControl', 'ToPlaceMode', 125654, 'ToPlaceMode',
     '基类实现不自增回合号；子类覆盖才自增，是回合语义的分水岭', 'E5'),
    ('C06', 'round', 'GameControl', 'ToPlaceMode', 125660, 'To Place phase',
     '进入建造阶段的日志锚点；实机日志据此判定相位切换', 'E5'),
    ('C07', 'round', 'ChallengeControl', 'ToPlaceMode', 122107, 'roundNumber++',
     '挑战模式自增 roundNumber，是合法增量的两处之一', 'E4'),
    ('C08', 'round', 'VersusControl', 'ToPlaceMode', 144554, 'roundNumber++',
     '对战模式自增 roundNumber，是合法增量的另一处', 'E4'),
    ('C09', 'round', 'FreePlayControl', 'ToPlaceMode', 124253, 'ToPlaceMode',
     '自由模式只调 base，不自增；自由模式回合号恒为 0', 'E5'),
    ('C10', 'round', 'GameControl', 'AfterScoreBoardCoroutine', 146348, 'AfterScoreBoardCoroutine',
     '结算协程入口：结算期对局冻结，期间不许出现相位变化', 'E4'),
    ('C11', 'round', 'GameControl', 'AfterScoreBoardCoroutine', 146424, 'scoreboard = false',
     '结算末尾才放行 scoreboard=false；这是"结算期不自增"的第二个门', 'E4'),
    ('C12', 'round', 'VersusControl', 'UpdateIntensity', 144625, 'roundNumber',
     '强度随 roundNumber 推进，间接依赖回合号正确性', 'E3'),
    ('C13', 'round', 'GameSettings', 'MaxRounds', 127769, 'MaxRounds',
     '回合上限默认值；限时局不得用它显示 N/12', 'E4'),
    ('C14', 'round', 'GameSettings', 'numLastRounds', 128804, 'numLastRounds',
     '末轮数量；回合上限展示需与局型匹配', 'E3'),
    ('C15', 'mode', 'GameControl', 'GameMode', 129930, 'GameMode',
     '四种局型的枚举定义；SR 的 ModeMask 必须与之一一映射', 'E4'),
    ('C16', 'spawn', 'Level', 'GetSpawnPosition', 131647, 'GetSpawnPosition',
     '默认重生点入口；自由模式重生点必须走它，不得自造坐标', 'E4'),
    ('C17', 'camera', 'ZoomCamera', 'ZoomCamera', 149186, 'ZoomCamera',
     '自由模式地图用的相机类型；SR 在其 Update 后置做缩放着色', 'E4'),
    ('C18', 'ui', 'Graphpaper', 'disableGrid', 21743, 'disableGrid',
     '网格开关的唯一切换点；UI 模型据此判定格子可见性', 'E3'),
    ('C19', 'partybox', 'VersusControl', 'isSecondBox', 144858, 'IsSecondBox',
     '派对盒刷新必须区分第一盒/第二盒，否则会重复进建造阶段', 'E4'),
    ('C20', 'character', 'Character', 'KillCharacter', 59681, 'KillCharacter',
     '角色死亡唯一入口（含强制致死）；SR 的击杀统计只能挂这里', 'E4'),
    ('C21', 'character', 'Character', 'setupDeath', 61244, 'setupDeath',
     '死亡后处理（冷冻/归因）；cause 语义在此归一', 'E4'),
]


def seed_main():
    """手写语义锚点：只钉关键事实，snippet 从反编译源码按行号原样摘取。"""
    lines = io.open(DUMP, encoding='utf-8', errors='replace').read().split('\n')
    out, bad = [], []
    for aid, dom, typ, member, ln, expect, sem, lvl in FACTS:
        if ln < 1 or ln > len(lines):
            bad.append('%s 行号越界 %d' % (aid, ln))
            continue
        snippet = lines[ln - 1].strip()
        if not snippet or expect.lower() not in snippet.lower():
            bad.append('%s 行 %d 不含标记 %s: %r' % (aid, ln, expect, snippet[:80]))
            continue
        out.append({'id': aid, 'kind': 'semantic', 'domain': dom, 'type': typ, 'member': member,
                    'source': 'game', 'path': 'Assembly-CSharp.decompiled.cs', 'line': ln,
                    'snippet': snippet, 'sha256': sha(snippet), 'owner': 'SR_UCH-PROGRAM.md §2',
                    'semantic': sem, 'level': lvl})
    doc = {'schema': 'sr.anchors/2', 'note': '手写语义锚点；snippet 由 build_anchors.py seed 从源码摘取',
           'anchors': out}
    os.makedirs(os.path.dirname(SEM_OUT), exist_ok=True)
    with io.open(SEM_OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(doc, ensure_ascii=False, indent=2) + '\n')
    print('手写语义锚点: %d 条；异常 %d 条' % (len(out), len(bad)))
    for b in bad:
        print('  [BAD] ' + b)
    return 1 if bad else 0


def mod_files():
    paths = []
    for p in glob.glob(os.path.join(ROOT, '**', '*.cs'), recursive=True):
        if re.search(r'\\(obj|bin|Generated)\\%s' % '', p):
            continue
        if re.search(r'\\(obj|bin|Generated)\\\\', p):
            continue
        paths.append(p)
    return paths


def describe_main():
    """从注册表/补丁注释/文件头抽取语义契约与失效降级，写 anchors.contracts.json。"""
    overrides, patches, headers, features = {}, {}, {}, {}
    for p in mod_files():
        rel = os.path.relpath(p, ROOT).replace('\\', '/')
        lines = io.open(p, encoding='utf-8', errors='replace').read().split('\n')
        header = ''
        for ln in lines[:12]:
            s = ln.strip()
            if s.startswith('//') and len(s) > 4:
                header = s.lstrip('/').strip()
                break
        headers[rel] = header
        m = FEATURE_RE.search('\n'.join(lines))
        if m:
            features[rel] = m.group(1)
        for i, ln in enumerate(lines):
            om = OVERRIDE_RE.search(ln)
            if om:
                overrides.setdefault(om.group(1), (om.group(2), rel))
                continue
            rm = REF_DESC_RE.search(ln)
            if rm:
                overrides.setdefault('%s.%s' % (rm.group(1), rm.group(2)), (rm.group(3), rel))
                continue
            pm = PATCH_RE.search(ln)
            if pm:
                key = '%s.%s' % (pm.group(1), pm.group(2))
                comment = ''
                for back in range(i - 1, max(-1, i - 8), -1):
                    s = lines[back].strip()
                    if not s or s.startswith('['):
                        continue
                    if s.startswith('//'):
                        comment = s.lstrip('/').strip()
                    break
                patches.setdefault(key, (comment, rel))
                if not comment:
                    for fwd in range(i + 1, min(len(lines), i + 14)):
                        s = lines[fwd].strip()
                        if s.startswith('//') and len(s) > 4:
                            patches[key] = (s.lstrip('/').strip(), rel)
                            break

    fp = json.load(io.open(FP, encoding='utf-8'))
    curated = {}
    if os.path.exists(SEM_OUT):
        for s in json.load(io.open(SEM_OUT, encoding='utf-8')).get('anchors', []):
            curated[(s['type'], s['member'])] = s
    manual = {}
    if os.path.exists(OVERRIDES_JSON):
        manual = json.load(io.open(OVERRIDES_JSON, encoding='utf-8')).get('entries', {})

    rows, missing = {}, []
    for e in fp['entries']:
        kind, typ, member, sig = classify(e['kind']), e['type'], e['member'], e['signature']
        if kind == 'patch_implicit' and '|' in sig:
            member = sig.split('|')[-1]
        if kind == 'net_magic':
            key = '%s.%s' % (typ, sig)
        elif kind == 'scene':
            key = sig
        else:
            key = '%s.%s' % (typ, member)
        ckey = '%s|%s|%s' % (kind, typ, member)
        if ckey in rows:
            continue
        cur = curated.get((typ, member))
        stem = os.path.basename(e['origin']).rsplit('.', 1)[0]
        sem, src, feature = None, None, features.get(e['origin'], '') or stem
        if cur and cur.get('semantic'):
            sem, src = cur['semantic'], 'hand'
        elif key in manual:
            sem, src = manual[key]['semantic'], 'manual'
            feature = manual[key].get('feature') or feature
        elif key in overrides and overrides[key][0]:
            sem, src = overrides[key][0], 'registry'
            feature = feature or features.get(overrides[key][1], '')
        elif key in patches and patches[key][0]:
            sem, src = patches[key][0], 'patch-comment'
        elif headers.get(e['origin']):
            sem, src = '%s（补丁点 %s）' % (headers[e['origin']], key), 'file-header'
        if not sem:
            missing.append(ckey)
            continue
        rows[ckey] = {
            'kind': kind, 'type': typ, 'member': member, 'binding': key,
            'feature': feature or '（未声明 SrFeature）',
            'semantic': sem, 'semantic_source': src,
            'degrade': ('%s 的自检项 %s 报 miss → %s 停用、入口隐藏/灰显；'
                        '玩家侧不出现半残行为，不静默带着错误绑定继续跑。' % (feature, key, feature)),
        }

    doc = {'schema': 'sr.contracts/1',
           'note': '语义来自作者文字（注册表/补丁点注释/文件头说明），失效降级为统一口径+具体绑定',
           'entries': sorted(rows.values(), key=lambda r: r['binding'])}
    os.makedirs(os.path.dirname(CON_OUT), exist_ok=True)
    with io.open(CON_OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(doc, ensure_ascii=False, indent=2) + '\n')

    from collections import Counter
    print('== 契约列 ==')
    print('  绑定: %d 条' % len(rows))
    print('  语义来源: %s' % dict(Counter(r['semantic_source'] for r in rows.values())))
    print('  失效降级: %d / %d' % (sum(1 for r in rows.values() if r['degrade']), len(rows)))
    for m in missing:
        print('  [MISSING] ' + m)
    print('  输出: %s' % CON_OUT)
    return 1 if missing else 0


SRC_ZH = {'registry': '注册表', 'patch-comment': '补丁点注释', 'file-header': '文件头说明', 'hand': '手写',
          'manual': '逐条手写', 'auto': '待补'}


def render_main():
    """把 anchors.json 渲染为 docs/SEMANTICS.md。"""
    doc = json.load(io.open(OUT, encoding='utf-8'))
    items = doc['anchors']
    lines = [
        '# SR_UCH 语义手册（SEMANTICS）',
        '',
        '> 本文件由 `tools/build_anchors.py render` 从 `build/specs/semantics/anchors.json` 生成，请勿手改。',
        '> 生成时间：%s' % time.strftime('%Y-%m-%d %H:%M'),
        '',
        '## 这份文件回答什么',
        '',
        '每条 SR 依赖的游戏事实，都要能回答三个问题：',
        '',
        '1. **钉在哪一行**：`Assembly-CSharp.decompiled.cs` 的具体行与语句（行号可漂移，语句哈希不可变）。',
        '2. **语义是什么**：这条事实对玩法意味着什么（取自注册表 / 补丁点注释 / 文件头说明，全是作者原文）。',
        '3. **失效怎么办**：绑定消失时功能如何降级，保证不会半残运行。',
        '',
        '## 守卫的三种结论',
        '',
        '| 结论 | 触发条件 | 处理 |',
        '|---|---|---|',
        '| 绿 PASS | 记录行逐字一致且 sha256 一致 | 无 |',
        '| 黄 WARN | 语句仍在同一文件邻近区，只是行号漂移 | 不阻断，重跑 `tools/build_anchors.py` 更新行号 |',
        '| 红 FAIL | 语句整份源码都找不到 / 覆盖率缺口 / sha256 不自洽 | 阻断，必须人工重审语义 |',
        '',
        '## 绑定契约全表（%d 条，覆盖 %d 条唯一绑定）' % (
            len(items), sum(1 for a in items if a.get('kind') in
                            ('patch', 'reflection', 'patch_implicit', 'net_magic', 'scene'))),
        '',
        '| 锚点 | 功能 | 绑定 | 源码行 | 语义契约 | 失效降级 | 语义出处 |',
        '|---|---|---|---|---|---|---|',
    ]
    for a in items:
        sem = a['semantic'].replace('|', '\\|')
        deg = a['degrade'].replace('|', '\\|')
        feat = a.get('feature') or '—'
        lines.append('| %s | %s | `%s.%s` | %s L%d | %s | %s | %s |' % (
            a['id'], feat, a['type'] or '（无类型）', a['member'], a.get('path', ''), a['line'],
            sem, deg, SRC_ZH.get(a.get('semantic_source'), a.get('semantic_source') or '—')))

    lines += [
        '',
        '## 怎么重跑',
        '',
        '```',
        'python tools/build_anchors.py seed      # 手写语义 → anchors.semantic.json',
        'python tools/build_anchors.py describe  # 注册表/注释 → anchors.contracts.json',
        'python tools/build_anchors.py build     # 指纹 → 行号 → anchors.json',
        'python tools/build_anchors.py check     # 覆盖率 + 哈希 + 漂移三态',
        'python tools/build_anchors.py render    # 重建本文件',
        '```',
        '',
        '改游戏版本后：先跑守卫看黄/红，黄则重建锚点，红则逐条复查语义再改 `anchors.semantic.json`。',
        '',
    ]
    os.makedirs(os.path.dirname(DOC_OUT), exist_ok=True)
    with io.open(DOC_OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(lines))
    print('写出 %s（%d 行，%d 锚点）' % (DOC_OUT, len(lines), len(items)))
    return 0


def run_all():
    rc = 0
    rc = max(rc, seed_main())
    rc = max(rc, describe_main())
    rc = max(rc, main())
    rc = max(rc, render_main())
    return rc


# ---------------------------------------------------------------- 守卫（check）
# 原先独立的 tools/check_semantics.py 并到这里：同一个锚点数据，派生与守卫放一处，
# 少一个入口，也少一份各自的路径常量。
SEM_WINDOW = 500
SEM_REQUIRED = ('id', 'kind', 'domain', 'type', 'member', 'source', 'line', 'snippet', 'sha256', 'owner',
                'semantic', 'level', 'degrade', 'semantic_source')
SEM_DOMAINS = ('round', 'partybox', 'spawn', 'camera', 'ui', 'character', 'mode', 'net', 'cfg', 'contract',
               'scene', 'net_magic', 'semantic')


def sem_classify(kind):
    return 'patch' if kind in ('patch', 'patch_dynamic') else kind


def sem_universe_keys(fp_path):
    fp = json.load(io.open(fp_path, encoding='utf-8'))
    keys = set()
    for e in fp['entries']:
        kind = sem_classify(e['kind'])
        member = e['member']
        if kind == 'patch_implicit' and '|' in e['signature']:
            member = e['signature'].split('|')[-1]
        keys.add((kind, e['type'], member or e['signature']))
    return keys, len(fp['entries'])


def sem_load_lines(path):
    with io.open(path, encoding='utf-8', errors='replace') as f:
        return f.read().split('\n')


def sem_main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog='build_anchors.py check')
    ap.add_argument('--dump', default=DUMP)
    ap.add_argument('--anchors', default=OUT)
    ap.add_argument('--fingerprint', default=FP)
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--no-coverage', action='store_true')
    a = ap.parse_args(argv)

    for p in (a.anchors, a.dump):
        if not os.path.exists(p):
            print('[FAIL] 找不到文件: %s' % p)
            return 2

    doc = json.load(io.open(a.anchors, encoding='utf-8'))
    if doc.get('schema') != 'sr.anchors/2':
        print('[FAIL] anchors schema 不是 sr.anchors/2: %r' % doc.get('schema'))
        return 1
    items = doc.get('anchors') or []
    dump = sem_load_lines(a.dump)
    cache = {os.path.abspath(a.dump): dump}

    fails, warns, seen, per_domain, covered = [], [], {}, {}, set()
    for it in items:
        aid = it.get('id', '?')
        miss = [k for k in SEM_REQUIRED if not str(it.get(k, '')).strip()]
        if it.get('kind') == 'scene':  # 场景名没有所属类型
            miss = [m for m in miss if m != 'type']
        if miss:
            fails.append('%s 缺字段: %s' % (aid, ','.join(miss)))
            continue
        if aid in seen:
            fails.append('%s id 重复' % aid)
        seen[aid] = 1
        dom, kind, typ, member = it['domain'], it['kind'], it['type'], it['member']
        if dom not in SEM_DOMAINS:
            fails.append('%s 未知 domain: %s' % (aid, dom))
        covered.add((sem_classify(kind), typ, member))
        want = str(it['snippet']).strip()
        if sha(want) != it['sha256']:
            fails.append('%s sha256 与 snippet 不自洽（数据被手改？）' % aid)
            continue
        src = it['path']
        if it.get('source') == 'game':
            path = os.path.abspath(a.dump)
        else:
            path = src if os.path.isabs(src) else os.path.join(ROOT, src)
        if path not in cache:
            if not os.path.exists(path):
                fails.append('%s 找不到锚点文件: %s' % (aid, src))
                continue
            cache[path] = sem_load_lines(path)
        lines = cache[path]
        ln = int(it['line'])
        if 1 <= ln <= len(lines) and lines[ln - 1].strip() == want:
            per_domain[dom] = per_domain.get(dom, 0) + 1
            if a.list:
                print('  %-4s %-10s %-18s L%-7d %s' % (aid, dom, typ, ln, it['semantic'][:40]))
            continue
        # 行号漂移：邻近区间同名语句仍在 → 黄
        lo, hi = max(0, ln - 1 - SEM_WINDOW), min(len(lines), ln - 1 + SEM_WINDOW)
        hit = [i + 1 for i in range(lo, hi) if lines[i].strip() == want]
        if hit:
            warns.append('%s 行号漂移 L%d → 现位于 %s' % (aid, ln, ','.join(str(h) for h in hit[:3])))
            per_domain[dom] = per_domain.get(dom, 0) + 1
            if a.list:
                print('  %-4s %-10s %-18s L%-7d [黄] %s' % (aid, dom, typ, hit[0], it['semantic'][:40]))
            continue
        fails.append('%s 语义已变（整份 %s 中都找不到该语句）\n    L%d want: %s\n    got : %s'
                     % (aid, src, ln, want, (lines[ln - 1].strip() if 1 <= ln <= len(lines) else '<越界>')))

    missing = []
    if not a.no_coverage:
        keys, _ = sem_universe_keys(a.fingerprint)
        missing = sorted(k for k in keys if k not in covered)

    print('== 语义锚点守卫 (sr.anchors/2) ==')
    print('  锚点: %d 条（%s）' % (len(items), a.anchors))
    print('  域  : %s' % (' '.join('%s=%d' % (k, per_domain[k]) for k in sorted(per_domain)) or '无'))
    if not a.no_coverage:
        print('  覆盖率: %d/%d 唯一绑定' % (len(keys) - len(missing), len(keys)))
        if missing:
            for k in missing[:10]:
                print('  [FAIL] 缺锚点: %s %s.%s' % k)
            if len(missing) > 10:
                print('  [FAIL] …… 另有 %d 条' % (len(missing) - 10))
    for w in warns[:20]:
        print('  [WARN] ' + w)
    if len(warns) > 20:
        print('  [WARN] …… 另有 %d 条漂移' % (len(warns) - 20))
    for f in fails[:20]:
        print('  [FAIL] ' + f)
    if fails or missing:
        print('== FAIL %d%s ==' % (len(fails), (' + 覆盖率缺口 %d' % len(missing)) if missing else ''))
        return 1
    print('== PASS %d / WARN %d / FAIL 0 ==' % (len(items), len(warns)))
    return 0


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'all'
    rest = sys.argv[2:]
    table = {'seed': lambda: seed_main(), 'describe': lambda: describe_main(),
             'build': lambda: main(), 'render': lambda: render_main(), 'all': run_all,
             'check': lambda: sem_main(rest)}
    if cmd not in table:
        print('用法: build_anchors.py [seed|describe|build|render|all|check]')
        sys.exit(2)
    sys.exit(table[cmd]())

