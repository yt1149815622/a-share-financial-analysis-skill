"""Task-specific checks, reproducible bridges and evidence selection. No network I/O."""
import json
import re
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path

import financials as fin

RULES=json.loads((Path(__file__).resolve().parents[1]/'resources/applicability.json').read_text('utf8'))
B,I,C=fin.BS,fin.IS,fin.CF
REV,NET,CFO,CAP='营业收入','净利润','经营活动产生的现金流量净额','购建固定资产、无形资产和其他长期资产支付的现金'
# Each metric declares its inputs. An invalid input never becomes a numerical zero.
SPECS={
    'debt':('资产负债率',B,('负债合计','资产总计')),
    'revenue':(REV,I,(REV,)),
    'net':(NET,I,(NET,)),
    'cfo':('经营现金流净额',C,(CFO,)),
    'gross':('毛利率',I,('营业成本',REV)),
    'margin':('净利率',I,(NET,REV)),
    'cash_ratio':('净现比',C,(CFO,NET)),
    'collection':('收现比',C,('销售商品、提供劳务收到的现金',REV)),
    'fcf':('简化FCF',C,(CFO,CAP)),
    'ar':('应收账款',B,('应收账款',)),
    'inventory':('存货',B,('存货',)),
    'sales_rate':('销售费用率',I,('销售费用',REV)),
    'rd_rate':('研发费用率',I,('研发费用',REV))
}
SINGLE={'profit','ratio','cash','debt'}


def policy(task, profile):
    ind=RULES['industries'][profile['industry']]
    if ind.get('financial'):
        return {k:'disabled' for k in SPECS}
    rules=[ind]+[RULES['tags'].get(t,{}) for t in profile.get('tags',[])]
    result={}
    for k in SPECS:
        result[k]='enabled' if k in RULES['tasks'][task] else 'skip'
        if task not in SINGLE and task!='quick':
            if any(k in rule.get('required',[]) for rule in rules):
                result[k]='required'
            elif any(k in rule.get('conditional',[]) for rule in rules):
                result[k]='conditional'
        if result[k]!='skip' and any(k in rule.get('diagnostic_only',[]) for rule in rules):
            result[k]='diagnostic_only'
        if any(k in rule.get('disabled',[]) for rule in rules):
            result[k]='disabled'
    return result


def field(tables, kind, label, i):
    t=tables.get('consolidated_'+kind)
    if not t or t['unit'] not in fin.UNITS or i>=len(t['columns']):
        return None,None
    keys=[k for k in t['rows'] if fin.canonical(k.split('#')[0])==label]
    if len(keys)!=1:
        return None,None
    v=fin.amount(t,label,i)
    return (None if v is None else v*fin.UNITS[t['unit']],t.get('row_pages',{}).get(keys[0]))


def valid(checks, tables, kind, i):
    key='consolidated_'+kind
    cols=tables.get(key,{}).get('columns',[])
    if i>=len(cols):
        return False
    tests=[c for c in checks if c['table']==key and c.get('column',cols[i])==cols[i]]
    # Net attribution is separate from consolidated net income. Missing minority
    # disclosure neither implies zero nor invalidates independently reconciled totals.
    if kind==I:
        tests=[c for c in tests if not (c['status']=='UNVERIFIED' and
               c.get('missing')==['少数股东损益'] and '归属于母公司股东' in c['rule'])]
    return fin.overall(tests)=='PASS'


