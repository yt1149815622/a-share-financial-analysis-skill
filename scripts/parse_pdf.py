# -*- coding: utf-8 -*-
"""直接从 A 股定期报告 PDF 原生文字层提取财务主表、定向检索附注、直出审计报告或按页转图。

设计原则：
  - 零中转：直接读 PDF（基于 pypdfium2），彻底淘汰 markitdown 全本转 .md。
  - 坐标列对齐：遇到单列数字行（例如仅期末或仅期初有数），按表头 x 坐标精准归列，避免串列。
  - 内置恒等式自检：抽出主表后自动核验 资产总计 == 负债合计 + 所有者权益合计，报错即提示回核页码。
  - 按需多模态：仅对扫描页、图表页或自检不平的 1-2 页渲染 PNG 供视觉核对。

用法：
  python parse_pdf.py <in.pdf> statements [--json out.json] [--text] [--grep 关键词]
  python parse_pdf.py <in.pdf> audit
  python parse_pdf.py <in.pdf> search "<关键词1|关键词2>" [--max 20]
  python parse_pdf.py <in.pdf> pages <start>[-<end>]
  python parse_pdf.py <in.pdf> render <页码1,页码2> <输出目录>
"""
import argparse
import hashlib
import financials as fin
import json
import os
import re
import sys
from pathlib import Path

# 自动加载同级 pylibs，无需外部手动配置 PYTHONPATH
_TOOL_DIR = Path(__file__).resolve().parent
_PYLIBS = _TOOL_DIR / 'pylibs'
if _PYLIBS.is_dir() and str(_PYLIBS) not in sys.path:
    sys.path.insert(0, str(_PYLIBS))

import pypdfium2 as pdfium  # noqa: E402

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')

CN_MAP = {'合并': 'consolidated', '母公司': 'parent'}
HEAD_RE = re.compile(
    r'^\s*(?:[（(]?\s*(?:\d+|[一二三四五六七八九十]+)\s*[）)、.．]\s*)?'
    r'(合并|母公司)\s*(?:年初到报告期末|本报告期)?\s*(资产负债表|利润表|现金流量表)\s*$'
)
STOP_RE = re.compile(
    r'^\s*(?:[（(]?\s*(?:\d+|[一二三四五六七八九十]+)\s*[）)、.．]\s*)?'
    r'(?:合并|母公司)?\s*(?:所有者权益变动表|股东权益变动表|财务报表附注|三、公司基本情况)'
)
NUM_TOKEN_RE = re.compile(r'^(?:[-−－]?\d[\d,]*(?:\.\d+)?|\(\d[\d,]*(?:\.\d+)?\)|-\*?|—)$')
UNIT_RE = re.compile(r'单位[:：]\s*([^\s，,。]+)')
PAGE_NOISE_RE = re.compile(
    r'^\d+(/\d+)?$|年度报告|半年度报告|季度报告|编制单位|法定代表人|主管会计工作负责人|会计机构负责人|公司负责人'
)
SECTION_TITLE_RE = re.compile(r'^.*[:：]$')


def extract_page_lines_with_x(page):
    """提取单页所有行文本，并附带行内数字 token 的起始 x 坐标（用于单值行归列）。"""
    tp = page.get_textpage()
    raw = tp.get_text_range()
    if not raw:
        return [], ''

    # 建立每个字符在 raw 中的索引与 x 坐标映射（仅对需要对齐的行按需查询）
    lines_info = []
    pos = 0
    for segment in raw.splitlines(keepends=True):
        clean = segment.rstrip('\r\n')
        start_idx = pos
        pos += len(segment)
        stripped = clean.strip()
        if not stripped:
            continue
        lines_info.append((stripped, start_idx, clean, tp))
    return lines_info, raw


def token_x_positions(tp, line_start_idx, raw_line):
    """返回该行中每个空格分隔 token 的 (text, x_left, x_right)。"""
    res = []
    for m in re.finditer(r'\S+', raw_line):
        tok = m.group(0)
        c_start = line_start_idx + m.start()
        c_end = line_start_idx + m.end() - 1
        try:
            l1, _, _, _ = tp.get_charbox(c_start)
            _, _, r2, _ = tp.get_charbox(c_end)
            res.append((tok, l1, r2))
        except Exception:
            res.append((tok, None, None))
    return res


