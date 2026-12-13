#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR_UCH 唯一维护入口（零外部依赖，Python 3.8+）。

  uch.py verify [--strict]       统一回归：固定 CHK 表 + 单一 manifest 基线
  uch.py seal                    登记生成器产物哈希（生成器写回产物后调用）
  uch.py smoke                   一条命令冒烟：读基线 + 环境诊断 + 双轨闸门
  uch.py doctor                  环境诊断，给出明确的下一步命令
  uch.py trace-gate              双轨退役闸门（批次覆盖率）
  uch.py rules --suite <name>    机械守卫唯一实现
  uch.py precompile              第一次真编译前的离线预检
  uch.py fingerprint --dump <.cs> 重比绑定表 + 变更影响报告（无需 DLL）
  uch.py fingerprint --strict-signatures  签名形状漂移也判红
  uch.py freeze-check            与已提交基线逐字节核对
  uch.py migrate [--dry-run]     列出/核对历轮结构改动是否齐备
  uch.py docs                    生成 docs/INDEX.md 单一文档入口
  uch.py add <Name>              生成功能骨架（无 pwsh 也能跑）
  uch.py remove <Name>           列出删除残渣清单
  uch.py analyze [--out FILE]    Awake 时序离线对账（装载顺序 + 门面注入前置）

