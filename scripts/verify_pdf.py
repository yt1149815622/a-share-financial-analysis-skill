r"""校验生成的 PDF：页数、页脚页码是否真的渲染出来、是否有内容溢出可打印区域，并逐页导出 PNG 供目视检查。

用法：
  python scripts/verify_pdf.py "<pdf路径>" <输出PNG目录> [缩放比]
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pylibs'))
import pypdfium2 as pdfium

# A4 与本次生成参数（毫米 → 点）。与 tools/md_to_html.py 的 @page 保持一致。
A4_W, A4_H = 595.276, 841.89
MM = 72 / 25.4
MARGIN = dict(left=15 * MM, right=15 * MM, top=16 * MM, bottom=20 * MM)
CONTENT_RIGHT = A4_W - MARGIN['right']
CONTENT_BOTTOM = A4_H - MARGIN['bottom']


def main(pdf_path, png_dir, scale=1.6):
    pdf = pdfium.PdfDocument(pdf_path)
    n = len(pdf)
    os.makedirs(png_dir, exist_ok=True)

    print(f'文件: {pdf_path}')
    print(f'字节: {os.path.getsize(pdf_path):,}')
    print(f'页数: {n}')
    print()
    print('| 页 | 字符数 | 页脚页码 | 正文最右(x) | 含页脚最右 | 正文横向溢出 |')
    print('|---|---|---|---|---|---|')

    overflow_pages = []
    footer_missing = []
    for i in range(n):
        page = pdf[i]
        tp = page.get_textpage()
        text = tp.get_text_range()

        has_footer = ('第' in text and '共' in text and '页' in text)

        body_max_x = 0.0     # 只统计位于下边距之上的字符，把页脚排除在外
        all_max_x = 0.0
        try:
            for c in range(tp.count_chars()):
                box = tp.get_charbox(c)
                if not box:
                    continue
                l, b, r, t = box
                all_max_x = max(all_max_x, r)
                if (A4_H - b) < CONTENT_BOTTOM:
                    body_max_x = max(body_max_x, r)
        except Exception:
            pass

        # 容差 5pt：右对齐单元格最右字形的 charbox 含字宽推进量，墨迹仍在边界内
        over = body_max_x > CONTENT_RIGHT + 5
        if over:
            overflow_pages.append(i + 1)
        if not has_footer:
            footer_missing.append(i + 1)

        print(f'| {i+1} | {len(text)} | {"有" if has_footer else "**无**"} | '
              f'{body_max_x:.1f} | {all_max_x:.1f} | {"**是**" if over else "否"} |')

    print()
    print(f'可打印区右边界 = {CONTENT_RIGHT:.1f} pt；下边界 = {CONTENT_BOTTOM:.1f} pt')
    print(f'横向溢出页: {overflow_pages or "无"}')
    print(f'缺页脚页: {footer_missing or "无"}')

    for i in range(n):
        img = pdf[i].render(scale=scale).to_pil()
        out = os.path.join(png_dir, f'pdf_p{i+1:02d}.png')
        img.save(out)
    print(f'\n已导出 {n} 张页面 PNG 到 {png_dir}')
    return 0 if not overflow_pages and not footer_missing else 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1], sys.argv[2],
                  float(sys.argv[3]) if len(sys.argv) > 3 else 1.6))