def locate_statement_pages(pdf, pages=None):
    """扫描整本 PDF，按表头首次出现位置定位 6 张主表起止页。"""
    n_pages = len(pdf)
    hits = {}
    # 跳过前几页目录（目录页通常同时出现多张表且带页码点线）
    for idx in range(n_pages):
        txt = pdf[idx].get_textpage().get_text_range() or ''
        if pages is not None:
            pages.append(txt)
        if '目录' in txt[:80] or '......' in txt or '……' in txt:
            continue
        # 审计报告正文第一段会提到“合并及母公司资产负债表”，不是独立行表头，HEAD_RE 不会误中
        for line in txt.splitlines():
            m = HEAD_RE.match(line.strip())
            if m:
                key = f"{CN_MAP[m.group(1)]}_{m.group(2)}"
                if key not in hits:
                    hits[key] = idx
    return hits


def parse_single_statement(pdf, start_page, end_page, target_key):
    """解析单张财务主表，返回 {unit, columns, rows: [(label, [v1, v2, ...])], page_range}。"""
    unit = None
    col_headers = []
    col_centers = []
    rows = []
    started = False
    pending_label = ''
    notes = False
    note_center = None
    for p_idx in range(start_page, min(end_page + 1, len(pdf))):
        lines_info, _ = extract_page_lines_with_x(pdf[p_idx])
        skip = 0
        for index, (stripped, start_idx, raw_line, tp) in enumerate(lines_info):
            if index < skip:
                continue
            m_head = HEAD_RE.match(stripped)
            if m_head:
                key = f"{CN_MAP[m_head.group(1)]}_{m_head.group(2)}"
                if key == target_key:
                    started = True
                    continue
                elif started:
                    # 遇到下一张主表，立即结束
                    return _finalize_table(unit, col_headers, rows, start_page + 1, p_idx + 1)

            if not started:
                continue

            if STOP_RE.match(stripped):
                return _finalize_table(unit, col_headers, rows, start_page + 1, p_idx + 1)

            u_m = UNIT_RE.search(stripped)
            if u_m and len(stripped) < 30:
                unit = u_m.group(1).removeprefix('人民币').split('币种')[0].rstrip(')）')
                continue

            if PAGE_NOISE_RE.search(stripped):
                continue

            # 识别表头行（如“项目 期末余额 期初余额”或“项目 2025年度 2024年度”）
            if stripped == '附注':
                dates = re.findall(r'\d{4}年\d{1,2}月\d{1,2}日', re.sub(r'\s+', '', ''.join(
                    x[0] for x in lines_info[index+1:index+5])))
                if len(dates)==2:
                    if not col_headers:
                        col_headers = [fin.header(x) for x in dates]
                        col_centers = [None, None]
                    notes = True
                    skip = index+5
                    continue
            if stripped.startswith(('项目','附注 ')) and ('余额' in stripped or '年度' in stripped or '本期' in stripped or '金额' in stripped or re.search(r'\d{4}\s*年', stripped)):
                notes = '附注' in stripped
                toks = token_x_positions(tp, start_idx, raw_line)
                # 合并类似 "2025" + "年度" 或 "2025年" + "12月31日" 的相邻表头
                merged_cols = []
                for tok, xl, xr in toks[1:]:
                    if tok == '附注':
                        note_center = (xl+xr)/2 if xl is not None and xr is not None else None
                        continue
                    if merged_cols and xl is not None and merged_cols[-1][2] is not None and (xl - merged_cols[-1][2]) < 12:
                        prev_t, prev_l, _ = merged_cols[-1]
                        merged_cols[-1] = (prev_t + tok, prev_l, xr)
                    else:
                        merged_cols.append((tok, xl, xr))
                if merged_cols and not col_headers:
                    col_headers = [fin.header(c[0]) for c in merged_cols]
                    col_centers = [((c[1] + c[2]) / 2.0) if (c[1] is not None and c[2] is not None) else None for c in merged_cols]
                continue

            # 解析数据行：从右侧分离数字 token
            if re.fullmatch(r'\d+\s*/\s*\d+',stripped):
                continue
            parts = stripped.split()
            num_start = len(parts)
            for k in range(len(parts) - 1, -1, -1):
                if NUM_TOKEN_RE.match(parts[k]):
                    num_start = k
                else:
                    break

            label_parts = parts[:num_start]
            num_parts = parts[num_start:]
            if notes and label_parts and re.fullmatch(r'[一二三四五六七八九十]+、\d+(?:[（(]\d+[）)])?',label_parts[-1]):
                label_parts.pop()
            elif notes and num_parts and len(col_headers)==2 and re.fullmatch(r'\d{1,3}',num_parts[0]):
                pos = token_x_positions(tp,start_idx,raw_line)[num_start]
                if (note_center is not None and pos[1] is not None and pos[2] is not None
                        and abs((pos[1]+pos[2])/2-note_center)<22):
                    num_parts=num_parts[1:]
            label = ' '.join(label_parts).strip()
            if num_parts and all(x in ('-','-*','—') for x in num_parts):
                pending_label=''
                continue

            # 纯数值行（极少数情况下折行导致数字在下一行）
            if not label and num_parts:
                if pending_label:
                    aligned = _align_nums(tp, start_idx, raw_line, num_parts, col_centers)
                    rows.append((pending_label, aligned, p_idx+1))
                    pending_label = ''
                continue

            # 纯文字行
            if label and not num_parts:
                # 分区标题（如“流动资产：”、“非流动负债：”）不作为待拼接科目
                if SECTION_TITLE_RE.match(label) or label in ('项目', '附注'):
                    pending_label = ''
                    continue
                # 可能是空余额科目，也可能是被折行的长科目名前半段
                # 若上一行也是纯文字且没有闭合括号或极短续尾，先暂存
                if pending_label:
                    # 上一个纯文字是空值科目，先落盘为空行或判断是否为折行续接
                    if _looks_like_continuation(pending_label, label):
                        pending_label = pending_label + label
                    else:
                        pending_label = label
                else:
                    pending_label = label
                continue

            # 既有科目名又有数字的正常行
            if label and num_parts:
                if pending_label and _looks_like_continuation(pending_label, label):
                    label = pending_label + label
                pending_label = ''
                aligned = _align_nums(tp, start_idx, raw_line, num_parts, col_centers)
                rows.append((label, aligned, p_idx+1))

    return _finalize_table(unit, col_headers, rows, start_page + 1, min(end_page + 1, len(pdf)))