设计原则：判定逻辑只有一份（spec_engine.py 派生 / uch_rules.py 守卫），
本入口统一调度、统一报告、统一基线；不再有第二套解析或转发薄壳。
"""
import argparse, datetime, glob, hashlib, io, json, os, re, shutil, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import maint_ops
import release_evidence
import uch_rules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
SPEC = 'build/specs/features.spec.json'
GENDIR = 'build/specs/generated'
MANIFEST = GENDIR + '/verify.manifest.json'
UCH_VERSION = 2
REQUIRED_SPEC_SCHEMA = 3
UCH_CHECKS = GENDIR + '/checks.generated.json'

# 这几个文件按设计就在 CC 父目录（编排脚本、纲领、反编译源码），不在 SR_UCH 仓库里。
# 于是 CI 单独克隆时它们必然缺失——那是运行环境差异，不是仓库缺陷，相关门禁记 INFO。
WORKSPACE_ONLY = ('build.ps1', 'SR_UCH-PROGRAM.md', 'Assembly-CSharp.decompiled.cs')


def parent_file(name):
    return os.path.join(ROOT, '..', name)


def standalone_clone():
    """父目录不是 CC 工作区（例如 CI 里单独克隆本仓库）时为 True。"""
    return not any(os.path.exists(parent_file(n)) for n in WORKSPACE_ONLY)


def rd(p):
    b = open(p, 'rb').read()
    if b.startswith(b'\xef\xbb\xbf'):
        b = b[3:]
    return b.decode('utf-8').replace('\r\n', '\n')


def wr(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'wb').write(s.encode('utf-8'))


def js(p):
    return json.loads(rd(p))


def sha(p):
    return hashlib.sha256(open(p, 'rb').read()).hexdigest()


def exists(p):
    return os.path.isfile(p)


# 构建中间产物目录：不是源码，不能进任何源码统计（obj 里是自动生成的 AssemblyAttributes.cs）。
PRUNE_DIRS = {'.git', 'obj', 'bin', '__pycache__', 'node_modules', '.vs'}


def cs_files(sub):
    out = []
    for dp, dn, fn in os.walk(sub):
        dn[:] = [d for d in dn if d not in PRUNE_DIRS]
        for f in sorted(fn):
            if f.endswith('.cs'):
                out.append(os.path.join(dp, f).replace('\\', '/'))
    return sorted(out)


def run_script(rel):
    try:
        r = subprocess.run([sys.executable, rel], cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
        tail = r.stdout.decode('utf-8', 'replace').strip().splitlines()
        last = tail[-1] if tail else '(no output)'
        return r.returncode == 0, 'exit=%d / %s' % (r.returncode, last[:110])
    except Exception as e:
        return False, '无法执行 %s: %s' % (rel, e)


# 运行时证据（进游戏后由 uch.py rules --update 写入）：由 spec 声明，不参与生成物哈希，
# 否则「跑完实机验证」本身就会把 GEN-002/GEN-004/MANIFEST-001 打红。
def runtime_evidence():
    try:
        return set(js(SPEC)['toolchain'].get('runtime_evidence') or [])
    except Exception:
        return set()


def gen_hashes(exclude_self=True):
    out = {}
    if not os.path.isdir(GENDIR):
        return out
    ev = runtime_evidence()
    for f in sorted(os.listdir(GENDIR)):
        p = GENDIR + '/' + f
        if not os.path.isfile(p):
            continue
        if exclude_self and f == 'verify.manifest.json':
            continue
        if f in ev:
            continue
        out[f] = sha(p)
    return out


def source_hashes():
    out = {}
    for d in ['SR_UCH', 'Features', 'Pure', 'tests', 'build', 'tools']:
        for dp, dn, fn in os.walk(d):
            for f in sorted(fn):
                p = os.path.join(dp, f).replace('\\', '/')
                if (f.endswith(('.cs', '.ps1', '.rsp', '.py', '.json', '.yml', '.props', '.targets'))
                        and p != MANIFEST):
                    out[p] = sha(p)
    out['MainPlugin.cs'] = sha('MainPlugin.cs')
    return out


# ---------------------------------------------------------------- 固定 CHK 表
# 每项 (id, 描述, 函数, 级别)：级别 fail 计入 FAIL；info 只报告。
# ID 与顺序稳定 —— 任何报告都引用同一套，不再出现 85/56/46/32 的口径漂移。
def _rules_quiet(action, *args):
    r = subprocess.run([sys.executable, 'tools/uch_rules.py', action] + list(args),
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return r.returncode, r.stdout.decode('utf-8', 'replace')


def C():
    s = js(SPEC)
    tc = s['toolchain']
    facts = js(GENDIR + '/facts.generated.json')
    checks = []
    # 单一引擎的纯函数（facts_block / status_doc）在生成器与守卫间共用；
    # 延迟 import 并还原 cwd：spec_engine 顶层有 os.chdir(ROOT)。
    _cwd = os.getcwd()
    try:
        import spec_engine as _SE
        SE = _SE
    finally:
        os.chdir(_cwd)

    def add(i, d, fn, level='fail'):
        checks.append((i, d, fn, level))

    # --- 环境 ---
    add('ENV-001', 'Python >= 3.8', lambda: (sys.version_info >= (3, 8), 'Python %d.%d.%d' % sys.version_info[:3]))
    add('ENV-002', 'pwsh 可用（生成器本体）',
        lambda: (shutil.which('pwsh') is not None, '本地需安装；CI 用 setup 自带'), 'info')
    add('ENV-003', 'dotnet 可用（真编译）',
        lambda: (shutil.which('dotnet') is not None, 'CI compile-gate / pure-tests 会跑'), 'info')
    add('ENV-004', 'UCH_MANAGED 已配置（全源码 IL）',
        lambda: (bool(os.environ.get('UCH_MANAGED') or os.environ.get('UCH_MANAGED_DIR')),
                 '未配置则跳过全源码 IL 编译，这是唯一硬缺口'), 'info')

    # --- 声明 ---
    add('SPEC-001', 'spec 存在且可解析',
        lambda: (exists(SPEC) and isinstance(s, dict) and
                 all(k in s for k in ['schema', 'groups', 'features', 'core_features', 'deployment', 'toolchain']) and
                 isinstance(s.get('schema'), int) and
                 isinstance(s.get('groups'), list) and isinstance(s.get('features'), list) and
                 isinstance(s.get('core_features'), list) and
                 isinstance(s.get('deployment'), dict) and isinstance(s.get('toolchain'), dict),
                 '%d 个顶层键，类型齐备' % len(s) if isinstance(s, dict) else '非对象'))
    add('SPEC-002', 'spec schema == %d' % REQUIRED_SPEC_SCHEMA,
        lambda: (s['schema'] == REQUIRED_SPEC_SCHEMA, 'schema=%s' % s['schema']))
    # 只比数量时「换掉一个 id、数量不变」不会红；这里逐集合对账：
    # 组 id ↔ 唯一源码清单的组键 / 磁盘 Features 文件，核心功能 ↔ 声明的文件。
    srcm_groups = set(js(GENDIR + '/sources.manifest.json')['groups'])
    gids = set(g['id'] for g in s['groups'])
    fids = set(f.get('id') for f in s['features'])
    core_files = [c.get('file') for c in s['core_features']]
    spec3_bad = []
    if (len(s['groups']), len(s['features']), len(s['core_features'])) != (
            facts['groups'], facts['features'], facts['core_features']):
        spec3_bad.append('数量与 facts 不符')
    if gids != srcm_groups:
        spec3_bad.append('组 id 与源码清单差 %d' % len(gids ^ srcm_groups))
    for g in gids:
        if not glob.glob('Features/' + g + '.*'):
            spec3_bad.append('组 %s 无磁盘源码' % g)
    if not all(isinstance(i, str) and i.startswith('sr.') for i in fids):
        spec3_bad.append('功能 id 形态异常')
    if not all(f and exists(f) for f in core_files):
        spec3_bad.append('核心功能声明的文件缺失')
    add('SPEC-003', '组/功能/核心功能逐集合与磁盘一致',
        lambda: (not spec3_bad, ', '.join(spec3_bad) or
                 '%d 组 / %d 功能 / %d 核心' % (len(gids), len(fids), len(core_files))))
    ids = [f.get('id') for f in s['features']]
    add('SPEC-004', 'feature id 唯一', lambda: (len(ids) == len(set(ids)), '%d 个 id' % len(ids)))
    need = ['entry', 'ci_entry_command', 'rsp_scope', 'api_level_scope', 'required_generated',
            'legacy_scripts', 'migrations', 'trace_gate', 'generated_policy']
    spec5_bad = []
    for k in need:
        if k not in tc:
            spec5_bad.append(k + ' 缺')
        elif tc[k] in (None, '', [], {}):
            spec5_bad.append(k + ' 为空')
    add('SPEC-005', 'toolchain 段完整且非空',
        lambda: (not spec5_bad, ', '.join(spec5_bad) or
                 '%d/%d 键' % (len(need) - len(spec5_bad), len(need))))

    # --- 元层冻结 ---
    def _all_rules():
        rc, out = _rules_quiet('run', '--suite', 'all', '--json')
        try:
            j = json.loads(out)
            return (rc == 0 and j['failed'] == 0 and j['total'] > 0,
                    '%d 项 / %d FAIL' % (j['total'], j['failed']))
        except Exception as e:
            return (False, '规则输出不可解析: %s' % e)
    add('META-001', '机械守卫唯一实现全绿', _all_rules)

    # --- 派生产物 ---
    add('GEN-001', 'generated/ 目录存在', lambda: (os.path.isdir(GENDIR), GENDIR))
    miss = [x for x in tc['required_generated'] if not exists(GENDIR + '/' + x)]
    gen_disk = set(f for f in os.listdir(GENDIR) if os.path.isfile(GENDIR + '/' + f))
    gen_req = set(tc['required_generated'])
    def _gen002():
        # 原实现只读 spec 自己声明的清单：把某项从 required_generated 删掉，守卫就跟着放宽。
        # 这里要求声明集合 == 磁盘实际生成物集合（除 verify.manifest.json），双向卡住。
        bad = []
        if miss: bad.append('缺 ' + ', '.join(miss))
        extra = gen_disk - gen_req - {'verify.manifest.json'} - runtime_evidence()
        if extra: bad.append('声明外: ' + ', '.join(sorted(extra)))
        orphan = gen_req - gen_disk
        if orphan: bad.append('声明了但不在磁盘: ' + ', '.join(sorted(orphan)))
        return (not bad, ', '.join(bad) or '%d 项与磁盘集合一致' % len(gen_req))
    add('GEN-002', '必需生成物齐备且与声明互卡', _gen002)
    badjson = []
    for f in sorted(os.listdir(GENDIR)):
        if f.endswith('.json'):
            try:
                js(GENDIR + '/' + f)
            except Exception as e:
                badjson.append(f)
    add('GEN-003', '生成物 JSON 全部可解析', lambda: (not badjson, ', '.join(badjson) or '全部 OK'))
    sealed = exists(MANIFEST) and bool(js(MANIFEST).get('generator_seal'))
    def _gen004():
        # 原实现：未 seal 直接返回 (True, ...) 且降级为 info —— 删掉 seal 字段就永远不再校验哈希。
        # fresh clone 自举会先 materialize（内含 seal），所以「未 seal」只可能是真缺件。
        if not sealed:
            return False, '未 seal（manifest 缺失或 generator_seal 为空）：跑 uch.py gen'
        h = js(MANIFEST)['generator_seal']['hashes']
        cur = gen_hashes()
        return (h == cur, '一致' if h == cur else '哈希漂移：跑 uch.py gen')
    add('GEN-004', '生成器产物哈希与 seal 一致', _gen004)
    srcm = js(GENDIR + '/sources.manifest.json')
    srclist = [x.replace('\\', '/') for x in srcm['compile']]
    miss_src = [x for x in srclist if not exists(x)]
    disk_cs = set(p.replace('\\', '/') for p in glob.glob('**/*.cs', recursive=True)
                  if not any(x in p for x in ('/bin/', '/obj/', '.cache')))
    want_cs = disk_cs - set(cs_files('tests'))  # tests/ 4 个桩不在主链编译清单
    def _gen005():
        # 原实现只查清单里的路径存在：清单漏写一个 .cs、或多写一个无关路径都不发现。
        bad = []
        if miss_src: bad.append('缺 %d 条' % len(miss_src))
        if set(srclist) != want_cs:
            d = set(srclist) ^ want_cs
            bad.append('清单与磁盘源码差 %d：%s' % (len(d), ', '.join(sorted(d)[:3])))
        return (not bad, ', '.join(bad) or '%d 条与磁盘源码集合一致' % len(srclist))
    add('GEN-005', '唯一源码清单与磁盘源码集合一致', _gen005)

    # --- 构建清单 ---
    rspgroups = [f for f in os.listdir('build/rsp') if f.startswith('feat_') and f.endswith('.rsp')]
    add('RSP-001', '单链构建：无 feat_*.rsp / 无 split 残留',
        lambda: (not rspgroups and not exists('build/rsp/sr_uch_core.rsp')
                 and not exists('build/rsp/sr_uch_contracts.rsp'),
                 'feat=%d / core=%s' % (len(rspgroups), exists('build/rsp/sr_uch_core.rsp'))))
    rspbad = []
    rsp_all = glob.glob('build/rsp/**/*.rsp', recursive=True)
    for p in rsp_all:
        b = open(p, 'rb').read()
        if not b.startswith(b'\xef\xbb\xbf') or b'\r\n' in b:
            rspbad.append(p)
    extra_rsp = [p for p in rsp_all if p.replace('\\', '/') != 'build/rsp/sr_uch.rsp']
    add('RSP-002', '全部 .rsp 为 BOM + LF 且单链只有 sr_uch.rsp',
        lambda: (not rspbad and not extra_rsp,
                 ', '.join(rspbad + [x + ' (多余)' for x in extra_rsp]) or '全部合规'))
    main_rsp = rd('build/rsp/sr_uch.rsp')
    n_src = len([l for l in main_rsp.splitlines() if re.search(r'\.cs"?\s*$', l)])
    add('RSP-003', 'sr_uch.rsp 源码数与 facts 一致',
        lambda: (n_src == facts['rsp_sources'], '%d / %d' % (n_src, facts['rsp_sources'])))
    rsp_scope = tc['rsp_scope']
    comp = set(x.replace('\\', '/') for x in js(GENDIR + '/sources.manifest.json')['compile'])
    def _inscope(f):
        for pat in rsp_scope['checked']:
            if pat == f:
                return True
            if '*' in pat:
                a, b = pat.split('*', 1)
                if f.startswith(a) and f.endswith(b):
                    return True
        return False
    rsp_ref_miss, rsp_checked = [], 0
    for f in sorted(os.listdir('build/rsp')):
        if not f.endswith('.rsp') or not _inscope(f):
            continue  # 外部插件清单按声明豁免
        for l in rd('build/rsp/' + f).splitlines():
            t = l.strip()
            if t.startswith('/'):
                continue
            m = re.search(r'([A-Za-z0-9_./\\-]+\.cs)"?\s*$', t)
            if m:
                rsp_checked += 1
                p = m.group(1).replace('\\', '/')
                if p not in comp:
                    rsp_ref_miss.append('%s:%s' % (f, p))
    add('RSP-004', '主链 rsp 源码行全部命中唯一源码清单',
        lambda: (not rsp_ref_miss and rsp_checked > 0,
                 '%d 行核对 / %d 条漂移（单链，外部清单 0 份）' %
                 (rsp_checked, len(rsp_ref_miss))))

    # --- 源码 ---
    allcs = cs_files('SR_UCH') + cs_files('Features') + cs_files('Pure') + cs_files('tests') + ['MainPlugin.cs']
    enc_bad = []
    for p in allcs:
        b = open(p, 'rb').read()
        if b.startswith(b'\xef\xbb\xbf') or b'\r\n' in b:
            enc_bad.append(p)
    add('SRC-001', '.cs 编码合规（无 BOM / LF）',
        lambda: (not enc_bad, '%d 个文件，%d 异常' % (len(allcs), len(enc_bad))))

    # --- 棘轮（口径来自 spec，不再各自硬编码）---
    scope = tc['api_level_scope']
    ex = tuple(scope['exclude_dirs'])
    afiles = [p for p in cs_files(scope['root']) if not any(x in p for x in ex)]
    am = re.search(r'public\s+const\s+int\s+ApiLevel\s*=\s*(\d+)', rd('SR_UCH/Contracts/Contracts.cs'))
    a_level, a_members = int(am.group(1)), sum(
        1 for p in afiles for l in rd(p).splitlines() if re.match(r'^\s*public\s', l))
    rat = js(GENDIR + '/ratchets.json')
    add('RATCHET-001', 'api_level 从声明口径派生且与 ratchets 一致',
        lambda: ((rat['api_level']['ApiLevel'], rat['api_level']['members']) == (a_level, a_members),
                 'ApiLevel=%d / public=%d（排除 Generated/）' % (a_level, a_members)))
    pat = re.compile(r'catch\s*(\([^)]*\))?\s*\{\s*(\}|/\*\s*静默)')
    sc_total = 0
    for d in ['SR_UCH', 'Features', 'Pure']:
        for p in cs_files(d):
            if '/tests/' in p:
                continue
            sc_total += len(pat.findall(rd(p)))
    sc_total += len(pat.findall(rd('MainPlugin.cs')))
    add('RATCHET-002', '静默 catch 棘轮一致',
        lambda: (sc_total == rat['silent_catch_total'], '%d / %d' % (sc_total, rat['silent_catch_total'])))

    # --- 工具链收敛 ---
    add('TOOL-001', '权威脚本齐备',
        lambda: (all(exists(x) for x in tc['legacy_scripts'] + ['tools/uch.py']),
                 '%d 个' % (len(tc['legacy_scripts']) + 1)))
    wf = rd('.github/workflows/guards.yml')
    ci_calls = re.findall(r'python3\s+tools/([A-Za-z0-9_.\-/]+)', wf)
    def _tool002():
        # 原实现只查两个子串：新加一条 python3 tools/xxx.py 旁路不会被发现。
        bad = [c for c in ci_calls if c != 'uch.py']
        if 'python3 tools/uch.py verify' not in wf:
            bad.append('缺统一回归入口')
        return (not bad, ', '.join(bad) or '%d 次调用全部经 uch.py' % len(ci_calls))
    add('TOOL-002', 'CI 每条 Python 调用都经 uch.py', _tool002)
    eng_src = rd('tools/spec_engine.py')
    eng_has_seal = bool(re.search(
        r"subprocess\.run\(\[sys\.executable,\s*'tools/uch\.py',\s*'seal'\]", eng_src))
    add('TOOL-003', '单一引擎 generate 末尾会 seal',
        lambda: (eng_has_seal, '精确 seal 调用' if eng_has_seal else '引擎未真正调用 uch.py seal'))

    # --- 权威实现统一调度 ---
    add('ARCH-001', '源码分层与依赖方向', lambda: run_script('tools/check_architecture.py'))
    add('UI-001', '声明式页面模型对账', lambda: run_script('tools/check_uimodel.py'))
    add('SINGLE-001', '单产物声明与部署一致',
        lambda: (s['deployment']['mode'] == 'single' and s['deployment']['dll'] == s['artifacts']['dll'],
                 '%s / %s' % (s['deployment']['mode'], s['deployment']['dll'])))

    # --- 页面与双轨 ---
    pages = js('build/specs/ui.pages.json')['pages']
    uim = js(GENDIR + '/ui-model.generated.json')
    page_ids = set(p['id'] for p in pages)
    trace_ids = set(uim['traces'])
    def _ui002():
        # 页数由 ui.pages.json 派生，不再把 29 写死；换掉一页 id 仍会被集合比对抓住。
        bad = []
        if len(pages) != uim['page_count']:
            bad.append('数量 %d/%d' % (len(pages), uim['page_count']))
        if page_ids != trace_ids:
            bad.append('页 id 与 traces 差 %d' % len(page_ids ^ trace_ids))
        return (not bad, ', '.join(bad) or '%d 页 id 与 traces 集合一致' % len(pages))
    add('UI-002', '页面 id 逐集合与生成物一致', _ui002)
    add('UI-003', 'trace-gate 状态可读',
        lambda: (isinstance(uim.get('traces'), (list, dict)), 'traces 字段存在'), 'info')

    # --- 文档 / 健康 / 契约 ---
    idx = 'docs/INDEX.md'
    def _doc001():
        # 原实现只查标记在不在；标记留着、正文被改空照样通过。改为全文逐字比对。
        if not exists(idx):
            return False, 'INDEX.md 缺失：跑 uch.py docs'
        bad = []
        if rd(idx) != docs_text():
            bad.append('内容与 uch.py docs 派生不一致')
        mds = sorted(f for f in os.listdir('docs') if f.endswith('.md'))
        if mds != sorted(uch_rules.DOC_FILES):
            bad.append('文档集合异常: %s' % mds)
        return (not bad, ', '.join(bad) or '全文逐字一致 / %d 份文档' % len(uch_rules.DOC_FILES))
    add('DOC-001', 'docs/INDEX.md 单一入口全文与派生一致', _doc001)
    def _doc002():
        # STATUS.md 已折进 INDEX：这里只校验内嵌状态块与 facts 派生逐字一致。
        p = 'docs/INDEX.md'
        if not exists(p):
            return False, 'INDEX.md 缺失：跑 uch.py docs'
        cur, want = rd(p), status_block_text()
        return (want in cur, 'INDEX 状态块与 facts 派生一致' if want in cur else '状态块漂移：跑 uch.py docs')
    add('DOC-002', 'INDEX 状态块与 facts 派生一致', _doc002)
    rmbad = []
    # 区块文本只由 spec_engine.facts_block 构造（C() 开头已缓存 SE），守卫不另拼口径。
    expect_block = SE.facts_block(facts)
    end_tag = '<!-- generated:facts:end -->'
    for f in ['README.md', 'README.zh-CN.md']:
        t = rd(f)
        b = t.find('<!-- generated:facts:begin')
        e = t.find(end_tag)
        if b < 0 or e <= b:
            rmbad.append(f + ' 缺生成标记')
        elif t[b:e + len(end_tag)] != expect_block:
            rmbad.append(f + ' 区块与 facts 派生值不一致')
    add('DOC-003', '中英 README 生成区块与 facts 一致',
        lambda: (not rmbad, ', '.join(rmbad) or '两份'))
    hs = js(GENDIR + '/health.schema.json')
    hsrc = rd('SR_UCH/Contracts/HealthSnapshot.cs')
    hm = re.search(r'Fields\s*=\s*new\s+string\[\]\s*\{(.*?)\}', hsrc, re.S)
    cs_fields = re.findall(r'"([a-z_]+)"', hm.group(1)) if hm else []
    def _health001():
        # 原实现只比字段数：字段名改了、数量不变就不红。与 C# 里的权威声明逐集合对账。
        bad = []
        if len(hs['fields']) != facts['health_fields']:
            bad.append('数量与 facts 不符')
        if not cs_fields or set(hs['fields']) != set(cs_fields) or len(hs['fields']) != len(cs_fields):
            bad.append('字段名与 HealthSchema.Fields 不一致')
        if hs.get('version') != 1:
            bad.append('version 非 1')
        return (not bad, ', '.join(bad) or '%d 字段名与 C# 声明一致' % len(cs_fields))
    add('HEALTH-001', '健康 schema 字段名逐集合与 C# 一致', _health001)
    exp = js(GENDIR + '/selftest.expected.json')
    all_text = '\n'.join(rd(p) for p in cs_files('SR_UCH') + cs_files('Features') + ['MainPlugin.cs'])
    ref_keys = set(re.findall(r'Ref\.Override(?:<[^>]*>)?\s*\(\s*"([^"]+)"', all_text))
    key_digest = hashlib.sha256('\n'.join(sorted(ref_keys)).encode('utf-8')).hexdigest()
    def _contract001():
        # 原实现只比三个计数：换掉一个 key、补一个同数量假 key，数量不变就不红。
        bad = []
        if (exp['reflection_unique_keys'], exp['features_declared'], exp['groups_declared']) != (
                len(ref_keys), len(s['features']), len(s['groups'])):
            bad.append('计数漂移')
        if exp.get('reflection_key_digest') != key_digest:
            bad.append('反射 key 集合漂移')
        return (not bad, ', '.join(bad) or '%d 个 key，集合摘要一致' % len(ref_keys))
    add('CONTRACT-001', '自检期望与源码逐集合一致', _contract001)
    # 判定逻辑只有一份：直接复用 uch_rules 的 CTR-001 实现，不再另写一份 verdict 子串检查。
    add('CONTRACT-002', '契约绑定表结构完整且离线比对 OK',
        lambda: uch_rules.contract_fingerprint())
    net = rd('SR_UCH/Contracts/Generated/NetMessages.g.cs')
    add('NET-001', '网络消息零裸号', lambda: (not re.search(r'=\s*\d{3,}', net), 'NetMsgId 常量'))
    add('CFG-001', 'cfg schema 门 == 3', lambda: (s['cfg']['schema'] == 3, 'schema=%s' % s['cfg']['schema']))

    # --- CI ---
    wj = wf[wf.find('\njobs:'):] if '\njobs:' in wf else wf
    jobs = re.findall(r'^  ([a-z][a-z0-9_-]*):\s*$', wj, re.M)
    bg = rd('SR_UCH/Contracts/Generated/SrBuildGraph.g.cs')
    bgm = re.search(r'CiJobCount = (\d+)', bg)
    def _ci001():
        # 原实现只比数量：把入口 job 改名、数量不变就不红，而 CI 入口会真的消失。
        bad = []
        if len(jobs) != facts['ci_jobs']:
            bad.append('数量 %d/%d' % (len(jobs), facts['ci_jobs']))
        if s['ci']['job'] not in jobs:
            bad.append('入口 job %s 不在' % s['ci']['job'])
        if len(set(jobs)) != len(jobs):
            bad.append('job 名重复')
        if not bgm or int(bgm.group(1)) != len(jobs):
            bad.append('CiJobCount 与 workflow 不符')
        return (not bad, ', '.join(bad) or '%d 个 job，入口/常量互卡' % len(jobs))
    add('CI-001', 'CI job 集合与入口/生成常量互卡', _ci001)
    def _ci002():
        # 原实现 wf.count('steps:') >= len(jobs)：某个 job 完全没 steps、别处多写一行仍能凑够。
        parts = re.split(r'^  ([a-z][a-z0-9_-]*):\s*$', wj, flags=re.M)
        bad = []
        seen = 0
        for i in range(1, len(parts) - 1, 2):
            name, body = parts[i], parts[i + 1]
            seen += 1
            # 必须整行匹配：'#steps:' / 注释里提到 steps: 都不算真有 steps 段。
            if not re.search(r'^\s+steps:\s*$', body, re.M):
                bad.append(name + ' 无 steps')
        if seen != len(jobs):
            bad.append('分块数 %d != job 数 %d' % (seen, len(jobs)))
        return (not bad, ', '.join(bad) or '%d 个 job 均有 steps' % seen)
    add('CI-002', '逐 job 块确认 steps 段在位', _ci002)

    # --- 本轮：单一引擎 / 错误模型 / 双轨 / 路由 / 重放 ---
    add('ENGINE-001', '单一声明引擎可跑且派生自洽', _engine_check)
    add('ENGINE-002', '判定逻辑只有一份实现（无第二套解析）',
        lambda: (not any(x in rd('build/build.ps1') + rd('build/run-tests.ps1')
                         for x in ['function Sync-', 'Get-Ratchet', 'WriteBaseline'])
                 and exists('tools/spec_engine.py') and exists('tools/uch_rules.py'),
                 'build/ 仅 2 个实脚本，判定全在 Python'))
    dupe_bad = _dupes()
    add('DUPE-001', '无重复注入块（历轮脚本累加垃圾已清）',
        lambda: (not dupe_bad, ', '.join(dupe_bad) or 'pwsh / CI / 生成器均干净'))
    chk_owners = js(UCH_CHECKS) if exists(UCH_CHECKS) else {'checks': {}}
    add('IMPACT-001', '固定 CHK 与影响路由表一一对应',
        lambda: (set(chk_owners['checks']) == set(i for i, d, f, l in checks) and
                 len(chk_owners['checks']) == len(checks),
                 '%d 项' % len(chk_owners['checks'])))
    es = js(GENDIR + '/error-sites.generated.json') if exists(GENDIR + '/error-sites.generated.json') else {'count': -1}
    es_sites = es.get('sites', [])
    gcs = rd('SR_UCH/Contracts/Generated/SrCatchSites.g.cs') if exists(
        'SR_UCH/Contracts/Generated/SrCatchSites.g.cs') else ''
    gcodes = set(re.findall(r'"(SR-H-[A-Z0-9_-]+)"', gcs))
    def _error001():
        # 原实现只比 count + 文件在不在：站点内容换成假数据、count 凑对就不红。
        bad = []
        if es['count'] != js(GENDIR + '/ratchets.json')['silent_catch_total']:
            bad.append('数量与棘轮不符')
        if len(es_sites) != es['count']:
            bad.append('sites 长度 %d != count %d' % (len(es_sites), es['count']))
        need_k = ['site', 'owner', 'domain', 'kind', 'code', 'severity', 'action']
        if any(any(k not in x for k in need_k) for x in es_sites):
            bad.append('站点字段缺失')
        if any(not exists(x['site'].split(':')[0]) for x in es_sites if 'site' in x):
            bad.append('站点指向的文件不存在')
        scodes = set(x['code'] for x in es_sites if 'code' in x)
        if scodes != gcodes:
            bad.append('生成物 code 集合与站点差 %d' % len(scodes ^ gcodes))
        if not exists('SR_UCH/Contracts/SrError.cs'):
            bad.append('SrError.cs 缺失')
        return (not bad, ', '.join(bad) or '%d 站点结构/文件/code 集合齐备' % len(es_sites))
    add('ERROR-001', '结构化错误站点逐条与生成物一致', _error001)
    sh = js(GENDIR + '/ui-shadow.generated.json') if exists(GENDIR + '/ui-shadow.generated.json') else {}
    add('SHADOW-001', '双轨闸门：声明与实机证据分离',
        lambda: (sh.get('declaration_ready') is True and sh.get('allowed') ==
                 (bool(sh.get('cutover_requested')) and bool(sh.get('runtime_ab_evidence'))),
                 'cutover=%s / ab=%s' % (sh.get('allowed'), sh.get('runtime_ab_evidence'))))
    add('RUNTIME-001', '组合根关机顺序可注入替身单测',
        lambda: (all(x in rd('SR_UCH/Contracts/SrRuntime.cs') for x in
                     ['Configure(ISrServices', 'RuntimeRules.ShutdownOrder', 'SrErrorSink.Pending']) and
                 'SrErrorSink.Flush(s)' in rd('SR_UCH/SR.Health.cs') and
                 'RuntimeRules.OrderIsValid' in rd('tests/PureTests.cs'),
                 '4 域 + 错误合流 + 纯函数断言'))
    add('CODEMOD-001', '结构规则可重放且当前齐备',
        lambda: (maint_ops.status(), '10 条幂等规则全 OK' if maint_ops.status() else '有待重放项'))
    smoke = js(GENDIR + '/smoke.generated.json') if exists(GENDIR + '/smoke.generated.json') else {'steps': []}
    def _smoke001():
        # 原实现只查 steps>=7 + golden 文件存在：步骤换成 7 条无关项、golden 清空都不发现。
        bad = []
        ids = [x.get('id') for x in smoke['steps'] if isinstance(x, dict)]
        if ids != ['S1', 'S2', 'S3', 'S4', 'S5', 'S6', 'S7']:
            bad.append('步骤序列异常: %s' % ids)
        # 期望自检值就在 smoke.generated.json 的 expect 段（不再单独维护 health.golden.json）。
        g = smoke.get('expect')
        if not g or not isinstance(g, dict):
            bad.append('expect 为空')
        elif set(g) != {'features_declared', 'groups_declared',
                        'reflection_unique_keys', 'contract'}:
            bad.append('expect 键集合漂移')
        return (not bad, ', '.join(bad) or '7 步序列 + 期望自检值齐备')
    add('SMOKE-001', '全链路 smoke 步骤序列与 golden 齐备', _smoke001)

    # --- 退役 / 自洽 ---
    stale = [f for f in tc['retired_baselines'] if exists('build/' + f)]
    add('LEGACY-001', '手填基线全部退役',
        lambda: (not stale, ', '.join(stale) or '%d 项已清' % len(tc['retired_baselines'])))
    def _manifest001():
        # 原实现：manifest 不存在直接 okm=True 放行。首次运行确实会生成，
        # 但「检查自身」不该对缺失无条件点头；自举发生在 main() 之前，此处必已有文件。
        if not exists(MANIFEST):
            return False, 'manifest 缺失：跑 uch.py gen'
        m = js(MANIFEST)
        bad = []
        if m.get('schema') != UCH_VERSION: bad.append('schema')
        if m.get('spec_schema') != REQUIRED_SPEC_SCHEMA: bad.append('spec_schema')
        if not (m.get('generator_seal') or {}).get('hashes'): bad.append('generator_seal 空')
        if m.get('generated_hashes') != gen_hashes(): bad.append('generated_hashes 漂移')
        csx = m.get('checks') or []
        if csx:  # 空壳是自举中间态，合法；非空时必须与本表 ID 集合一致
            ids = set(x['id'] for x in csx if isinstance(x, dict) and 'id' in x)
            if ids != set(i for i, d, f, l in checks):
                bad.append('checks ID 集合与本表不符')
        return (not bad, ', '.join(bad) or 'schema / seal / 生成物哈希 / CHK ID 集合齐备')
    add('MANIFEST-001', 'verify.manifest.json 自洽', _manifest001)
    def _sem001():
        # 语义锚点守卫：实现在 tools/build_anchors.py check，此处只做路由与结论汇总。
        # 锚点绑定的是反编译源码（在 CC 父目录、不入库），独立克隆里没有可比对的对象。
        if not os.path.exists(parent_file('Assembly-CSharp.decompiled.cs')):
            return (False, '独立克隆无反编译源码（CC 父目录）：语义锚点跳过（本机上下文）', 'info')
        r = subprocess.run([sys.executable, 'tools/build_anchors.py', 'check'], cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180,
                           env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        out = r.stdout.decode('utf-8', 'replace') if isinstance(r.stdout, bytes) else r.stdout
        cov = [l.strip() for l in out.splitlines() if '覆盖率' in l]
        tail = [l.strip() for l in out.splitlines() if l.strip().startswith('== PASS')
                or l.strip().startswith('== FAIL')]
        detail = ' / '.join([x for x in (cov[-1] if cov else '', tail[-1] if tail else '') if x])
        return (r.returncode == 0, detail or 'exit %d' % r.returncode)
    add('SEM-001', '语义锚点：绑定覆盖率 / 语句哈希 / 行号漂移', _sem001)
    def _rt002():
        # 运行时证据：只读校验。日志在就按日志重算并和基线/快照比对，但绝不重写快照
        # （--check），否则门禁会改写自己的输入，CI 里也永远 diff 不干净。
        logp = os.path.join(os.environ.get('UCH_GAMEDIR') or
                            r'D:\EF\Steam\steamapps\common\Ultimate Chicken Horse', 'BepInEx', 'LogOutput.log')
        if not os.path.exists(logp):
            return (True, '无实机日志（%s）：跳过采集（INFO）' % logp)
        r = subprocess.run([sys.executable, 'tools/collect_runtime.py', '--check'], cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180,
                           env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        out = r.stdout.decode('utf-8', 'replace') if isinstance(r.stdout, bytes) else r.stdout
        tail = [l.strip() for l in out.splitlines() if l.strip().startswith('== PASS')
                or l.strip().startswith('== FAIL')]
        snap = [l.strip() for l in out.splitlines() if l.strip().startswith('[SNAP]')]
        detail = ' / '.join([x for x in (snap[-1] if snap else '', tail[-1] if tail else '') if x])
        return (r.returncode == 0, detail or 'exit %d' % r.returncode)
    add('RUNTIME-002', '运行时证据：日志 → JSON → 基线 diff', _rt002)

    def _perf_rule(rule):
        # 性能守卫统一路由：实现在 tools/check_perf.py，这里只取结论行。
        r = subprocess.run([sys.executable, 'tools/check_perf.py', '--rule', rule], cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180,
                           env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        out = r.stdout.decode('utf-8', 'replace') if isinstance(r.stdout, bytes) else r.stdout
        tail = [l.strip() for l in out.splitlines() if l.strip().startswith('== PERF')]
        return r.returncode, (tail[-1] if tail else 'exit %d' % r.returncode)

    def _perf001():
        rc, line = _perf_rule('003')
        return (rc == 0, line)
    add('PERF-001', '帧钩子零分配：new/格式化/LINQ/热查询扫描', _perf001)

    def _perf002():
        rc, line = _perf_rule('004')
        return (rc == 0, line)
    add('PERF-002', '预算常量与 docs/REPORTS.md 阈值表一致', _perf002)

    def _perf003():
        p = os.path.join(ROOT, 'build', 'specs', 'perf', 'report.json')
        if not os.path.exists(p):
            return (True, '无性能报告（Tick Profiling 默认关）：未采集，不伪绿（INFO）')
        try:
            d = json.load(io.open(p, encoding='utf-8'))
        except Exception as e:
            return (False, 'report.json 解析失败：%s' % e)
        bad = []
        for k in ('schema', 'stats', 'hooks', 'hook_count'):
            if k not in d:
                bad.append('缺 %s' % k)
        if 'stats' in d:
            for k in ('samples', 'p50_ms', 'p95_ms', 'p99_ms', 'steady_ms', 'max_ms'):
                if k not in (d['stats'] or {}):
                    bad.append('stats 缺 %s' % k)
        if d.get('hook_count', 0) < 1:
            bad.append('hook_count=%s' % d.get('hook_count'))
        n = (d.get('stats') or {}).get('samples', 0)
        if n < 10:
            bad.append('样本 %s 条过少（≥10 才判稳态）' % n)
        return (not bad, 'schema/report 字段齐备（%s 条样本 / %s 个钩子）' % (n, d.get('hook_count'))
                if not bad else '; '.join(bad))
    add('PERF-003', '性能报告结构完整（schema/样本量/统计量）', _perf003)

    def _perf004():
        p = os.path.join(ROOT, 'build', 'specs', 'perf', 'report.json')
        if not os.path.exists(p):
            return (True, '无性能报告：达标判定待实机采集（INFO）')
        d = json.load(io.open(p, encoding='utf-8'))
        st = d.get('stats') or {}
        t = d.get('targets') or {}
        bad = []
        if st.get('steady_ms', 99) > t.get('steady_ms', 0.35):
            bad.append('稳态 %.2f > %.2f ms' % (st['steady_ms'], t.get('steady_ms', 0.35)))
        if st.get('p99_ms', 99) > t.get('p99_ms', 1.0):
            bad.append('P99 %.2f > %.2f ms' % (st['p99_ms'], t.get('p99_ms', 1.0)))
        return (not bad, '稳态 %.2fms / P99 %.2fms 达标' % (st.get('steady_ms', -1), st.get('p99_ms', -1))
                if not bad else '; '.join(bad))
    add('PERF-004', '性能达标：稳态 ≤0.35ms 且 P99 ≤1.0ms', _perf004)

    def _perf005():
        rc, line = _perf_rule('005')
        if rc == 2:
            return (True, '无基线/无报告：回归比对待实机采集（INFO）')
        return (rc == 0, line)
    add('PERF-005', '性能回归：稳态相对基线 ≤ +15%', _perf005)

    def _risk001():
        # 高风险不变量：5 行表 + 纯规则 + 源码调用点；缺一行就红。
        p = 'build/specs/audit/risk_invariants.json'
        if not exists(p):
            return (False, '缺 build/specs/audit/risk_invariants.json')
        try:
            d = js(p)
        except Exception as e:
            return (False, '风险表解析失败：%s' % e)
        bad = []
        if d.get('schema') != 'sr.audit.risk/1':
            bad.append('schema=%s' % d.get('schema'))
        rows = d.get('rows') or []
        want = {'freecam-fov', 'levelbounds-camera', 'partybox-host',
                'destroyblocks-perm', 'online-join-timeout'}
        ids = [r.get('id') for r in rows]
        if len(rows) != 5 or set(ids) != want or len(set(ids)) != len(ids):
            bad.append('风险行集合不符：%s' % ids)
        pure = rd('tests/PureTests.cs')
        rt_cases = []
        if exists('build/specs/audit/runtime_regression.json'):
            try:
                rt_cases = js('build/specs/audit/runtime_regression.json').get('cases') or []
            except Exception:
                rt_cases = []
        for r in rows:
            rid = r.get('id') or '?'
            for k in ('feature', 'source', 'assertion', 'test'):
                if not r.get(k):
                    bad.append('%s 缺 %s' % (rid, k))
            src = r.get('source') or ''
            if src and not exists(src):
                bad.append('%s 源码不存在：%s' % (rid, src))
            t = r.get('test') or ''
            found = t and (t in pure or any(t == c.get('test') or t == c.get('id') for c in rt_cases))
            if not found:
                bad.append('%s 断言未落地：%s' % (rid, t))
        # 源码契约：只看实际调用块，避免全文件同名代码冒充。
        fc = rd('Features/Experiments.Misc.cs')
        if 'FovSnapshotRules.NeedsCapture' not in fc:
            bad.append('FreeCam 未接 FovSnapshotRules.NeedsCapture')
        restore = fc.split('private static void RestoreFov', 1)
        restore = restore[1].split('private static', 1)[0] if len(restore) == 2 else ''
        if 'FovSnapshotRules.NoValue' not in restore:
            bad.append('FreeCam RestoreFov 未清快照')
        lb = rd('Features/Experiments.LevelBounds.cs')
        rest = lb.split('internal static void Restore()', 1)
        rest = rest[1].split('// 换场景', 1)[0] if len(rest) == 2 else ''
        if 'isCameraConfigured = false' not in rest or 'fx.enabled = true' not in rest:
            bad.append('LevelBounds Restore 未交回相机')
        pb = rd('Features/Level.PartyBox.cs')
        for fn, split_at in (('RefreshPartyBox', 'private static void ForcePlacePhase'),
                              ('ClosePartyBox', '// 旧道具须广播销毁')):
            block = pb.split('void ' + fn + '()', 1)
            block = block[1].split(split_at, 1)[0] if len(block) == 2 else ''
            if 'PartyBoxGate.CanArmBusy' not in block or 'BoxBusyUntil' not in block:
                bad.append('%s 未接 PartyBoxGate/忙碌窗口' % fn)
            elif block.index('PartyBoxGate.CanArmBusy') > block.index('BoxBusyUntil'):
                bad.append('%s 房主门在忙碌窗口之后' % fn)
        db = rd('Features/DestroyBlocks.cs')
        if 'DestroyAuth.CanDestroy(SRApi.CanControlLocally, AllowClientsOn)' not in db:
            bad.append('DestroyBlocks 未接 DestroyAuth')
        ow = rd('Features/Online.Watchdog.cs')
        on = rd('Features/Online.cs')
        if 'JoinDeadline.Due' not in ow or 'JoinDeadline.AbortAfter' not in on:
            bad.append('Online 未接 JoinDeadline')
        return (not bad, ', '.join(bad) or '5/5 不变量在位')
    add('RISK-001', '高风险不变量：5 行（FOV/相机/房主/权限/联机时限）', _risk001)

    def _risk002():
        # 离线事件序列模型：5 条路径 × 随机顺序；同时锁住高风险功能的默认关闭值。
        p = 'build/specs/audit/risk_sequences.json'
        if not exists(p):
            return (False, '缺 build/specs/audit/risk_sequences.json')
        try:
            d = js(p)
        except Exception as e:
            return (False, '序列表解析失败：%s' % e)
        bad = []
        if d.get('schema') != 'sr.audit.risk_sequences/1':
            bad.append('schema=%s' % d.get('schema'))
        model = d.get('model') or ''
        if not model or not exists(model):
            bad.append('模型不存在：%s' % model)
        else:
            src = rd(model)
            for req in ('internal static int Run', 'FreeCamOk()', 'PartyBoxOk()',
                        'BoundsOk()', 'DestroyOk()', 'OnlineOk()', 'NegativeControl()'):
                if req not in src:
                    bad.append('模型缺 %s' % req)
        pure = rd('tests/PureTests.cs')
        suite = d.get('test_suite') or ''
        if suite not in pure or 'RiskSequenceModel.Run(' not in pure:
            bad.append('PureTests 未接 %s' % suite)
        if 'RiskSequenceModel.NegativeControl()' not in pure or '序列负向对照' not in pure:
            bad.append('PureTests 缺负向对照')
        if (d.get('random_cases') or 0) < 2000:
            bad.append('random_cases<2000')
        if (d.get('steps_per_case') or 0) < 50:
            bad.append('steps_per_case<50')
        rows = d.get('sequences') or []
        want = {'freecam-fov', 'levelbounds-camera', 'partybox-host',
                'destroyblocks-perm', 'online-join-timeout'}
        ids = [r.get('id') for r in rows]
        if len(rows) != 5 or set(ids) != want or len(set(ids)) != len(ids):
            bad.append('序列行集合不符：%s' % ids)
        for r in rows:
            rid = r.get('id') or '?'
            if len(r.get('events') or []) < 3:
                bad.append('%s 事件<3' % rid)
            if not r.get('invariant'):
                bad.append('%s 缺 invariant' % rid)
            t = r.get('test') or ''
            if t and t not in pure:
                bad.append('%s 断言未落地：%s' % (rid, t))
        defaults = d.get('safe_defaults') or []
        if len(defaults) < 5:
            bad.append('safe_defaults<5')
        for s in defaults:
            f = s.get('file') or ''
            needle = s.get('needle') or ''
            if not f or not exists(f):
                bad.append('默认值源码不存在：%s' % f)
            elif needle and needle not in rd(f):
                bad.append('%s 默认值不是关闭：%s' % (s.get('feature') or '?' , needle))
        return (not bad, ', '.join(bad) or '5 路径 × %d 序列；默认关闭值在位' % (d.get('random_cases') or 0))
    add('RISK-002', '高风险事件序列：5 路径 × 随机顺序 + 安全默认值', _risk002)


    def _audit001():
        # 全量功能审查：28 行结论齐备 + 四条 P1 修复契约仍在位。
        p = 'build/specs/audit/features.json'
        if not exists(p):
            return (False, '缺审查表：先跑 python tools/release_evidence.py audit --write')
        try:
            d = js(p)
        except Exception as e:
            return (False, '审查表解析失败：%s' % e)
        bad = []
        if d.get('schema') != 'sr.audit.features/1':
            bad.append('schema=%s' % d.get('schema'))
        expected = set(f['name'] for f in s['features'])
        rows = d.get('rows') or []
        names = [r.get('name') for r in rows]
        if len(rows) != len(expected) or set(names) != expected:
            bad.append('功能集合不符：%d 行 / 期望 %d' % (len(rows), len(expected)))
        if d.get('missing'):
            bad.append('缺 %s' % ','.join(d['missing']))
        allowed = ('通过（静态）', '已修复', '已登记')
        for r in rows:
            st = r.get('status')
            if st not in allowed:
                bad.append('%s 结论=%s' % (r.get('name'), st))
            if not r.get('note'):
                bad.append('%s 无复核要点' % r.get('name'))
            if st == '已修复' and not r.get('fix'):
                bad.append('%s 已修复但无 fix 标识' % r.get('name'))
        fixes = set(r.get('fix') for r in rows if r.get('fix'))
        want_fix = {'freecam-fov', 'levelbounds-camera', 'autopartyitem-deadcode', 'levelpartybox-busy', 'partyglow-cache'}
        if fixes != want_fix:
            bad.append('fix 集合不符：%s' % sorted(fixes))
        # 修复契约（源码可失败断言）：任一条被改回去，这里直接红。
        fc = rd('Features/Experiments.Misc.cs')
        if '_fovCam' not in fc or 'FovSnapshotRules.NeedsCapture' not in fc:
            bad.append('FreeCam 快照重抓契约缺失')
        lb = rd('Features/Experiments.LevelBounds.cs')
        restore = lb.split('internal static void Restore()', 1)
        restore = restore[1].split('// 换场景', 1)[0] if len(restore) == 2 else ''
        if 'isCameraConfigured = false' not in restore:
            bad.append('LevelBounds 相机交回契约缺失（Restore 未清 isCameraConfigured）')
        api = rd('Features/Level.AutoPartyItem.cs')
        if 'TickHoverPick' in api or 'StartPickCoroutine' in api:
            bad.append('AutoPartyItem 死代码回归')
        pg = rd('Features/PartyGlow.cs')
        if '__pl.GetInstanceID()' not in pg or 'if (!anyInBox && _wById.Count > 0) _wById.Clear();' not in pg:
            bad.append('品质光芒缓存键/空盒清理契约缺失')
        pb = rd('Features/Level.PartyBox.cs')
        for fn in ('RefreshPartyBox', 'ClosePartyBox'):
            if ('void ' + fn + '()') not in pb:
                bad.append('%s 入口缺失' % fn)
                continue
            block = pb.split('void ' + fn + '()', 1)[1]
            block = block.split('private static void ForcePlacePhase', 1)[0]
            block = block.split('internal static void ClosePartyBox', 1)[0]
            block = block.split('// 旧道具须广播销毁', 1)[0]
            if 'CanDoHost' not in block or 'BoxBusyUntil' not in block:
                bad.append('%s 缺少房主判定或忙碌窗口' % fn)
            elif block.index('BoxBusyUntil') < block.index('CanDoHost'):
                bad.append('%s 在房主判定前写 BoxBusyUntil' % fn)
        return (not bad, ', '.join(bad) or '%d/%d 结论齐备；5 条修复契约在位' % (len(rows), len(expected)))
    add('AUDIT-001', '全量审查：功能结论齐备 + P1 修复契约', _audit001)

    def _release_hold():
        # 发布判定为 HOLD 时，缺证据/证据过期是预期状态；只有声明 GO 才必须证据齐。
        try:
            return js('build/specs/release/readiness.json').get('decision') != 'GO'
        except Exception:
            return True

    def _audit002():
        # 运行时证据门：PASS 必须有可为审计复查的日志/截图/检查项，且绑定当前发布。
        # 分级：证据缺失/过期且发布仍 HOLD → INFO（不造假也不拦人）；声明 GO 却证据不匹配 → FAIL。
        try:
            v = release_evidence.validate()
        except Exception as e:
            return (False, '证据包校验异常：%s' % e, 'fail')
        s = v.get('summary') or {}
        if v.get('ok'):
            return (True, 'R1–R8 证据 %d/%d PASS；无伪造 PASS' % (
                s.get('valid_pass', 0), s.get('plan_total', 0)), 'fail')
        detail = '; '.join((v.get('errors') or ['证据包未通过'])[:4])
        if _release_hold():
            return (False, '发布仍 HOLD，缺当前发布证据属预期：' + detail, 'info')
        return (False, '发布已声明 GO，证据不匹配：' + detail, 'fail')
    add('AUDIT-002', '运行证据门：PASS 绑定日志/截图/检查项/发布哈希', _audit002)

    def _mode001():
        # 页面 × 模式矩阵；页数与格数由 ui.pages.json / 模式列表派生，重算必须与声明一致。
        r = subprocess.run([sys.executable, 'tools/check_uimodel.py', '--modes'], cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120,
                           env=dict(os.environ, PYTHONIOENCODING='utf-8'))
        out = r.stdout.decode('utf-8', 'replace') if isinstance(r.stdout, bytes) else r.stdout
        lines = [l.strip() for l in out.splitlines() if l.strip().startswith('[modes]')]
        return (r.returncode == 0, ' / '.join(lines[-2:]) if lines else 'exit %d' % r.returncode)
    add('MODE-001', '页面 × 模式矩阵：可用 / 禁用·有提示', _mode001)

    # ---- 文档交叉校验（D8）----
    def _md_files():
        return sorted(glob.glob('docs/*.md'))

    def _doc004():
        bad = []
        for p in _md_files():
            s = io.open(p, encoding='utf-8-sig').read()
            for m in re.finditer(r'\]\(([^)#]+)(?:#[^)]*)?\)', s):
                t = m.group(1).strip()
                if re.match(r'^(https?:|mailto:)', t):
                    continue
                if not os.path.exists(os.path.normpath(os.path.join('docs', t))):
                    bad.append(os.path.basename(p) + ' → ' + t)
        return (not bad, '文档内相对链接全部可达' if not bad else '; '.join(bad[:8]))
    add('DOC-004', 'docs/ 内部相对链接可达（无断链）', _doc004)

    def _doc005():
        p = parent_file('SR_UCH-PROGRAM.md')
        if not os.path.exists(p):
            if standalone_clone():
                return (False, '独立克隆无 CC 父目录的纲领文件：跳过（本机上下文）', 'info')
            return (False, '缺纲领文件 SR_UCH-PROGRAM.md')
        s = io.open(p, encoding='utf-8-sig').read()
        miss = [d for d in range(1, 11) if ('| D%d |' % d) not in s]
        return (not miss, 'D1–D10 十条判据齐备' if not miss else '缺 %s' % miss)
    add('DOC-005', '纲领 D1–D10 判据表完整', _doc005)

    def _doc006():
        s = io.open('docs/INDEX.md', encoding='utf-8-sig').read()
        # 三份报告已并进 REPORTS.md 的一节，入口按“文档 + 节次”核对。
        want = ['SEMANTICS.md', 'docs/REPORTS.md', '第 1 节', '第 2 节', '第 3 节']
        miss = [w for w in want if w not in s]
        return (not miss, 'INDEX 登记语义手册与报告三节' if not miss else '缺入口: %s' % miss)
    add('DOC-006', 'INDEX 列出语义/性能/矩阵/运行时入口', _doc006)

    def _doc007():
        bad = []
        for p in _md_files():
            s = io.open(p, encoding='utf-8-sig').read()
            if 'TODO' in s or '待补' in s:
                bad.append(os.path.basename(p))
        return (not bad, '无 TODO/待补占位' if not bad else ','.join(bad))
    add('DOC-007', 'docs/ 无 TODO / 待补 占位', _doc007)

    # ---- 卫生守卫（D10）----
    def _cs_sources():
        out = []
        for p in glob.glob('**/*.cs', recursive=True):
            if '\\Generated\\' in p or '/Generated/' in p or p.startswith('tests'):
                continue
            out.append(p.replace('\\', '/'))
        return sorted(out)

    HYG_LINE_RATCHET = 800   # D10 目标：单文件 ≤ 800 行（已由拆分达成，禁止回涨）

    def _hyg001():
        worst = max(((sum(1 for _ in io.open(p, encoding='utf-8', errors='replace')), p)
                     for p in _cs_sources()), default=(0, ''))
        ok = worst[0] <= HYG_LINE_RATCHET
        return (ok, '最大 %d 行（%s）；上限 %d' % (worst[0], worst[1], HYG_LINE_RATCHET))
    add('HYG-001', '单文件 ≤ 800 行（超限即红）', _hyg001)

    def _hyg002():
        bad = []
        for p in _cs_sources():
            s = io.open(p, encoding='utf-8', errors='replace').read()
            if re.search(r'\b(TODO|FIXME|HACK)\b', s):
                bad.append(p)
        return (not bad, '源码无 TODO/FIXME/HACK' if not bad else ','.join(bad[:6]))
    add('HYG-002', '源码禁止 TODO / FIXME / HACK 标记', _hyg002)

    def _hyg003():
        keys, dup = [], []
        for p in _cs_sources():
            s = io.open(p, encoding='utf-8', errors='replace').read()
            for m in re.finditer(r'RegisterTick\(\s*"([^"]+)"', s):
                k = m.group(1)
                if k in keys:
                    dup.append(k)
                keys.append(k)
        return (not dup, '%d 个帧钩子名唯一' % len(keys) if not dup else '重复: %s' % dup)
    add('HYG-003', 'RegisterTick 钩子名唯一（无重复注册）', _hyg003)

    # ---- 发布回滚（D9）----
    def _root_build():
        """取 CC 父目录的编排脚本；独立克隆里它按设计不存在，回 (None, INFO 结果)。"""
        p = parent_file('build.ps1')
        if os.path.exists(p):
            return io.open(p, encoding='utf-8-sig').read(), None
        if standalone_clone():
            return None, (False, 'build.ps1 在 CC 父目录，独立克隆里不存在：跳过（本机上下文）', 'info')
        return None, (False, '缺 CC 父目录的 build.ps1：编排入口丢了')

    def _rel001():
        s, skip = _root_build()
        if skip:
            return skip
        ok = ('[switch]$Rollback' in s) and ('.sr_rollback' in s) and ('Copy-Item' in s)
        return (ok, '-Rollback 备份目录 + 还原实现齐备' if ok else '缺 -Rollback 参数或还原逻辑')
    add('REL-001', 'build.ps1 支持 -Rollback 一键还原', _rel001)

    def _rel002():
        s, skip = _root_build()
        if skip:
            return skip
        ok = ('[switch]$VerifyRelease' in s) and ('SR_UCH.release.json' in s) and ('Get-FileHash' in s)
        return (ok, '-VerifyRelease 逐文件哈希 + 版本串核对' if ok else '缺 -VerifyRelease 或哈希核对')
    add('REL-002', 'build.ps1 支持 -VerifyRelease 发布自校验', _rel002)

    def _rel003():
        s, skip = _root_build()
        if skip:
            return skip
        parts = {'部署前备份': 'prev', '清单写入': 'ConvertTo-Json',
                 '版本串': 'SR_UCH.version.txt', '哈希': 'Get-FileHash'}
        miss = [k for k, v in parts.items() if v not in s]
        return (not miss, '备份/清单/版本/哈希四要素齐备' if not miss else '缺 %s' % miss)
    add('REL-003', '部署写 release 清单 + 上版备份', _rel003)

    def _rel004():
        # 发布就绪：功能风险矩阵 + 高风险证据门；有阻塞时只允许 HOLD。
        p = 'build/specs/release/readiness.json'
        if not exists(p):
            return (False, '缺 build/specs/release/readiness.json：先跑 release_evidence.py readiness --write')
        try:
            d = js(p)
        except Exception as e:
            return (False, '就绪矩阵解析失败：%s' % e)
        bad = []
        if d.get('schema') != 'sr.release.readiness/1':
            bad.append('schema=%s' % d.get('schema'))
        rows = d.get('rows') or []
        feats = js('build/specs/audit/features.json').get('rows') or []
        ids = [r.get('id') for r in rows]
        want_ids = [f.get('id') for f in feats]
        if len(rows) != len(feats) or set(ids) != set(want_ids) or len(set(ids)) != len(ids):
            bad.append('功能集合不符：%d/%d' % (len(rows), len(feats)))
        for r in rows:
            rid = r.get('id') or '?'
            for k in ('name', 'risk', 'status', 'runtime_status', 'evidence', 'rollback'):
                if not r.get(k):
                    bad.append('%s 缺 %s' % (rid, k))
            if r.get('risk') not in ('high', 'medium', 'low'):
                bad.append('%s risk=%s' % (rid, r.get('risk')))
            if r.get('runtime_status') not in ('PASS', 'FAIL', 'BLOCKED', 'NOT_COVERED', 'STATIC_ONLY', 'UNVERIFIED'):
                bad.append('%s runtime=%s' % (rid, r.get('runtime_status')))
        high = [r for r in rows if r.get('risk') == 'high']
        want_high = set(release_evidence.HIGH_RISK)
        if len(high) != len(want_high) or {r.get('id') for r in high} != want_high:
            bad.append('高风险集合不符')
        blockers = []
        for r in rows:
            if r.get('runtime_status') in ('BLOCKED', 'FAIL', 'UNVERIFIED'):
                blockers.append(r.get('name') + ':' + r.get('runtime_status'))
            elif r.get('risk') == 'high' and r.get('runtime_status') == 'NOT_COVERED':
                blockers.append(r.get('name') + ':NOT_COVERED')
        expected = 'HOLD' if blockers else 'GO'
        if d.get('decision') != expected:
            bad.append('判定应为 %s，实际 %s' % (expected, d.get('decision')))
        if d.get('decision') == 'GO' and blockers:
            bad.append('有阻塞却判 GO')
        if sorted(d.get('blockers') or []) != sorted(blockers):
            bad.append('阻塞清单与物化结果不一致')
        if (d.get('feature_count') or 0) != len(rows) or (d.get('high_count') or 0) != len(high):
            bad.append('汇总数字不一致')
        report = '../artifacts/release_readiness.md'
        if not exists(report):
            # 就绪报告在 CC 父目录的 artifacts/，独立克隆里没有；矩阵本身已在上文校验完毕。
            if not standalone_clone():
                bad.append('缺发布就绪报告：%s' % report)
        elif d.get('decision') not in rd(report):
            bad.append('报告未写判定：%s' % d.get('decision'))
        return (not bad, ', '.join(bad) or '%d/%d 功能；%d 高风险；判定 %s（%d 阻塞）' % (len(rows), len(feats), len(high), expected, len(blockers)))
    add('REL-004', '发布就绪：功能风险矩阵 + 高风险证据门', _rel004)


    # ---- 页面矩阵结构（D5）----
    def _matrix():
        return json.load(io.open('build/specs/ui.modes.json', encoding='utf-8'))

    def _mat001():
        d = _matrix()
        pages = {c['page'] for c in d['cells']}
        modes = d.get('modes') or []
        expected = len(pages) * len(modes)
        ok = (d['cell_count'] == expected and len(d['cells']) == expected
              and d.get('page_count') == len(pages))
        return (ok, '%d 格 / %d 页 / %d 模式' % (len(d['cells']), len(pages), len(modes))
                if ok else '%d 格 / %d 页 / %d 模式；期望 %d' % (len(d['cells']), len(pages), len(modes), expected))
    add('MAT-001', '矩阵页面 × 4 模式齐全', _mat001)

    def _mat002():
        d = _matrix()
        bad = [c['page'] + '@' + c['mode'] for c in d['cells'] if not (c.get('why') or '').strip()]
        return (not bad, '每格判定理由非空' if not bad else ','.join(bad[:6]))
    add('MAT-002', '矩阵每格判定理由非空', _mat002)

    def _mat003():
        d = _matrix()
        decl = json.load(io.open('build/specs/ui.pages.json', encoding='utf-8-sig'))
        a, b = {c['page'] for c in d['cells']}, {p['id'] for p in decl['pages']}
        return (a == b, '矩阵页集合与 ui.pages.json 一致' if a == b else '差集 %s' % sorted(a ^ b)[:6])
    add('MAT-003', '矩阵页集合与页面声明一致', _mat003)

    def _mat004():
        d = _matrix()
        bad = []
        for p in sorted({c['page'] for c in d['cells']}):
            modes = [c['mode'] for c in d['cells'] if c['page'] == p]
            if modes != d['modes']:
                bad.append(p)
        return (not bad, '每页四模式顺序固定' if not bad else ','.join(bad[:6]))
    add('MAT-004', '每页四模式顺序与声明一致', _mat004)

    def _mat005():
        d = _matrix()
        act = {'available': sum(1 for c in d['cells'] if c['state'] == 'available'),
               'disabled': sum(1 for c in d['cells'] if c['state'] == 'disabled'),
               'hinted': sum(1 for c in d['cells'] if c['state'] == 'disabled' and c['hint']),
               'silent': sum(1 for c in d['cells'] if c['state'] == 'disabled' and not c['hint'])}
        bad = [k for k in act if d['counts'].get(k) != act[k]]
        return (not bad, '统计 available %d / disabled %d / hinted %d / silent %d'
                % (act['available'], act['disabled'], act['hinted'], act['silent']) if not bad
                else '统计不符: %s' % bad)
    add('MAT-005', '矩阵统计数字与逐格计数一致', _mat005)

    # ---- 运行时三项（D4）----
    def _log_text():
        p = os.path.join(os.environ.get('UCH_GAMEDIR') or
                         r'D:\EF\Steam\steamapps\common\Ultimate Chicken Horse',
                         'BepInEx', 'LogOutput.log')
        return io.open(p, encoding='utf-8', errors='replace').read() if os.path.exists(p) else ''

    def _rt003():
        s = _log_text()
        if not s:
            return (True, '无实机日志：契约行待采集（INFO）')
        m = re.search(r'\[SR\.SelfTest\]\s*(\w+).*?契约=v(\d+).*?补丁=(\d+)/(\d+).*?反射=(\d+)/(\d+).*?API=(\d+)/(\d+)', s)
        if not m:
            return (False, '日志缺 SR.SelfTest 契约行')
        ok = m.group(2) == '2' and m.group(3) == m.group(4) and m.group(5) == m.group(6) and m.group(7) == m.group(8)
        return (ok, '契约=v%s 补丁=%s/%s 反射=%s/%s API=%s/%s'
                % (m.group(2), m.group(3), m.group(4), m.group(5), m.group(6), m.group(7), m.group(8)))
    add('RUNTIME-003', '实机契约行：契约 v2 且四组计数全通过', _rt003)

    def _rt004():
        s = _log_text()
        if not s:
            return (True, '无实机日志：启动耗时待采集（INFO）')
        vals = [int(x) for x in re.findall(r'=(\d+)ms', s.split('[SR.Boot]')[-1].split('\n')[0])] if '[SR.Boot]' in s else []
        total = sum(vals)
        return (bool(vals) and total <= 3000, '启动合计 %dms（阈值 3000ms）' % total if vals else '日志缺 [SR.Boot] 明细')
    add('RUNTIME-004', '实机启动耗时 ≤ 3000ms', _rt004)

    def _rt005():
        s = _log_text()
        if not s:
            return (True, '无实机日志：每帧方法计数待采集（INFO）')
        m = re.search(r'补丁目标方法\s*(\d+)\s*个（其中每帧方法\s*(\d+)\s*个）', s)
        if not m:
            return (False, '日志缺 [SR.Gate] 每帧方法行')
        return (int(m.group(2)) <= 12, '每帧方法 %s / 总方法 %s（阈值 12）' % (m.group(2), m.group(1)))
    add('RUNTIME-005', '每帧补丁方法 ≤ 12', _rt005)

    # ---- 工具链自检 ----
    def _tool004():
        bad = []
        for p in sorted(glob.glob('tools/*.py')):
            try:
                compile(io.open(p, encoding='utf-8-sig').read(), p, 'exec')
            except SyntaxError as e:
                bad.append('%s:%s' % (p, e.lineno))
        return (not bad, '%d 个工具脚本语法通过' % len(glob.glob('tools/*.py')) if not bad else '; '.join(bad))
    add('TOOL-004', 'tools/*.py 全量语法自检', _tool004)

    def _evt001():
        d = json.load(io.open('build/specs/generated/health.schema.json', encoding='utf-8-sig'))
        codes = d.get('event_codes') or []
        if len(codes) != len(set(codes)):
            return (False, '事件码重复')
        src = '\n'.join(io.open(p, encoding='utf-8', errors='replace').read() for p in _cs_sources())
        miss = [c for c in codes if c not in src]
        return (not miss, '%d 个事件码唯一且均被源码引用' % len(codes) if not miss else '未被引用: %s' % miss)
    add('EVT-001', 'health 事件码唯一且源码有引用', _evt001)
    add('CATCH-001', '静默 catch 可见性（诊断）',
        lambda: (True, '%d 处；事件码见 health.schema.json event_codes' % sc_total), 'info')
    return checks, s, facts



def _engine_check():
    r = subprocess.run([sys.executable, 'tools/spec_engine.py', 'derive'], cwd=ROOT,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    out = r.stdout.decode('utf-8', 'replace') if r.stdout else ''
    if r.returncode != 0:
        return False, 'derive 退出码 %d / %s' % (r.returncode, out.strip()[-90:])
    # 原实现只看退出码：引擎算错了但只要没崩就「自洽」。逐项对账派生的 8 个数。
    nums = dict(re.findall(r'(\w+)=(\d+)', out))
    f = js(GENDIR + '/facts.generated.json')
    pairs = {'groups': f['groups'], 'features': f['features'], 'core': f['core_features'],
             'compile': f['rsp_sources'], 'pure': f['pure_files'], 'ci_jobs': f['ci_jobs'],
             'ref_unique': f['reflection_unique'], 'health_fields': f['health_fields']}
    bad = ['%s=%s/%s' % (k, nums.get(k), v) for k, v in pairs.items()
           if nums.get(k) != str(v)]
    return (not bad, '派生 %d 项与 facts 一致' % len(pairs) if not bad else '漂移: ' + ' '.join(bad))


def _dupes():
    bad = []
    for p in ['.github/workflows/guards.yml', 'tools/spec_engine.py', 'tools/uch.py']:
        if not exists(p):
            continue
        seen = {}
        for l in rd(p).splitlines():
            k = l.strip()
            if len(k) > 25:
                seen[k] = seen.get(k, 0) + 1
        if any(v > 3 for k, v in seen.items()
               if 'doctor' in k or 'Get-Command python3' in k or '统一维护入口' in k or 'uch.py seal' in k):
            bad.append(p)
    return bad


def cmd_verify(strict=False, as_json=False, fast=False, changed=None, nowrite=False):
    checks, s, facts = C()
    sel = None
    if fast or changed:
        paths = list(changed or [])
        if fast and exists(MANIFEST):
            base = js(MANIFEST).get('source_hashes', {})
            paths += [p for p, h in base.items() if not exists(p) or sha(p) != h]
        routed = set()
        for p in paths:
            for cid, why in maint_ops.route(p):
                routed.add(cid)
        for cid, meta in maint_ops.IMPACT.items():
            if '#' in meta['owners']:
                routed.add(cid)
        sel = routed
        print('[fast] 变更 %d 个文件 → 路由命中 %d / %d 项 CHK（含全局项）' %
              (len(set(paths)), len(sel), len(checks)))
    owners_map = js(UCH_CHECKS)['checks'] if exists(UCH_CHECKS) else {}
    results, nfail, ninfo = [], 0, 0
    for i, d, fn, level in checks:
        if sel is not None and i not in sel:
            continue
        try:
            r = fn()
            if isinstance(r, tuple) and len(r) == 3:
                ok, detail, level = r[0], r[1], r[2]
            else:
                ok, detail = r
        except Exception as e:
            ok, detail = False, '检查自身异常: %s' % e
        status = 'ok' if ok else ('info' if level == 'info' else 'fail')
        if status == 'fail':
            nfail += 1
        if status == 'info':
            ninfo += 1
        results.append({'id': i, 'desc': d, 'status': status, 'detail': detail,
                       'owners': owners_map.get(i, {}).get('owners', [])})
        if not as_json:
            print('[%s] %-9s %-34s %s' % (
                {'ok': ' OK ', 'info': 'INFO', 'fail': 'FAIL'}[status], i, d, detail))
    if nowrite:
        print('\n== UCH verify (fast)  PASS %d / FAIL %d / INFO %d ==' %
              (len(results) - nfail - ninfo, nfail, ninfo))
        return 1 if nfail else 0
    mf = {
        'schema': UCH_VERSION, 'tool': 'tools/uch.py', 'spec_schema': s['schema'],
        'checks': results, 'counts': {'total': len(results), 'ok': len(results) - nfail - ninfo,
                                      'fail': nfail, 'info': ninfo},
        'generated_hashes': gen_hashes(), 'source_hashes': source_hashes(),
        'generator_seal': (js(MANIFEST).get('generator_seal') if exists(MANIFEST) else None),
        'engine': 'tools/spec_engine.py',
        'impact': UCH_CHECKS,
        'next': 'uch.py doctor'
    }
    wr(MANIFEST, json.dumps(mf, ensure_ascii=False, indent=2) + '\n')
    if not as_json:
        print('\n== UCH verify  PASS %d / FAIL %d / INFO %d  (共 %d 项) ==' %
              (len(results) - nfail - ninfo, nfail, ninfo, len(results)))
        # 基线路径与后续建议是噪音：只有失败时才提示怎么查。
        if nfail:
            print('基线: ' + MANIFEST)
            print('下一步: uch.py doctor')
    else:
        print(json.dumps(mf, ensure_ascii=False))
    return 1 if (nfail and (strict or True)) else 0


def cmd_seal():
    h = gen_hashes()
    mf = js(MANIFEST) if exists(MANIFEST) else {
        'schema': UCH_VERSION, 'tool': 'tools/uch.py', 'spec_schema': js(SPEC)['schema'],
        'checks': [], 'counts': {}, 'generated_hashes': {}, 'source_hashes': {}, 'next': ''}
    mf['schema'] = UCH_VERSION
    mf['generator_seal'] = {'sealed_by': 'tools/spec_engine.py generate', 'count': len(h), 'hashes': h}
    mf['generated_hashes'] = h
    mf['spec_schema'] = js(SPEC)['schema']
    wr(MANIFEST, json.dumps(mf, ensure_ascii=False, indent=2) + '\n')
    print('[seal] %d 个生成物哈希已写入 %s' % (len(h), MANIFEST))
    return 0


def cmd_trace_gate(enforce=False):
    uim = js(GENDIR + '/ui-model.generated.json')
    pages = js('build/specs/ui.pages.json')['pages']
    tc = js(SPEC)['toolchain']['trace_gate']
    traces = uim.get('traces', {})
    cov = {}
    for b in ['1', '2', '3']:
        batch = [p for p in pages if str(p.get('batch')) == b]
        traced = [p for p in batch if isinstance(traces, dict) and p['id'] in traces]
        cov[b] = (len(traced), len(batch))
    print('== 双轨退役闸门（target batch %s / %s） ==' % (tc['target_batch'], tc['mode']))
    for b, (t, n) in cov.items():
        print('  批 %s: %d/%d 页有 trace  %s' % (b, t, n, 'READY' if n and t == n else 'BLOCKED'))
    t, n = cov[str(tc['target_batch'])]
    ready = n > 0 and t == n
    print('结论: %s' % ('声明层 READY（三批 trace 齐备）' if ready else '声明层 BLOCKED'))
    sh = js(GENDIR + '/ui-shadow.generated.json') if exists(GENDIR + '/ui-shadow.generated.json') else {}
    ab = bool(sh.get('runtime_ab_evidence'))
    want = bool(sh.get('cutover_requested'))
    allowed = bool(sh.get('allowed'))
    print('运行时证据: %s / cutover 请求: %s / 允许: %s' %
          ('PASS' if ab else 'MISSING', 'YES' if want else 'no', 'YES' if allowed else 'NO'))
    print('注意: 声明齐备只说明节点树完整；移除旧 IMGUI 必须同时有实机 A/B 证据。')
    if enforce and want and not allowed:
        print('结论: BLOCKED —— cutover_requested=true 但实机 A/B 证据缺失，禁止合入。')
        return 1
    if enforce and not want:
        print('结论: 声明层 READY / 未请求 cutover，旧绘制路径保持（CI 不红）。')
        return 0
    return 0 if (ready or tc['mode'] != 'enforce') else 1


def _dump_present(e, types, members, text):
    """在反编译源码里查一个 Type.Member 是否还在。宽松哨兵：宁可不报，不造假红。"""
    typ = (e.get('type') or '').split('`')[0]
    mem = e.get('member') or ''
    if not mem:
        return True, ''
    alias = re.sub(r'^(?:get_|set_)', '', mem)
    type_ok = (not typ) or typ in types \
        or re.search(r'\b(?:class|struct|interface|enum)\s+' + re.escape(typ) + r'\b', text) \
        or (typ + '.') in text
    mem_ok = mem in members or alias in members \
        or re.search(r'\b' + re.escape(mem) + r'\b', text) \
        or re.search(r'\b' + re.escape(alias) + r'\b', text)
    if not type_ok:
        return False, 'type missing: ' + typ
    if not mem_ok:
        return False, 'member missing: ' + mem
    return True, ''


def _strip_code_line(line):
    """去掉行注释与字符串字面量，避免括号计数被字符串/注释里的 { } 带偏。"""
    s = line
    # 去掉 // 之后
    s = re.sub(r'//.*$', '', s)
    # 去掉字符串字面量（含 @"" 与逐字字符串，简化处理即可）
    s = re.sub(r'@?"(?:\\.|[^"\\])*"', '""', s)
    # 去掉字符字面量
    s = re.sub(r"'(?:\\.|[^'\\])*'", "''", s)
    return s


def _dump_bindings(text):
    """一次扫描反编译源码：用大括号作用域栈精确归属 (Type.Member) 声明。

    返回 (exact, by_name, parents)：
      exact['Type.Member'] = {return_type, static, access, params, kind,
                              decl_line, raw, shape}
      by_name['Member']    = [同名 exact key]（最后的回退依据）
      parents['Type']      = [直接基类名]（继承链校准用）
    形状 shape 是可比较的稳定字符串；按名回退只在作用域栈无法归属时使用。
    """
    lines = text.splitlines()
    type_re = re.compile(
        r'^(?:\[[^\]]*\]\s*)*(?:(?:public|internal|private|protected|static|sealed|'
        r'abstract|partial|unsafe|readonly|new|global)\s+)*'
        r'(?:class|struct|interface|enum)\s+([A-Za-z_]\w*)\s*'
        r'(?::\s*(?P<bases>[^{\n]+))?')
    mods_re = re.compile(
        r'^(?:(?:public|private|protected|internal|static|virtual|override|abstract|'
        r'sealed|extern|unsafe|new|partial|async|readonly|const|event|global)\s+)+')
    stack = []          # (depth_at_open, typename)
    parents = {}
    exact = {}
    depth = 0
    pending = None

    for i, raw in enumerate(lines, 1):
        st = raw.strip()
        code = _strip_code_line(raw).strip()

        # 1) 类型声明（可能与其 { 分行）
        tm = type_re.match(st) if st and not st.startswith('//') else None
        if tm:
            tn = tm.group(1)
            pending = tn
            bases = tm.group('bases') or ''
            ps = []
            for b in bases.split(','):
                b = b.strip()
                if not b:
                    continue
                # 去掉泛型实参，只留基类名
                b = re.sub(r'<.*>', '', b).strip()
                if re.match(r'^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*$', b):
                    ps.append(b.split('.')[-1])
            parents.setdefault(tn, [])
            for x in ps:
                if x not in parents[tn]:
                    parents[tn].append(x)

        # 2) 成员声明：先切声明头，再取最后一个标识符为成员名
        if (st and not st.startswith('//') and not st.startswith('*')
                and len(st) <= 400 and not tm and stack):
            head = re.split(r'[(=;{]', st, 1)[0].strip()
            mm = mods_re.match(head)
            mods = mm.group(0) if mm else ''
            rest_head = head[len(mods):].strip()
            toks = rest_head.split()
            if len(toks) >= 2:
                name = toks[-1]
                ret = ' '.join(toks[:-1]) or toks[0]
                if re.match(r'^[A-Za-z_]\w*$', name):
                    owner = stack[-1][1]
                    access = ('public' if 'public' in mods else
                              'private' if 'private' in mods else
                              'protected' if 'protected' in mods else 'internal')
                    is_static = 'static' in mods
                    pm = re.search(r'\(([^)]*)\)', st)
                    params = []
                    if pm:
                        for pp in pm.group(1).split(','):
                            pp = pp.strip()
                            if not pp:
                                continue
                            toks2 = [t for t in pp.split()
                                     if t not in ('ref', 'out', 'in', 'params', 'this')]
                            params.append(toks2[0] if toks2 else pp)
                    tail = st[len(head):]
                    if tail.lstrip().startswith('('):
                        kind = 'method'
                    elif ('get;' in tail or 'set;' in tail or
                          tail.lstrip().startswith('{') or tail.lstrip().startswith('=>')):
                        kind = 'property'
                    else:
                        kind = 'field'
                    shape = '%s|%s|%s|%s|(%s)|%s' % (
                        access, 'static' if is_static else 'instance',
                        ret, name, ','.join(params), kind)
                    key = owner + '.' + name
                    rec = {
                        'type': owner, 'member': name, 'return_type': ret,
                        'static': is_static, 'access': access, 'params': params,
                        'kind': kind, 'decl_line': i,
                        'raw': re.sub(r'\s+', ' ', st)[:220], 'shape': shape,
                    }
                    if key not in exact:
                        exact[key] = rec
                        exact[key]['_shapes'] = [shape]
                    else:
                        exact[key]['_shapes'].append(shape)

        # 3) 大括号栈（用去注释/字符串后的行）
        for ch in code:
            if ch == '{':
                depth += 1
                if pending is not None:
                    stack.append((depth, pending))
                    pending = None
            elif ch == '}':
                if stack and stack[-1][0] == depth:
                    stack.pop()
                depth -= 1

    by_name = {}
    for k, v in exact.items():
        v['shape'] = ' || '.join(sorted(set(v.pop('_shapes'))))
        by_name.setdefault(v['member'], []).append(k)
    return exact, by_name, parents


def _inherits(child, parent, parents, depth=0):
    """child 是否（沿 dump 里的继承链）可访问 parent 的成员。"""
    if child == parent:
        return True
    if depth > 8:
        return False
    for b in parents.get(child, []):
        if _inherits(b, parent, parents, depth + 1):
            return True
    return False



def _feature_of(origin):
    if origin.startswith('Features/'):
        return origin.split('/')[1].split('.')[0]
    if origin.startswith('SR_UCH/'):
        return 'core'
    return 'bootstrap'


def _code_sites(member, origins):
    """建议改哪一行：优先真实调用/注册点，跳过纯注释（否则报告指向说明文字）。"""
    if not member:
        return []
    files = [o for o in sorted(origins) if o.endswith('.cs') and os.path.exists(o)]
    if not files:
        for d, _, fs in os.walk('.'):
            if '__pycache__' in d:
                continue
            for f in fs:
                if f.endswith('.cs') and (d.startswith('./Features') or d.startswith('./SR_UCH')):
                    files.append(os.path.join(d, f).replace('./', ''))
    pat = re.compile(r'\b' + re.escape(member) + r'\b')
    strong = re.compile(r'HarmonyPatch|Ref\.(?:Field|Method|Override)|typeof\(')
    primary, fallback = [], []
    for f in files:
        try:
            for i, l in enumerate(rd(f).splitlines(), 1):
                s = l.strip()
                if s.startswith('//') or s.startswith('*') or not pat.search(s):
                    continue
                rec = {'file': f, 'line': i, 'text': s[:120]}
                (primary if strong.search(s) else fallback).append(rec)
        except Exception:
            pass
    return (primary + fallback)[:4]



def _impact_map(entries, exact, by_name, parents):
    """把 (type,member) 映射到：影响哪些功能 / 哪些注册种类 / 建议改哪一行 / dump 形状。

    解析分四级（可信度递减，绝不把低可信伪装成精确）：
      exact     作用域栈给出的声明类 == 期望类型
      inherited 声明类是期望类型的基类（项目通过派生类反射访问基类成员，合法）
      by-name   只能按成员名回退（同名多载合并，标注候选数）
      none      dump 未解析到声明
    """
    agg = {}
    for e in entries:
        if e['kind'] in ('scene', 'net_magic', 'patch_implicit'):
            continue
        if e.get('external') or e.get('member_alias'):
            continue
        key = '%s.%s' % (e.get('type') or '', e.get('member') or '')
        x = agg.setdefault(key, {'origins': set(), 'kinds': set(),
                                 'member': e.get('member') or '',
                                 'type': e.get('type') or ''})
        x['origins'].add(e.get('origin', ''))
        x['kinds'].add(e['kind'])
    out = {}
    for key, x in agg.items():
        member = x['member']
        want = x['type']
        rec = exact.get(key)
        match = 'exact'
        if rec is None:
            # 继承校准：找同名候选里，声明类是期望类型基类的那一条
            cand = []
            for k in sorted(by_name.get(member, [])):
                owner = k.rsplit('.', 1)[0]
                if want and _inherits(want, owner, parents):
                    cand.append(exact[k])
            if cand:
                rec = dict(cand[0])
                match = 'inherited(%s)' % rec['type']
            else:
                alts = [exact[k] for k in sorted(by_name.get(member, []))]
                if alts:
                    shapes = sorted(set(a['shape'] for a in alts))
                    rec = dict(alts[0])
                    rec['shape'] = ' || '.join(shapes)
                    rec['raw'] = ' || '.join(sorted(set(a['raw'] for a in alts)))
                    rec['decl_line'] = min(a['decl_line'] for a in alts)
                    match = 'by-name(%d)' % len(alts)
                else:
                    rec, match = {}, 'none'
        origins = sorted(x['origins'])
        kinds = sorted(x['kinds'])
        acts = []
        if any(k.startswith('patch') for k in kinds):
            acts.append('核对 HarmonyPatch 目标签名')
        if 'reflection' in kinds:
            acts.append('核对 Ref.Override 字符串与 GetMethod/GetField 参数')
        out[key] = {
            'features': sorted(set(_feature_of(o) for o in origins)),
            'kinds': kinds,
            'origins': origins,
            'sites': _code_sites(member, origins),
            'action': ' / '.join(acts) or '核对绑定',
            'dump_shape': rec.get('shape', ''),
            'match': match,
            'decl_line': rec.get('decl_line', 0),
            'raw': rec.get('raw', ''),
        }
    return out



def cmd_fingerprint(dump=None, write=True, strict_signatures=False):
    """用反编译源码重比唯一绑定表，并输出「哪条变了 → 影响哪几个功能 → 建议改哪一行」。

    不需要游戏 DLL，也不需要编译器。绑定表 contract-fingerprint.json 同时承载：
    entries（声明清单）/ bindings（每条的 dump 形状 + 影响面）/ verification（结论）/ changes（变更影响）。
    """
    path = dump or os.environ.get('UCH_DUMP') or '/data/inputs/Assembly-CSharp.decompiled.cs'
    if not path or not os.path.exists(path):
        print('[fingerprint] 找不到反编译源码：%s' % path)
        print('  用法：python3 tools/uch.py fingerprint --dump <反编译.cs>')
        return 2
    raw = open(path, 'rb').read()
    text = raw.decode('utf-8', 'replace').replace('\r\n', '\n')
    sha = hashlib.sha256(raw).hexdigest()

    fp = js(GENDIR + '/contract-fingerprint.json')
    old_impact = fp.get('bindings', {}) or {}
    old_dump = (fp.get('verification') or {}).get('dump_sha256', '')

    types = set(re.findall(
        r'^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|internal|private|protected|static|sealed|'
        r'abstract|partial|unsafe|readonly|new|global)\s+)*'
        r'(?:class|struct|interface|enum)\s+([A-Za-z_]\w*)', text, re.M))
    members = set(re.findall(
        r'^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|internal|private|protected|static|virtual|'
        r'override|abstract|extern|unsafe|readonly|const|new|partial|async|sealed|event)\s+)+'
        r'[\w<>,\[\]\.\?`]+\s+([A-Za-z_]\w*)\s*(?:\(|\{|;|=|=>)', text, re.M))
    exact, by_name, parents = _dump_bindings(text)
    impact = _impact_map(fp['entries'], exact, by_name, parents)

    seen = set()
    checked = 0
    missing = []
    reviewed = []
    changes = []
    for e in fp['entries']:
        kind = e['kind']
        if kind in ('scene', 'net_magic', 'patch_implicit'):
            continue
        if e.get('external'):
            reviewed.append(e['signature'] + ' (external, skipped)')
            continue
        if e.get('member_alias'):
            reviewed.append(e['signature'] + ' (property alias: ' + str(e['member_alias']) + ')')
            continue
        key = (e.get('type'), e.get('member'))
        if key in seen:
            continue
        seen.add(key)
        checked += 1
        sig = e['signature']
        ok, why = _dump_present(e, types, members, text)
        if not ok:
            missing.append({'signature': sig, 'origin': e.get('origin', ''), 'reason': why})
        shape_now = impact.get(sig, {}).get('dump_shape', '')
        shape_old = (old_impact.get(sig) or {}).get('dump_shape', '')
        if old_impact and shape_old and shape_old != shape_now:
            changes.append({'key': sig, 'change': 'shape' if shape_now else 'decl-lost',
                            'old': shape_old, 'new': shape_now or '(dump 未解析到声明行)'})
        elif old_impact and sig not in old_impact:
            changes.append({'key': sig, 'change': 'new-binding', 'old': '(无)', 'new': shape_now})
        if not shape_now:
            reviewed.append(sig + ' (dump 未解析到声明行，仅按名字比对)')

    for c in changes:
        im = impact.get(c['key'], {})
        c['features'] = im.get('features', [])
        c['kinds'] = im.get('kinds', [])
        c['sites'] = im.get('sites', [])
        c['action'] = im.get('action', '核对绑定')
    for m in missing:
        im = impact.get(m['signature'], {})
        m.update({'features': im.get('features', []), 'sites': im.get('sites', []),
                  'action': im.get('action', '核对绑定')})
        changes.append(dict(m, change='missing'))

    match_stats = {}
    for v in impact.values():
        m = v['match']
        k = ('exact' if m == 'exact' else
             'inherited' if m.startswith('inherited') else
             'by-name' if m.startswith('by-name') else 'none')
        match_stats[k] = match_stats.get(k, 0) + 1
    # 同一份 dump 重跑：结论幂等，不重复报告上一次的变更。
    if sha == old_dump and not missing:
        changes = []
    verdict = 'MISSING' if missing else ('DRIFT' if changes and strict_signatures else 'OK')
    at = datetime.datetime.fromtimestamp(os.path.getmtime(path),
                                         datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    fp['schema'] = 2
    fp['note'] = ('唯一绑定表：entries=声明清单，bindings=每条 dump 形状+影响面，'
                  'verification=比对结论，changes=换 dump 后的变更影响报告。'
                  '由 uch.py fingerprint --dump 写回；hash 只覆盖 entries，结论写回不改动它。')
    fp['bindings'] = impact
    fp['verification'] = {
        'verdict': verdict, 'checked': checked, 'suspected_missing': missing,
        'reviewed': sorted(set(reviewed)), 'match_stats': match_stats,
        'dump_sha256': sha, 'at': at,
        'checked_basis': 'unique (type,member); scene/net_magic/patch_implicit/external/alias excluded',
        'fingerprint_hash': fp['hash'], 'tool': 'uch.py fingerprint --dump',
    }
    fp['changes'] = changes

    print('== uch.py fingerprint ==')
    print('  dump        : %s' % path)
    print('  sha256      : %s…  （上次 %s…）' % (sha[:16], (old_dump or '(无)')[:12]))
    print('  类型/成员   : %d / %d（解析自反编译源码）' % (len(types), len(members)))
    print('  指纹条目    : %d（去重后实查 %d）' % (len(fp['entries']), checked))
    print('  绑定形状    : %d 条  [精确 %d / 继承 %d / 按名 %d / 未解析 %d]' %
          (len(impact), match_stats.get('exact', 0), match_stats.get('inherited', 0),
           match_stats.get('by-name', 0), match_stats.get('none', 0)))
    print('  疑似缺失    : %d / 人工确认 %d' % (len(missing), len(set(reviewed))))
    print('')
    print('== 变更影响报告 ==')
    if not changes:
        print('  0 条变更：dump 形状与基线一致，无需改代码。')
    else:
        print('  %d 条变更：' % len(changes))
        for n, c in enumerate(changes[:30], 1):
            print('  %d) %-46s [%s]' % (n, c['key'], c['change']))
            if c.get('old') != c.get('new'):
                print('      旧 %s' % str(c.get('old', ''))[:150])
                print('      新 %s' % str(c.get('new', ''))[:150])
            ft = ', '.join(c.get('features', [])) or '(未定位)'
            print('      影响功能 %s  [%s]' % (ft, ', '.join(c.get('kinds', []))))
            for s in c.get('sites', [])[:3]:
                print('      建议改 %s:%d  %s' % (s['file'], s['line'], s['text'][:70]))
            print('      动作 %s' % c.get('action', ''))
        if len(changes) > 30:
            print('  … 其余 %d 条见 generated/contract-fingerprint.json 的 changes' % (len(changes) - 30))
    print('')
    print('  verdict     : %s' % verdict)
    if write:
        wr(GENDIR + '/contract-fingerprint.json', json.dumps(fp, ensure_ascii=False, indent=2) + '\n')
        print('  已写回: %s/contract-fingerprint.json（唯一绑定表）' % GENDIR)
        cmd_seal()
        print('  随后跑: python3 tools/uch.py verify --strict  # 全套回归')
    if verdict == 'MISSING' or verdict == 'DRIFT':
        return 1
    return 0



def cmd_doctor(code=None):
    if code:
        return cmd_doctor_code(code)
    print('== uch.py doctor ==')
    have_pwsh = shutil.which('pwsh') is not None
    have_dotnet = shutil.which('dotnet') is not None
    have_managed = bool(os.environ.get('UCH_MANAGED') or os.environ.get('UCH_MANAGED_DIR'))
    have_dump = bool(os.environ.get('UCH_DUMP')) or os.path.exists('/data/inputs/Assembly-CSharp.decompiled.cs')
    print('  pwsh        : %s' % ('有' if have_pwsh else '无（不影响统一入口）'))
    print('  dotnet      : %s' % ('有' if have_dotnet else '无（CI tests / build-graph 承担真编译）'))
    print('  UCH_MANAGED : %s' % ('有 → 可跑全源码 IL 编译' if have_managed else '无 → 全源码 IL 编译跳过'))
    print('  game dump   : %s' % ('有 → 可离线重比契约指纹' if have_dump else '无 → 用 --dump 指定反编译源码'))
    try:
        b = js(GENDIR + '/contract-fingerprint.json')
        v = b.get('verification', {})
        print('  契约绑定    : %s / 实查 %d / 缺失 %d / 变更 %d / dump %s…' %
              (v.get('verdict'), v.get('checked', 0),
               len(v.get('suspected_missing', [])), len(b.get('changes', [])),
               (v.get('dump_sha256') or '')[:12]))
        print('               复验于 %s；游戏更新后重跑 fingerprint 才会刷新此行' % v.get('at', '?'))
    except Exception:
        pass
    print('')
    print('下一步（按序，任选起点）：')
    print('  1) python3 tools/uch.py verify --strict              # 日常只需要这条')
    print('  2) python3 tools/uch.py fingerprint --dump <反编译.cs> --strict-signatures  # 游戏更新后重比')
    print('  3) python3 tools/uch.py gen && python3 tools/uch.py seal # 改声明后重算 + 重新封印')
    print('  4) dotnet build SR_UCH.csproj -c Release -warnaserror  # 需 UCH_MANAGED')
    print('  5) 进游戏取 [SR.SelfTest] / 实机 A-B 证据 → uch.py ship')
    print('')
    print('按事件码查站点：uch.py doctor --code <CODE>')
    print('核对是否有人偷改：uch.py freeze-check')
    return 0


def cmd_smoke(full=False):
    if full:
        return cmd_smoke_full()
    print('== uch.py smoke ==')
    r = cmd_verify(strict=False)
    print()
    cmd_doctor()
    print()
    t = cmd_trace_gate()
    if exists(MANIFEST):
        mf = js(MANIFEST)
        print('\n[health] %s / 检查 %d 项 / 生成物 %d / 源码 %d' %
              ('PASS' if mf['counts'].get('fail', 0) == 0 else 'FAIL',
               mf['counts'].get('total', 0), len(mf['generated_hashes']), len(mf['source_hashes'])))
    return r or t




def _needs_bootstrap():
    try:
        req = js(SPEC)['toolchain']['required_generated']
    except Exception:
        req = ['facts.generated.json', 'sources.manifest.json']
    if any(not exists(GENDIR + '/' + x) for x in req):
        return True
    return not exists('build/rsp/sr_uch.rsp')


MAT_HEAD_MAIN = ['/nologo', '/target:library', '/out:bin\\Release\\SR_UCH.dll', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\mscorlib.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\netstandard.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\System.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\System.Core.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\System.Xml.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\Assembly-CSharp.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\UnityEngine.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\UnityEngine.CoreModule.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\UnityEngine.UNETModule.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\UnityEngine.IMGUIModule.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\UnityEngine.InputLegacyModule.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\UnityEngine.Physics2DModule.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\UnityEngine.TextRenderingModule.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\UnityEngine.UI.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\UnityEngine.UIModule.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\UnityEngine.AudioModule.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\UnityEngine.AnimationModule.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\InControl.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\com.unity.multiplayer-hlapi.Runtime.dll"', '/r:"%GAME%\\UltimateChickenHorse_Data\\Managed\\AK.Wwise.Unity.API.dll"', '/r:"%GAME%\\BepInEx\\core\\BepInEx.dll"', '/r:"%GAME%\\BepInEx\\core\\0Harmony.dll"']

# 历史基线与手写编译输入随仓库入库，materialize 不创建、不覆盖它们。
MAT_BASELINES = [
    'build/specs/generated/contract-fingerprint.json',
    'build/specs/generated/ratchets.json',
    'build/specs/generated/health.schema.json',
    'build/specs/generated/selftest.expected.json',
    'SR_UCH/Contracts/Generated/NetMessages.g.cs',
    'SR_UCH/Contracts/Generated/SrBuildGraph.g.cs',
    'SR_UCH/Contracts/Generated/SrStateMap.g.cs',
]


def _mat_wr(p, text, bom=True):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'wb').write((b'\xef\xbb\xbf' if bom else b'') + text.encode('utf-8'))


def _mat_seed_rsp():
    n = 0
    for name, head in [('sr_uch.rsp', MAT_HEAD_MAIN)]:
        p = 'build/rsp/' + name
        if not os.path.exists(p):
            _mat_wr(p, '\n'.join(head) + '\n')
            n += 1
    return n


def _mat_seed_gen():
    os.makedirs(GENDIR, exist_ok=True)
    os.makedirs('SR_UCH/Contracts/Generated', exist_ok=True)
    miss = [x for x in MAT_BASELINES if not os.path.exists(x)]
    if miss:
        raise SystemExit('[materialize] 基线缺失（应从仓库恢复）: ' + ', '.join(miss))
    return 0


def _mat_run(args):
    r = subprocess.run([sys.executable] + args, cwd=ROOT,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
    out = r.stdout.decode('utf-8', 'replace')
    print('  [materialize] %-52s exit=%d' % (' '.join(args[1:]), r.returncode))
    if r.returncode:
        print(out[-1800:])
    return r.returncode


def cmd_materialize():
    print('== materialize: 恢复派生物 ==')
    print('  seed rsp=%d  gen=%d' % (_mat_seed_rsp(), _mat_seed_gen()))
    rc = 0
    # 顺序有依赖：先出 sources.manifest，rsp 守卫才能对账；再补齐其余派生物。
    rc |= _mat_run(['tools/spec_engine.py', 'generate'])
    rc |= _mat_run(['tools/uch.py', 'rules', '--suite', 'rsp', '--generate'])
    rc |= _mat_run(['tools/uch.py', 'rules', '--suite', 'all', '--generate'])
    rc |= _mat_run(['tools/uch.py', 'docs'])
    rc |= _mat_run(['tools/uch.py', 'codemod', '--apply'])
    # 收口：上述步骤会增删磁盘文件，派生的「磁盘快照」必须在最终状态下重算一次。
    rc |= _mat_run(['tools/spec_engine.py', 'generate'])
    rc |= _mat_run(['tools/uch.py', 'seal'])
    missing = [x for x in ('facts.generated.json', 'sources.manifest.json',
                           'compile.targets', 'references.props', 'verify.manifest.json')
               if not os.path.exists(GENDIR + '/' + x)]
    gcs = len([x for x in os.listdir('SR_UCH/Contracts/Generated') if x.endswith('.g.cs')]) \
        if os.path.isdir('SR_UCH/Contracts/Generated') else 0
    print('  rsp=%d  generated=%d  .g.cs=%d  缺=%s' % (
        len([x for x in os.listdir('build/rsp') if x.endswith('.rsp')]),
        len(os.listdir(GENDIR)), gcs, missing or 0))
    if rc or missing or gcs < 6:
        print('== materialize FAILED ==')
        return 1
    print('== materialize OK ==')
    return 0


def _ensure():
    if os.environ.get('UCH_NO_BOOTSTRAP') == '1':
        return 0
    try:
        if _needs_bootstrap():
            print('[bootstrap] 派生物缺失，自动恢复…')
            os.environ['UCH_NO_BOOTSTRAP'] = '1'
            r = cmd_materialize()
            os.environ.pop('UCH_NO_BOOTSTRAP', None)
            return r
    except Exception:
        pass
    return 0

def cmd_gen(mode='generate'):
    r = subprocess.run([sys.executable, 'tools/spec_engine.py', mode], cwd=ROOT)
    print('完成后跑: python3 tools/uch.py verify --strict')
    return r.returncode


def cmd_impact(path):
    rows = maint_ops.route(path)
    print('== 影响路由: %s ==' % path)
    for cid, why in rows:
        print('  %-12s %s' % (cid, why))
    print('\n共 %d / %d 项 CHK；只跑这些用：uch.py verify --changed %s' %
          (len(rows), len(maint_ops.IMPACT), path))
    return 0


def cmd_smoke_full():
    steps = js(GENDIR + '/smoke.generated.json')['steps']
    print('== uch.py smoke --full（全链路可复现） ==')
    failed, skipped = [], []
    for st in steps:
        cmd = st['cmd']
        optional = bool(st.get('optional'))
        if cmd.startswith('dotnet') and shutil.which('dotnet') is None:
            skipped.append(st['id']); print('  [%s] %-20s SKIP（无 dotnet）' % (st['id'], st['name'])); continue
        if cmd.startswith('spec_engine.py'):
            args = [sys.executable, 'tools/spec_engine.py'] + cmd.split()[1:]
        elif cmd.startswith('maint_ops.py'):
            args = [sys.executable, 'tools/maint_ops.py'] + cmd.split()[1:]
        elif cmd.startswith('uch.py'):
            args = [sys.executable, 'tools/uch.py'] + cmd.split()[1:]
        else:
            args = cmd.split()
        r = subprocess.run(args, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        out = r.stdout.decode('utf-8', 'replace').strip().splitlines()
        tail = out[-1][:90] if out else '(no output)'
        ok = r.returncode == 0
        if not ok and not optional:
            failed.append(st['id'])
        print('  [%s] %-20s %s / %s' % (st['id'], st['name'], 'OK' if ok else 'FAIL', tail))
    print('\n== smoke: FAIL %d / SKIP %d / 共 %d 步 ==' % (len(failed), len(skipped), len(steps)))
    if skipped:
        print('跳过（本地补跑）: ' + ', '.join(skipped))
    return 1 if failed else 0


def cmd_report(as_json=False):
    """一页结论：只读现有产物，不重算、不写盘。给“现在什么状态”一个答案。"""
    rows = []

    def row(k, v):
        rows.append((k, v))

    # 运行侧（实机日志解析出来的那份）
    ev = 'build/specs/runtime/evidence.latest.json'
    e = js(ev) if exists(ev) else {}
    ss = ((e.get('parsed') or {}).get('selftest') or {})
    boot = ((e.get('parsed') or {}).get('boot_ms') or {})
    if ss:
        row('构建', '%s（补丁 %s/%s，反射 %s/%s，API %s/%s）' % (
            ss.get('game_version', '?'),
            (ss.get('patches') or {}).get('hit'), (ss.get('patches') or {}).get('total'),
            (ss.get('reflection') or {}).get('hit'), (ss.get('reflection') or {}).get('total'),
            (ss.get('api') or {}).get('hit'), (ss.get('api') or {}).get('total')))
        n_rt = ss.get('features', 0)
        n_sp = len(js(SPEC)['features'])
        extra = n_rt - n_sp
        row('功能数', '%d（规格声明 %d%s）' % (
            n_rt, n_sp, '＋外部/兜底 %d' % extra if extra > 0 else ''))
    if boot:
        tot = sum(boot.values())
        top = sorted(boot.items(), key=lambda kv: -kv[1])[:3]
        row('启动', '%dms  %s' % (tot, ' / '.join('%s %d' % (k, v) for k, v in top if v > 0)))
        row('日志', '%s  %s' % (e.get('collected_at', '?'), e.get('verdict', '?')))
    else:
        row('运行侧', '无实机证据（跑 tools/collect_runtime.py 采集）')

    # 门禁
    c = (js(MANIFEST).get('counts') or {}) if exists(MANIFEST) else {}
    if c:
        row('门禁', '%d PASS / %d FAIL / %d INFO' % (c.get('ok', 0), c.get('fail', 0), c.get('info', 0)))
    else:
        row('门禁', '无 verify.manifest.json（先跑 uch.py verify）')

    # 发布
    rp = 'build/specs/release/readiness.json'
    if exists(rp):
        r = js(rp)
        row('发布判定', '%s（%d 阻塞）' % (r.get('decision', '?'), len(r.get('blockers') or [])))
    try:
        v = release_evidence.validate()
        s = v.get('summary') or {}
        row('发布证据', 'R1–R8 有效 PASS %d/%d%s' % (
            s.get('valid_pass', 0), s.get('plan_total', 0),
            '' if v.get('ok') else '（与当前发布不符，发布保持 HOLD）'))
    except Exception as ex:
        row('发布证据', '校验异常：%s' % ex)

    if as_json:
        print(json.dumps({'rows': [{'item': k, 'value': v} for k, v in rows]},
                         ensure_ascii=False, indent=2))
        return 0
    print('== SR_UCH 一页结论 ==')
    for k, v in rows:
        print('  %-6s %s' % (k, v))
    return 0


def cmd_ship():
    p = GENDIR + '/ship.checklist.json'
    if not exists(p):
        print('缺 ' + p + '，先跑 uch.py gen')
        return 1
    d = js(p)
    print('== uch.py ship（兑现清单，由单一引擎派生） ==')
    for x in d['items']:
        print('  %s  %-38s [%s] %s' % (x['id'], x['name'], x['owner'], x['why']))
    print('\n本侧已就绪：单一引擎 / 固定 CHK / 影响路由 / 错误码 / 闸门 / 重放。')
    print('清单: ' + p)
    return 0


def cmd_doctor_code(code):
    p = GENDIR + '/error-sites.generated.json'
    if not exists(p):
        print('缺 ' + p); return 1
    d = js(p)
    hit = [x for x in d['sites'] if x['code'] == code]
    print('== %s：%d 个站点 / %s ==' % (code, len(hit), d['sites'][0]['action'] if d['sites'] else ''))
    for x in hit[:20]:
        print('  %-46s %-14s %-8s %s' % (x['site'], x['owner'], x.get('kind', x['severity']), x.get('scope', '')))
    return 0


def cmd_freeze_check():
    """与已提交基线逐字节核对：谁在我不知情时改了源码或生成物。"""
    if not exists(MANIFEST):
        print('[frozen] 缺基线，先跑 uch.py verify')
        return 1
    mf = js(MANIFEST)
    src_base = {k: v for k, v in mf.get('source_hashes', {}).items() if k != MANIFEST}
    gen_base = mf.get('generated_hashes', {})
    drift = []
    for p, h in src_base.items():
        if not exists(p):
            drift.append('源码 缺失: %s' % p)
        elif sha(p) != h:
            drift.append('源码 变更: %s' % p)
    for f, h in gen_base.items():
        p = GENDIR + '/' + f
        if not exists(p):
            drift.append('生成物 缺失: %s' % f)
        elif sha(p) != h:
            drift.append('生成物 变更: %s' % f)
    cur = gen_hashes()
    extra = [f for f in cur if f not in gen_base]
    print('== uch.py freeze-check ==')
    print('  基线: 源码 %d / 生成物 %d' %
          (len(mf.get('source_hashes', {})), len(mf.get('generated_hashes', {}))))
    if drift or extra:
        print('  漂移 %d 项：' % (len(drift) + len(extra)))
        for d in (drift + ['生成物新增: ' + f for f in extra])[:20]:
            print('   - ' + d)
        print('  改完确认无误后跑 uch.py verify 重新写基线。')
        return 1
    print('  OK：当前树与已提交基线逐字节一致')
    return 0


def cmd_migrate(dry=False, apply=False):
    tc = js(SPEC)['toolchain']
    print('== 结构改动清单（可重放） ==')
    for m in tc['migrations']:
        print('  %s  %-42s → %s' % (m['id'], m['title'], m['chk']))
    if apply:
        print('\n[apply] 逐条真重放（幂等）…')
        return maint_ops.codemod(True)
    checks, _, _ = C()
    by = {i: fn for i, d, fn, lv in checks}
    misses = []
    for m in tc['migrations']:
        i = m['chk']
        if i not in by:
            misses.append('%s 缺 CHK %s' % (m['id'], i)); continue
        ok, _ = by[i]()
        if not ok:
            misses.append('%s (%s) 未通过' % (m['id'], i))
    print('\n结论: %s（加 --apply 真重放）' % ('全部齐备' if not misses else '缺 %d 项' % len(misses)))
    return 1 if misses else 0


def status_block_text():
    """INDEX 内嵌的 facts 状态块；DOC-002 与 docs_text() 共用这一份构造。"""
    f = js('build/specs/generated/facts.generated.json')
    keys = ['groups', 'features', 'core_features', 'ci_jobs', 'loc_ids', 'rsp_sources',
            'reflection_unique', 'fingerprint_reflection_entries', 'pure_files', 'scenes',
            'net_magics', 'health_fields', 'fingerprint_hash']
    rows = '\n'.join('| %s | %s |' % (k, f.get(k, '')) for k in keys)
    return '\n'.join([
        '<!-- generated:status:begin -->',
        '## 项目事实（自动生成）',
        '',
        '| 项 | 值 |',
        '|---|---|',
        rows,
        '<!-- generated:status:end -->',
    ])


def reports_text():
    """docs/REPORTS.md：页面矩阵 / 性能阈值 / 运行时证据三份报告并成一份，全部由 JSON 渲染。"""
    L = ['<!-- generated:uch.py docs -->', '# SR_UCH 报告（矩阵 / 阈值 / 证据）', '',
         '由 `python3 tools/uch.py docs` 生成，三节都来自 JSON，勿手改。', '']

    # ---- 1. 页面 × 模式矩阵 ----
    mm = js('build/specs/ui.modes.json')
    modes = list(mm.get('modes') or [])
    cnt = mm.get('counts') or {}
    L += ['## 1. 页面 × 模式矩阵', '',
          '口径：`可用` = 该页所属功能在本模式生效；`禁用·有提示` = 模式限制且页内有提示（不存在“按了没反应”）。',
          '数据源 `build/specs/ui.modes.json`（%d 页 × %d 模式 = %d 格），重算对账由 `tools/check_uimodel.py --modes` 做。'
          % (int(mm.get('page_count') or 0), len(modes), int(mm.get('cell_count') or 0)), '',
          '| 页面 | ' + ' | '.join(modes) + ' |',
          '|---' * (len(modes) + 1) + '|']
    order, by = [], {}
    for c in mm.get('cells') or []:
        pg = c.get('page')
        if pg not in by:
            by[pg] = {}
            order.append(pg)
        by[pg][c.get('mode')] = c.get('state')
    for pg in order:
        row = []
        for mo in modes:
            st = by.get(pg, {}).get(mo)
            row.append('可用' if st == 'available' else
                       ('禁用·有提示' if st == 'disabled' else
                        ('禁用·无提示' if st == 'silent' else (st or '?'))))
        L.append('| ' + str(pg) + ' | ' + ' | '.join(row) + ' |')
    L += ['', '统计：可用 %d / 禁用 %d / 无提示 %d。' % (
        int(cnt.get('available') or 0), int(cnt.get('disabled') or 0),
        int(cnt.get('silent') or 0)), '']

    # ---- 2. 性能阈值 ----
    tp = 'build/specs/perf/thresholds.json'
    th = js(tp) if exists(tp) else {'values': []}
    L += ['## 2. 性能阈值与预算', '',
          '唯一声明是 `build/specs/perf/thresholds.json`；`tools/check_perf.py` 把它与 `SR.Hooks.cs` 常量逐值对账（`PERF-004`）。',
          '改阈值必须同时改声明和代码，否则门禁判红。', '',
          '| 常量 | 值 | 含义 |', '|---|---|---|']
    for v in th.get('values') or []:
        L.append('| `%s` | %s | %s |' % (v.get('name'), v.get('value'), v.get('meaning')))
    L += ['']

    # ---- 3. 运行时证据 ----
    ep = 'build/specs/release/evidence_plan.json'
    cases = (js(ep).get('cases') if exists(ep) else None) or []
    ev = js('build/specs/release/evidence.json') if exists('build/specs/release/evidence.json') else {}
    recs = {r.get('case'): r for r in (ev.get('cases') or [])}
    okn = sum(1 for r in recs.values() if r.get('result') == 'PASS')
    L += ['## 3. 运行时证据 R1–R8', '',
          '状态：**%d / %d PASS**。`AUDIT-002` 只认有日志、截图、检查项且绑定当前发布哈希的 `PASS`；'
          '`BLOCKED` 不会被推断成通过。采集与收口用 `python tools/release_evidence.py evidence --help`。'
          % (okn, len(cases)), '',
          '| 用例 | 功能 | 通过条件 | 当前 |', '|---|---|---|---|']
    for c in cases:
        expect = c.get('expect') or []
        rec = recs.get(c.get('id')) or {}
        L.append('| %s | %s | %s | %s |' % (
            c.get('id'), c.get('name'), expect[0] if expect else '-',
            rec.get('result') or 'BLOCKED'))
    L += ['', '详细步骤见 `build/specs/release/evidence_plan.json`；'
          '`python tools/release_evidence.py evidence --list` 可逐条打印。', '']
    return '\n'.join(L)


def docs_text():
    """INDEX.md 全文的唯一构造实现：cmd_docs 写回、DOC-001 守卫逐字比对都用它。"""
    mm = js('build/specs/ui.modes.json')
    page_count = int(mm.get('page_count') or 0)
    cell_count = int(mm.get('cell_count') or 0)
    mode_count = len(mm.get('modes') or [])
    L = ['<!-- generated:uch.py docs -->', '# SR_UCH 维护手册', '',
         '本文件是唯一文档入口，由 `python3 tools/uch.py docs` 生成。',
         '数值来自 `build/specs/generated/facts.generated.json`。', '',
         status_block_text(), '',
         '## 结构：一个入口 / 一个引擎 / 一份规则', '',
         '```',
         '  MainPlugin / Features/*        功能实现（只经 SRApi 碰游戏）',
         '        │ 只依赖',
         '  SR_UCH/Contracts/*            契约层：SRApi、页面模型、健康快照',
         '        │ 只依赖',
         '  Pure/*                        纯函数层：判定、门控、构建三态（无 Unity、可断言）',
         '```', '',
         '依赖只能向下。`tools/check_architecture.py` 逐文件核方向，反向引用即红（ARCH-001）。', '',
         '- 唯一声明：`build/specs/features.spec.json`（schema 3，旧版直接拒绝）',
         '- 唯一入口：`tools/uch.py`（verify / gen / doctor / smoke / add / remove / docs …）',
         '- 维护入口：`tools/maintain.py`（status / verify / release / evidence）',
         '- 唯一引擎：`tools/spec_engine.py`（从 spec + 磁盘源码派生全部生成物）',
         '- 唯一规则：`tools/uch_rules.py`（%d 条机械守卫，`uch.py rules --suite all`）' % len(uch_rules.RULES),
         '- 独立守卫：`tools/check_architecture.py`（分层）、`tools/check_uimodel.py`（页面）',
         '- 语义手册：`docs/SEMANTICS.md`（`tools/build_anchors.py render` 生成；绑定 × 源码锚点 × 语义契约 × 失效降级）',
         '- 性能阈值：`docs/REPORTS.md` 第 2 节（声明 `build/specs/perf/thresholds.json`；`tools/check_perf.py` 逐值对账）',
         '- 页面矩阵：`docs/REPORTS.md` 第 1 节（%d 页 × %d 模式 = %d 格；`tools/check_uimodel.py --modes` 重算对账）' % (page_count, mode_count, cell_count),
         '- 运行时证据：`docs/REPORTS.md` 第 3 节（R1–R8 日志/截图/检查项；`AUDIT-002` 逐哈希校验）',
         '- 构建：`build/build.ps1`（rsp 单链）、`build/run-tests.ps1`（真实程序集测试）',
         '- 派生物：`build/rsp/`、`build/specs/generated/`、`*.g.cs` 由 `uch.py gen` 重算，勿手改', '',
         '## 日常命令', '', '```',
         'python3 tools/uch.py verify --strict   # 统一回归（固定 CHK + 单一基线）',
         'python3 tools/uch.py doctor            # 环境诊断与下一步',
         'python3 tools/uch.py gen               # 改了声明/源码后重算派生物',
         'python3 tools/uch.py analyze          # 装载顺序 / SRApi 门面注入前置离线对账',
         '```', '',
         '加功能：`uch.py add <Name>`（生成骨架并打印声明片段）；',
         '删功能：`uch.py remove <Name>`（列出残渣清单）→ 手工删除后 `gen` + `verify`。', '',
         '## 口径（既定，不再改动）', '',
         '- 单 DLL 构建；split 需求已移除；EX 与独立插件在各自项目构建',
         '- 关闭混乱牌组 → 所有人的修改器清空（无快照回滚）',
         '- 派对盒炸弹不处理；不加搜索框；README 描述文案人工维护',
         '- 不兼容旧版本：Tid 只认 @id，cfg schema 门 == 3', '',
         '## 诊断与游戏更新', '',
         '- 游戏更新后跑 `uch.py fingerprint --dump <反编译.cs>`：重比签名，红哪条改哪个功能',
         '- 运行时健康状态由 `[SR.SelfTest]` / 诊断报告 / 结构化事件码给出',
         '- 双轨 UI 仍并跑：`uch.py trace-gate --enforce` 校验声明完整；',
         '  旧 IMGUI 路径的退役需实机 A/B 证据，未达标不请求 cutover', '',
         '## 验证边界', '',
         '- CI（3 个 job）：统一回归 / 契约层与纯函数层真实编译 / 构建图与全源码 IL',
         '- 编译输入（rsp / compile.targets / references.props）已入库，fresh clone 直接 `dotnet build` 只需 `UCH_MANAGED_DIR`',
         '- 报告与基线：`build/specs/generated/verify.manifest.json`（固定 CHK ID）', '']
    return '\n'.join(L)


def cmd_docs():
    """唯一文档入口：维护手册 + 三份报告，共两份生成文档（另一份 SEMANTICS.md 由 build_anchors 出）。"""
    wr('docs/INDEX.md', docs_text())
    wr('docs/REPORTS.md', reports_text())
    print('[docs] docs/INDEX.md + docs/REPORTS.md 已生成（报告合成一份）')
    return 0

def cmd_add_remove(name, remove=False):
    """加功能：生成骨架 + 打印声明片段；删功能：列出残渣清单（真删仍需人工）。"""
    if remove:
        # 残渣清单按仓库实际布局现算，不再读一份手写的 generated 文件（那份文件没人派生、只会过期）。
        print('== 删除 %s：残渣清单 ==' % name)
        for hint in ('Features/%s*.cs（实现与拆分文件）' % name,
                     'build/specs/features.spec.json 里的 features 条目与 group 引用',
                     'tests/PureTests.cs 与 tools/uch_rules.py 里引用该 id 的断言',
                     'README*.md 的功能清单与 cfg 里遗留的 section',
                     'docs/SEMANTICS.md（跑 tools/build_anchors.py render 重生成）'):
            print('  - ' + hint)
        print('手工删除后跑: python3 tools/uch.py gen && python3 tools/uch.py verify --strict')
        return 0
    if not re.match(r'^[A-Za-z][A-Za-z0-9]*$', name):
        print('功能名只能用字母/数字且以字母开头')
        return 1
    fid = 'sr.' + name.lower()
    spec = js(SPEC)
    if any(f['id'] == fid for f in spec['features']):
        print('声明里已有该功能 id：' + fid)
        return 1
    path = 'Features/' + name + '.cs'
    if exists(path):
        print('已存在，不覆盖：' + path)
        return 1
    ranks = set()
    for p in glob.glob('Features/**/*.cs', recursive=True):
        ranks.update(int(x) for x in re.findall(r'SRApi\.Nav\([^,]+,\s*(\d+)\s*\)', rd(p)))
    rank = 131
    while rank in ranks:
        rank += 1
    tpl = """// <N>：<一句话说明>（由 tools/uch.py add 生成，按需补实现）。
