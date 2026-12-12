"""Offline comparison against pinned filings. Pass --skill to run a previous parser."""
import argparse
import hashlib
import json
import statistics
import subprocess
import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(script, *args):
    start = time.perf_counter()
    result = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(script), *map(str,args)],
                            encoding='utf8', capture_output=True, timeout=180)
    if result.returncode not in (0, 2, 3):
        raise RuntimeError(result.stderr[-500:] or result.stdout[-500:])
    return round(time.perf_counter()-start, 3), result.stdout


def measure(args, case, folder):
    code = case['code']
    pdf = args.reports / (code+'.pdf')
    if hashlib.sha256(pdf.read_bytes()).hexdigest() != case['sha256']:
        raise ValueError(f'{code} 原件版本不符')
    scripts = args.skill/'scripts'
    dst = folder/(code+'.json')
    row = {'code':code}
    if case['industry'] != 'banking':
        times = [run(scripts/'parse_pdf.py',pdf,'statements','--require-parent','--json',dst)[0]
                 for _ in range(args.runs)]
        row['parse_seconds'] = statistics.median(times)
        row['raw_chars'] = len(dst.read_text('utf8')) if dst.exists() else 0
        data = json.loads(dst.read_text('utf8')) if dst.exists() else {}
        row['consolidated'] = data.get('consolidated_status','NO_TABLE')
        checks = []
        for kind, label, amount, page in case['checks']:
            t = data.get('tables',{}).get('consolidated_'+kind,{})
            values = t.get('rows',{}).get(label,[])
            checks.append(dict(label=label, correct=bool(values and values[0] is not None
                and Decimal(values[0])==Decimal(amount) and t.get('unit')==case['unit']),
                page_correct=t.get('row_pages',{}).get(label)==page))
        row['checks'] = checks
    if (scripts/'analyze.py').exists():
        cli = [scripts/'analyze.py',code,'--root',folder,'--offline','--pdf',pdf,
               '--disclosed',case['date'],'--period',case['period']]
        if case['industry']!='banking':
            cli.extend(['--industry',case['industry']])
        row['cold_seconds'], report = run(*cli)
        brief = json.loads(report)
        row['summary_chars'] = len(report.strip())
        row['warm_seconds'], again = run(*cli,'--resume')
        row['repeat_ok'] = brief == json.loads(again)
        row['unverified'] = brief.get('issue_count',0)
        row['pending'] = brief.get('pending',[])
        row['route'] = brief['route']
        row['route_ok'] = brief['route']==case['route']
        row['gates'] = brief.get('gates',[])
        row['risk_ok'] = all(x in report for x in case.get('expect',[]))
    return row


if __name__ == '__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('reports',type=Path)
    cli.add_argument('--skill',type=Path,default=ROOT)
    cli.add_argument('--runs',type=int,default=1)
    cli.add_argument('--output',type=Path)
    args=cli.parse_args()
    cases=json.loads(Path(__file__).with_name('benchmark_cases.json').read_text('utf8'))
    results=[]
    with tempfile.TemporaryDirectory() as wd:
        for case in cases:
            row=measure(args,case,Path(wd))
            print(row,flush=True)
            results.append(row)
    output={'runs':args.runs,'cases':results,'model_tokens':None,'model_cost':None}
    if args.output:
        args.output.write_text(json.dumps(output,ensure_ascii=False,indent=2),'utf8')
    if (args.skill/'scripts/analyze.py').exists() and any(
            not (c['correct'] and c['page_correct']) for r in results for c in r.get('checks',[])):
        raise SystemExit(2)
    if any(not r.get(k,True) for r in results for k in ('repeat_ok','route_ok','risk_ok')):
        raise SystemExit(2)
