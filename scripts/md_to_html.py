# -*- coding: utf-8 -*-
"""把本工作区产出的分析报告 Markdown 转成适合打印的独立 HTML（自带 CSS）。

只覆盖报告实际用到的 Markdown 子集：ATX 标题、表格（含对齐行）、围栏代码块、
引用块、有序/无序列表、水平线、段落，以及行内 **粗体**、`代码`、[链接](url)、<br>。

表格的数值列会自动右对齐（按列统计数据特征），这是财务表格可读性的关键。
"""
import html
import re
import sys

NUMERIC = re.compile(r'^[+\-−]?[¥$]?[\d,]+(\.\d+)?%?$|^[—\-–]$|^[+\-]?[\d.]+pp$|^[（）()\s]*$')


def esc(s):
    return html.escape(s, quote=False)


def inline(s):
    """行内标记 → HTML。先整体转义，再放开 <br>，最后套用行内样式。"""
    s = esc(s)
    s = re.sub(r'&lt;br\s*/?&gt;', '<br>', s)
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
    s = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'(?<!\*)\*([^*\n]+)\*(?!\*)', r'<em>\1</em>', s)
    s = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', r'<a href="\2">\1</a>', s)
    return s


def is_numeric(cell):
    t = re.sub(r'</?strong>|<code>|</code>|<br>', '', cell).strip()
    if not t or t in ('—', '-', '–'):
        return True
    return bool(NUMERIC.match(t))


def split_row(line):
    s = line.strip()
    s = s[1:] if s.startswith('|') else s
    s = s[:-1] if s.endswith('|') else s
    return [c.strip() for c in s.split('|')]


def is_sep_row(line):
    if '|' not in line:
        return False
    cells = split_row(line)
    return bool(cells) and all(re.fullmatch(r':?-{2,}:?', c) for c in cells if c != '')


def render_table(rows, out):
    header = split_row(rows[0])
    body = [split_row(r) for r in rows[2:]]
    ncol = len(header)
    # 数值列判定：除首列外，若该列 ≥60% 单元格为数值则右对齐
    align = ['l'] * ncol
    for i in range(1, ncol):
        vals = [r[i] for r in body if i < len(r) and r[i] != '']
        if vals and sum(1 for v in vals if is_numeric(v)) / len(vals) >= 0.6:
            align[i] = 'r'
    out.append('<table>')
    out.append('<thead><tr>' + ''.join(
        f'<th class="{align[i]}">{inline(c)}</th>' for i, c in enumerate(header)) + '</tr></thead>')
    out.append('<tbody>')
    for r in body:
        if len(r) != ncol:
            raise ValueError(f'表格列数不一致 {r}')
        cells = ''.join(
            f'<td class="{align[i]}">{inline(r[i]) if i < len(r) else ""}</td>'
            for i in range(ncol))
        out.append(f'<tr>{cells}</tr>')
    out.append('</tbody></table>')


