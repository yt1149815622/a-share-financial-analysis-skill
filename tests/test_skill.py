"""Offline regression tests. Optional REPORT_PDF_DIR points to sample filings."""
from pathlib import Path
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import fetch_cninfo as fc
import financials as fin
import parse_pdf as parser
import md_to_html as html
from verify_pdf import verify


def sample():
    tables = {}
    for k, rows in {
        fin.BS: {'资产总计':20, '负债合计':10, '所有者权益合计':10, '负债和所有者权益总计':20},
        fin.IS: {'营业利润':25, '营业外收入':5, '营业外支出':2, '利润总额':28, '所得税费用':8,
                 '净利润':20, '归属于母公司股东的净利润':18, '少数股东损益':2},
        fin.CF: {'经营活动产生的现金流量净额':10, '投资活动产生的现金流量净额':-3,
                 '筹资活动产生的现金流量净额':-1, '汇率变动对现金及现金等价物的影响':1,
                 '现金及现金等价物净增加额':7, '期初现金及现金等价物余额':12, '期末现金及现金等价物余额':19},
    }.items():
        rows={k:[str(v)]*2 for k,v in rows.items()}
        tables['consolidated_'+k] = dict(unit='元', columns=['期末余额','期初余额'] if k==fin.BS
            else ['2025年度','2024年度'], rows=rows)
    return tables


class Statements(unittest.TestCase):
    def test_two_periods(self):
        data = sample()
        self.assertEqual(fin.overall(fin.validate(data)), 'PASS')
        data['consolidated_资产负债表']['rows']['资产总计'][1] = '0'
        self.assertEqual(fin.overall(fin.validate(data)), 'FAIL')

    def test_cross_period(self):
        a, b = [dict(status='PASS',consolidated_status='PASS',tables=sample()) for _ in range(2)]
        for k in (fin.IS,fin.CF):
            b['tables']['consolidated_'+k]['columns']=['2024年度','2023年度']
        for t in (a,b):
            t['tables']['consolidated_利润表']['rows']['营业收入']=['100','100']
        self.assertTrue(all(x['status']=='PASS' for x in fin.compare_annual(a,b)))
        b['tables']['consolidated_利润表']['rows']['营业收入'][0]='120'
        self.assertIn('REVIEW',{x['status'] for x in fin.compare_annual(a,b)})
        self.assertRaises(ValueError,fin.compare_annual,b,a)

    def test_missing(self):
        d = sample()
        d['consolidated_资产负债表']['rows']['资产总计'][0] = None
        self.assertEqual(fin.overall(fin.validate(d)), 'UNVERIFIED')
        self.assertRaises(ValueError, fin.metrics, d)
        self.assertEqual(fin.overall(fin.validate({})), 'UNVERIFIED')
        self.assertEqual(fin.overall(fin.validate(sample(), True)), 'UNVERIFIED')

    def test_dates_and_alignment(self):
        self.assertEqual(fin.header('2023 年 1 月 1 日'), '2023-01-01')
        with patch.object(parser,'token_x_positions',return_value=[('84,380.59',491,532)]):
            self.assertEqual(parser._align_nums(None,0,'',['84,380.59'],[298,458]), [None,'84380.59'])
        for n in [14,19]:
            s='购建固定资产、无形资产和其他长期资产支付的现金'
            self.assertTrue(parser._looks_like_continuation(s[:n],s[n:]))

    def test_units_and_wrong_width(self):
        d = sample()
        t = d['consolidated_现金流量表']
        t['unit']='万元'
        t['rows']['购建固定资产、无形资产和其他长期资产支付的现金']=['1','2']
        self.assertEqual(fin.metrics(d)[0]['简化FCF_元'],90000)
        t['rows']['未知']=['2']
        self.assertEqual(fin.overall(fin.validate(d)),'UNVERIFIED')
        t['unit']=None
        self.assertEqual(fin.overall(fin.validate(d)),'UNVERIFIED')

    def test_ratios(self):
        self.assertIsNone(fin.ratio(-10,-1))
        self.assertIsNone(fin.runway_months(100,0))
        self.assertEqual(fin.runway_months(125,-100),15)
        self.assertEqual(fin.scenario_per_share(20,15,10,1),15)
        self.assertEqual(fin.ttm(110,50,40),120)

    def test_cli_status(self):
        d = sample()
        d['consolidated_资产负债表']['rows']['资产总计'][0]='999'
        with patch.object(parser,'locate_statement_pages',return_value={k:i for i,k in enumerate(d)}), \
                patch.object(parser,'parse_single_statement',side_effect=lambda pdf,a,b,k:d[k]), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            args = SimpleNamespace(require_parent=False, pdf=__file__, json=None, grep='资产',text=False)
            self.assertEqual(parser.cmd_statements([1,2,3],args),2)