def _looks_like_continuation(prev_text, cur_text):
    """判断 cur_text 是否是 prev_text 被换行折断的后半段。"""
    if ('（' in prev_text and '）' not in prev_text and '）' in cur_text) or (
            cur_text.startswith('（或股东权益）') and prev_text.endswith('权益')):
        return True
    if prev_text.endswith('净利润') and cur_text.startswith('（净亏损以'):
        return True
    joined = prev_text + cur_text
    if '汇率变动' in prev_text and joined.endswith('汇率变动对现金及现金等价物的影响'):
        return True
    if joined in {
        '购建固定资产、无形资产和其他长期资产支付的现金',
        '购建固定资产、无形资产和其他长期资产所支付的现金',
        '处置固定资产、无形资产和其他长期资产收回的现金净额',
    }:
        return True
    if (
        prev_text.endswith('现金等价物的') and cur_text == '影响'
    ):
        return True
    if len(prev_text) >= 14 and not prev_text.endswith(('）', ')')) and (
        cur_text.startswith(('的', '现金', '额', '润', '失', '益', '产', '债', '金'))
        or ('（' in prev_text and '）' not in prev_text)
        or ('(' in prev_text and ')' not in prev_text)
    ):
        return True
    return False


def _align_nums(tp, start_idx, raw_line, num_parts, col_centers):
    """当列数少于表头列数时，利用 x 坐标将数字精准落入对应列，空列补 None。"""
    def number(n):
        if n in ('-','-*','—'):
            return None
        n = n.replace(',', '').replace('−','-').replace('－','-')
        return '-'+n[1:-1] if n.startswith('(') else n
    clean_nums = [number(n) for n in num_parts]
    n_cols = len(col_centers)
    if n_cols == 0 or len(clean_nums) >= n_cols or any(c is None for c in col_centers):
        return clean_nums

    toks = token_x_positions(tp, start_idx, raw_line)
    # 从右侧取与 num_parts 数量一致的数值 token 坐标
    num_toks = [t for t in toks if NUM_TOKEN_RE.match(t[0])][-len(clean_nums):]
    if len(num_toks) != len(clean_nums):
        return clean_nums

    aligned = [None] * n_cols
    for (tok, xl, xr), val in zip(num_toks, clean_nums):
        if xl is None or xr is None:
            return clean_nums
        cx = (xl + xr) / 2.0
        nearest = sorted(range(n_cols), key=lambda j: abs(col_centers[j]-cx))
        j = nearest[0]
        if aligned[j] is not None or abs(col_centers[j]-cx) >= abs(col_centers[j]-col_centers[nearest[1]])/2:
            return clean_nums  # length mismatch forces review
        aligned[j] = val
    return aligned