def convert(md):
    lines = md.splitlines()
    out, i, n = [], 0, len(lines)
    while i < n:
        line = lines[i]

        if line.strip() == '<!-- PAGE_BREAK_AFTER_SUMMARY -->':
            out.append('<div class="summary-end"></div>')
            i += 1
            continue

        if line.strip().startswith('```'):
            i += 1
            buf = []
            while i < n and not lines[i].strip().startswith('```'):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append('<pre>' + esc('\n'.join(buf)) + '</pre>')
            continue

        if not line.strip():
            i += 1
            continue

        m = re.match(r'^(#{1,6})\s+(.*)$', line)
        if m:
            lv = len(m.group(1))
            out.append(f'<h{lv}>{inline(m.group(2).strip())}</h{lv}>')
            i += 1
            continue

        if re.fullmatch(r'\s*(-{3,}|\*{3,}|_{3,})\s*', line):
            out.append('<hr>')
            i += 1
            continue

        # 表格：当前行有竖线，且下一行是分隔行
        if '|' in line and i + 1 < n and is_sep_row(lines[i + 1]):
            rows = []
            while i < n and '|' in lines[i] and lines[i].strip():
                rows.append(lines[i])
                i += 1
            render_table(rows, out)
            continue

        if line.lstrip().startswith('>'):
            buf = []
            while i < n and lines[i].lstrip().startswith('>'):
                buf.append(re.sub(r'^\s*>\s?', '', lines[i]))
                i += 1
            out.append('<blockquote>' + '<br>'.join(inline(b) for b in buf) + '</blockquote>')
            continue

        m = re.match(r'^(\s*)([-*+]|\d+\.)\s+(.*)$', line)
        if m:
            ordered = bool(re.match(r'\d+\.', m.group(2)))
            tag = 'ol' if ordered else 'ul'
            items = []
            while i < n:
                mm = re.match(r'^(\s*)([-*+]|\d+\.)\s+(.*)$', lines[i])
                if not mm:
                    break
                items.append(inline(mm.group(3)))
                i += 1
            out.append(f'<{tag}>' + ''.join(f'<li>{t}</li>' for t in items) + f'</{tag}>')
            continue

        buf = [line]
        i += 1
        while i < n and lines[i].strip() and lines[i].strip() != '<!-- PAGE_BREAK_AFTER_SUMMARY -->' and not re.match(
                r'^(#{1,6}\s|\s*>|\s*([-*+]|\d+\.)\s|\s*```)', lines[i]) and not (
                '|' in lines[i] and i + 1 < n and is_sep_row(lines[i + 1])):
            buf.append(lines[i])
            i += 1
        out.append('<p>' + '<br>'.join(inline(b) for b in buf) + '</p>')
    body = '\n'.join(out)
    marker = '<div class="summary-end"></div>'
    if marker in body:
        if body.count(marker) != 1:
            raise ValueError('摘要分页标记重复')
        summary, detail = body.split(marker)
        return '<section class="summary">' + summary + '</section><section class="detail">' + detail + '</section>'
    return body


