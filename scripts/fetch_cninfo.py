"""CNINFO probe/list/get/periodic. See references/cli-guide.md for CLI and index format."""
import argparse
import http.client
import hashlib
from pathlib import Path
from datetime import datetime, timezone, timedelta
import tempfile
import json
import re
import sys
import time
import urllib.parse
import urllib.request

QUERY = 'https://www.cninfo.com.cn/new/hisAnnouncement/query'
STATIC = 'https://static.cninfo.com.cn/'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/126.0 Safari/537.36')
HEAD = {
    'User-Agent': UA,
    'Referer': 'https://www.cninfo.com.cn/new/commonUrl/pageOfSearch?url=disclosure/list/search',
    'X-Requested-With': 'XMLHttpRequest',
    'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
}

COLUMN = 'sse'  # override via --column; validate by issuer, never infer coverage
CATS = {
    'annual': 'category_ndbg_szsh',
    'semi': 'category_bndbg_szsh',
    'q1': 'category_yjdbg_szsh',
    'q3': 'category_sjdbg_szsh',
}
EXCLUDE = ('摘要', '英文', 'English', 'H股', '正文', '修订说明')


def page(searchkey, se_date, category='', num=1, size=30, timeout=45):
    """抓单页。**单页超时**是关键——避免整轮跑挂。"""
    data = {
        'pageNum': str(num), 'pageSize': str(size), 'column': COLUMN,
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
            'date': datetime.fromtimestamp(a['announcementTime']/1000, timezone(timedelta(hours=8))).date().isoformat(),
            'timestamp': a['announcementTime'],
            'secCode': str(a.get('secCode') or ''),
            'secName': clean(a.get('secName')),
            'orgId': a.get('orgId'),
            'announcementId': str(a.get('announcementId') or ''),
            'title': clean(a['announcementTitle']),
            'adjunctUrl': a.get('adjunctUrl'),
        })
    return sorted(out, key=lambda x: x['date'])


def fetch(searchkey, se_date, category='', max_pages=6):
    """带上限的翻页；增量打印，随时可中断。"""
    rows, num, seen = [], 1, set()
    expected = 0
    while num <= max_pages:
        d = page(searchkey, se_date, category, num)
        if 'announcements' not in d or (d.get('announcements') is None and d.get('totalAnnouncement') != 0):
            raise ValueError('公告接口返回异常')
        lst = d.get('announcements') or []
        before = len(rows)
        for item in lst:
            key = (item.get('secCode'), item.get('announcementId') or item.get('adjunctUrl'))
            if key not in seen:
                seen.add(key)
                rows.append(item)
        total = int(d.get('totalAnnouncement') or 0)
        expected = max(expected, total)
        if lst and len(rows) == before:
            raise RuntimeError('公告页重复，未完成检索，请按日期拆分')

        print(f'  [page {num}] +{len(lst)}  累计 {len(rows)}/{total}', flush=True)
        if (expected and len(rows) >= expected) or not lst or not d.get('hasMore'):
            break
        num += 1
        time.sleep(0.3)
    else:
        raise RuntimeError(f'已达页数上限 {max_pages}，请缩小日期区间')
    if len(rows) < expected:
        raise RuntimeError('公告数量不足，请重查')
    return norm(rows)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        tmp.write(data)
    try:
        name.replace(path)
    finally:
        name.unlink(missing_ok=True)


def download(adjunct, out):
    if not adjunct or not re.fullmatch(r'[A-Za-z0-9_./-]+', adjunct) or '..' in adjunct:
        return False
    try:
        req = urllib.request.Request(STATIC + adjunct.lstrip('/'), headers={'User-Agent': UA})
        with urllib.request.urlopen(req, timeout=90) as r:
            data = r.read()
        if not data.startswith(b'%PDF') or b'%%EOF' not in data[-4096:]:
            raise ValueError('非 PDF 或文件不完整')
        write_atomic(out, data)
        return True
    except (OSError, ValueError, http.client.HTTPException) as exc:
        print(f'下载失败 {adjunct}: {exc}', file=sys.stderr)
        return False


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
    print('命中数仅供诊断，请核对简称、代码、区间和市场参数。')


