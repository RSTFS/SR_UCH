#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""发布证据包：共享 schema、发布元数据与校验逻辑，以及证据采集 / 就绪矩阵单入口。

证据包只回答一个问题：某个 PASS 是否有可复查的日志、截图、检查项，并且绑定到
当前部署的 SR_UCH 版本。它不替代实机操作，也不把 BLOCKED 推断成 PASS。

用法：
  python tools/release_evidence.py evidence --list
  python tools/release_evidence.py evidence --status
  python tools/release_evidence.py evidence --case R1 --result PASS --check "..." --shot ...
  python tools/release_evidence.py evidence --finalize
  python tools/release_evidence.py readiness --write

库用法（uch.py / maintain.py）：
  import release_evidence as ev
  v = ev.validate()
"""
import argparse
import hashlib
import io
import json
import os
import platform
import re
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = os.path.join(ROOT, 'build/specs/features.spec.json')
GAMEDIR = os.environ.get('UCH_GAMEDIR') or r'D:\EF\Steam\steamapps\common\Ultimate Chicken Horse'
PLAN = 'build/specs/release/evidence_plan.json'
EVIDENCE = 'build/specs/release/evidence.json'
RUNTIME = 'build/specs/audit/runtime_regression.json'
READINESS = 'build/specs/release/readiness.json'
SCHEMA = 'sr.release.evidence/1'
PLAN_SCHEMA = 'sr.release.evidence_plan/1'
RESULTS = ('PASS', 'FAIL', 'BLOCKED')
IMAGE_EXT = ('.png', '.jpg', '.jpeg', '.bmp')

# 发布就绪的高风险集合来自唯一声明 build/specs/features.spec.json:release.high_risk。
# release_evidence.py / uch.py 不再各维护一份。


def rd(p):
    b = open(p, 'rb').read()
    if b.startswith(b'\xef\xbb\xbf'):
        b = b[3:]
    return b.decode('utf-8').replace('\r\n', '\n')


def js(p):
    return json.loads(rd(p))


def _release_policy():
    try:
        return js(SPEC).get('release') or {}
    except Exception:
        return {}


HIGH_RISK = set(_release_policy().get('high_risk') or [])


def wr(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'wb').write(s.encode('utf-8'))


def sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def full(p):
    if not p:
        return ''
    p = p.replace('\\', '/')
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


def exists(p):
    return bool(p) and os.path.isfile(full(p))


def rel(p):
    return os.path.relpath(p, ROOT).replace('\\', '/')


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%S%z')


def release_id(version):
    if not version:
        return None
    m = re.search(r'SR_UCH\s+([0-9A-Fa-f]{16})', version)
    return m.group(1).upper() if m else None


def release_meta(game_dir=None):
    """从部署目录读版本与 DLL 哈希；不猜版本，不把 readme 当发布凭据。"""
    game = game_dir or os.environ.get('UCH_GAMEDIR') or GAMEDIR
    plugins = os.path.join(game, 'BepInEx', 'plugins')
    ver = os.path.join(plugins, 'SR_UCH.version.txt')
    dll = os.path.join(plugins, 'SR_UCH.dll')
    rel_json = os.path.join(plugins, 'SR_UCH.release.json')
    version = None
    if os.path.isfile(ver):
        version = rd(ver).strip()
    elif os.path.isfile(rel_json):
        version = js(rel_json).get('version')
    return {
        'version': version,
        'release_id': release_id(version),
        'dll_sha256': sha(dll) if os.path.isfile(dll) else None,
        'dll_path': dll,
        'game_dir': game,
        'source': 'game_dir' if os.path.isfile(ver) else ('release_json' if os.path.isfile(rel_json) else 'missing'),
    }


def current_release():
    """优先部署目录；CI/离线时退回 readiness.json 里已生成的发布元数据。"""
    m = release_meta()
    if m.get('version') and m.get('dll_sha256'):
        return m
    if exists(READINESS):
        try:
            r = js(full(READINESS)).get('release') or {}
            if r.get('version') and r.get('dll_sha256'):
                return {
                    'version': r.get('version'),
                    'release_id': r.get('release_id') or release_id(r.get('version')),
                    'dll_sha256': r.get('dll_sha256'),
                    'dll_path': r.get('dll_path'),
                    'game_dir': r.get('game_dir'),
                    'source': 'readiness',
                }
        except Exception:
            pass
    return m


def load_plan():
    if not exists(PLAN):
        return None
    return js(full(PLAN))


def load_manifest(path=EVIDENCE):
    return js(full(path)) if exists(path) else None


def _case_detail(c, plan_case, errors):
    """校验单条证据；返回该用例是否可以作为 PASS 凭据。"""
    cerr = []
    cid = c.get('id') or '?'
    result = c.get('result')
    if result not in RESULTS:
        cerr.append('%s result=%s' % (cid, result))
    if plan_case:
        if c.get('feature') != plan_case.get('feature'):
            cerr.append('%s feature=%s（期望 %s）' % (cid, c.get('feature'), plan_case.get('feature')))
        if c.get('name') != plan_case.get('name'):
            cerr.append('%s name=%s（期望 %s）' % (cid, c.get('name'), plan_case.get('name')))
    if result == 'PASS':
        checks = c.get('checks') or []
        if not checks:
            cerr.append('%s PASS 缺检查项' % cid)
        for i, ch in enumerate(checks):
            if not (ch.get('name') or '').strip():
                cerr.append('%s 检查项 %d 缺名称' % (cid, i + 1))
            if ch.get('pass') is not True:
                cerr.append('%s 检查项 %d 未通过' % (cid, i + 1))
        log = c.get('log') or {}
        lp = full(log.get('path'))
        if not lp or not os.path.isfile(lp):
            cerr.append('%s 缺日志文件' % cid)
        elif not log.get('sha256') or sha(lp) != log.get('sha256'):
            cerr.append('%s 日志哈希不符' % cid)
        shots = c.get('screenshots') or []
        if not shots:
            cerr.append('%s PASS 缺截图' % cid)
        for i, s in enumerate(shots):
            sp = full(s.get('path'))
            if not sp or not os.path.isfile(sp):
                cerr.append('%s 截图 %d 不存在' % (cid, i + 1))
                continue
            if os.path.splitext(sp)[1].lower() not in IMAGE_EXT:
                cerr.append('%s 截图 %d 非图片' % (cid, i + 1))
            if not s.get('sha256') or sha(sp) != s.get('sha256'):
                cerr.append('%s 截图 %d 哈希不符' % (cid, i + 1))
        if not c.get('collected_at'):
            cerr.append('%s PASS 缺采集时间' % cid)
    for x in cerr:
        errors.append(x)
    return {'id': cid, 'result': result, 'valid': result == 'PASS' and not cerr,
            'errors': cerr, 'checks': len(c.get('checks') or []),
            'shot_count': len(c.get('screenshots') or []), 'case': c}


def validate(manifest_path=EVIDENCE, runtime_path=RUNTIME, release=None, require_all=False):
    """校验证据包，返回 ok / errors / summary / cases。

    PASS 必须同时满足：runtime 声明 PASS、证据 result=PASS、检查项全过、
    日志存在且哈希一致、至少一张截图存在且哈希一致、发布 ID 与 DLL 哈希一致。
    BLOCKED 可以没有证据；FAIL 本身就让门禁红。
    """
    errors = []
    plan = load_plan()
    plan_cases = {}
    if not plan:
        errors.append('缺证据计划：%s' % PLAN)
    else:
        if plan.get('schema') != PLAN_SCHEMA:
            errors.append('证据计划 schema=%s' % plan.get('schema'))
        for c in plan.get('cases') or []:
            cid = c.get('id')
            if not cid or cid in plan_cases:
                errors.append('证据计划用例重复/空：%s' % cid)
            else:
                plan_cases[cid] = c
    plan_ids = set(plan_cases)
    if plan_ids != {'R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'R8'}:
        errors.append('证据计划用例集合不符：%s' % sorted(plan_ids))

    try:
        rt = js(full(runtime_path)) if exists(runtime_path) else {'cases': []}
    except Exception as e:
        rt = {'cases': []}
        errors.append('runtime_regression 解析失败：%s' % e)
    rt_cases = {c.get('id'): c for c in (rt.get('cases') or []) if c.get('id')}
    rt_pass = {i for i, c in rt_cases.items() if c.get('result') == 'PASS'}
    rt_fail = {i for i, c in rt_cases.items() if c.get('result') == 'FAIL'}

    manifest = None
    if exists(manifest_path):
        try:
            manifest = js(full(manifest_path))
        except Exception as e:
            errors.append('evidence.json 解析失败：%s' % e)

    expected = release or current_release()
    ev_pass = set()
    details = {}

    if not manifest:
        if rt_pass:
            errors.append('runtime 声明 PASS 但缺 evidence.json：%s' % ','.join(sorted(rt_pass)))
        summary = {'plan_total': len(plan_ids), 'manifest_cases': 0, 'pass': 0,
                   'fail': 0, 'blocked': 0, 'valid_pass': 0}
        return {'ok': not errors, 'errors': errors, 'summary': summary, 'cases': details,
                'release': expected, 'manifest': None}

    if manifest.get('schema') != SCHEMA:
        errors.append('evidence schema=%s' % manifest.get('schema'))
    rel_block = manifest.get('release') or {}
    exp_id = expected.get('release_id') or release_id(expected.get('version'))
    rel_id = rel_block.get('release_id') or release_id(rel_block.get('version'))
    if exp_id:
        if rel_id != exp_id:
            errors.append('证据发布 ID 与当前发布不符：%s != %s' % (rel_id, exp_id))
    elif rt_pass:
        errors.append('找不到当前发布 ID；PASS 不能绑定版本')
    if expected.get('dll_sha256'):
        if rel_block.get('dll_sha256') != expected.get('dll_sha256'):
            errors.append('证据 DLL 哈希与当前发布不符')
    elif rt_pass:
        errors.append('找不到当前发布 DLL 哈希；PASS 不能绑定产物')

    seen = {}
    for c in manifest.get('cases') or []:
        cid = c.get('id')
        if not cid:
            errors.append('证据用例缺 id')
            continue
        if cid in seen:
            errors.append('证据用例重复：%s' % cid)
            continue
        seen[cid] = c
        details[cid] = _case_detail(c, plan_cases.get(cid), errors)
        if c.get('result') == 'PASS':
            ev_pass.add(cid)
        if c.get('result') == 'FAIL':
            errors.append('%s 证据结果为 FAIL（门禁直接红）' % cid)
        if c.get('result') == 'PASS' and cid not in plan_ids:
            errors.append('%s 不在证据计划中' % cid)

    missing_plan = plan_ids - set(seen)
    if require_all and missing_plan:
        errors.append('证据包缺用例：%s' % ','.join(sorted(missing_plan)))
    for cid in rt_pass:
        if cid not in plan_ids:
            errors.append('runtime PASS 不在证据计划：%s' % cid)
        if cid not in ev_pass:
            errors.append('runtime 声明 %s PASS，但证据包没有 PASS' % cid)
    for cid in ev_pass:
        if cid not in rt_pass:
            errors.append('证据声明 %s PASS，但 runtime_regression 不是 PASS' % cid)
    for cid in rt_fail:
        errors.append('runtime 声明 %s FAIL（门禁直接红）' % cid)
    for cid in rt_fail:
        if cid in ev_pass:
            errors.append('%s runtime FAIL 但证据 PASS' % cid)

    summary = {
        'plan_total': len(plan_ids),
        'manifest_cases': len(seen),
        'pass': len(ev_pass),
        'fail': sum(1 for c in seen.values() if c.get('result') == 'FAIL'),
        'blocked': sum(1 for c in seen.values() if c.get('result') == 'BLOCKED'),
        'valid_pass': sum(1 for d in details.values() if d.get('valid')),
        'missing': len(missing_plan),
    }
    return {'ok': not errors, 'errors': errors, 'summary': summary, 'cases': details,
            'release': expected, 'manifest': manifest}


# ---------------------------------------------------------------------------
# 发布族单入口：evidence（采集 R1–R8 证据）→ readiness（就绪矩阵）
# 历史上 tools/collect_release_evidence.py 与 tools/release_readiness.py 已合并，
# 共享 schema / 发布元数据 / 证据校验仍只在本文件实现一份。
# ---------------------------------------------------------------------------
EVIDENCE_DIR = 'build/specs/release/evidence'
FEATURES = os.path.join(ROOT, 'build/specs/audit/features.json')
RISK = os.path.join(ROOT, 'build/specs/audit/risk_invariants.json')
OUT_DIR = os.path.join(ROOT, 'build/specs/release')
OUT_JSON = os.path.join(OUT_DIR, 'readiness.json')
OUT_MD = os.path.join(ROOT, '../artifacts/release_readiness.md')


def collect_plan():
    p = load_plan()
    if not p:
        raise SystemExit('缺证据计划：%s' % PLAN)
    return p


def blank_manifest(release):
    return {
        'schema': SCHEMA,
        'generated_by': 'tools/release_evidence.py evidence',
        'release': {
            'version': release.get('version'),
            'release_id': release.get('release_id'),
            'dll_sha256': release.get('dll_sha256'),
            'dll_path': release.get('dll_path'),
            'game_dir': release.get('game_dir'),
        },
        'host': platform.node(),
        'created_at': now(),
        'updated_at': now(),
        'cases': [],
    }


def save_manifest(m):
    m['updated_at'] = now()
    wr(full(EVIDENCE), json.dumps(m, ensure_ascii=False, indent=2) + '\n')


def copy_artifact(src, dest_dir, name):
    src = os.path.abspath(src)
    dest = os.path.join(dest_dir, name)
    os.makedirs(dest_dir, exist_ok=True)
    if os.path.abspath(src) != os.path.abspath(dest):
        shutil.copy2(src, dest)
    return {'path': rel(dest), 'sha256': sha(dest), 'bytes': os.path.getsize(dest)}


def sync_runtime(manifest):
    plan = collect_plan()
    rt = js(full(RUNTIME)) if exists(RUNTIME) else {'schema': 'sr.audit.runtime/1', 'cases': []}
    existing = {c.get('id'): c for c in (rt.get('cases') or []) if c.get('id')}
    evidence = {c.get('id'): c for c in (manifest.get('cases') or []) if c.get('id')}
    rows = []
    for pc in plan.get('cases') or []:
        cid = pc['id']
        row = existing.get(cid) or {
            'id': cid, 'name': pc.get('name'), 'test': '%s %s' % (cid, pc.get('name')),
            'result': 'BLOCKED', 'evidence': '未执行：尚无实机取证',
        }
        ec = evidence.get(cid)
        if ec:
            row['result'] = ec.get('result')
            row['collected_at'] = ec.get('collected_at')
            row['evidence'] = 'evidence.json#%s' % cid
        rows.append(row)
    for cid, row in existing.items():
        if cid not in {p['id'] for p in plan.get('cases') or []}:
            rows.append(row)
    rt['cases'] = rows
    rt['updated_at'] = now()
    if any(r.get('result') == 'PASS' for r in rows) and not any(r.get('result') in ('BLOCKED', 'FAIL') for r in rows):
        rt['blocked_reason'] = '无；R1–R8 已采集'
    elif any(r.get('result') in ('BLOCKED', 'FAIL') for r in rows):
        rt['blocked_reason'] = '仍有未闭合用例：' + '、'.join(
            '%s:%s' % (r.get('id'), r.get('result')) for r in rows
            if r.get('result') in ('BLOCKED', 'FAIL'))
    wr(full(RUNTIME), json.dumps(rt, ensure_ascii=False, indent=2) + '\n')


def print_plan(plan):
    print('== R1–R8 证据清单 ==')
    for c in plan.get('cases') or []:
        print('\n[%s] %s (%s)' % (c.get('id'), c.get('name'), c.get('feature')))
        for i, s in enumerate(c.get('steps') or [], 1):
            print('  %d. %s' % (i, s))
        for e in c.get('expect') or []:
            print('  期望：' + e)
    print('\n采集：--case <ID> --result PASS --check "<观察>" --shot <图片> [--log <日志>]')


def print_status(plan, manifest):
    v = validate()
    cases = {c.get('id'): c for c in (manifest or {}).get('cases') or []}
    print('== 证据包状态 ==')
    print('  evidence : %s' % (EVIDENCE if manifest else '未生成'))
    bound = ((manifest or {}).get('release') or {}).get('version', '?')
    current = ((v.get('release') or {}).get('version'))
    print('  release  : %s' % bound)
    if current and current != bound:
        print('  current  : %s（发布 ID / DLL 哈希一致，证据继续有效）' % current)
    for pc in plan.get('cases') or []:
        cid = pc.get('id')
        c = cases.get(cid)
        if not c:
            print('  %-3s %-18s MISSING' % (cid, pc.get('name')))
            continue
        print('  %-3s %-18s %-7s checks=%d shots=%d' % (
            cid, pc.get('name'), c.get('result'),
            len(c.get('checks') or []), len(c.get('screenshots') or [])))
    s = v.get('summary') or {}
    print('  coverage : %d/%d PASS（valid=%d）' % (
        s.get('pass', 0), s.get('plan_total', 0), s.get('valid_pass', 0)))
    if v.get('errors'):
        print('  gate     : FAIL')
        for e in v.get('errors')[:6]:
            print('    - ' + e)
        return 1
    print('  gate     : OK（无伪造 PASS）')
    return 0


def record(plan, args):
    case = next((c for c in (plan.get('cases') or []) if c.get('id') == args.case), None)
    if not case:
        raise SystemExit('未知用例：%s（先 --list）' % args.case)
    result = args.result.upper()
    if result not in RESULTS:
        raise SystemExit('result 只能是 PASS / FAIL / BLOCKED')

    release = release_meta(args.game_dir)
    if not release.get('version') or not release.get('dll_sha256'):
        raise SystemExit('找不到当前发布版本/哈希：先 build.ps1 -Deploy，或设 UCH_GAMEDIR')

    manifest = load_manifest()
    if manifest:
        mrel = manifest.get('release') or {}
        old_id = mrel.get('release_id') or release_id(mrel.get('version'))
        if not old_id or old_id != release.get('release_id'):
            raise SystemExit('evidence.json 绑定的是旧发布 %s；先备份并 --init 重新采集' %
                             (mrel.get('version') or '?'))
        manifest['release'] = blank_manifest(release)['release']
    if not manifest:
        manifest = blank_manifest(release)

    default_log = os.path.join(release.get('game_dir') or '', 'BepInEx', 'LogOutput.log')
    log_path = args.log or default_log
    if result == 'PASS':
        if not args.check:
            raise SystemExit('PASS 至少需要一条 --check（写你实际观察到的结果）')
        if not os.path.isfile(log_path):
            raise SystemExit('PASS 需要日志文件：%s' % log_path)
        if not args.shot:
            raise SystemExit('PASS 至少需要一张 --shot 截图')

    rid = release.get('release_id') or 'unknown'
    bundle = full(os.path.join(EVIDENCE_DIR, rid, case['id']))
    log_obj = None
    if os.path.isfile(log_path):
        log_obj = copy_artifact(log_path, bundle, 'LogOutput.log')
    shots = []
    for i, s in enumerate(args.shot or [], 1):
        if not os.path.isfile(s):
            raise SystemExit('截图不存在：%s' % s)
        name = os.path.basename(s)
        if os.path.exists(os.path.join(bundle, 'screenshots', name)):
            name = '%02d-%s' % (i, name)
        shots.append(copy_artifact(s, os.path.join(bundle, 'screenshots'), name))

    checks = []
    for x in args.check or []:
        x = x.strip()
        if x:
            checks.append({'name': x, 'pass': result == 'PASS'})

    entry = {
        'id': case['id'],
        'feature': case['feature'],
        'name': case['name'],
        'result': result,
        'collected_at': now(),
        'checks': checks,
        'log': log_obj,
        'screenshots': shots,
        'bundle': rel(bundle),
        'note': args.note or '',
    }
    cases = [c for c in (manifest.get('cases') or []) if c.get('id') != case['id']]
    cases.append(entry)
    cases.sort(key=lambda c: c.get('id'))
    manifest['cases'] = cases
    save_manifest(manifest)
    sync_runtime(manifest)
    print('[evidence] %s %s / checks=%d / shots=%d' % (case['id'], result, len(checks), len(shots)))
    print('[evidence] 已写 %s' % EVIDENCE)
    return print_status(plan, manifest)


def evidence_main(argv=None):
    ap = argparse.ArgumentParser(prog='release_evidence.py evidence')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--status', action='store_true')
    ap.add_argument('--init', action='store_true', help='清空并重建空证据包')
    ap.add_argument('--finalize', action='store_true')
    ap.add_argument('--case')
    ap.add_argument('--result', choices=['PASS', 'FAIL', 'BLOCKED'])
    ap.add_argument('--check', action='append', default=[])
    ap.add_argument('--shot', action='append', default=[])
    ap.add_argument('--log')
    ap.add_argument('--note')
    ap.add_argument('--game-dir')
    a = ap.parse_args(argv)

    plan = collect_plan()
    if a.list:
        print_plan(plan)
        return 0
    if a.init:
        release = release_meta(a.game_dir)
        if not release.get('version') or not release.get('dll_sha256'):
            raise SystemExit('找不到当前发布版本/哈希：先 build.ps1 -Deploy')
        save_manifest(blank_manifest(release))
        print('[evidence] 已重建 %s' % EVIDENCE)
        return 0
    if a.case:
        if not a.result:
            raise SystemExit('--case 需要同时给 --result PASS/FAIL/BLOCKED')
        return record(plan, a)
    if a.finalize:
        v = validate(require_all=True)
        if not v.get('ok'):
            print('[evidence] FAIL')
            for e in v.get('errors') or []:
                print('  - ' + e)
            return 1
        s = v.get('summary') or {}
        print('[evidence] PASS %d/%d；可运行 python tools/release_evidence.py readiness --write' %
              (s.get('pass', 0), s.get('plan_total', 0)))
        return 0

    return print_status(plan, load_manifest())


def load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def risk_of(row):
    fid = row.get('id') or ''
    if fid in HIGH_RISK:
        return 'high'
    flags = row.get('flags') or []
    if row.get('status') in ('已修复', '已登记') or '全场景查找' in flags or 'Camera.main' in flags:
        return 'medium'
    return 'low'


def readiness_main(argv=None):
    ap = argparse.ArgumentParser(prog='release_evidence.py readiness')
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args(argv)
    if not os.path.exists(FEATURES):
        print('缺 features.json；先跑 release_evidence.py audit --write')
        return 1
    features = load_json(FEATURES)
    runtime = load_json(RUNTIME) if os.path.exists(RUNTIME) else {'cases': []}
    cases = {c.get('id'): c for c in (runtime.get('cases') or [])}
    risk_rows = load_json(RISK).get('rows') or [] if os.path.exists(RISK) else []
    risk_ids = {r.get('id') for r in risk_rows if r.get('id')}
    release = current_release()
    validation = validate(release=release)
    details = validation.get('cases') or {}
    plan = load_plan() or {'cases': []}
    case_for = {c.get('feature'): c.get('id') for c in (plan.get('cases') or [])}

    rows = []
    for f in features.get('rows') or []:
        fid = f.get('id') or ''
        name = f.get('name') or fid
        risk = risk_of(f)
        case = cases.get(case_for.get(fid))
        if case:
            cid = case.get('id') or '?'
            rt_status = case.get('result') or 'BLOCKED'
            detail = details.get(cid) or {}
            ev_case = detail.get('case') or {}
            if rt_status == 'PASS':
                if detail.get('valid') and validation.get('ok'):
                    runtime_status = 'PASS'
                    evidence = 'runtime_regression.json#%s + evidence.json#%s' % (cid, cid)
                else:
                    runtime_status = 'UNVERIFIED'
                    evidence = 'runtime PASS 未绑定有效证据（AUDIT-002）'
            elif ev_case.get('result') == 'FAIL':
                runtime_status = 'FAIL'
                evidence = 'evidence.json#%s' % cid
            elif ev_case.get('result') == 'PASS':
                runtime_status = 'UNVERIFIED'
                evidence = '证据 PASS 未同步到 runtime_regression'
            else:
                runtime_status = rt_status
                evidence = 'runtime_regression.json#%s + RISK-001' % cid
        elif risk == 'high':
            runtime_status = 'NOT_COVERED'
            evidence = 'RISK-001 / 源码 + PureTests；无对应实机用例'
        else:
            runtime_status = 'STATIC_ONLY'
            evidence = 'AUDIT-001 静态结论'
        rollback = '关闭功能开关；必要时 build.ps1 -Rollback'
        rows.append({
            'id': fid, 'name': name, 'risk': risk,
            'status': f.get('status') or '?', 'fix': f.get('fix'),
            'runtime_status': runtime_status, 'evidence': evidence, 'rollback': rollback,
        })

    blockers = []
    for r in rows:
        if r['runtime_status'] in ('BLOCKED', 'FAIL', 'UNVERIFIED'):
            blockers.append(r['name'] + ':' + r['runtime_status'])
        elif r['risk'] == 'high' and r['runtime_status'] == 'NOT_COVERED':
            blockers.append(r['name'] + ':NOT_COVERED')
    decision = 'HOLD' if blockers else 'GO'
    reason = ('运行时证据未闭合：' + '、'.join(blockers)) if blockers else '高风险运行时证据齐全'
    high_rows = [r for r in rows if r['risk'] == 'high']

    data = {
        'schema': 'sr.release.readiness/1', 'decision': decision, 'reason': reason,
        'feature_count': len(rows), 'high_count': len(high_rows), 'blockers': blockers,
        'risk_invariants': sorted(risk_ids),
        'release': {
            'version': release.get('version'), 'release_id': release.get('release_id'),
            'dll_sha256': release.get('dll_sha256'), 'dll_path': release.get('dll_path'),
            'source': release.get('source'),
        },
        'evidence': {
            'path': EVIDENCE if exists(EVIDENCE) else None,
            'gate': 'AUDIT-002', 'summary': validation.get('summary'),
            'errors': validation.get('errors'),
        },
        'rows': rows,
    }

    print('[readiness] %s / %d rows / %d high / blockers=%d' %
          (decision, len(rows), len(high_rows), len(blockers)))
    print('[readiness] ' + reason)
    if not a.write:
        return 0
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(OUT_JSON, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write('\n')

    md = []
    md.append('# SR_UCH 发布就绪矩阵\n')
    md.append('目标：%d 个功能都有风险级别、运行时证据状态、回滚路径；高风险无实机证据时整体判定 `HOLD`，不允许悄悄 `GO`。\n' % len(rows))
    md.append('## 判定\n')
    md.append('| 项 | 值 |')
    md.append('|---|---|')
    md.append('| 结论 | **%s** |' % decision)
    md.append('| 功能 / 高风险 | %d / %d |' % (len(rows), len(high_rows)))
    md.append('| 阻塞项 | %d |' % len(blockers))
    md.append('| 发布 | %s |' % (release.get('version') or '未找到部署版本'))
    md.append('| 证据门 | `AUDIT-002`（%d/%d PASS） |' % (
        (validation.get('summary') or {}).get('valid_pass', 0),
        (validation.get('summary') or {}).get('plan_total', 0)))
    md.append('| 原因 | %s |' % reason)
    md.append('')
    md.append('## 证据包\n')
    md.append('| 用例 | 功能 | 结果 | 检查项 | 截图 | 凭据校验 |')
    md.append('|---|---|---|---|---|---|')
    for pc in plan.get('cases') or []:
        cid = pc.get('id')
        d = details.get(cid) or {}
        c = d.get('case') or {}
        result = c.get('result') or 'MISSING'
        checks = d.get('checks', 0) if d else 0
        shots = d.get('shot_count', 0) if d else 0
        valid = 'PASS' if d.get('valid') and validation.get('ok') else ('缺失' if not c else '未通过')
        md.append('| %s | %s | %s | %d | %d | %s |' % (
            cid, pc.get('name'), result, checks, shots, valid))
    md.append('')
    md.append('采集步骤与命令见 `docs/REPORTS.md 第 3 节`；`PASS` 不是手填，必须由 `AUDIT-002` 校验日志/截图/哈希。\n')
    md.append('## 功能矩阵\n')
    md.append('| 功能 | 风险 | 审查 | 运行时 | 回滚 |')
    md.append('|---|---|---|---|---|')
    for r in rows:
        md.append('| %s | %s | %s | %s | %s |' % (
            r['name'], r['risk'], r['status'], r['runtime_status'], r['rollback']))
    md.append('')
    md.append('## 口径\n')
    md.append('- `BLOCKED` / `FAIL` / `UNVERIFIED`：不允许写成 `PASS`；高风险 `NOT_COVERED` 也计入阻塞。')
    md.append('- `PASS` 必须同时满足：`runtime_regression` 为 PASS、`evidence.json` 为 PASS、检查项全过、日志/截图存在且哈希一致、发布 ID 与 DLL 哈希绑定当前发布。')
    md.append('- `STATIC_ONLY`：只有 `AUDIT-001` 静态结论，不代表引擎运行时通过。')
    md.append('- `GO` 只在没有阻塞项时成立；当前结论由脚本自动计算，不手填。')
    md.append('')
    md.append('## 复现')
    md.append('```')
    md.append('cd D:\\RS_TFS\\CC\\SR_UCH')
    md.append('python tools/release_evidence.py evidence --status')
    md.append('python tools/release_evidence.py evidence --finalize')
    md.append('python tools/release_evidence.py readiness --write')
    md.append('python tools/uch.py verify --strict')
    md.append('```')
    md.append('')
    with open(OUT_MD, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(md))
    print('[readiness] 已写 ' + OUT_JSON)
    print('[readiness] 已写 ' + OUT_MD)
    return 0




# ---------------------------------------------------------------- 功能审查表
# 原先独立的 tools/audit_features.py 并到这里：审查表是发布证据的输入之一，同一处维护。
def af_rd(p):
    return io.open(p, encoding='utf-8-sig').read().replace('\r\n', '\n')

AF_SPEC = 'build/specs/features.spec.json'
AF_JSON = 'build/specs/audit/features.json'
AF_MD = '../artifacts/feature_audit.md'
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




def feature_meta():
    spec = json.loads(af_rd(AF_SPEC))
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
            text = af_rd(os.path.join(d, f))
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


def audit_main():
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
        io.open(AF_JSON, 'wb').write(body.encode('utf-8'))
        lines = ['# 全量功能逻辑审查表', '',
                 '## 范围与方法', '',
                 '覆盖 %d 组 / %d 个功能。每条按 8 个维度核对：开关可逆、模式门控、状态机、幂等、场景生命周期、主机/客机、失效可见、性能。' % (len(set(groups.values())), len(feats)),
                 '结论分三档：`通过（静态）` = 源码核对未见 P0/P1；`已修复` = 本轮修掉 P1 并由 `AUDIT-001` 锁契约；`已登记` = P2，只记录不改行为。',
                 '', '生成：`python tools/release_evidence.py audit --write`；结论齐备后由 `AUDIT-001` 校验。',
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
        io.open(AF_MD, 'wb').write('\n'.join(lines).encode('utf-8'))
        print('[audit] %d 行 → %s / %s（缺 %s；待复核 %d）' % (
            len(rows), AF_MD, AF_JSON, missing or '无', data['pending']))
        return 0 if not missing and data['pending'] == 0 else 1
    print(body)
    return 0


def cli():
    if len(sys.argv) > 1 and sys.argv[1] == 'audit':
        return audit_main()
    if len(sys.argv) > 1 and sys.argv[1] in ('evidence', 'readiness'):
        cmd, argv = sys.argv[1], sys.argv[2:]
    elif len(sys.argv) > 1 and sys.argv[1].startswith('-'):
        cmd, argv = 'evidence', sys.argv[1:]  # 兼容旧的 --status/--list 直调
    else:
        print('用法: release_evidence.py evidence [...] | readiness [--write] | audit [--write]')
        return 2
    return evidence_main(argv) if cmd == 'evidence' else readiness_main(argv)


if __name__ == '__main__':
    sys.exit(cli())

