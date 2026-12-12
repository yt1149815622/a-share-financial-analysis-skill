"""Check actual page size, body bounds, pagination and report sections."""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent/'pylibs'))
import pypdfium2 as pdfium

MM = 72/25.4
SUMMARY = '一页纸结论速览'
DETAIL = '〇、数据来源'
END = '5.初步投资适配度评级与关键跟踪项'


def compact(s):
    return re.sub(r'\s+', '', s)


def verify(pdf, png_dir=None, scale=1.6, report=True):
    problems, bodies = [], []
    if png_dir:
        Path(png_dir).mkdir(parents=True, exist_ok=True)
    for i in range(len(pdf)):
        page = pdf[i]
        w, h = page.get_size()
        tp = page.get_textpage()
        body = compact(tp.get_text_bounded(0, 20*MM, w, h))
        footer = compact(tp.get_text_bounded(0, 0, w, 20*MM))
        bodies.append(body)
        def flag(msg):
            problems.append(f'第{i+1}页 {msg}')
        if abs(w-210*MM)>2 or abs(h-297*MM)>2:
            flag('非 A4')
        if not body:
            flag('空白或正文不可读')
        if not footer.endswith(f'第{i+1}页/共{len(pdf)}页'):
            flag('缺少正确页码')
        if not re.fullmatch(r'.*第\d+页/共\d+页',footer) or '页/共' in body:
            flag('页脚位置异常')
        try:
            for j in range(tp.count_chars()):
                l,b,r,t = tp.get_charbox(j)
                if r<=l or t<=b:
                    continue
                if t<=20*MM-5:
                    # Footer is separate from the printable body.
                    if b < 0 or t > 16*MM:
                        flag('下边距异常')
                        break
                    continue
                if l<15*MM-5 or r>w-15*MM+5 or b<20*MM-5 or t>h-16*MM+5:
                    flag(f'正文越界 ({l:.1f}, {b:.1f}, {r:.1f}, {t:.1f})')
                    break
        except Exception as exc:
            flag(f'字符边界无法核验 {exc}')
        if png_dir:
            page.render(scale=scale).to_pil().save(Path(png_dir)/f'pdf_p{i+1:02d}.png')
    if not bodies:
        problems.append('无页面')
    if report and (len(bodies)<2 or not all(s in bodies[0] for s in [SUMMARY, END])
                   or DETAIL in bodies[0] or not bodies[1].startswith(DETAIL)):
        problems.append('首页摘要不完整或正文未从第 2 页开始')
    return problems


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('pdf')
    parser.add_argument('png_dir', nargs='?')
    parser.add_argument('scale', type=float, nargs='?', default=1.6)
    parser.add_argument('--generic', action='store_true', help='通用 PDF 不校验财报章节')
    args = parser.parse_args()
    pdf = pdfium.PdfDocument(args.pdf)
    try:
        errors = verify(pdf, args.png_dir, args.scale, not args.generic)
        print(f'{len(pdf)} 页，自动检查异常 {len(errors)} 项')
        for error in errors:
            print(error)
        sys.exit(2 if errors else 0)
    finally:
        pdf.close()
