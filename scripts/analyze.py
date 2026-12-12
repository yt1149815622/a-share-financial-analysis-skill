"""One filing per run. Network is used only when no eligible local filing exists or on refresh."""
import argparse
import contextlib
import copy
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import re
import sys

import fetch_cninfo as fc
import fetch_events
import financials as fin
import parse_pdf as parser
import screen

RULES=screen.RULES
VERSION='2.8.0'


def dump(obj):
    return json.dumps(obj,ensure_ascii=False,default=str,separators=(',',':'))


def save(path,obj):
    fc.write_atomic(path,json.dumps(obj,ensure_ascii=False,default=str,indent=2).encode())


def read(path, fallback=None):
    return json.loads(path.read_text('utf-8-sig')) if path.exists() else fallback


def command():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('code')
    cli.add_argument('--root',type=Path,default=Path('scratch/analysis'))
    cli.add_argument('--name',help='公告搜索用公司简称')
    cli.add_argument('--pdf',type=Path)
    cli.add_argument('--period',help='YYYY-annual / YYYY-semi / YYYY-q1 / YYYY-q3')
    cli.add_argument('--disclosed',type=date.fromisoformat)
    cli.add_argument('--as-of',type=date.fromisoformat)
    cli.add_argument('--mode',choices=RULES['tasks'],default=None)
    cli.add_argument('--industry',choices=RULES['industries'])
    cli.add_argument('--model',action='append',help='经营模式或特征标签，可重复')
    cli.add_argument('--lifecycle')
    cli.add_argument('--confirm',help='保存本次核实的分类，注明依据')
    cli.add_argument('--profile-pages',nargs='+',type=int)
    cli.add_argument('--verified-by',choices=['user','model'],default='model')
    cli.add_argument('--corrections',type=Path)
    cli.add_argument('--from',dest='start',choices=['parse','validate'])
    cli.add_argument('--resume',action='store_true')
    cli.add_argument('--plan',action='store_true')
    cli.add_argument('--events',action='store_true',help='同时查询半年公告')
    group=cli.add_mutually_exclusive_group()
    group.add_argument('--offline',action='store_true')
    group.add_argument('--refresh',action='store_true')
    cli.add_argument('--evidence',nargs='+',choices=RULES['signals'])
    cli.add_argument('--render-report',type=Path,metavar='TEMPLATE')
    cli.add_argument('--check-report',type=Path,metavar='MARKDOWN')
    return cli


def select_local(a, root, previous):
    if a.pdf:
        if a.as_of and not a.disclosed:
            raise ValueError('历史时点须注明原件披露日 --disclosed')
        return dict(file=str(a.pdf.resolve()),period=a.period,
                    date=str(a.disclosed) if a.disclosed else None,version='local')
    if previous and (a.resume or a.start or a.evidence or a.render_report):
        return previous['source']
    eligible=[]
    for row in read(root/'source/reports.json',[]):
        if row['secCode']!=a.code or (a.period and row['period']!=a.period):
            continue
        if a.as_of and date.fromisoformat(row['date'])>a.as_of:
            continue
        path=(root/'source'/row['file']).resolve()
        if not path.is_relative_to((root/'source').resolve()):
            raise ValueError('索引路径异常')
        if row['status']=='ok' and path.exists() and fc.digest(path)==row['sha256']:
            eligible.append(dict(file=str(path),period=row['period'],date=row['date'],
                version=row['announcementId'],url=row['url'],sha256=row['sha256']))
    return max(eligible,key=lambda x:period_key(x['period']),default=None)


def period_key(p):
    return (int(p[:4]),['q1','semi','q3','annual'].index(p[5:]))


def online(a,root):
    end=a.as_of or date.today()
    year=int(a.period[:4]) if a.period else end.year-1
    since=date(year,1,1)
    if since>end:
        raise ValueError('报告期晚于分析基准日')
    name=a.name or a.code
    cats=[fc.CATS[a.period[5:]]] if a.period else fc.CATS.values()
    with contextlib.redirect_stdout(sys.stderr):
        rows=[r for cat in cats for r in fc.fetch(name,f'{since}~{end}',cat)
              if date.fromisoformat(r['date'])<=end]
        if not a.name:
            matched=fc.issuer(rows,name,a.code)
            name=max(matched,key=lambda r:r['timestamp'])['secName']
            a.name=name
            rows.extend(r for cat in cats for r in fc.fetch(name,f'{since}~{end}',cat)
                        if date.fromisoformat(r['date'])<=end)
        reports=fc.select_reports(fc.issuer(rows,name,a.code))
        targets=[x for x in reports if not a.period or x['period']==a.period]
        if not targets:
            raise ValueError('没有可用报告，核对 --name、代码及披露日期')
        target=max(targets,key=lambda x:period_key(x['period']))
        if fc.download_selected([target],root/'source'):
            raise ValueError('下载失败，不沿用旧报告')
    return select_local(a,root,None)


