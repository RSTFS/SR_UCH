#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""运行时证据采集（D4）：从 BepInEx 日志抽取可判定的实机事实，生成 JSON 并与基线 diff。

采集项（全部来自日志原文，不做推断）：
  selftest  —— [SR.SelfTest] 的版本 / 契约 / 补丁命中 / 反射命中 / 功能数 / API 命中
  boot      —— [SR.Boot] 各阶段耗时（ms）
  gate      —— [SR.Gate] 补丁目标数与每帧方法数
  mods      —— [补丁归因] 里参与的其他 mod
  config    —— [SR.Cfg] 废弃键清理数

判定：
  补丁 / 反射 / API 任一 miss>0，或 SelfTest 非 OK → verdict=degraded，exit 1
  找不到日志或找不到 SelfTest → exit 2（不伪绿）
  与基线 diff：命中率下降或功能数变化 → exit 1

用法：
  python tools/collect_runtime.py                         # 自动找游戏目录下的 BepInEx/LogOutput.log
  python tools/collect_runtime.py --log X.log --out evidence.json
  python tools/collect_runtime.py --write-baseline        # 首次建立基线
  python tools/collect_runtime.py --diff                  # 与基线比对（默认就做）
  python tools/collect_runtime.py --check                 # 只读：不写快照，只校验日志/快照/基线三者一致
