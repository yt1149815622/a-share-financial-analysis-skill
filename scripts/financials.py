"""Validate each disclosed column independently and calculate supported metrics."""
import re
from decimal import Decimal, InvalidOperation
from datetime import datetime

UNITS = {'元': 1, '千元': 1000, '万元': 10000, '百万元': 1000000, '亿元': 100000000}
BS, IS, CF = '资产负债表', '利润表', '现金流量表'
ALIASES = {
    '年初现金及现金等价物余额': '期初现金及现金等价物余额',
    '年末现金及现金等价物余额': '期末现金及现金等价物余额',
    '现金及现金等价物净减少额': '现金及现金等价物净增加额',
    '购建固定资产、无形资产和其他长期资产所支付的现金': '购建固定资产、无形资产和其他长期资产支付的现金',
    '股东权益合计': '所有者权益合计',
    '负债和股东权益总计': '负债和所有者权益总计',
    '归属于母公司所有者的净利润': '归属于母公司股东的净利润',
    '营业总收入': '营业收入合计',
}
# No implied zeroes for omitted accounts. A missing component requires review.
RULES = {
    BS: [
        ('资产总计', ['负债合计', '所有者权益合计']),
        ('资产总计', ['负债和所有者权益总计']),
    ],
    IS: [
        ('利润总额', ['营业利润', '营业外收入', '-营业外支出']),
        ('净利润', ['利润总额', '-所得税费用']),
        ('净利润', ['归属于母公司股东的净利润', '少数股东损益']),
    ],
    CF: [
        ('现金及现金等价物净增加额', [x+'活动产生的现金流量净额' for x in '经营 投资 筹资'.split()]
         + ['汇率变动对现金及现金等价物的影响']),
        ('期末现金及现金等价物余额', ['期初现金及现金等价物余额', '现金及现金等价物净增加额']),
    ]
}


def canonical(label):
    label = re.sub(r'^(?:[一二三四五六七八九十]+、|\d+[.．]|其中[：:]|[加减][：:])', '', label)
    label = re.sub(r'[（(](?:净亏损|亏损|损失|亏损总额)以.*$', '', label)
    label = label.replace('（或股东权益）','').replace('活动使用的现金流量净额','活动产生的现金流量净额')
    return ALIASES.get(label, label)


def amount(table, label, i):
    vals = [v for k, v in table['rows'].items() if canonical(k.split('#')[0]) == label]
    if len(vals) != 1 or len(vals[0]) != len(table['columns']) or vals[0][i] is None:
        return None
    try:
        x = Decimal(str(vals[0][i]))
        return x if x.is_finite() else None
    except InvalidOperation:
        return None


def header(text):
    s = re.sub(r'\s+', '', text)
    if re.fullmatch(r'\d{4}年\d{1,2}月\d{1,2}日', s):
        try:
            return datetime.strptime(s, '%Y年%m月%d日').date().isoformat()
        except ValueError:
            return s
    return s


def periods_ok(cols, kind):
    if len(cols) != 2 or len(set(cols)) != 2:
        return False
    a, b = cols
    if kind == BS:
        if a == '期末余额' and b in ('期初余额', '年初余额', '上年年末余额', '上年末余额'):
            return True
        try:
            return datetime.fromisoformat(a) > datetime.fromisoformat(b)
        except ValueError:
            return False
    if a.startswith('本期') and b.startswith(('上期','上年同期')):
        return True
    return (bool(re.fullmatch(r'\d{4}年.+', a)) and b[:4].isdigit()
            and int(a[:4]) == int(b[:4])+1 and a[4:] == b[4:])


def validate(tables, require_parent=False):
    checks = []
    def record(key, rule, status, **details):
        checks.append(dict(table=key, rule=rule, status=status,
                           ok={'PASS':True, 'FAIL':False, 'UNVERIFIED':None}[status], **details))
    expected = ['consolidated']
    if require_parent or any(k.startswith('parent_') for k in tables):
        expected.append('parent')
    for scope in expected:
        for kind, rules in RULES.items():
            key = scope + '_' + kind
            t = tables.get(key)
            if not t:
                record(key, '主表缺失', 'UNVERIFIED')
                continue
            cols = t['columns']
            bad = [k for k,v in t['rows'].items() if len(v)!=len(cols) or not any(x is not None for x in v)]
            if t['unit'] not in UNITS or not periods_ok(cols, kind) or bad:
                record(key, '单位、期间或列对齐待核', 'UNVERIFIED', columns=cols, unit=t['unit'], rows=bad)
                continue
            for i, col in enumerate(cols):
                for lhs, terms in rules:
                    if scope == 'parent' and '少数股东损益' in terms:
                        continue
                    labels = [lhs] + [x.lstrip('-') for x in terms]
                    values = [amount(t, l, i) for l in labels]
                    rule = lhs + ' = ' + ' + '.join(terms).replace('+ -', '- ')
                    if None in values:
                        record(key, rule, 'UNVERIFIED', column=col,
                               missing=[k for k,v in zip(labels,values) if v is None])
                        continue
                    left = values[0]
                    right = sum(-v if term.startswith('-') else v for term,v in zip(terms,values[1:]))
                    diff = abs(left-right)
                    status = 'PASS' if diff <= abs(left)*Decimal('0.0002') else 'FAIL'
                    record(key, rule, status, column=col, lhs=str(left), rhs=str(right), diff=str(diff))
        inc, cash = (tables.get(scope+'_'+x) for x in [IS,CF])
        if inc and cash and inc['columns'] != cash['columns']:
            record(scope, '利润表与现金流量表期间不一致', 'UNVERIFIED')
    for check in checks:
        table = tables.get(check['table'], {})
        row_pages = table.get('row_pages', {})
        labels = [x.strip() for x in re.split(r' [=+-] ',check['rule'])]
        check['pages'] = sorted({p for k,p in row_pages.items() if canonical(k) in labels}) or table.get('pages',[])
    return checks


