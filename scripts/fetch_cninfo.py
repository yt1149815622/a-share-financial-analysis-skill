# -*- coding: utf-8 -*-
"""巨潮资讯网（CNINFO）取数工具：探针 → 列表 → 下载定期报告。

为什么需要这个工具（2026-09-30 踩坑记录）：
  1. **本接口按 `searchkey` 检索有效；用 `stock=601991,gssh0601991` 会静默返回 0 条**
     （orgId 不是想当然的 gssh+代码）。必须先 `probe` 确认再批量抓。
  2. 该接口翻页很慢，盲目 `while hasMore` 会跑挂（上次空转 14 分钟）。
     本工具默认单页 + 页数上限 + 每页超时，并把结果增量落盘。
  3. PDF 静态直链是 http://static.cninfo.com.cn/<adjunctUrl>，无防盗链，可直接下。

用法：
  python fetch_cninfo.py probe  <seDate> [searchkey]
  python fetch_cninfo.py list   <seDate> [category] [searchkey]
  python fetch_cninfo.py get    <adjunctUrl> <outfile>
  python fetch_cninfo.py periodic <seDate> <outdir> [searchkey]
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

QUERY = 'http://www.cninfo.com.cn/new/hisAnnouncement/query'
STATIC = 'http://static.cninfo.com.cn/'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/126.0 Safari/537.36')
HEAD = {
    'User-Agent': UA,
    'Referer': 'http://www.cninfo.com.cn/new/commonUrl/pageOfSearch?url=disclosure/list/search',
    'X-Requested-With': 'XMLHttpRequest',
    'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
}

# 定期报告分类码（沪市；深市把 _szsh 换成 _szsh 同样可用，见 CNINFO 前端）
CATS = {
    'annual': 'category_ndbg_szsh',
    'semi': 'category_bndbg_szsh',
    'q1': 'category_yjdbg_szsh',
    'q3': 'category_sjdbg_szsh',
}
EXCLUDE = ('摘要', '英文', 'English', 'H股', '正文', '修订说明')


def page(searchkey, se_date, category='', num=1, size=50, timeout=45):
    """抓单页。**单页超时**是关键——避免整轮跑挂。"""
    data = {
        'pageNum': str(num), 'pageSize': str(size), 'column': 'sse',
        'tabName': 'fulltext', 'searchkey': searchkey, 'seDate': se_date,
        'category': category, 'isHLtitle': 'true',
        'plate': '', 'stock': '', 'secid': '', 'trade': '',
        'sortName': '', 'sortType': '',
    }
    req = urllib.request.Request(
        QUERY, data=urllib.parse.urlencode(data, encoding='utf-8').encode(), headers=HEAD)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def clean(t):
    return re.sub(r'<[^>]+>', '', t or '')


def norm(anns):
    out = []
    for a in anns or []:
        out.append({
            'date': time.strftime('%Y-%m-%d', time.localtime(a['announcementTime'] / 1000)),
            'title': clean(a['announcementTitle']),
            'adjunctUrl': a.get('adjunctUrl'),
        })
    return sorted(out, key=lambda x: x['date'])


def fetch(searchkey, se_date, category='', max_pages=6):
    """带上限的翻页；增量打印，随时可中断。"""
    rows, num = [], 1
    while num <= max_pages:
        d = page(searchkey, se_date, category, num)
        lst = d.get('announcements') or []
        rows.extend(lst)
        total = d.get('totalAnnouncement') or 0
        print(f'  [page {num}] +{len(lst)}  累计 {len(rows)}/{total}', flush=True)
        if not lst or not d.get('hasMore'):
            break
        num += 1
        time.sleep(0.3)
    else:
        print(f'  [警告] 已达页数上限 {max_pages}，可能未取全', flush=True)
    return norm(rows)


def download(adjunct, out):
    if os.path.exists(out) and os.path.getsize(out) > 20000:
        print(f'SKIP  {os.path.basename(out)}  {os.path.getsize(out):,}', flush=True)
        return True
    os.makedirs(os.path.dirname(out) or '.', exist_ok=True)
    req = urllib.request.Request(STATIC + adjunct,
                                 headers={'User-Agent': UA,
                                          'Referer': 'http://www.cninfo.com.cn/'})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            data = r.read()
    except Exception as e:
        print(f'FAIL  {adjunct} -> {type(e).__name__}: {e}', flush=True)
        return False
    if not data.startswith(b'%PDF'):
        print(f'BAD   {adjunct}  {len(data)}B 非 PDF（可能是扫描件页或错误页）', flush=True)
        return False
    with open(out, 'wb') as f:
        f.write(data)
    print(f'OK    {os.path.basename(out)}  {len(data):,} bytes', flush=True)
    return True


def cmd_probe(se_date, searchkey):
    """先探针：确认 searchkey 能命中，再决定是否批量抓。成本 1 次请求。"""
    print(f'探针：searchkey={searchkey!r}  seDate={se_date!r}')
    for label, cat in [('全部', '')] + list(CATS.items()):
        try:
            d = page(searchkey, se_date, cat, 1, 5)
            n = d.get('totalAnnouncement') or 0
            flag = 'OK ' if n else '!! '
            print(f'  {flag}{label:6} {cat or "(不限)":22} 命中 {n} 条')
        except Exception as e:
            print(f'  ERR {label:6} {type(e).__name__}: {e}')
    print('\n提示：若"全部"为 0，说明 searchkey 写错（须用公司简称，如"大唐发电"）；'
          '\n      不要用 stock=代码,orgId，该参数会静默返回 0。')


def cmd_periodic(se_date, outdir, searchkey):
    found = {}
    for label, cat in CATS.items():
        print(f'\n== {label} ({cat}) ==', flush=True)
        for r in fetch(searchkey, se_date, cat):
            if any(k in r['title'] for k in EXCLUDE):
                continue
            found.setdefault(r['title'], r)
            print(f"   {r['date']}  {r['title'][:56]}", flush=True)
    print(f'\n== 下载 {len(found)} 份全文 ==', flush=True)
    names = {}
    for title, r in sorted(found.items(), key=lambda x: x[1]['date']):
        stem = re.sub(r'[\\/:*?"<>|]', '_', title)[:60]
        download(r['adjunctUrl'], os.path.join(outdir, stem + '.pdf'))
        names[r['date']] = r['title']
    with open(os.path.join(outdir, 'index.json'), 'w', encoding='utf-8') as f:
        json.dump(found, f, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == 'probe':
        cmd_probe(args[0], args[1] if len(args) > 1 else '')
    elif cmd == 'list':
        for r in fetch(args[2] if len(args) > 2 else '',
                       args[0], args[1] if len(args) > 1 else ''):
            print(f"{r['date']}  {r['title'][:64]}\n          {r['adjunctUrl']}")
    elif cmd == 'get':
        download(args[0], args[1])
    elif cmd == 'periodic':
        cmd_periodic(args[0], args[1], args[2] if len(args) > 2 else '')
    else:
        print(__doc__)
