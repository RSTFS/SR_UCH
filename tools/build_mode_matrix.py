#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""D5 页面 × 模式矩阵：逐格判定可用 / 禁用 / 有提示。

口径（可证伪，不靠人工填表）：
  · 页面可用性来自该页所属源文件里的 [SrFeature(..., Modes = ...)]：未声明 = 不限（四模式全可用）；
    声明了掩码 = 只有掩码内模式可用，其余模式该页的功能不生效。
  · 禁用格必须“有提示”：同一文件存在 GateFeatureForAction / RegisterRowGate / 模式限制 提示路径，
    否则记 silent（“按了没反应”，MODE-001 判红）。
  · 输出 build/specs/ui.modes.json；守卫 tools/check_modes.py 重算并与文件逐格比对。
"""
import io, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

PAGES = 'build/specs/ui.pages.json'
OUT = 'build/specs/ui.modes.json'
OUT_TSV = 'build/specs/ui.modes.tsv'
MODES = ['Freeplay', 'Party', 'Creative', 'Challenge']
BIT = {'Freeplay': 1, 'Party': 2, 'Creative': 4, 'Challenge': 8}
ATTR = re.compile(r'\[SrFeature\([^\]]*?Modes\s*=\s*(?:\(int\)\s*)?\(?\s*SRApi\.ModeMask\.(\w+)((?:\s*\|\s*SRApi\.ModeMask\.\w+)*)\s*\)?\)?')
HINT = ('GateFeatureForAction', 'RegisterRowGate', '模式限制',
        '仅自由模式', 'freeplay only', '仅挑战模式', 'challenge mode only', '仅派对')


def rd(p):
    return io.open(p, encoding='utf-8-sig').read().replace('\r\n', '\n')


def file_masks(path):
    """返回该文件所有 [SrFeature] 的模式掩码 OR；无声明返回 None（不限）。"""
    text = rd(path)
    found = False
    mask = 0
    for m in ATTR.finditer(text):
        found = True
        parts = [m.group(1)] + re.findall(r'ModeMask\.(\w+)', m.group(2) or '')
        for p in parts:
            mask |= BIT.get(p, 0)
    # 声明了 SrFeature 但没写 Modes：也算“不限”
    return mask if found and mask else None


def derive():
    decl = json.load(io.open(PAGES, encoding='utf-8-sig'))
    cells = []
    for p in decl['pages']:
        f = p['file']
        mask = file_masks(f)
        hinted = any(k in rd(f) for k in HINT)
        for mode in MODES:
            if mask is None or (mask & BIT[mode]):
                state, why = 'available', '功能在本模式生效'
            else:
                state, why = 'disabled', ('模式限制，操作时有节流提示' if hinted else '模式限制，无提示')
            cells.append({'page': p['id'], 'file': f, 'mode': mode,
                          'state': state, 'hint': bool(hinted), 'why': why})
    silent = [c['page'] + '@' + c['mode'] for c in cells if c['state'] == 'disabled' and not c['hint']]
    return {'schema': 'sr.ui.modes/1',
            'source': PAGES,
            'note': '%d 页 × %d 模式；available=功能生效，disabled=模式限制' % (len(decl['pages']), len(MODES)),
            'modes': MODES,
            'page_count': len(decl['pages']),
            'cell_count': len(cells),
            'counts': {'available': sum(1 for c in cells if c['state'] == 'available'),
                       'disabled': sum(1 for c in cells if c['state'] == 'disabled'),
                       'hinted': sum(1 for c in cells if c['state'] == 'disabled' and c['hint']),
                       'silent': len(silent)},
            'silent': silent,
            'cells': cells}


def doc_text(d):
    L = ['# 页面 × 模式矩阵（D5）', '',
         '由 `python tools/build_mode_matrix.py --doc` 生成；数据源 `build/specs/ui.modes.json`（%d 页 × %d 模式 = %d 格）。'
         % (d['page_count'], len(d['modes']), d['cell_count']), '',
         '口径：`可用` = 该页所属功能在本模式生效；`禁用·有提示` = 模式限制且页内/行级有提示（不存在“按了没反应”）。', '',
         '| 页面 | ' + ' | '.join(d['modes']) + ' |', '|---|' + '---|' * len(d['modes'])]
    cells = {}
    for c in d['cells']:
        cells[(c['page'], c['mode'])] = c
    for p in sorted({c['page'] for c in d['cells']}):
        row = []
        for m in d['modes']:
            c = cells[(p, m)]
            row.append('可用' if c['state'] == 'available' else '禁用·有提示')
        L.append('| ' + p + ' | ' + ' | '.join(row) + ' |')
    L += ['', '统计：可用 %d / 禁用 %d / 无提示 %d。' % (d['counts']['available'], d['counts']['disabled'], d['counts']['silent']), '']
    return '\n'.join(L)


def main():
    gen = '--generate' in sys.argv
    doc = '--doc' in sys.argv
    d = derive()
    body = json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    tsv = 'page\tmode\tstate\thint\twhy\n' + ''.join(
        '%s\t%s\t%s\t%d\t%s\n' % (c['page'], c['mode'], c['state'], 1 if c['hint'] else 0, c['why'])
        for c in d['cells'])
    if gen:
        io.open(OUT, 'wb').write(body.encode('utf-8'))
        io.open(OUT_TSV, 'wb').write(tsv.encode('utf-8'))
        print('[modes] 已写 %s + %s（%d 格 / available %d / disabled %d / silent %d）'
              % (OUT, OUT_TSV, d['cell_count'], d['counts']['available'], d['counts']['disabled'], d['counts']['silent']))
    if doc:
        io.open('docs/MODES.md', 'wb').write(doc_text(d).encode('utf-8'))
        print('[modes] 已写 docs/MODES.md（%d 页 × %d 模式）' % (d['page_count'], len(d['modes'])))
    if not os.path.exists(OUT):
        print('[modes] 缺 %s：先跑 --generate' % OUT)
        return 1
    same = rd(OUT) == body
    same_tsv = os.path.exists(OUT_TSV) and rd(OUT_TSV) == tsv
    print('[modes] 声明文件与重算%s；TSV %s；silent %d'
          % ('一致' if same else '不一致', '一致' if same_tsv else '不一致', d['counts']['silent']))
    return 0 if same and same_tsv and not d['counts']['silent'] else 1


if __name__ == '__main__':
    sys.exit(main())