def detect_period(text):
    m=re.search(r'(20\d\d)年?(半年度|年度|第一季度|第三季度|一季度|三季度)报告',re.sub(r'\s+','',text))
    if m:
        return m[1]+'-'+{'年度':'annual','半年度':'semi','一季度':'q1','三季度':'q3'}[m[2].replace('第','')]


def profile_for(a,root,pages,source):
    saved=read(root/'profile.json',{})
    if a.as_of and (not saved.get('date') or saved['date']>str(a.as_of)):
        saved={}
    text=''.join(pages[:40])
    cover=''.join(pages[:3])
    hits={k:sum(text.count(w) for w in rule.get('keywords',[]))
          for k,rule in RULES['industries'].items() if not rule.get('financial')}
    financial=next((k for k,r in RULES['industries'].items()
                    if r.get('financial') and any(w in cover[:900] for w in r['keywords'])),None)
    guess=financial or (max(hits,key=hits.get) if max(hits.values())>=2 else 'unknown')
    ind=a.industry or saved.get('industry') or guess
    if financial and ind!=financial:
        raise ValueError('封面显示金融企业，与指定分类冲突，暂停工商分析')
    if ind not in RULES['industries']:
        raise ValueError('未知分类')
    same=saved.get('sha256')==source['sha256']
    state='verified' if same else 'review_required' if saved else 'unknown' if ind=='unknown' else 'provisional'
    if a.industry or a.model or a.lifecycle:
        state='temporary'
    if saved and not same and not a.industry and (
            guess not in ('unknown',ind) or '重大资产重组' in text):
        state='review_required'
    profile=dict(industry=ind,candidate=guess,status=state,
                 business_models=a.model if a.model is not None else saved.get('business_models',[]),
                 lifecycle=a.lifecycle or saved.get('lifecycle','unknown'))
    profile['tags']=profile['business_models']+[profile['lifecycle']]
    if same and state=='verified':
        profile.update({k:saved[k] for k in ('reason','verified_by','evidence_pages') if k in saved})
    if a.confirm:
        if not a.industry or ind=='unknown' or not a.profile_pages or not a.confirm.strip():
            raise ValueError('确认分类需 --industry、--profile-pages 和依据')
        if not all(1<=i<=len(pages) for i in a.profile_pages):
            raise ValueError('分类依据页码越界')
        if a.verified_by=='model' and read(root/'profile.json',{}).get('verified_by')=='user':
            raise ValueError('不能自动覆盖人工分类')
        profile.update(status='verified',reason=a.confirm,evidence_pages=a.profile_pages,
                       verified_by=a.verified_by,sha256=source['sha256'],period=source['period'],date=source['date'])
        save(root/'profile.json',profile)
    profile['confidence']={'verified':'high','temporary':'specified','provisional':'low'}.get(profile['status'],'unknown')
    return profile


def corrected(original,changes,sha,total):
    tables=copy.deepcopy(original)
    edited=set()
    for item in changes:
        if item['sha256']!=sha or not item['reason'].strip() or not 1<=item['page']<=total:
            raise ValueError('修正依据、页码或原件哈希不匹配')
        table=tables[item['table']]
        key=item['row']
        i=table['columns'].index(item['column'])
        if not isinstance(item['value'],str) or not re.fullmatch(r'-?\d+(?:\.\d+)?',item['value']):
            raise ValueError('修正金额须按原表单位写为十进制字符串')
        if not table['pages'][0]<=item['page']<=table['pages'][1]:
            raise ValueError('修正页码不在报表范围')
        cell=(item['table'],key,i)
        if cell in edited or table['rows'][key][i]!=item['before']:
            raise ValueError('修正重复或原值已改变')
        edited.add(cell)
        table['rows'][key][i]=item['value']
        table['row_pages'][key]=item['page']
    return tables