def compute(k,tables,checks,i):
    name,kind,inputs=SPECS[k]
    src=[kind]*len(inputs)
    if k in ('cash_ratio','collection'):
        src[1]=I
    pages=set()
    values=[]
    unavailable=[]
    for table,label in zip(src,inputs):
        x,page=field(tables,table,label,i)
        if page:
            pages.add(page)
        if x is None:
            unavailable.append(label)
        values.append(x)
    result={'name':name,'pages':sorted(pages),'inputs':list(inputs)}
    bad=[t for t in sorted(set(src)) if not valid(checks,tables,t,i)]
    if len(set(src))>1 and any(c['table']=='consolidated' for c in checks):
        bad.append('跨表期间')
    if bad:
        return dict(result,status='BLOCKED',reason=bad)
    if unavailable:
        return dict(result,status='UNVERIFIED',reason=unavailable)
    amount=values[0]
    if k=='fcf':
        amount-=abs(values[1])
    elif len(values)>1:
        if values[1]<=0:
            return dict(result,status='NOT_APPLICABLE',reason=['分母非正'])
        amount=amount/values[1]
        if k=='gross':
            amount=1-amount
    unit='元' if len(inputs)==1 or k=='fcf' else '倍' if k in ('cash_ratio','collection') else '%'
    if unit=='%':
        amount*=100
    return dict(result,status='PASS',value=str(amount),unit=unit)


def bridge(tables,checks,kind):
    """Additive explanations reconcile exactly, unmodelled items stay in residual."""
    if not all(valid(checks,tables,kind,i) for i in (0,1)):
        return None
    if kind==I:
        target=NET
        terms=[(REV,1),('营业成本',-1),('税金及附加',-1),('销售费用',-1),('研发费用',-1),
               ('管理费用',-1),('财务费用',-1),('其他收益',1),('投资收益',1),('信用减值损失',1),
               ('资产减值损失',1),('公允价值变动收益',1),('资产处置收益',1),('营业外收入',1),
               ('营业外支出',-1),('所得税费用',-1)]
    else:
        target=CFO
        terms=[('经营活动现金流入小计',1),('经营活动现金流出小计',-1)]
    parts=[]
    for label,sign in [(target,1)]+terms:
        pair=[field(tables,kind,label,i) for i in (0,1)]
        if any(x is None for x,page in pair):
            if label==target:
                return None
            continue
        a,b=[abs(x) if label=='经营活动现金流出小计' else x for x,page in pair]
        parts.append({'item':label,'delta':sign*(a-b),'page':pair[0][1]})
    total=parts.pop(0)
    parts.sort(key=lambda x:-abs(x['delta']))
    return dict(target=total,components=parts,residual=total['delta']-sum(x['delta'] for x in parts))


def display(value,unit):
    n=D(str(value))
    if unit=='元' and abs(n)>=100000000:
        n,unit=n/D(100000000),'亿元'
    return f"{n.quantize(D('.01'),rounding=ROUND_HALF_UP):f}{unit}"


def statements(tables, checks, task, profile, period):
    policies=policy(task,profile)
    results={}
    for k,action in policies.items():
        if action in ('disabled','skip'):
            continue
        if action=='conditional' and field(tables,SPECS[k][1],SPECS[k][2][0],0)[0] is None:
            continue
        results[k]=[compute(k,tables,checks,i) for i in (0,1)]
    facts={}
    summary={}
    for k,pair in results.items():
        name,kind,_=SPECS[k]
        texts=[]
        for i,val in enumerate(pair):
            if val['status']!='PASS':
                texts.append(val['status'])
                continue
            cols=tables['consolidated_'+kind]['columns']
            caption=f"{period} {cols[i]} {name}"
            text=display(val['value'],val['unit'])
            texts.append(text)
            facts[f'{k}_{i}']=f'{caption} {text}'
        summary[k]=[name,*texts,sorted({p for v in pair for p in v['pages']})]
        if all(v['status']=='PASS' for v in pair):
            diff=D(pair[0]['value'])-D(pair[1]['value'])
            unit=pair[0]['unit']
            if unit=='%':
                unit='个百分点'
            direction='增加' if diff>0 else '减少' if diff<0 else '持平'
            facts[k+'_change']=f"{period} {name}较比较列{direction}"+(display(abs(diff),unit) if diff else '')
    bridges={}
    if task in ('profit','standard','deep'):
        bridges['profit']=bridge(tables,checks,I)
    if task in ('cash','standard','deep'):
        bridges['cash']=bridge(tables,checks,C)
    if 'fcf_change' in facts:
        cap=[field(tables,C,CAP,i)[0] for i in (0,1)]
        bridges['fcf']={'经营净额变化':field(tables,C,CFO,0)[0]-field(tables,C,CFO,1)[0],
                        '资本开支贡献':abs(cap[1])-abs(cap[0])}
    return dict(period=period,policy=policies,metrics=results,facts=facts,summary=summary,bridges=bridges)


