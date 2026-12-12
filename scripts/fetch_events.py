# -*- coding: utf-8 -*-
"""按 searchkey 抓「全部」公告清单（不限分类），落盘为 UTF-8 文本 + JSON。

为什么单独写一个：
  `fetch_cninfo.py list` 的签名是 `list <seDate> [category] [searchkey]`，
  要抓"全部分类"必须传空字符串 category，而 **PowerShell 会把空字符串参数直接丢掉**，
  结果 searchkey 落到 args[1] 位置被当成 category，接口静默返回全市场公告
  （实测：本想查冰轮环境，返回了 484,199 条全站记录）。

用法：
  python fetch_events.py <seDate> <searchkey> <outdir> [max_pages]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_cninfo as fc  # noqa: E402


def main(se_date, searchkey, outdir, max_pages=8, code=None):
    rows = fc.fetch(searchkey, se_date, '', max_pages=max_pages)
    rows = fc.issuer(rows, searchkey, code)
    seen, uniq = set(), []
    for r in rows:
        key = r['announcementId'] or (r['date'], r['title'], r['adjunctUrl'])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
    os.makedirs(outdir, exist_ok=True)
    fc.write_atomic(os.path.join(outdir, 'events.json'), json.dumps(uniq, ensure_ascii=False, indent=1).encode())
    for r in sorted(uniq, key=lambda x: x['date']):
        print(f"{r['date']}  {r['title']}")
        print(f"          {r['adjunctUrl']}")
    print(f'\n共 {len(uniq)} 条（原始 {len(rows)} 条）')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for arg in ('se_date','searchkey','outdir'):
        parser.add_argument(arg)
    parser.add_argument('max_pages', nargs='?', type=int, default=8)
    parser.add_argument('--code')
    parser.add_argument('--column', default=fc.COLUMN)
    args = vars(parser.parse_args())
    fc.COLUMN = args.pop('column')
    main(**args)