def _finalize_table(unit, col_headers, rows, p_start, p_end):
    dedup = {}
    row_pages = {}
    for label, nums, page in rows:
        # 去掉前导冗余空格
        k = re.sub(r'\s+', '', label)
        if k in dedup:
            # 极少数同名子项（如“其中：优先股”、“永续债”在负债和权益各出现一次）加序号防覆盖
            idx = 2
            while f"{k}#{idx}" in dedup:
                idx += 1
            k = f"{k}#{idx}"
        dedup[k] = nums
        row_pages[k] = page
    return {
        'unit': unit,
        'columns': col_headers,
        'pages': [p_start, p_end],
        'rows': dedup,
        'row_pages': row_pages,
    }


def verify_identities(tables, require_parent=False):
    return fin.validate(tables, require_parent)


def extract_tables(pdf, hits):
    ordered = sorted(hits.items(), key=lambda kv: kv[1])
    tables = {}
    for i, (key, start_p) in enumerate(ordered):
        next_p = ordered[i+1][1] if i+1 < len(ordered) else min(start_p+6,len(pdf)-1)
        tables[key] = parse_single_statement(pdf, start_p, next_p, key)
    return tables


def cmd_statements(pdf, args):
    hits = locate_statement_pages(pdf)
    if not hits:
        print('未定位到三大财务主表（可能是扫描版 PDF，请用 render 命令转图后由视觉核对）。', file=sys.stderr)
        return 1

    tables = extract_tables(pdf, hits)
    require_parent = args.require_parent or '年度报告' in Path(args.pdf).stem
    checks = verify_identities(tables, require_parent)
    status = fin.overall(checks)
    consolidated = {k:v for k,v in tables.items() if k.startswith('consolidated_')}
    group_status = fin.overall(fin.validate(consolidated))
    code = {'PASS':0, 'FAIL':2, 'UNVERIFIED':3}[status]
    payload = {
        'source': str(Path(args.pdf).resolve()),
        'source_sha256': hashlib.sha256(Path(args.pdf).read_bytes()).hexdigest(),
        'total_pages': len(pdf),
        'tables': tables,
        'identity_checks': checks,
        'status': status,
        'consolidated_status': group_status,
        'metrics': fin.metrics(consolidated) if group_status == 'PASS' and status != 'FAIL' else None,
    }

    if args.json:
        out_path = Path(args.json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
        print(f'已导出结构化主表 JSON：{out_path}（共 {len(tables)} 张表）')

    if args.grep:
        pat = args.grep
        for k, tbl in tables.items():
            for label, vals in tbl['rows'].items():
                if pat in label:
                    v_str = '  '.join(str(v) if v is not None else '-' for v in vals)
                    print(f'{k:24} [{tbl["unit"]}] {label}: {v_str}')
    elif args.text:
        for k, tbl in tables.items():
            print(f'\n=== {k} (第 {tbl["pages"][0]}-{tbl["pages"][1]} 页, 单位: {tbl["unit"]}, 列: {tbl["columns"]}) ===')
            for label, vals in tbl['rows'].items():
                v_str = '  '.join(str(v) if v is not None else '-' for v in vals)
                print(f'{label}: {v_str}')
    else:
        print(f'源文件：{Path(args.pdf).name}（共 {len(pdf)} 页）')
        print('| 表名 | 页码 | 单位 | 列头 | 科目数 |')
        print('|---|---|---|---|---:|')
        for k, tbl in tables.items():
            print(f'| {k} | {tbl["pages"][0]}-{tbl["pages"][1]} | {tbl["unit"]} | {", ".join(tbl["columns"])} | {len(tbl["rows"])} |')

    print(f'校验状态 {status}')
    for c in checks:
        if c['status'] != 'PASS':
            print(json.dumps(c, ensure_ascii=False), file=sys.stderr)
    return code


def cmd_audit(pdf, args):
    """一键直出审计报告与关键审计事项页文本。"""
    n = len(pdf)
    audit_start = None
    for i in range(n):
        txt = pdf[i].get_textpage().get_text_range() or ''
        if '目录' in txt[:80] or '......' in txt or '……' in txt:
            continue
        if '审计意见类型' in txt or ('审计报告正文' in txt and '关键审计事项' in txt):
            audit_start = i
            break
    if audit_start is None:
        print('未找到审计报告正文（季报/半年报通常未经审计，或为扫描版 PDF）。')
        return 1

    # 往后读取直到出现“合并资产负债表”或最多 4 页
    for p in range(audit_start, min(audit_start + 4, n)):
        txt = pdf[p].get_textpage().get_text_range() or ''
        print(f'\n--- 第 {p + 1} 页 ---')
        if p > audit_start and any(HEAD_RE.match(line.strip()) for line in txt.splitlines()):
            idx = txt.find('二、财务报表')
            print(txt[:idx] if idx > 0 else txt[:1500])
            break
        print(txt)
    return 0


def cmd_search(pdf, args):
    """按正则/多关键词定向检索附注或正文，返回命中页码与上下文片段。"""
    pat = re.compile(args.pattern)
    hits = 0
    for i in range(len(pdf)):
        txt = pdf[i].get_textpage().get_text_range() or ''
        lines = txt.splitlines()
        for ln_idx, line in enumerate(lines):
            if pat.search(line):
                hits += 1
                s = max(0, ln_idx - args.context)
                e = min(len(lines), ln_idx + args.context + 1)
                snippet = ' / '.join(x.strip() for x in lines[s:e] if x.strip())
                print(f'P{i + 1:>3} L{ln_idx + 1:>3}: {snippet[:220]}')
                if hits >= args.max:
                    print(f'（已达上限 {args.max} 条，可缩小关键词或用 pages 命令读取目标页）')
                    return 0
    if hits == 0:
        print('未命中任何内容。')
    return 0


def cmd_pages(pdf, args):
    """按页码范围提取纯文本（1-based，包含起止页）。"""
    spec = args.range.strip()
    if '-' in spec:
        a, b = spec.split('-', 1)
        start, end = int(a), int(b)
    else:
        start = end = int(spec)
    start = max(1, start)
    end = min(len(pdf), end)
    for p in range(start - 1, end):
        print(f'\n--- 第 {p + 1} 页 ---')
        print(pdf[p].get_textpage().get_text_range() or '')
    return 0


def cmd_render(pdf, args):
    """将指定页码（1-based，逗号分隔）渲染为 PNG 供多模态视觉核对。"""
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pages = [int(x.strip()) for x in args.pages.split(',') if x.strip()]
    saved = []
    for p in pages:
        if not (1 <= p <= len(pdf)):
            print(f'跳过越界页码：{p}（总页数 {len(pdf)}）', file=sys.stderr)
            continue
        bitmap = pdf[p - 1].render(scale=args.scale)
        pil_img = bitmap.to_pil()
        out_file = out_dir / f'{Path(args.pdf).stem}_p{p:03d}.png'
        pil_img.save(out_file)
        saved.append(str(out_file))
        print(f'已渲染：{out_file}')
    return 0 if saved else 1


def main():
    parser = argparse.ArgumentParser(description='A 股定期报告 PDF 直读与主表抽取工具')
    parser.add_argument('pdf', help='PDF 文件绝对路径')
    sub = parser.add_subparsers(dest='cmd', required=True)

    p_st = sub.add_parser('statements', help='抽取 6 张财务主表并做恒等式自检')
    p_st.add_argument('--require-parent', action='store_true', help='要求同时有母公司三表')
    p_st.add_argument('--json', help='导出结构化 JSON 路径')
    p_st.add_argument('--text', action='store_true', help='打印全量紧凑文本')
    p_st.add_argument('--grep', help='按科目名关键词筛选打印')

    sub.add_parser('audit', help='一键直出审计报告与关键审计事项')

    p_se = sub.add_parser('search', help='按关键词或正则检索全文，返回命中页码与上下文')
    p_se.add_argument('pattern', help='关键词或正则表达式，如 "受限|存货跌价"')
    p_se.add_argument('--context', type=int, default=1, help='上下文行数，默认 1')
    p_se.add_argument('--max', type=int, default=25, help='最大返回条数，默认 25')

    p_pg = sub.add_parser('pages', help='按页码范围提取纯文本（1-based）')
    p_pg.add_argument('range', help='单页如 85 或范围如 83-86')

    p_rd = sub.add_parser('render', help='将指定页码渲染为 PNG 供多模态复核')
    p_rd.add_argument('pages', help='逗号分隔页码，如 85,89')
    p_rd.add_argument('out_dir', help='PNG 输出目录')
    p_rd.add_argument('--scale', type=float, default=2.0, help='渲染倍率，默认 2.0')

    args = parser.parse_args()
    pdf = pdfium.PdfDocument(args.pdf)
    try:
        dispatch = {
            'statements': cmd_statements,
            'audit': cmd_audit,
            'search': cmd_search,
            'pages': cmd_pages,
            'render': cmd_render,
        }
        return dispatch[args.cmd](pdf, args)
    finally:
        pdf.close()


if __name__ == '__main__':
    sys.exit(main())