def findings(data, audit):
    results=data['metrics']
    groups={}
    def add(group,rank,signal,note):
        g=groups.setdefault(group,{'rank':rank,'signals':[],'observations':[]})
        g['rank']=min(g['rank'],rank)
        if signal not in g['signals']:
            g['signals'].append(signal)
        g['observations'].append(note)
    def series(k):
        pair=results.get(k)
        if pair and all(v['status']=='PASS' for v in pair):
            return [D(v['value']) for v in pair]
    def change(k):
        a=series(k)
        return a[0]-a[1] if a else None
    if audit:
        add('审计',0,'AU05',audit)
    rev,net,cfo,ar=map(series,['revenue','net','cfo','ar'])
    for kind,b in data['bridges'].items():
        if not b or 'residual' not in b:
            continue
        target=series('net' if kind=='profit' else 'cfo')
        if target and abs(b['residual'])>max(D('1'),max(map(abs,target))*D('.01')):
            add('归因待核',1,'PL04' if kind=='profit' else 'CF02',
                b['target']['item']+'未解释差额较大，核对缺失分项、单位和修正记录')
    if rev and net and change('revenue')>0 and change('net')<=0:
        add('盈利变化',1,'PL04','收入上升而净利润未增长')
    if net and cfo and change('net')>=0 and change('cfo')<0:
        add('现金转化',1,'CF02','利润与经营现金流背离')
    if cfo and cfo[0]<0:
        add('现金转化',1,'CF02','当期经营现金流为负')
    if data['period'].endswith('annual') and ar and rev and min(ar[1],rev[1])>0 and ar[0]/ar[1]-rev[0]/rev[1]>D('.1'):
        add('现金转化',2,'AR01','应收存量增幅高于收入增幅超过10个百分点，核对两者期间及季节性')
    for k,sid in [('sales_rate','PL04'),('rd_rate','RD03')]:
        if series(k) and abs(change(k))>=2:
            add('盈利变化',2,sid,SPECS[k][0]+'变动至少2个百分点')
    if series('fcf') and series('fcf')[0]<0:
        add('现金转化',2,'CF02','简化FCF为负，检查扩产及付款时间')
    if series('debt') and change('debt')>=5:
        add('偿债',2,'BS07','资产负债率增加至少5个百分点，复核融资期限')
    if not groups and series('fcf') and series('fcf')[0]>0 and change('fcf')<0:
        add('现金转化',3,'CF02','简化FCF仍为正但较上期减少')
    out=[]
    for title,g in groups.items():
        rules=[RULES['signals'][k] for k in g['signals']]
        out.append(dict(group=title,priority='P'+str(g['rank']),status='WARN',
                        signals=g['signals'],why=g['observations'],
                        counter=[r['alternative'] for r in rules],cards=sorted({r['card'] for r in rules})))
    return sorted(out,key=lambda g:g['priority'])


def evidence(pages, ids, limit=3):
    # Read many topics in one pass. Headings outrank mentions in running text.
    found={}
    for signal in ids:
        terms=RULES['signals'][signal]['terms']
        matches=[]
        for n,page in enumerate(pages,1):
            lines=page.splitlines()
            hits=[j for j,line in enumerate(lines) if any(x in line for x in terms)]
            if not hits:
                continue
            def score(j):
                return (5 if re.match(r'^\s*(?:[（(]?\d+[）)、.．]|[一二三四五六七八九十]+、)',lines[j])
                        and len(lines[j])<38 else 0)+sum(x in lines[j] for x in terms)
            j=max(hits,key=score)
            matches.append((score(j)+min(len(hits),4),n,' '.join(lines[max(0,j-1):j+3])[:210]))
        for _,n,s in sorted(matches,reverse=True)[:limit]:
            found.setdefault(n,{})[signal]=s
    return found