using System;
using BepInEx.Configuration;
using UnityEngine;

namespace SR_UCH.Tweaks {
    [SrFeature("<ID>", "<N>", "1.0")]
    public class <N> : ITweak {
        private const string Sec = "<N>";
        private static ConfigEntry<bool> _enabled;

        private static void SelfReg() {
            SRApi.LocSec(Sec, "<N>", "<N>");
            SRApi.Nav(Sec, <RANK>);
            SRApi.RegisterPage(Sec, "Main", "主页", "Main", 10, RenderPage);
            SRApi.LocKey(Sec, "Enabled", "启用<N>", "Enable <N>");
            SRApi.LocDesc(Sec, "Enabled", "启用<N>\n打开后本功能才生效。",
                "Enable <N>\nTurn on to activate this feature.");
        }

        public void Initialize(IFeatureHost plugin) {
            try {
                SelfReg();
                _enabled = plugin.Config.Bind(Sec, "Enabled", false, "总开关：打开后本功能才生效。");
                SRApi.OnShutdown("<N>", Shutdown);
            } catch (Exception __ex) { SRApi.Guard.Log("<N>/初始化", __ex); }
        }

        public void Shutdown() { }

        private static void RenderPage() {
            if (_enabled != null) SRApi.Ctl.DrawEntryRow(_enabled, SRApi.Ctl.Sc(180f));
        }
    }
}
"""
    tpl = tpl.replace('<N>', name).replace('<ID>', fid).replace('<RANK>', str(rank))
    wr(path, tpl)
    print('已生成: %s (rank=%d)' % (path, rank))
    print('回填声明片段：')
    print('  groups[]  : { "id": "%s", "feature_ids": [ "%s" ] }' % (name, fid))
    print('  features[]: { "id": "%s", "name": "%s", "version": "1.0", "modes": "all", "provides": [] }' % (fid, name))
    print('随后跑: python3 tools/uch.py gen && python3 tools/uch.py verify --strict')
    return 0

def main():
    ap = argparse.ArgumentParser(description='SR_UCH 唯一维护入口')
    sub = ap.add_subparsers(dest='cmd')
    p = sub.add_parser('verify'); p.add_argument('--strict', action='store_true')
    p.add_argument('--json', action='store_true'); p.add_argument('--fast', action='store_true')
    p.add_argument('--changed', nargs='*', default=None)
    sub.add_parser('gen'); sub.add_parser('seal'); sub.add_parser('materialize'); sub.add_parser('smoke').add_argument('--full', action='store_true')
    p = sub.add_parser('doctor'); p.add_argument('--code', default=None)
    p = sub.add_parser('fingerprint'); p.add_argument('--dump', default=None)
    p.add_argument('--strict-signatures', action='store_true')
    sub.add_parser('freeze-check')
    p = sub.add_parser('trace-gate'); p.add_argument('--enforce', action='store_true')
    p = sub.add_parser('migrate'); p.add_argument('--dry-run', action='store_true'); p.add_argument('--apply', action='store_true')
    p = sub.add_parser('codemod'); p.add_argument('--dry-run', action='store_true'); p.add_argument('--apply', action='store_true')
    p = sub.add_parser('impact'); p.add_argument('path')
    p = sub.add_parser('analyze'); p.add_argument('--out', default=None)
    sub.add_parser('ship'); sub.add_parser('docs')
    p = sub.add_parser('report'); p.add_argument('--json', action='store_true')
    sub.add_parser('precompile')
    p = sub.add_parser('rules'); p.add_argument('--suite', default='all')
    p.add_argument('--json', action='store_true'); p.add_argument('--generate', action='store_true')
    p.add_argument('--log'); p.add_argument('--health'); p.add_argument('--update', action='store_true')
    p = sub.add_parser('add'); p.add_argument('name')
    p = sub.add_parser('remove'); p.add_argument('name')
    a = ap.parse_args()
    if a.cmd not in (None, 'materialize', 'gen', 'seal'):
        if _ensure(): return 1
    if a.cmd == 'materialize': return cmd_materialize()
    if a.cmd == 'verify':
        return cmd_verify(a.strict, a.json, a.fast, a.changed, nowrite=(a.fast or a.changed is not None))
    if a.cmd == 'gen': return cmd_gen('generate')
    if a.cmd == 'seal': return cmd_seal()
    if a.cmd == 'smoke': return cmd_smoke(a.full)
    if a.cmd == 'doctor': return cmd_doctor(a.code)
    if a.cmd == 'fingerprint': return cmd_fingerprint(a.dump, True, a.strict_signatures)
    if a.cmd == 'freeze-check': return cmd_freeze_check()
    if a.cmd == 'trace-gate': return cmd_trace_gate(a.enforce)
    if a.cmd == 'migrate': return cmd_migrate(a.dry_run, a.apply)
    if a.cmd == 'codemod': return cmd_migrate(False, a.apply)
    if a.cmd == 'impact': return cmd_impact(a.path)
    if a.cmd == 'analyze': return maint_ops.cmd_analyze(a.out)
    if a.cmd == 'ship': return cmd_ship()
    if a.cmd == 'docs': return cmd_docs()
    if a.cmd == 'report': return cmd_report(a.json)
    if a.cmd == 'rules':
        return uch_rules.run_suite(a.suite, a.json, a.generate, a.log, a.health, a.update)
    if a.cmd == 'precompile': return uch_rules.precompile()
    if a.cmd == 'add': return cmd_add_remove(a.name, False)
    if a.cmd == 'remove': return cmd_add_remove(a.name, True)
    ap.print_help(); return 0


if __name__ == '__main__':
    sys.exit(main())