class Announcements(unittest.TestCase):
    def setUp(self):
        self.rows=fc.norm([dict(announcementTime=i*1000, announcementTitle='2025年年度报告',
            secCode='000001',secName='样本',announcementId=str(i),adjunctUrl=f'{i}.pdf') for i in (1,2)])

    def test_duplicate_page(self):
        repeated = dict(announcements=[dict(secCode='000001',announcementId='1')],
                        totalAnnouncement=40,hasMore=True)
        with patch.object(fc,'page',return_value=repeated),patch.object(fc.time,'sleep'),contextlib.redirect_stdout(io.StringIO()):
            self.assertRaises(RuntimeError,fc.fetch,'样本','2022-01-01~2022-01-02')

    def test_revision(self):
        self.assertEqual(fc.select_reports(self.rows)[0]['announcementId'],'2')
        self.rows[0]['title']+='（更新后）'
        self.assertTrue(fc.select_reports(self.rows)[0]['revised'])
        self.rows[0]['secCode']='000002'
        self.assertRaises(ValueError, fc.issuer, self.rows,'样本',None)
        self.assertEqual(len(fc.issuer(self.rows,'样本','000001')),1)

    def test_download_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(fc,'fetch',return_value=self.rows), \
                patch.object(fc,'download',return_value=False), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(fc.cmd_periodic('',tmp,'样本'),2)
            index = Path(tmp)/'reports.json'
            self.assertEqual(json.loads(index.read_text('utf8'))[0]['status'],'failed')
            def success(url,path):
                path.write_bytes(b'%PDF fake %%EOF')
                return True
            with patch.object(fc,'download',side_effect=success) as download:
                for _ in range(2):
                    self.assertEqual(fc.cmd_periodic('',tmp,'样本'),0)
                self.assertEqual(download.call_count,1)
                next(Path(tmp).glob('*.pdf')).write_bytes(b'corrupt')
                fc.cmd_periodic('',tmp,'样本')
                self.assertEqual(download.call_count,2)


class Layout(unittest.TestCase):
    def test_break(self):
        out=html.convert((ROOT/'resources/report-template.md').read_text('utf8'))
        self.assertIn('<section class="detail">',out)
        self.assertNotIn('PAGE_BREAK',out)

    def test_false_footer(self):
        class Page:
            def get_size(self): return (595,842)
            def get_textpage(self): return self
            def count_chars(self): return 0
            def get_text_bounded(self,l,b,r,t):
                return '第 1 页，共同分析' if b else ''
        self.assertTrue(verify([Page()],report=False))


@unittest.skipUnless(os.environ.get('REPORT_PDF_DIR'), 'optional local sample directory')
class LocalFilings(unittest.TestCase):
    def test_filings(self):
        paths = list(Path(os.environ['REPORT_PDF_DIR']).glob('*.pdf'))
        self.assertTrue(paths)
        for f in paths:
            with self.subTest(file=f.name), tempfile.TemporaryDirectory() as tmp:
                pdf = parser.pdfium.PdfDocument(f)
                output = Path(tmp)/'statement.json'
                args = SimpleNamespace(pdf=str(f),json=str(output),text=False,grep=None,
                                       require_parent='年度报告' in f.name)
                try:
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        status=parser.cmd_statements(pdf,args)
                finally:
                    pdf.close()
                data=json.loads(output.read_text('utf8'))
                self.assertIn(status,(0,3))
                self.assertEqual(data['consolidated_status'],'PASS')
                self.assertTrue(all(m['简化FCF_元'] is not None for m in data['metrics']))
                if '三七互娱' in str(f) and f.stem=='2023年半年度报告':
                    self.assertEqual(data['tables']['consolidated_资产负债表']['rows']['交易性金融负债'],
                                     [None,'84380.59'])