"""
import argparse
import hashlib
import io
import json
import os
import platform
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAMEDIR = os.environ.get('UCH_GAMEDIR') or r'D:\EF\Steam\steamapps\common\Ultimate Chicken Horse'
DEFAULT_LOG = os.path.join(GAMEDIR, 'BepInEx', 'LogOutput.log')
OUT = os.path.join(ROOT, 'build', 'specs', 'runtime', 'evidence.latest.json')
BASE = os.path.join(ROOT, 'build', 'specs', 'runtime', 'baseline.json')

RE_SELF = re.compile(r'\[SR\.SelfTest\]\s+([A-Z]+)\s+游戏版本=(\S+)\s+契约=(\S+)\s+补丁=(\d+)/(\d+)\s+反射=(\d+)/(\d+)\s+功能=(\d+)\s+API=(\d+)/(\d+)')
RE_BOOT = re.compile(r'\[SR\.Boot\]\s+启动耗时:\s+(.*)')
RE_GATE = re.compile(r'\[SR\.Gate\]\s+补丁目标方法\s+(\d+)\s+个（其中每帧方法\s+(\d+)\s+个）')
RE_CFG = re.compile(r'\[SR\.Cfg\]\s+已自动清理\s+(\d+)\s+个废弃配置键')
RE_ATTR = re.compile(r'\[补丁归因\]\s+扫描\s+(\d+)\s+个被改方法：我们参与\s+(\d+)，其它 mod 参与\s+(\d+)；其它 mod：(.+)')


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def parse(text):
    out = {'selftest': None, 'boot_ms': {}, 'gate': None, 'config_cleaned': None, 'patch_attribution': None}
    for ln in text.split('\n'):
        m = RE_SELF.search(ln)
        if m and not out['selftest']:
            g = m.groups()
            out['selftest'] = {
                'verdict': g[0], 'game_version': g[1], 'contract': g[2],
                'patches': {'hit': int(g[3]), 'total': int(g[4])},
                'reflection': {'hit': int(g[5]), 'total': int(g[6])},
                'features': int(g[7]),
                'api': {'hit': int(g[8]), 'total': int(g[9])},
            }
            continue
        m = RE_BOOT.search(ln)
        if m and not out['boot_ms']:
            for part in m.group(1).split(' '):
                if '=' in part:
                    k, v = part.rsplit('=', 1)
                    if v.endswith('ms') and v[:-2].isdigit():
                        out['boot_ms'][k] = int(v[:-2])
            continue
        m = RE_GATE.search(ln)
        if m and not out['gate']:
            out['gate'] = {'patch_targets': int(m.group(1)), 'per_frame': int(m.group(2))}
            continue
        m = RE_CFG.search(ln)
        if m and out['config_cleaned'] is None:
            out['config_cleaned'] = int(m.group(1))
            continue
        m = RE_ATTR.search(ln)
        if m and not out['patch_attribution']:
            out['patch_attribution'] = {'scanned': int(m.group(1)), 'ours': int(m.group(2)),
                                        'others': int(m.group(3)), 'mods': [x.strip() for x in m.group(4).split(',')]}
    return out


def verdict_of(st):
    if not st:
        return 'missing'
    bad = [k for k in ('patches', 'reflection', 'api') if st[k]['hit'] != st[k]['total']]
    if st['verdict'] != 'OK' or bad:
        return 'degraded'
    return 'ok'


def diff(base, cur):
    """返回 (失败项, 提示项)。功能数增加属正常演进，只有减少才可能是装载失败或被裁剪。"""
    out, note = [], []
    for k in ('patches', 'reflection', 'api'):
        b, c = base.get('selftest') or {}, cur.get('selftest') or {}
        if not b or not c:
            continue
        if c[k]['hit'] < b[k]['hit'] or c[k]['total'] != b[k]['total']:
            out.append('%s 命中率下降/总数变化: %d/%d → %d/%d' % (k, b[k]['hit'], b[k]['total'], c[k]['hit'], c[k]['total']))
    bf = (base.get('selftest') or {}).get('features')
    cf = (cur.get('selftest') or {}).get('features')
    if bf != cf:
        if isinstance(bf, int) and isinstance(cf, int) and cf < bf:
            out.append('功能数减少: %s → %s' % (bf, cf))
        else:
            note.append('功能数 %s → %s（增加不计失败，基线待确认）' % (bf, cf))
    return out, note


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--log', default=DEFAULT_LOG)
    ap.add_argument('--out', default=OUT)
    ap.add_argument('--baseline', default=BASE)
    ap.add_argument('--write-baseline', action='store_true')
    ap.add_argument('--diff', action='store_true', default=True)
    # 只读：门禁（uch.py verify 的 RUNTIME-002）只校验、不落盘，避免“门禁改写自己的输入”。
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()

    if not os.path.exists(a.log):
        print('[MISS] 找不到日志: %s（游戏未运行或路径不对，需 --log 指定）' % a.log)
        return 2
    text = io.open(a.log, encoding='utf-8', errors='replace').read()
    p = parse(text)
    v = verdict_of(p['selftest'])
    doc = {
        'schema': 'sr.runtime/1',
        'generated_by': 'tools/collect_runtime.py',
        'collected_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'host': platform.node(),
        'log': {'path': a.log, 'bytes': os.path.getsize(a.log), 'sha256': sha(a.log)},
        'verdict': v,
        'parsed': p,
        'note': '帧预算未采（需 profiler 侧埋点）；本文件只记日志可判定的事实',
    }
    if a.check:
        # 只读：快照只比对不重写，日志/快照/基线三者不一致只说清楚，不伪绿也不改仓库。
        print('== 运行时校验（只读）==')
        if os.path.exists(a.out):
            try:
                snap = json.load(io.open(a.out, encoding='utf-8'))
            except Exception as e:
                snap = None
                print('  [SNAP] 快照无法解析（%s）' % e)
            if isinstance(snap, dict):
                ssha = (snap.get('log') or {}).get('sha256')
                if ssha and ssha != doc['log']['sha256']:
                    print('  [SNAP] 快照落后于当前日志（快照采集于 %s）→ 跑 tools/collect_runtime.py 刷新'
                          % snap.get('collected_at'))
                else:
                    print('  [SNAP] 与当前日志一致（采集于 %s）' % snap.get('collected_at'))
            elif snap is not None:
                print('  [SNAP] 快照结构异常：%s' % a.out)
        else:
            print('  [SNAP] 无快照：跑 tools/collect_runtime.py 采集（本次只校验日志与基线）')
    else:
        os.makedirs(os.path.dirname(a.out), exist_ok=True)
        io.open(a.out, 'w', encoding='utf-8', newline='\n').write(json.dumps(doc, ensure_ascii=False, indent=2) + '\n')

    print('== 运行时采集 ==')
    print('  verdict : %s' % v)
    if p['selftest']:
        s = p['selftest']
        print('  补丁 %d/%d  反射 %d/%d  API %d/%d  功能 %d' % (
            s['patches']['hit'], s['patches']['total'], s['reflection']['hit'],
            s['reflection']['total'], s['api']['hit'], s['api']['total'], s['features']))
    if p['boot_ms']:
        parts = ' / '.join('%s=%d' % (k, v) for k, v in p['boot_ms'].items())
        total = sum(p['boot_ms'].values())
        print('  启动耗时: %s ms（总计 %d）' % (parts, total))
    if p['gate']:
        print('  补丁目标: %d 个（每帧 %d）' % (p['gate']['patch_targets'], p['gate']['per_frame']))
    print('  输出: %s' % ('（只读，未写入）' if a.check else a.out))

    if v == 'missing':
        print('  [FAIL] 日志里没有 [SR.SelfTest] 行：无法判定，视为失败')
        return 2

    if a.write_baseline and not a.check:
        io.open(a.baseline, 'w', encoding='utf-8', newline='\n').write(json.dumps(doc, ensure_ascii=False, indent=2) + '\n')
        print('  基线已写入: %s' % a.baseline)

    rc = 0 if v == 'ok' else 1
    if os.path.exists(a.baseline):
        base = json.load(io.open(a.baseline, encoding='utf-8'))
        d, notes = diff(base['parsed'], p)
        for x in notes:
            print('  [NOTE] ' + x)
        if d:
            for x in d:
                print('  [DIFF] ' + x)
            rc = 1
        else:
            print('  [DIFF] 与基线一致（无回退）')
    else:
        print('  [DIFF] 无基线（跑 --write-baseline 建立）')
    print('== %s ==' % ('PASS' if rc == 0 else 'FAIL'))
    return rc


if __name__ == '__main__':
    sys.exit(main())
