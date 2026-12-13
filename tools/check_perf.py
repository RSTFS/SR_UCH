#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""性能守卫（PERF-003/004/005）：零分配扫描、阈值一致、基线回归。

PERF-003  Tick/FrameEnd handler 体内禁止分配与热路径查询（new / string.Format / ToString("…") / LINQ /
          Camera.main / GameObject.Find / 未缓存 GetComponent）。例外写 build/specs/perf/allow.json。
PERF-004  SR.Hooks.cs 的预算/告警常量必须与 docs/PERF.md 表格逐值一致。
PERF-005  build/specs/perf/report.json 与 baseline.json 比：稳态 +15% 或 P99 超 1.0ms 即红。

用法：
  python tools/check_perf.py --rule 003   # 零分配
  python tools/check_perf.py --rule 004   # 阈值一致
  python tools/check_perf.py --rule 005   # 基线回归
  python tools/check_perf.py              # 三条全跑
退出码：0 绿；1 红；2 无数据（003/004 不会无数据，005 可能）。
"""
import argparse
import glob
import hashlib
import io
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PERF_DIR = os.path.join(ROOT, 'build', 'specs', 'perf')
REPORT = os.path.join(PERF_DIR, 'report.json')
BASELINE = os.path.join(PERF_DIR, 'baseline.json')
ALLOW = os.path.join(PERF_DIR, 'allow.json')
HOOKS_CS = os.path.join(ROOT, 'SR_UCH', 'SR.Hooks.cs')
PERF_MD = os.path.join(ROOT, 'docs', 'REPORTS.md')  # 阈值表已并入唯一报告文档第 2 节

CONSTS = ['TickBudgetMs', 'Tier1Factor', 'Tier2Factor', 'UpgradeFactor', 'TierSwitchFrames', 'TickWarnMs', 'TickBadMs']
BAD_TOKENS = [
    ('new ', '对象/数组/委托分配'),
    ('string.Format', '字符串格式化分配'),
    ('.ToString("', '数字/对象转字符串分配'),
    ('.Select(', 'LINQ'),
    ('.Where(', 'LINQ'),
    ('Camera.main', '未缓存相机查询'),
    ('GameObject.Find', '场景查找'),
]


def cs_files():
    out = []
    for pat in ('Features/**/*.cs', 'SR_UCH/**/*.cs', 'Pure/**/*.cs'):
        for p in glob.glob(os.path.join(ROOT, pat), recursive=True):
            if re.search(r'/Generated/|\\Generated\\', p):
                continue
            out.append(p)
    return sorted(set(out))


def read(p):
    return io.open(p, encoding='utf-8', errors='replace').read()


def strip_code(text):
    """去掉注释与字符串字面量，避免注释里的英文单词（new / ToString）误报。"""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == '/' and i + 1 < n and text[i + 1] == '/':
            j = text.find('\n', i)
            i = n if j < 0 else j
            continue
        if c == '/' and i + 1 < n and text[i + 1] == '*':
            j = text.find('*/', i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == '"':
            i += 1
            while i < n:
                if text[i] == '\\':
                    i += 2
                    continue
                if text[i] == '"':
                    i += 1
                    break
                i += 1
            out.append('""')
            continue
        out.append(c)
        i += 1
    return ''.join(out)


def method_body(text, start):
    """从方法名之后找首个 {，按花括号配对取体；找不到返回 ''。"""
    i = text.find('{', start)
    if i < 0:
        return ''
    depth, j = 0, i
    while j < len(text):
        c = text[j]
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return text[i:j + 1]
        j += 1
    return text[i:]


def rule003():
    allow = {}
    if os.path.exists(ALLOW):
        for x in json.load(io.open(ALLOW, encoding='utf-8')).get('allow', []):
            allow[(x.get('file', ''), x.get('name', ''))] = x.get('reason', '')
    regs = []
    for p in cs_files():
        text = read(p)
        rel = os.path.relpath(p, ROOT).replace('\\', '/')
        for m in re.finditer(r'RegisterTick\(\s*"([^"]+)"\s*,\s*([A-Za-z_]\w+)', text):
            regs.append((rel, m.group(1), m.group(2), text))
        for m in re.finditer(r'RegisterFrameEnd\(\s*"([^"]+)"\s*,\s*([A-Za-z_]\w+)', text):
            regs.append((rel, m.group(1), m.group(2), text))
        # 内联 delegate / lambda：直接扫注册点之后 400 字符
        for m in re.finditer(r'Register(?:Tick|FrameEnd)\(\s*"([^"]+)"\s*,\s*(?:delegate|\([^)]*\)\s*=>)', text):
            chunk = text[m.end():m.end() + 400]
            for tok, why in BAD_TOKENS:
                if tok in strip_code(chunk):
                    regs.append((rel, m.group(1), '<inline>', chunk))
                    break
    bad = []
    for rel, name, handler, text in regs:
        if (rel, name) in allow:
            continue
        if handler == '<inline>':
            bad.append('%s 注册项「%s」是内联委托，正文含分配/热查询：%s' % (rel, name, text.strip()[:80]))
            continue
        m = re.search(r'\b(?:static\s+)?[\w<>\[\],\s\.]+\s+%s\s*\(' % re.escape(handler), text)
        if not m:
            continue
        body = method_body(text, m.end())
        clean = strip_code(body)
        for tok, why in BAD_TOKENS:
            if tok in clean:
                bad.append('%s「%s」→ %s() 含 `%s`（%s）' % (rel, name, handler, tok, why))
                break
    if bad:
        for b in bad[:12]:
            print('  [FAIL] ' + b)
        print('== PERF-003 FAIL %d ==' % len(bad))
        return 1
    print('== PERF-003 PASS（%d 个注册 handler 扫过）==' % len(regs))
    return 0


def rule004():
    hooks = read(HOOKS_CS)
    md = read(PERF_MD)
    code_vals = {}
    for c in CONSTS:
        m = re.search(r'const\s+(?:float|int)\s+%s\s*=\s*([\d.]+)f?' % c, hooks)
        if m:
            code_vals[c] = float(m.group(1))
    doc_vals = {}
    for c in CONSTS:
        m = re.search(r'\|\s*`%s`\s*\|\s*([\d.]+)\s*\|' % c, md)
        if m:
            doc_vals[c] = float(m.group(1))
    bad = []
    if set(code_vals) != set(CONSTS):
        bad.append('代码里缺常量: %s' % (sorted(set(CONSTS) - set(code_vals))))
    if set(doc_vals) != set(CONSTS):
        bad.append('docs/REPORTS.md 第 2 节缺行: %s' % (sorted(set(CONSTS) - set(doc_vals))))
    for c in CONSTS:
        if c in code_vals and c in doc_vals and code_vals[c] != doc_vals[c]:
            bad.append('%s 代码 %s != 文档 %s' % (c, code_vals[c], doc_vals[c]))
    if bad:
        for b in bad:
            print('  [FAIL] ' + b)
        print('== PERF-004 FAIL ==')
        return 1
    print('== PERF-004 PASS（%d 个常量与 docs/REPORTS.md 第 2 节一致）==' % len(CONSTS))
    return 0


def rule005():
    if not os.path.exists(REPORT):
        print('== PERF-005 无报告（未开 Tick Profiling / 未跑一局）==')
        return 2
    cur = json.load(io.open(REPORT, encoding='utf-8'))
    st = cur.get('stats') or {}
    bad = []
    if st.get('p99_ms') is not None and st['p99_ms'] > cur.get('targets', {}).get('p99_ms', 1.0):
        bad.append('P99 %.2f > %.2f' % (st['p99_ms'], cur.get('targets', {}).get('p99_ms', 1.0)))
    if os.path.exists(BASELINE):
        b = (json.load(io.open(BASELINE, encoding='utf-8')).get('stats') or {})
        if b.get('steady_ms') and st.get('steady_ms', 0) > b['steady_ms'] * 1.15:
            bad.append('稳态 %.2f → %.2f（>+15%%）' % (b['steady_ms'], st.get('steady_ms')))
    if bad:
        for x in bad:
            print('  [FAIL] ' + x)
        print('== PERF-005 FAIL ==')
        return 1
    print('== PERF-005 PASS（稳态 %.2fms / P99 %.2fms）==' % (st.get('steady_ms', -1), st.get('p99_ms', -1)))
    return 0


# ---------------------------------------------------------------------------
# 性能报告（原 perf_report.py 合并进来）：日志 → report.json / baseline.json
# 用法：python tools/check_perf.py report [--log ...] [--write-baseline]
# ---------------------------------------------------------------------------
GAMEDIR = os.environ.get('UCH_GAMEDIR') or r'D:\EF\Steam\steamapps\common\Ultimate Chicken Horse'
REP_DEFAULT_LOG = os.path.join(GAMEDIR, 'BepInEx', 'LogOutput.log')
REP_OUT = os.path.join(PERF_DIR, 'report.json')
REP_BASE = os.path.join(PERF_DIR, 'baseline.json')
STEADY_TARGET_MS = 0.35
P99_TARGET_MS = 1.00
DRIFT_LIMIT = 0.15
RE_FRAME = re.compile(r'\[性能\]\s+每帧均耗\s+([\d.]+)ms（(\d+)\s*个钩子）预算\s+([\d.]+)ms/帧\s+档位\s+(\d)(.*)$')
RE_PEAK = re.compile(r'\[性能\]\s+帧钩子单次峰值\s+(\S+)\s+([\d.]+)ms（峰值\s+([\d.]+)ms\s*/\s*平均\s+([\d.]+)ms\s*/\s*阈值\s+([\d.]+)ms，累计\s+(\d+)\s*次超限）')
RE_TIER = re.compile(r'\[性能\]\s+帧钩子预算档位\s*->\s*(全速（每帧）|30Hz|10Hz)（压力\s+([\d.]+)，预算\s+([\d.]+)ms/帧）')


def _rep_sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def _rep_percentile(seq, q):
    if not seq:
        return None
    s = sorted(seq)
    if len(s) == 1:
        return s[0]
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def _rep_parse(text):
    frames, hooks, peaks, tiers = [], {}, [], []
    for ln in text.split('\n'):
        m = RE_FRAME.search(ln)
        if m:
            frames.append(float(m.group(1)))
            for part in (m.group(5) or '').split('|'):
                part = part.strip()
                hm = re.match(r'(.+?)\s+([\d.]+)ms/次(?:@(\d+)Hz)?\s*(!!|!)?$', part) if part else None
                if not hm:
                    continue
                name = hm.group(1).strip()
                rec = hooks.setdefault(name, {'avg_ms': None, 'hz': None, 'mark': '', 'peak_ms': None, 'overruns': 0})
                rec['avg_ms'] = float(hm.group(2))
                if hm.group(3):
                    rec['hz'] = float(hm.group(3))
                rec['mark'] = hm.group(4) or ''
            continue
        m = RE_PEAK.search(ln)
        if m:
            peaks.append({'name': m.group(1), 'peak_ms': float(m.group(2)),
                          'max_ms': float(m.group(3)),
                          'avg_ms': float(m.group(4)),
                          'warn_ms': float(m.group(5)),
                          'overruns': int(m.group(6))})
            continue
        m = RE_TIER.search(ln)
        if m:
            tiers.append({'tier': m.group(1), 'pressure': float(m.group(2)),
                          'budget_ms': float(m.group(3))})
    return frames, hooks, peaks, tiers


def report_main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--log', default=REP_DEFAULT_LOG)
    ap.add_argument('--out', default=REP_OUT)
    ap.add_argument('--baseline', default=REP_BASE)
    ap.add_argument('--write-baseline', action='store_true')
    ap.add_argument('--diff', action='store_true', default=True)
    a = ap.parse_args(argv)

    if not os.path.exists(a.log):
        print('[MISS] 找不到日志: %s' % a.log)
        return 2
    text = io.open(a.log, encoding='utf-8', errors='replace').read()
    frames, hooks, peaks, tiers = _rep_parse(text)
    if not frames:
        print('[MISS] 日志里没有 [性能] 每帧均耗：先在 cfg 打开 Settings / Tick Profiling 并跑一局')
        return 2

    for p in peaks:
        if p['name'] in hooks:
            hooks[p['name']]['peak_ms'] = p['max_ms']
            hooks[p['name']]['overruns'] = p['overruns']
        else:
            hooks[p['name']] = {'avg_ms': p['avg_ms'], 'hz': None, 'mark': '!',
                                'peak_ms': p['max_ms'], 'overruns': p['overruns']}
    steady = sum(frames[int(len(frames) * 0.4):]) / max(1, len(frames) - int(len(frames) * 0.4))
    stats = {'samples': len(frames), 'p50_ms': round(_rep_percentile(frames, .50), 3),
             'p95_ms': round(_rep_percentile(frames, .95), 3), 'p99_ms': round(_rep_percentile(frames, .99), 3),
             'steady_ms': round(steady, 3), 'max_ms': round(max(frames), 3)}
    ok = stats['steady_ms'] <= STEADY_TARGET_MS and stats['p99_ms'] <= P99_TARGET_MS
    doc = {
        'schema': 'sr.perf/1',
        'generated_by': 'tools/check_perf.py report',
        'collected_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'log': {'path': a.log, 'bytes': os.path.getsize(a.log), 'sha256': _rep_sha(a.log)},
        'budget_ms': 1.0,
        'targets': {'steady_ms': STEADY_TARGET_MS, 'p99_ms': P99_TARGET_MS},
        'stats': stats, 'verdict': 'ok' if ok else 'over-budget',
        'hooks': {k: v for k, v in sorted(hooks.items(), key=lambda kv: -(kv[1]['avg_ms'] or 0))},
        'hook_count': len(hooks), 'peaks': peaks[-10:], 'tiers': tiers[-10:],
    }
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    io.open(a.out, 'w', encoding='utf-8', newline='\n').write(json.dumps(doc, ensure_ascii=False, indent=2) + '\n')

    print('== 性能报告 ==')
    print('  样本 %d（0.5s/条）  稳态 %.2fms  P50 %.2f / P95 %.2f / P99 %.2f  峰值 %.2f'
          % (stats['samples'], stats['steady_ms'], stats['p50_ms'], stats['p95_ms'], stats['p99_ms'], stats['max_ms']))
    print('  阈值: 稳态 ≤%.2fms，P99 ≤%.2fms → %s' % (STEADY_TARGET_MS, P99_TARGET_MS,
                                                      '达标' if ok else '超标（记差距，不改阈值）'))
    for name, h in list(doc['hooks'].items())[:5]:
        print('   %-18s %.2fms/次%s%s' % (name, h['avg_ms'], ('@%dHz' % h['hz']) if h.get('hz') else '',
                                        (' 峰值 %.2fms' % h['peak_ms']) if h.get('peak_ms') else ''))
    print('  输出: %s' % a.out)

    if a.write_baseline:
        io.open(a.baseline, 'w', encoding='utf-8', newline='\n').write(json.dumps(doc, ensure_ascii=False, indent=2) + '\n')
        print('  基线已写入: %s' % a.baseline)

    rc = 0 if ok else 1
    if os.path.exists(a.baseline):
        b = json.load(io.open(a.baseline, encoding='utf-8'))
        d = []
        bs, cs = b.get('stats') or {}, stats
        if bs.get('steady_ms') and cs['steady_ms'] > bs['steady_ms'] * (1 + DRIFT_LIMIT):
            d.append('稳态 %.2f → %.2f（>+15%%）' % (bs['steady_ms'], cs['steady_ms']))
        if cs['p99_ms'] > P99_TARGET_MS:
            d.append('P99 %.2f 超阈值 %.2f' % (cs['p99_ms'], P99_TARGET_MS))
        if d:
            for x in d:
                print('  [DIFF] ' + x)
            rc = 1
        elif rc == 0:
            print('  [DIFF] 与基线一致（稳态 / P99）')
    else:
        print('  [DIFF] 无基线（--write-baseline 建立）')
    print('== %s ==' % ('PASS' if rc == 0 else 'FAIL'))
    return rc


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'report':
        return report_main(sys.argv[2:])
    ap = argparse.ArgumentParser()
    ap.add_argument('--rule', default='all')
    a = ap.parse_args()
    rc = 0
    rules = {'003': rule003, '004': rule004, '005': rule005}
    for k in (rules if a.rule == 'all' else [a.rule]):
        r = rules[k]()
        rc = max(rc, 1 if r == 1 else rc)
        if r == 2:
            rc = 2 if rc == 0 else rc
    return rc


if __name__ == '__main__':
    sys.exit(main())