def audit_flags(pages):
    hits={}
    for n,page in enumerate(pages,1):
        for line in page.splitlines():
            m=re.search(r'^(?:[一二三四五六七八九十]+、|审计意见类型|[（(]一[）)])(否定意见|无法表示意见|保留意见|与持续经营相关的重大不确定性|强调事项)',re.sub(r'\s+','',line))
            if m:
                hits.setdefault(m[1],n)
    return hits


def extract(pdf_path,folder,sha,a):
    cache=folder/'extracted.json'
    index=folder/'pages.json'
    build=fc.digest(Path(parser.__file__))+'|'+fc.digest(Path(fin.__file__))
    stamp={} if a.start=='parse' else read(folder/'checkpoint.json',{})
    if (a.start!='parse' and cache.exists() and index.exists() and stamp.get('build')==build
            and stamp.get('extracted')==fc.digest(cache) and stamp.get('pages')==fc.digest(index)):
        return read(cache),read(index)
    if a.start=='validate':
        raise ValueError('底稿过期或损坏，请从 parse 恢复')
    pages=[]
    pdf=parser.pdfium.PdfDocument(pdf_path)
    try:
        hits=parser.locate_statement_pages(pdf,pages)
        data=dict(sha256=sha,total_pages=len(pages),tables=parser.extract_tables(pdf,hits))
    finally:
        pdf.close()
    save(cache,data)
    save(index,pages)
    save(folder/'checkpoint.json',dict(build=build,extracted=fc.digest(cache),pages=fc.digest(index)))
    return data,pages


def render(template,facts):
    ids=re.findall(r'\{\{([a-z_]+_(?:0|1|change))\}\}',template)
    if not ids or any(k not in facts for k in ids):
        raise ValueError('缺少指标标记或引用了不可用指标')
    body=re.sub(r'\{\{([a-z_]+_(?:0|1|change))\}\}',lambda m:facts[m[1]],template)
    if '{{' in body or '}}' in body:
        raise ValueError('未识别的报告标记')
    return body


def report_check(a,facts):
    template=a.render_report.read_text('utf8')
    text=render(template,facts)
    if a.check_report:
        if text!=a.check_report.read_text('utf8'):
            raise ValueError('交付稿与本期重算稿不一致，请复核金额、单位、期间和方向')
        return {'verified':'标记字段与底稿一致','manual':'其余文字和数字仍须复核'}
    return text