class Workflow(unittest.TestCase):
    def setUp(self):
        import analyze
        import screen
        self.a=analyze
        self.s=screen
        self.tables=sample()
        for t in self.tables.values():
            t.update(row_pages={k:1 for k in t['rows']},pages=[1,2])
        self.tables['consolidated_利润表']['rows'].update({'营业收入':['100','70'],'营业成本':['50','30']})

    def screen(self,task='standard',ind='gaming'):
        return self.s.statements(self.tables,fin.validate(self.tables),task,{'industry':ind},'2025-annual')

    def test_scope_and_chain(self):
        self.assertEqual(set(self.screen('ratio')['metrics']),{'cash_ratio'})
        self.assertFalse(self.screen('standard','banking')['metrics'])
        self.assertNotIn('inventory',self.screen('deep','gaming')['metrics'])
        self.tables['consolidated_资产负债表']['rows']['资产总计'][0]='99'
        d=self.screen()
        self.assertEqual(d['metrics']['debt'][0]['status'],'BLOCKED')
        self.assertEqual(d['metrics']['debt'][1]['status'],'PASS')
        self.assertEqual(d['metrics']['cash_ratio'][0]['status'],'PASS')
        self.assertNotIn('debt_0',d['facts'])

    def test_attribution(self):
        result=self.screen()
        bridge=result['bridges']['profit']
        self.assertEqual(sum(x['delta'] for x in bridge['components'])+bridge['residual'],bridge['target']['delta'])
        self.assertEqual(bridge['components'][0]['delta'],30)
        self.assertIn('PL04',self.s.findings(result,{})[0]['signals'])
        self.assertEqual(self.s.findings(result,{'保留意见':5})[0]['priority'],'P0')

    def test_negative_capex(self):
        t=self.tables['consolidated_现金流量表']
        t['rows'][self.s.CAP]=['-5','12']
        d=self.screen('cash')
        self.assertEqual(d['metrics']['fcf'][0]['value'],'5')
        self.assertEqual(d['bridges']['fcf']['资本开支贡献'],7)

    def test_correction_rejected(self):
        item=dict(sha256='a',reason='核实原文',page=1,table='consolidated_资产负债表',
                  row='资产总计',column='期末余额',before='20',value='21')
        self.assertRaises(ValueError,self.a.corrected,self.tables,[item],'b',2)
        self.assertRaises(ValueError,self.a.corrected,self.tables,[item,item],'a',2)
        new=self.a.corrected(self.tables,[item],'a',2)
        self.assertEqual(new[item['table']]['rows'][item['row']][0],'21')
        self.assertEqual(self.tables[item['table']]['rows'][item['row']][0],'20')

    def test_report(self):
        facts=self.screen()['facts']
        self.assertIn('增加30.00元',self.a.render('{{revenue_change}}',facts))
        self.assertRaises(ValueError,self.a.render,'{{fcf_0}}',facts)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.md'
            path.write_text('{{revenue_change}}','utf8')
            other=Path(tmp)/'report.md'
            other.write_text('减少30.00元','utf8')
            args=SimpleNamespace(render_report=path,check_report=other)
            self.assertRaises(ValueError,self.a.report_check,args,facts)

    def test_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            a=self.a.command().parse_args(['002555','--industry','gaming','--confirm','业务分部',
                                            '--profile-pages','1','--verified-by','user'])
            src=dict(sha256='abc',period='2024-annual',date='2025-04-19')
            self.assertEqual(self.a.profile_for(a,root,['网络游戏'],src)['status'],'verified')
            a=self.a.command().parse_args(['002555'])
            self.assertEqual(self.a.profile_for(a,root,['网络游戏'],src)['status'],'verified')
            src['sha256']='other'
            self.assertEqual(self.a.profile_for(a,root,['重大资产重组'],src)['status'],'review_required')
            a.industry='consumer'
            self.assertEqual(self.a.profile_for(a,root,['白酒'],src)['industry'],'consumer')
            self.assertEqual(self.a.read(root/'profile.json')['industry'],'gaming')

    def test_offline_gate(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(fc,'fetch',side_effect=AssertionError):
            opts=['002555','--root',tmp,'--offline']
            self.assertRaises(ValueError,self.a.run,self.a.command().parse_args(opts))
            more=opts+['--pdf','absent.pdf','--as-of','2020-01-01','--disclosed','2021-01-01']
            self.assertRaises(ValueError,self.a.run,self.a.command().parse_args(more))
            self.assertFalse(self.a.run(self.a.command().parse_args(opts+['--plan']))[0]['network'])

    def test_mutually_exclusive(self):
        for args in [['--render-report','base.md','--corrections','edit.json'],
                     ['--evidence','PL04','--render-report','base.md'],
                     ['--plan','--check-report','bad.md']]:
            self.assertRaises(ValueError,self.a.run,self.a.command().parse_args(['002555',*args]))

    def test_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf=Path(tmp)/'raw.pdf'
            pdf.write_bytes(b'%PDF mock')
            opts=['002555','--root',tmp,'--pdf',str(pdf),'--offline']
            folder=Path(tmp)/'002555'/fc.digest(pdf)
            folder.mkdir(parents=True)
            (folder/'checkpoint.json').write_text('{','utf8')
            fake=unittest.mock.MagicMock()
            fake.__len__.return_value=1
            fake.__getitem__.return_value.get_textpage.return_value.get_text_range.return_value='002555 2024年年度报告'
            with patch.object(parser.pdfium,'PdfDocument',return_value=fake), \
                    patch.object(parser,'extract_tables',return_value=self.tables):
                args=opts+['--from','parse','--disclosed','2025-04-19','--as-of','2025-04-30','--mode','profit']
                self.a.run(self.a.command().parse_args(args))
            with patch.object(parser.pdfium,'PdfDocument',side_effect=AssertionError):
                result,_=self.a.run(self.a.command().parse_args(opts+['--resume']))
            self.assertEqual(result['disclosed'],'2025-04-19')
            self.assertEqual(result['route'],'profit')
            self.assertEqual(self.a.read(folder.parent/'last.json')['as_of'],'2025-04-30')

    def test_numeric_note_is_not_a_balance(self):
        lines=['合并资产负债表','单位：元','项目 附注 期末余额 期初余额','其他流动资产 10 121.00']
        def coords(tp,idx,line):
            return list(zip(line.split(),[0,250,340,460],[50,280,380,500]))
        with patch.object(parser,'extract_page_lines_with_x',
                          return_value=([(line,0,line,None) for line in lines],'')), \
                patch.object(parser,'token_x_positions',side_effect=coords):
            t=parser.parse_single_statement([None],0,0,'consolidated_资产负债表')
        self.assertEqual(t['rows']['其他流动资产'],['121.00',None])
        self.assertEqual(t['row_pages']['其他流动资产'],1)

    def test_candidates(self):
        p=self.s.evidence(['应收账款及账龄\n经营性应收项目减少'],['AR01','CF02'])
        self.assertEqual(set(p[1]),{'AR01','CF02'})

    def test_missing_minority_is_not_zero(self):
        self.tables['consolidated_利润表']['rows'].pop('少数股东损益')
        self.assertEqual(fin.overall(fin.validate(self.tables)),'UNVERIFIED')
        self.assertEqual(self.screen('ratio')['metrics']['cash_ratio'][0]['status'],'PASS')

    def test_docs_hygiene(self):
        import re
        for rel in ('README.md', 'SKILL.md', 'references/cli-guide.md'):
            text = (ROOT / rel).read_text('utf8')
            self.assertNotIn('projects/tools', text, f'{rel} 包含本地工作区私有路径，请改用通用依赖安装说明')
            for ref in re.findall(r'(?:scripts|resources|references|tests)/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*', text):
                ref = ref.rstrip('.')
                self.assertTrue((ROOT / ref).exists(), f'{rel} 引用的路径 {ref} 不存在，请同步更新文件路径')


if __name__ == '__main__':
    unittest.main()
