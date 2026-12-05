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
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_cninfo as fc  # noqa: E402


def main(se_date, searchkey, outdir, max_pages=8):
    rows = fc.fetch(searchkey, se_date, '', max_pages=max_pages)
    # fetch() 只返回规范化后的字段，去掉重复标题+日期的组合
    seen, uniq = set(), []
    for r in rows:
        key = (r['date'], r['title'])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, 'index.json'), 'w', encoding='utf-8') as f:
        json.dump(uniq, f, ensure_ascii=False, indent=1)
    for r in sorted(uniq, key=lambda x: x['date']):
        print(f"{r['date']}  {r['title']}")
        print(f"          {r['adjunctUrl']}")
    print(f'\n共 {len(uniq)} 条（原始 {len(rows)} 条）')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3],
         int(sys.argv[4]) if len(sys.argv) > 4 else 8)
