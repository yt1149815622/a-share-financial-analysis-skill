# 能力索引（完整版）

| capability_id | 标题 | 重要度 | 意图 | 关键词 | 能力卡 |
|---|---|---|---|---|---|
| cap.tangchao.stock-type-routing | 股票定性分类与方法适用度路由 | critical | 判断一只 A 股属于周期股、红利股、消费白马、重资产制造、AI 高成长还是金融/题材股；评估唐朝财报方法对当前股票的适用度与盲区；为不同类型股票匹配正确的财务重点和估值尺子 | 股票分类、周期股、红利股、成长股、AI科技股、白马股、金融股拦截、方法适用度、stock-routing | capabilities/stock-type-routing.md |
| cap.tangchao.cninfo-fetch-and-accounting-align | 一手财报联网取数与 2026 现行准则口径对齐 | critical | 仅凭股票名称自动联网下载年报、半年报、季报与近期异动公告；用 `parse_pdf.py` 直读 PDF 主表与附注；把 2015 年原书旧科目映射到 2026 现行 CAS 14/21/22 新准则；统一追溯重述、永续债双口径、修订版年报与季报季节性口径 | 巨潮取数、cninfo、parse_pdf、PDF直读、现行会计准则、合同负债、使用权资产、信用减值、永续债、追溯重述 | capabilities/cninfo-fetch-and-accounting-align.md |
| cap.tangchao.audit-gate-and-governance | 门禁初筛与审计/治理排雷 | critical | 核查审计意见类型与关键审计事项；排查换所、独董辞职、控股股东占款、违规担保与高比例质押；测算员工平均薪酬与工资黏性异常 | 先排除、审计意见、关键审计事项、KAM、更换会计师事务所、资金占用、股权质押、人均薪酬 | capabilities/audit-gate-and-governance.md |
| cap.tangchao.balance-sheet-quality | 资产负债表先右后左扫描与资产水分排雷 | critical | 分析资产负债表结构、有息负债率与轻重资产属性；排查存贷双高、受限货币资金、应收账款与商票风险；核查存货积压跌价、在建工程三鬼、商誉减值与研发资本化异常 | 资产负债表、有息负债、存贷双高、轻重资产、应收账款、存货、在建工程、商誉、其他应收款、研发资本化 | capabilities/balance-sheet-quality.md |
| cap.tangchao.income-statement-quality | 利润表四要点速读与盈利质量验真 | critical | 分析营收增长质量、毛利率变化与费用率控制；区分归母净利润、扣非净利润与老唐口径核心营业利润；验证研发费用真实性与含税营收现金勾稽 | 利润表、核心营业利润、毛利率、费用占毛利比、扣非净利润、研发费用、含税勾稽、利润含金量 | capabilities/income-statement-quality.md |
| cap.tangchao.cashflow-portrait-and-fcf | 现金流量表八大肖像与自由现金流诊断 | critical | 绘制企业 3–5 年现金流八大肖像（奶牛/老母鸡/蛮牛/妖精等）；计算简化自由现金流并评估分红覆盖与造血能力；识别拖欠应付、保理贴现与投资流出转经营流入等现金流异常；评估未盈利高研发科技股的现金跑道（Cash Runway） | 现金流量表、现金流肖像、自由现金流、FCF、收现比、含金量、现金跑道、资金链 | capabilities/cashflow-portrait-and-fcf.md |
| cap.tangchao.integrated-dupont-and-peer-benchmark | 综合四步分析、杜邦 ROE 归因与同行横比 | high | 执行企业财务综合四步分析与 5 年历史趋势对比；用杜邦分析拆解 ROE 来源并判定商业模式优劣；将目标公司与 2–3 家核心竞争对手做横向财务对标 | 四步走、杜邦分析、ROE、茅台模式、沃尔玛模式、银行模式、同行比较、四维财务比率 | capabilities/integrated-dupont-and-peer-benchmark.md |
| cap.tangchao.notes-and-mda-backtest | 财报附注搜索大法与管理层叙述回测 | high | 定向检索财报附注解释异常科目、会计政策、关联交易与日后事项；通过少数股东权益反推核心子公司净资产；核查 MD&A 产销存实物量与募投/在建项目兑现进度；跨年度纵向与同行横向回测管理层战略预判与承诺兑现度 | 财报附注、搜索大法、MD&A、董事会报告、募投项目、关联交易、少数股东权益、管理层回测 | capabilities/notes-and-mda-backtest.md |
| cap.tangchao.anti-fraud-anomaly-chain | 系统化反欺诈与异常核查链调查 | critical | 系统排查公司是否存在虚构收入、洗大澡、费用资本化或现金流美化；把分散的异常科目串联成跨表异常核查链；为每条财报疑点给出具体可执行的“下一步查什么”取证清单 | 反欺诈、财务造假、异常核查链、551号文、洗大澡、虚增收入、存贷双高、事反必妖 | capabilities/anti-fraud-anomaly-chain.md |
| cap.tangchao.valuation-macro-and-decision-report | 分类型估值定锚、近期异动/宏观联动与 PDF 报告交付 | critical | 核查公司近半年异动公告与股价涨跌能否被财报解释；结合 10 年国债、大盘风格切换与行业景气度做宏观适配判断；按股票类型计算 PE/PEG/PB 历史百分位、股息率利差或 DCF/远期市值安全边际；输出“第 1 页一页纸速览 + 后续详细拆解”的标准化财报初判 PDF 报告 | 估值定锚、历史百分位、近期异动、宏观风格、行业景气、投资适配度、一页纸速览、PDF报告 | capabilities/valuation-macro-and-decision-report.md |