def issuer(rows, name, code):
    if not name.strip() or (code and not re.fullmatch(r'\d{6}', code)):
        raise ValueError('请提供公司简称和有效的六位证券代码')
    if not code:
        codes = {r['secCode'] for r in rows if r['secName'] == name and r['secCode']}
        if len(codes) != 1:
            raise ValueError('简称无精确唯一匹配，请核对名称与证券代码并指定 --code')
        code = codes.pop()
    matched = [r for r in rows if r['secCode'] == code]
    if not matched or len({r['orgId'] for r in matched if r.get('orgId')}) > 1:
        raise ValueError('无匹配公告或机构标识冲突，请核查')
    return matched


def select_reports(rows):
    chosen = {}
    for r in rows:
        title = re.sub(r'\s+', '', r['title'])
        if any(x in title for x in EXCLUDE + ('公告','意见','提示','说明','问询','回复','审计报告','取消','作废')):
            continue
        m = re.search(r'(20\d{2})年?(年度|半年度|第?[一三]季度|[13]季度)报告', title)
        if not m:
            continue
        kind = {'年度':'annual','半年度':'semi','一季度':'q1','三季度':'q3',
                '1季度':'q1','3季度':'q3'}[m[2].replace('第','')]
        period = m[1]+'-'+kind
        revised = bool(re.search('修订|更新|更正|修正|补充后',title))
        rank = (revised, r['timestamp'], r['announcementId'])
        key = (r['secCode'], period)
        entry = dict(r, period=period, revised=revised)
        if key not in chosen or rank > chosen[key][0]:
            chosen[key] = rank, entry
    return [v[1] for v in chosen.values()]


def cmd_periodic(se_date, outdir, searchkey, code=None):
    if not searchkey.strip():
        raise ValueError('缺少公司简称')
    rows = [r for cat in CATS.values() for r in fetch(searchkey, se_date, cat)]
    selected = select_reports(issuer(rows, searchkey, code))
    if not selected:
        raise ValueError('未匹配到定期报告全文，请核对日期、分类及公告标题')
    return download_selected(selected,outdir)


def download_selected(selected, outdir):
    index = Path(outdir)/'reports.json'
    cache = json.loads(index.read_text('utf8')) if index.exists() else []
    for r in selected:
        url = r['adjunctUrl'] or ''
        token = hashlib.sha256((r['announcementId']+'|'+url).encode()).hexdigest()[:16]
        target = index.parent / f"{r['secCode']}-{r['period']}-{token}.pdf"
        r.update(file=target.name, url=STATIC+url.lstrip('/'), status='failed', sha256=None)
        old = next((x for x in cache if x.get('file')==target.name and x.get('status')=='ok'), None)
        if (old and target.exists() and digest(target)==old['sha256']) or download(url, target):
            r.update(status='ok', sha256=digest(target))
        print(r['period'], r['date'], r['title'], r['status'])
    write_atomic(index, json.dumps(selected, ensure_ascii=False, indent=2).encode())
    return 0 if all(x['status']=='ok' for x in selected) else 2


def main():
    global COLUMN
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cmd', choices=['probe','list','get','periodic'])
    parser.add_argument('args', nargs='*')
    parser.add_argument('--code')
    parser.add_argument('--column', default=COLUMN)
    p = parser.parse_args()
    COLUMN, a = p.column, p.args
    lo, hi = {'get':(2,2), 'list':(1,3), 'probe':(1,2), 'periodic':(3,3)}[p.cmd]
    if not lo <= len(a) <= hi:
        parser.error('参数数量有误，见 references/cli-guide.md')
    if p.cmd == 'get':
        return 0 if download(*a) else 2
    if p.cmd == 'periodic':
        return cmd_periodic(*a, code=p.code)
    if p.cmd == 'probe':
        cmd_probe(a[0], a[1] if len(a)>1 else '')
    else:
        for row in fetch(a[2] if len(a)>2 else '', a[0], a[1] if len(a)>1 else ''):
            print(row['secCode'], row['date'], row['title'], row['adjunctUrl'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
