#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""语义锚点守卫（W1-09 判据）：覆盖率 + 语义哈希 + 行号漂移分级。

三级结论：
  绿 PASS  —— 记录行逐字一致，且 sha256 与记录一致。
  黄 WARN  —— 行号漂移：语句在同一文件邻近区间仍存在，语义未变，不阻断，只要求更新行号。
  红 FAIL  —— 语句在整份源码中都不存在（或指纹已复核），语义真变了，必须人工重审。

另做两件机械对账：
  1) 覆盖率：anchors 必须覆盖 contract-fingerprint.json 的全部唯一绑定（缺一条即红）。
  2) 自洽性：记录里的 sha256 必须等于自身 snippet 的 sha256（手改数据即红）。

用法：
  python tools/check_semantics.py                    # 默认锚点与 dump
  python tools/check_semantics.py --anchors X --dump Y
  python tools/check_semantics.py --list             # 打印清单（含漂移）
  python tools/check_semantics.py --no-coverage      # 负向对照用：跳过覆盖率对账

退出码：0 绿或仅黄；1 有红/覆盖率缺口；2 参数/文件错误。
"""
import argparse
import hashlib
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # SR_UCH/
DEFAULT_ANCHORS = os.path.join(ROOT, 'build', 'specs', 'semantics', 'anchors.json')
DEFAULT_DUMP = os.environ.get('UCH_DUMP') or os.path.join(ROOT, '..', 'Assembly-CSharp.decompiled.cs')
FINGERPRINT = os.path.join(ROOT, 'build', 'specs', 'generated', 'contract-fingerprint.json')
WINDOW = 500
REQUIRED = ('id', 'kind', 'domain', 'type', 'member', 'source', 'line', 'snippet', 'sha256', 'owner', 'semantic', 'level',
            'degrade', 'semantic_source')
DOMAINS = ('round', 'partybox', 'spawn', 'camera', 'ui', 'character', 'mode', 'net', 'cfg', 'contract', 'scene', 'net_magic', 'semantic')


def sha(text):
    return hashlib.sha256(text.strip().encode('utf-8')).hexdigest()


def classify(kind):
    return 'patch' if kind in ('patch', 'patch_dynamic') else kind


def universe_keys(fp_path):
    fp = json.load(io.open(fp_path, encoding='utf-8'))
    keys = set()
    for e in fp['entries']:
        kind = classify(e['kind'])
        member = e['member']
        if kind == 'patch_implicit' and '|' in e['signature']:
            member = e['signature'].split('|')[-1]
        keys.add((kind, e['type'], member or e['signature']))
    return keys, len(fp['entries'])


def load_lines(path):
    with io.open(path, encoding='utf-8', errors='replace') as f:
        return f.read().split('\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dump', default=DEFAULT_DUMP)
    ap.add_argument('--anchors', default=DEFAULT_ANCHORS)
    ap.add_argument('--fingerprint', default=FINGERPRINT)
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--no-coverage', action='store_true')
    a = ap.parse_args()

    for p in (a.anchors, a.dump):
        if not os.path.exists(p):
            print('[FAIL] 找不到文件: %s' % p)
            return 2

    doc = json.load(io.open(a.anchors, encoding='utf-8'))
    if doc.get('schema') != 'sr.anchors/2':
        print('[FAIL] anchors schema 不是 sr.anchors/2: %r' % doc.get('schema'))
        return 1
    items = doc.get('anchors') or []
    dump = load_lines(a.dump)
    cache = {os.path.abspath(a.dump): dump}

    fails, warns, seen, per_domain, covered = [], [], {}, {}, set()
    for it in items:
        aid = it.get('id', '?')
        miss = [k for k in REQUIRED if not str(it.get(k, '')).strip()]
        if it.get('kind') == 'scene':  # 场景名没有所属类型
            miss = [m for m in miss if m != 'type']
        if miss:
            fails.append('%s 缺字段: %s' % (aid, ','.join(miss)))
            continue
        if aid in seen:
            fails.append('%s id 重复' % aid)
        seen[aid] = 1
        dom, kind, typ, member = it['domain'], it['kind'], it['type'], it['member']
        if dom not in DOMAINS:
            fails.append('%s 未知 domain: %s' % (aid, dom))
        covered.add((classify(kind), typ, member))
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
            cache[path] = load_lines(path)
        lines = cache[path]
        ln = int(it['line'])
        if 1 <= ln <= len(lines) and lines[ln - 1].strip() == want:
            per_domain[dom] = per_domain.get(dom, 0) + 1
            if a.list:
                print('  %-4s %-10s %-18s L%-7d %s' % (aid, dom, typ, ln, it['semantic'][:40]))
            continue
        # 行号漂移：邻近区间同名语句仍在 → 黄
        lo, hi = max(0, ln - 1 - WINDOW), min(len(lines), ln - 1 + WINDOW)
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
        keys, n_entries = universe_keys(a.fingerprint)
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
    sys.exit(main())
