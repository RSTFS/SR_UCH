#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR_UCH 统一维护入口（日常只记四个命令）。

  python tools/maintain.py status              # 只读汇总：门禁/发布/就绪/证据/新鲜度
  python tools/maintain.py verify [--build]    # 统一守卫；--build 再跑构建校验 + PureTests
  python tools/maintain.py release [--dry-run] # Verify -> PureTests -> Deploy -> VerifyRelease -> readiness
  python tools/maintain.py evidence [args]     # 透传 release_evidence.py evidence

设计原则：不新增第二套判定。所有结果都来自既有脚本或既有 JSON。
"""
import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CC = os.path.dirname(ROOT)
GENDIR = os.path.join(ROOT, 'build/specs/generated')
FACTS = os.path.join(GENDIR, 'facts.generated.json')
MANIFEST = os.path.join(GENDIR, 'verify.manifest.json')
READINESS = os.path.join(ROOT, 'build/specs/release/readiness.json')

sys.path.insert(0, os.path.join(ROOT, 'tools'))
import release_evidence as ev


def rd_json(p, default=None):
    if not os.path.isfile(p):
        return default
    with open(p, encoding='utf-8-sig') as f:
        return json.load(f)


def run(cmd, cwd=ROOT):
    shown = list(cmd)
    if shown and shown[0] == sys.executable:
        shown[0] = 'python'
    print('$ ' + ' '.join(shown))
    return subprocess.run(cmd, cwd=cwd).returncode


def _freshness(mf):
    ignore = ('build/.cache/', 'build/rsp/', 'build/specs/release/', 'bin/', 'obj/',
              'tests/bin/', 'tests/obj/', 'tools/__pycache__/')
    if not os.path.isfile(MANIFEST):
        return {'verified_at': None, 'verify_stale': True, 'newer_sources': []}
    verified_at = datetime.datetime.fromtimestamp(os.path.getmtime(MANIFEST)).strftime('%Y-%m-%d %H:%M:%S')
    newer = []
    for p in (mf.get('source_hashes') or {}):
        norm = p.replace('\\', '/')
        if norm.startswith(ignore):
            continue
        ap = p if os.path.isabs(p) else os.path.join(ROOT, p)
        if os.path.isfile(ap) and os.path.getmtime(ap) > os.path.getmtime(MANIFEST):
            newer.append(norm)
    return {'verified_at': verified_at, 'verify_stale': bool(newer), 'newer_sources': sorted(newer)}


def _snapshot():
    facts = rd_json(FACTS, {}) or {}
    mf = rd_json(MANIFEST, {}) or {}
    counts = mf.get('counts') or {}
    ready = rd_json(READINESS, {}) or {}
    v = ev.validate()
    rel = ev.current_release()
    fresh = _freshness(mf)
    return {
        'features': facts.get('features'),
        'groups': facts.get('groups'),
        'gates_total': counts.get('total'),
        'gates_ok': counts.get('ok'),
        'gates_fail': counts.get('fail'),
        'verified_at': fresh['verified_at'],
        'verify_stale': fresh['verify_stale'],
        'newer_sources': fresh['newer_sources'],
        'release': rel.get('version'),
        'dll_sha256': rel.get('dll_sha256'),
        'decision': ready.get('decision'),
        'blockers': ready.get('blockers') or [],
        'evidence': v.get('summary') or {},
        'evidence_errors': v.get('errors') or [],
    }


def cmd_status(args):
    s = _snapshot()
    if getattr(args, 'json', False):
        print(json.dumps(s, ensure_ascii=False, indent=2))
        return 1 if (s.get('gates_fail') or s.get('evidence_errors')) else 0
    gates = '%s/%s' % (s['gates_ok'], s['gates_total']) if s.get('gates_total') is not None else '未运行'
    if s.get('gates_fail'):
        gates += '  FAIL=%s' % s['gates_fail']
    evs = s.get('evidence') or {}
    print('== SR_UCH status ==')
    print('  spec      : %s 功能 / %s 组' % (s.get('features'), s.get('groups')))
    print('  gates     : %s' % gates)
    print('  verify    : %s' % (s.get('verified_at') or '未运行'))
    if s.get('verify_stale'):
        newer = s.get('newer_sources') or []
        print('             源码有 %d 项更新，门禁结果可能过期' % len(newer))
        for p in newer[:3]:
            print('             - %s' % p)
    print('  release   : %s' % (s.get('release') or '未找到部署版本'))
    print('  decision  : %s（%d 阻塞）' % (s.get('decision') or '?', len(s.get('blockers') or [])))
    print('  evidence  : %d/%d PASS（missing %d）' % (
        evs.get('pass', 0), evs.get('plan_total', 0), evs.get('missing', 0)))
    if s.get('blockers'):
        print('  blockers  : ' + '、'.join(s['blockers']))
    if s.get('evidence_errors'):
        print('  evidence  : FAIL')
        for e in s['evidence_errors'][:3]:
            print('    - ' + e)
    if s.get('decision') == 'HOLD' and evs.get('pass', 0) < evs.get('plan_total', 0):
        print('  next      : python tools/maintain.py evidence --list')
    elif s.get('gates_fail'):
        print('  next      : python tools/maintain.py verify')
    else:
        print('  next      : python tools/maintain.py release')
    return 1 if (s.get('gates_fail') or s.get('evidence_errors')) else 0


def cmd_verify(args):
    if args.build:
        ps = _pwsh()
        if not ps:
            print('[maintain] 找不到 pwsh；不能跑 build.ps1')
            return 1
        rc = run([ps, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                  os.path.join(CC, 'build.ps1'), '-Verify'], cwd=CC)
        if rc != 0:
            return rc
        return run_puretests()
    return run([sys.executable, 'tools/uch.py', 'verify', '--strict'], cwd=ROOT)


def _pwsh():
    return shutil.which('pwsh') or shutil.which('powershell')


def _dotnet():
    p = shutil.which('dotnet')
    if p:
        return p
    for c in (r'C:\Program Files\dotnet\dotnet.exe', r'C:\Program Files (x86)\dotnet\dotnet.exe'):
        if os.path.isfile(c):
            return c
    return None


def run_puretests():
    dotnet = _dotnet()
    if not dotnet:
        print('[maintain] 找不到 dotnet；不能跑 PureTests')
        return 1
    return run([dotnet, 'run', '--project', 'tests/SR_UCH.Pure.Tests.csproj', '-c', 'Release'], cwd=ROOT)


def cmd_release(args):
    ps = _pwsh()
    if not ps:
        print('[maintain] 找不到 pwsh；不能跑 build.ps1')
        return 1
    build_ps = os.path.join(CC, 'build.ps1')

    print('\n== 全链路校验 ==')
    rc = run([ps, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', build_ps, '-Verify'], cwd=CC)
    if rc != 0:
        print('[maintain] 停在：全链路校验（exit=%d）' % rc)
        return rc

    print('\n== PureTests ==')
    rc = run_puretests()
    if rc != 0:
        print('[maintain] 停在：PureTests（exit=%d）' % rc)
        return rc

    if getattr(args, 'dry_run', False):
        print('\n== 发布就绪（只读） ==')
        rc = run([sys.executable, 'tools/release_evidence.py', 'readiness'], cwd=ROOT)
        print('\n== 证据状态 ==')
        rc2 = run([sys.executable, 'tools/release_evidence.py', 'evidence', '--status'], cwd=ROOT)
        print()
        st = cmd_status(argparse.Namespace(json=False))
        print('\n[maintain] dry-run：未部署、未改写就绪报告')
        return rc or rc2 or st

    print('\n== 部署 ==')
    rc = run([ps, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', build_ps, '-Deploy'], cwd=CC)
    if rc != 0:
        print('[maintain] 停在：部署（exit=%d）' % rc)
        return rc

    print('\n== 发布自校验 ==')
    rc = run([ps, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', build_ps, '-VerifyRelease'], cwd=CC)
    if rc != 0:
        print('[maintain] 停在：发布自校验（exit=%d）' % rc)
        return rc

    print('\n== 重算发布就绪 ==')
    rc = run([sys.executable, 'tools/release_evidence.py', 'readiness', '--write'], cwd=ROOT)
    if rc != 0:
        return rc
    print('\n== 证据状态 ==')
    rc = run([sys.executable, 'tools/release_evidence.py', 'evidence', '--status'], cwd=ROOT)
    print()
    st = cmd_status(argparse.Namespace(json=False))
    return rc or st


def cmd_evidence(args, extra=None):
    extra = list(extra or []) + list(args.args or [])
    if not extra:
        extra = ['--status']
    return run([sys.executable, 'tools/release_evidence.py', 'evidence'] + extra, cwd=ROOT)


def main():
    ap = argparse.ArgumentParser(description='SR_UCH 统一维护入口')
    sub = ap.add_subparsers(dest='cmd')
    p = sub.add_parser('status')
    p.add_argument('--json', action='store_true')
    p = sub.add_parser('verify')
    p.add_argument('--build', action='store_true')
    p = sub.add_parser('release')
    p.add_argument('--dry-run', '--no-deploy', dest='dry_run', action='store_true')
    p = sub.add_parser('evidence')
    p.add_argument('args', nargs=argparse.REMAINDER)
    a, unknown = ap.parse_known_args()
    if a.cmd in (None, 'status'):
        return cmd_status(a)
    if a.cmd == 'verify':
        return cmd_verify(a)
    if a.cmd == 'release':
        if unknown:
            ap.error('unrecognized arguments: ' + ' '.join(unknown))
        return cmd_release(a)
    if a.cmd == 'evidence':
        return cmd_evidence(a, unknown)
    ap.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