def overall(checks):
    if not checks or any(c['status']=='FAIL' for c in checks):
        return 'FAIL' if checks else 'UNVERIFIED'
    return 'PASS' if all(c['status']=='PASS' for c in checks) else 'UNVERIFIED'


def ratio(x, y):
    return float(x/y) if x is not None and y is not None and y > 0 else None


def difference(x, y):
    return x-y if x is not None and y is not None else None


def metrics(tables):
    """Amounts in yuan. Stock and flow comparisons have separate periods."""
    if overall(validate(tables)) != 'PASS':
        raise ValueError('校验未通过，禁止自动复算')
    bs, inc, cf = [tables['consolidated_'+k] for k in (BS,IS,CF)]
    out = []
    for i in range(2):
        def get(t, k):
            val = amount(t,k,i)
            return val * UNITS[t['unit']] if val is not None else None
        rev = get(inc,'营业收入')
        if rev is None and not any(canonical(k)=='营业收入' for k in inc['rows']):
            rev = get(inc,'营业收入合计')
        profit = get(inc,'净利润')
        cfo, cfi, cff = [get(cf, k+'活动产生的现金流量净额') for k in ('经营','投资','筹资')]
        capex = get(cf,'购建固定资产、无形资产和其他长期资产支付的现金')
        out.append({
            '存量期间':bs['columns'][i], '流量期间':inc['columns'][i],
            '资产负债率':ratio(get(bs,'负债合计'),get(bs,'资产总计')),
            '毛利率':ratio(difference(rev,get(inc,'营业成本')),rev),
            '净利率':ratio(profit,rev), '净现比':ratio(cfo,profit),
            '收现比':ratio(get(cf,'销售商品、提供劳务收到的现金'),rev),
            '简化FCF_元':difference(cfo,abs(capex) if capex is not None else None),
            '现金流画像':''.join('+' if x>0 else '-' if x<0 else '0' for x in (cfo,cfi,cff)),
        })
    return out


def ttm(annual, current_ytd, previous_ytd):
    return annual + current_ytd - previous_ytd if None not in (annual,current_ytd,previous_ytd) else None


def runway_months(available, annual_fcf):
    if available is None or annual_fcf is None or annual_fcf >= 0:
        return None
    return 12 * max(available, 0) / -annual_fcf


def scenario_per_share(profit, pe, shares, total_return):
    if None in (profit,pe,shares,total_return) or min(profit, pe, shares) <= 0 or total_return <= -1:
        return None
    return profit * pe / (1+total_return) / shares


def compare_annual(current, prior):
    """Compare annual consolidated data after the caller verifies issuer and scope."""
    for report in (current, prior):
        if report.get('status') == 'FAIL' or report.get('consolidated_status') != 'PASS':
            raise ValueError('需先完成两份合并报表校验')
    a, b = current['tables'], prior['tables']
    for kind in (IS, CF):
        key = 'consolidated_'+kind
        year = a[key]['columns'][1]
        if not re.fullmatch(r'\d{4}年度',year) or year != b[key]['columns'][0]:
            raise ValueError('仅支持相邻年度，需相同的比较期列名')
    checks = []
    for kind, names in [(BS,['资产总计','负债合计','所有者权益合计']),
                        (IS,['营业收入','净利润']), (CF,['经营活动产生的现金流量净额','期末现金及现金等价物余额'])]:
        key = 'consolidated_'+kind
        for name in names:
            left, right = [amount(t, name, i) for t,i in [(a[key],1),(b[key],0)]]
            if left is not None:
                left *= UNITS[a[key]['unit']]
            if right is not None:
                right *= UNITS[b[key]['unit']]
            status = 'UNVERIFIED' if None in (left,right) else 'PASS' if left==right else 'REVIEW'
            checks.append(dict(item=name, comparison_yuan=left, prior_yuan=right, status=status))
    return checks


if __name__ == '__main__':
    import argparse
    import json
    from pathlib import Path
    cli = argparse.ArgumentParser(description='确认同一公司后，比较相邻年报。差异需复核追溯重述。')
    cli.add_argument('current')
    cli.add_argument('prior')
    args = cli.parse_args()
    result = compare_annual(*(json.loads(Path(x).read_text('utf8')) for x in (args.current,args.prior)))
    print(json.dumps(result,ensure_ascii=False,indent=2,default=str))
    raise SystemExit(0 if all(c['status']=='PASS' for c in result) else 3)