CSS = """
/* 页边距用 CSS @page 显式声明：Chrome 会优先采用它，生成端再传一份相同的值兜底。
   下边距留 20mm 给页脚页码。 */
@page { size: A4; margin: 16mm 15mm 20mm 15mm; }
.detail { break-before: page; page-break-before: always; }
.summary { font-size: 9pt; line-height: 1.33; }
.summary h2 { margin: 4px 0; font-size: 12pt; }
.summary h3 { margin: 6px 0 2px; font-size: 10pt; }
.summary p, .summary ul, .summary li, .summary table, .summary blockquote { margin-top: 2px; margin-bottom: 2px; }
.summary td, .summary th { padding: 2px 4px; }
.summary hr { display: none; }
.summary table { font-size: 8pt; line-height: 1.28; }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body {
  font-family: "Microsoft YaHei", "微软雅黑", "Segoe UI", sans-serif;
  font-size: 10.2pt; line-height: 1.62; color: #1c2530; margin: 0;
}
.doc-head { border-bottom: 3px solid #1f4e79; padding-bottom: 10px; margin-bottom: 18px; }
h1 { font-size: 17pt; color: #14375c; margin: 0 0 8px; line-height: 1.34; }
.meta { font-size: 8.8pt; color: #55636f; line-height: 1.42; }
.meta b { color: #14375c; }
h2 {
  font-size: 14pt; color: #14375c; margin: 26px 0 10px; padding: 6px 0 6px 10px;
  border-left: 5px solid #1f4e79; background: #eef3f8;
  page-break-after: avoid; break-after: avoid;
}
h3 {
  font-size: 11.4pt; color: #1f4e79; margin: 18px 0 7px;
  page-break-after: avoid; break-after: avoid;
}
h4 { font-size: 10.4pt; color: #1f4e79; margin: 14px 0 6px; }
p { margin: 7px 0; text-align: justify; }
strong { color: #b03a1a; font-weight: 700; }
h1 strong, h2 strong, h3 strong, th strong { color: inherit; }
code {
  font-family: Consolas, "Courier New", "Microsoft YaHei", monospace;
  font-size: 9pt; background: #f2f4f7; border: 1px solid #e2e6ea;
  border-radius: 3px; padding: 0 3px; color: #1c3d5a;
}
pre {
  font-family: Consolas, "Courier New", "Microsoft YaHei", monospace;
  font-size: 8.4pt; line-height: 1.5; background: #f7f9fb;
  border: 1px solid #d8dee5; border-left: 4px solid #1f4e79; border-radius: 3px;
  padding: 9px 11px; margin: 10px 0; white-space: pre-wrap; word-break: break-all;
  page-break-inside: avoid; break-inside: avoid;
}
blockquote {
  margin: 9px 0; padding: 8px 12px; background: #fbf7ec;
  border-left: 4px solid #c9a227; border-radius: 3px; color: #40371f; font-size: 9.5pt;
  page-break-inside: avoid; break-inside: avoid;
}
table {
  width: 100%; border-collapse: collapse; margin: 10px 0 14px;
  font-size: 8.8pt; line-height: 1.45;
}
thead { display: table-header-group; }
th {
  background: #1f4e79; color: #fff; font-weight: 600; text-align: left;
  padding: 5px 6px; border: 1px solid #17405f; vertical-align: middle;
}
td { padding: 4px 6px; border: 1px solid #c9d3dd; vertical-align: top; }
/* 首列多为科目/日期/环节名，给一个下限宽度，避免 "2024-03-12" 这类标记被拆行 */
th:first-child, td:first-child { min-width: 5.4em; }
tbody tr:nth-child(even) td { background: #f5f8fb; }
tr { page-break-inside: avoid; break-inside: avoid; }
th.r, td.r { text-align: right; white-space: nowrap; }
th.l, td.l { text-align: left; }
ul, ol { margin: 7px 0 7px 20px; padding-left: 8px; }
li { margin: 3px 0; text-align: justify; }
hr { border: none; border-top: 1px solid #d8dee5; margin: 20px 0; }
a { color: #1f4e79; text-decoration: none; word-break: break-all; }
"""

TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{title}</title>
<style>{css}</style>
</head>
<body>
{body}
</body>
</html>
"""


def main(src, dst):
    with open(src, encoding='utf-8') as f:
        md = f.read()

    lines = md.splitlines()
    title = lines[0].lstrip('# ').strip() if lines and lines[0].startswith('# ') else '财务报告分析'

    # 把正文首个 h1 + 紧随的引用块抽出来做成封面抬头
    body_lines, head_meta = [], []
    idx = 0
    if lines and lines[0].startswith('# '):
        idx = 1
        while idx < len(lines) and not lines[idx].strip():
            idx += 1
        while idx < len(lines) and lines[idx].lstrip().startswith('>'):
            head_meta.append(re.sub(r'^\s*>\s?', '', lines[idx]))
            idx += 1
    body_lines = lines[idx:]

    marker = '<!-- PAGE_BREAK_AFTER_SUMMARY -->'
    if marker in body_lines:
        for pos in (body_lines.index(marker) + 1, 0):
            while pos < len(body_lines) and not body_lines[pos].strip():
                pos += 1
            if pos < len(body_lines) and body_lines[pos].strip() == '---':
                body_lines.pop(pos)
    head = ['<div class="doc-head">', f'<h1>{inline(title)}</h1>']
    if head_meta:
        head.append('<div class="meta">' + '<br>'.join(inline(h) for h in head_meta) + '</div>')
    head.append('</div>')

    html_doc = TEMPLATE.format(
        title=esc(title), css=CSS, body='\n'.join(head) + '\n' + convert('\n'.join(body_lines)))

    with open(dst, 'w', encoding='utf-8') as f:
        f.write(html_doc)
    print(f'{dst}  {len(html_doc)} chars')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