def run(a):
    if not re.fullmatch(r'\d{6}',a.code) or (a.period and not re.fullmatch(r'20\d\d-(?:annual|semi|q1|q3)',a.period)):
        raise ValueError('需要六位证券代码和有效期间')
    if sum(map(bool,(a.plan,a.evidence,a.render_report)))>1:
        raise ValueError('计划、取证和出稿为互斥动作')
    if a.check_report and not a.render_report:
        raise ValueError('核验需要 --render-report 模板')
    if a.events and (a.offline or a.resume or a.evidence or a.start or a.render_report):
        raise ValueError('离线、恢复流程不重新查公告')
    if a.events and a.mode in screen.SINGLE:
        raise ValueError('单项任务不批量查公告')
    if (a.confirm or a.corrections) and (a.render_report or a.evidence):
        raise ValueError('分类确认和修正须单独执行，不与出稿或取证混用')
    if a.pdf and a.refresh:
        raise ValueError('本地文件不允许自动替换')
    root=a.root.resolve()/a.code
    prev={} if a.start=='parse' and a.pdf else read(root/'last.json',{})
    continuing=a.resume or a.start or a.evidence or a.render_report
    if continuing and prev and a.pdf and (a.resume or a.start):
        if fc.digest(a.pdf)!=prev['source']['sha256']:
            raise ValueError('无法用另一份原件恢复旧任务，请去掉 --resume 或 --from')
        if a.disclosed and str(a.disclosed)!=prev['source']['date']:
            raise ValueError('恢复任务披露日不符')
        prev['source']['file']=str(a.pdf.resolve())
        a.pdf=None
    if continuing and prev and not a.pdf:
        if a.period and prev['source']['period']!=a.period:
            raise ValueError('恢复任务期间不符')
        for k in ('mode','industry','model','lifecycle'):
            if getattr(a,k) is None:
                setattr(a,k,prev.get(k))
        if not a.as_of and prev.get('as_of'):
            a.as_of=date.fromisoformat(prev['as_of'])
    a.mode=a.mode or 'standard'
    source=select_local(a,root,prev)
    if a.plan:
        return {'code':a.code,'mode':a.mode,'source':source,'network':not bool(a.offline or continuing) and
                (not source or a.refresh or a.events),'metrics':screen.policy(a.mode,dict(industry=a.industry or 'unknown',
                tags=(a.model or [])+[a.lifecycle])),'scope':'仅估算，未执行取数或解析'},0
    if a.refresh and continuing:
        raise ValueError('先刷新原件，再恢复分析或提取证据')
    if not source or a.refresh:
        if a.offline or continuing:
            raise ValueError('无可恢复的本地报告，请指定 --pdf')
        source=online(a,root)
    if a.as_of and (not source.get('date') or date.fromisoformat(source['date'])>a.as_of):
        raise ValueError('原件披露日未知或晚于基准日')
    path=Path(source['file'])
    sha=fc.digest(path)
    if source.get('sha256',sha)!=sha:
        raise ValueError('原件已变化，请重新确认版本')
    source['sha256']=sha
    folder=root/sha
    # Use the sealed text cache on resume, including for issuer identification.
    stamp={} if a.start=='parse' else read(folder/'checkpoint.json',{})
    pages_file=folder/'pages.json'
    front=None
    if a.start!='parse' and pages_file.exists() and stamp.get('pages')==fc.digest(pages_file):
        front=read(pages_file)[:12]
    if front is None:
        doc=parser.pdfium.PdfDocument(path)
        try:
            front=[doc[n].get_textpage().get_text_range() or '' for n in range(min(12,len(doc)))]
        finally:
            doc.close()
    intro=''.join(front)
    found=detect_period(''.join(front[:3]))
    if found and source['period'] and found!=source['period']:
        raise ValueError('封面与指定报告期冲突')
    source['period']=source['period'] or found
    codes=re.findall(r'(?:公司|股票|证券|證券)代[码碼]\s*[:：]?\s*([0-9]{6})(?!\d)',intro)
    if codes and a.code not in codes:
        raise ValueError('公司资料中的证券代码不匹配')
    if not source['period'] or not re.search(r'(?<!\d)'+a.code+r'(?!\d)',intro):
        raise ValueError('无法确认报告期或证券代码，请复核封面、公司资料或扫描件')
    period=source['period']
    fin_sector=RULES['industries'].get(a.industry,{}).get('financial') or any(
        w in intro[:900] for r in RULES['industries'].values() if r.get('financial') for w in r['keywords'])
    if fin_sector:
        pages=front
        if a.confirm or a.evidence:
            doc=parser.pdfium.PdfDocument(path)
            try:
                pages=[doc[n].get_textpage().get_text_range() or '' for n in range(len(doc))]
            finally:
                doc.close()
    else:
        raw,pages=extract(path,folder,sha,a)
    profile=profile_for(a,root,pages,source)
    industry=RULES['industries'][profile['industry']]
    result={'code':a.code,'period':period,'version':source['version'],'disclosed':source['date'],
            'route':a.mode,'classification':profile,'review':industry['review'],'gates':[]}
    last=dict(source=source,mode=a.mode,industry=None if a.confirm else a.industry,
              model=None if a.confirm else a.model,lifecycle=None if a.confirm else a.lifecycle,as_of=a.as_of)
    if a.evidence:
        return {'source':source,'candidates':screen.evidence(pages,a.evidence)},0
    if industry.get('financial'):
        if a.render_report:
            raise ValueError('金融企业不套用标准报告')
        result.update(route='financial',gates=['金融企业，停止工商三表和估值，专项指标需另行核查'])
        save(root/'last.json',last)
        return result,0
    if fin_sector:
        raise ValueError('金融分类待确认')
    if a.events:
        end=a.as_of or date.today()
        with contextlib.redirect_stdout(sys.stderr):
            fetch_events.main(f'{end-timedelta(days=183)}~{end}',a.name or a.code,str(root/'source'),code=a.code)
        result['events']=len(read(root/'source/events.json'))
    patch=folder/'corrections.json'
    changes=read(a.corrections, None) if a.corrections else read(patch,[])
    if not isinstance(changes,list):
        raise ValueError('corrections 应为数组')
    tables=corrected(raw['tables'],changes,sha,len(pages))
    checks=fin.validate(tables,require_parent=period.endswith(('annual','semi')))
    for key,t in tables.items():
        if t['columns'] and re.match(r'^\d{4}',t['columns'][0]) and t['columns'][0][:4]!=period[:4]:
            checks.append(dict(table=key,rule='报告年度与首列冲突',pages=t['pages'],status='FAIL'))
    scopes={'profit':{fin.IS}, 'debt':{fin.BS}, 'ratio':{fin.IS,fin.CF}, 'cash':{fin.IS,fin.CF}}
    if a.mode in scopes:
        keep={'consolidated_'+k for k in scopes[a.mode]}
        if len(keep)>1:
            keep.add('consolidated')
        checks=[c for c in checks if c['table'] in keep]
    issues=[c for c in checks if c['status']!='PASS']
    data=screen.statements(tables,checks,a.mode,profile,period)
    data['source']=source
    audit=audit_flags(pages) if a.mode not in screen.SINGLE else {}
    signals=screen.findings(data,audit)
    if any(x in audit for x in ['否定意见','无法表示意见']):
        result['gates'].append('停止估值，必须复核审计意见及其基础')
    elif audit:
        result['gates'].append('逐项复核审计影响，暂停受影响判断')
    elif a.mode not in screen.SINGLE:
        result['gates'].append('审计及治理须核对原文，未命中不等于无风险')
    if a.mode in screen.SINGLE:
        result.pop('review')
        result.pop('classification')
    if changes:
        result['gates'].append('已应用 '+str(len(changes))+' 项修正，须核对原件及修正记录')
    if not source['date']:
        result['gates'].append('本地原件披露日未核实')
    if profile['status'] in ('review_required','unknown','provisional') and a.mode not in screen.SINGLE:
        result['gates'].append('分类待核实，仅通用结论')
    if a.mode not in screen.SINGLE and not period.endswith('annual'):
        result['gates'].append('单期中报/季报，不足以下完整判断，另核年报')
    pending=[k for k,v in data['metrics'].items() if any(x['status'] in ('BLOCKED','UNVERIFIED') for x in v)]
    result.update(checks=fin.overall(checks),metrics=data['summary'],pending=pending,
                  diagnostic=[k for k,v in data['policy'].items() if v=='diagnostic_only'],
                  findings=signals,issue_count=len(issues))
    if issues:
        result['issues']=[{k:v for k,v in c.items() if k in ('table','column','status','diff','pages','missing','rule')}
                          for c in issues if c['status']=='FAIL' or c['table'].startswith('consolidated')]
        result['gates'].append('见 issues.json，未验证项目不可推定为零')
        if any(x['table'].startswith('parent') for x in issues):
            result['gates'].append('母公司存在独立待核项')
    if data['bridges']:
        result['drivers']={'unit':'元'}
        for k,b in data['bridges'].items():
            if b and 'components' in b:
                result['drivers'][k]={'target':b['target'],'top':b['components'][:3],
                                      'other_components':sum(x['delta'] for x in b['components'][3:]),
                                      'residual':b['residual']}
            else:
                result['drivers'][k]=b
    ids=sorted({sid for g in signals for sid in g['signals']})
    candidates=screen.evidence(pages,ids)
    result['candidate_pages']={sid:[n for n,d in candidates.items() if sid in d] for sid in ids}
    if a.mode in ('standard','deep'):
        result['gates'].append('仅本份底稿，核对版本及其他期间后再作综合判断')
    if a.render_report:
        if any(c['status']=='FAIL' for c in issues) or any(x in audit for x in ['否定意见','无法表示意见']):
            raise ValueError('存在实质校验失败或审计判停，不生成标准报告')
        return report_check(a,data['facts']),0
    if a.corrections:
        if any(c['status']=='FAIL' for c in fin.validate(tables)):
            raise ValueError('修正后仍存在校验失败，未替换已保存的修正')
        save(patch,changes)
    save(folder/'validated.json',dict(source=source,tables=tables,identity_checks=checks,changes=changes))
    save(folder/'metrics.json',data)
    save(folder/'issues.json',dict(source=source,issues=issues,pending=pending,signals=signals))
    save(folder/'summary.json',result)
    save(root/'last.json',last)
    status=2 if any(x['status']=='FAIL' for x in issues) else 3 if issues or pending else 0
    return result,status


if __name__=='__main__':
    try:
        value,code=run(command().parse_args())
        print(value if isinstance(value,str) else dump(value),end='' if isinstance(value,str) else '\n')
        sys.exit(code)
    except (ValueError,RuntimeError,OSError,KeyError,TypeError,IndexError,ArithmeticError,parser.pdfium.PdfiumError) as exc:
        print(dump({'status':'ERROR','reason':str(exc)}),file=sys.stderr)
        sys.exit(1)
