# a-share-financial-analysis-skill

面向 A 股财报排雷、单项复算和深度研究的 Agent 技能。流程及适用边界见 [SKILL.md](SKILL.md)。默认先核查关键风险，通过后再补充估值与行业资料。指定本地材料时可离线工作。

## 快速部署

1. 将本仓库克隆到你的 Agent 技能目录（例如工作区的 `.agent/skills/a-share-financial-analysis` 或全局 `~/.agents/skills/a-share-financial-analysis`）：

```bash
git clone https://github.com/yt1149815622/a-share-financial-analysis-skill.git a-share-financial-analysis
```

2. 安装极简 Python 依赖（仅 PDF 直读解析与验收需要；巨潮取数与网页渲染脚本零外部依赖）：

```bash
pip install -r a-share-financial-analysis/scripts/requirements.txt
```

3. 如需使用**模式 B** 导出排版 A4 PDF，本机需具备 Node.js 22+ 以及 Chrome / Edge / Chromium（`scripts/html_to_pdf.mjs` 会自动探测，也可通过 `CHROME_PATH` 环境变量指定）。

## v2.8 快速上手

从技能目录运行，建议指定工作区绝对路径作为 --root。使用已有部署副本时可跳过克隆。通用入口需要 pypdfium2，若工作区已随附可信的 projects/tools/pylibs，可在当前进程中将它加入 PYTHONPATH，或将依赖装入专用虚拟环境。

```text
python scripts/analyze.py 002555 --root <目录> --plan --industry gaming
python scripts/analyze.py 002555 --root <目录> --name 三七互娱 --period 2024-annual --as-of 2025-05-01 --mode standard
python scripts/analyze.py 002555 --root <目录> --offline --pdf <年报.pdf> --mode profit
python scripts/analyze.py 002555 --root <目录> --resume --mode ratio
python scripts/analyze.py 002555 --root <目录> --evidence PL04 CF02 ID06
```

- 默认 standard，也可选 quick、deep、profit、cash、debt、ratio。先根据用户的问题选范围。单点模式仅使用相关合并表校验，完整模式展示母公司独立状态。每次针对一份报告；无指定期间优先复用成功的本地查询，联网需要最新版本时用 --refresh。期间格式 YYYY-annual、YYYY-semi、YYYY-q1、YYYY-q3。代码检索可能不全，已知简称时同时传 --name。可加 --events 同查半年公告，离线或单点任务禁用。历史基准日只接受已知披露日，手工输入原件用 --disclosed YYYY-MM-DD 并自行核实版本。
- --plan 不下载、不解析；--offline 禁止联网；--resume 恢复上次分析；--from validate 只复用校验过哈希的解析缓存，--from parse 能重建损坏的缓存。报告正文按页缓存，不发送给模型。请给不同任务或并行进程使用独立根目录，避免同代码的 last.json 相互覆盖。
- 分类初判只提供候选。先用 --evidence ID06 查分部构成，再加 --industry gaming --model asset_light --lifecycle mature 临时指定，完整标签见 resources/applicability.json。若要保存，追加 --confirm "主营分部依据" --profile-pages 18 24 并注明 --verified-by model 或 user。只有用户明确确认才标 user。用户确认优先。更换原件或画像发生冲突须复核，不能把临时覆盖长期沿用。金融类仅提示专属核查项。
- 输出 metrics 数组依次为科目、本期、比较期和实际 PDF 页码（从 1 开始）。货币按元或亿元显示，drivers 一律以元计。主表原值在 extracted.json，单位看 unit，日期看 columns，取数页看 row_pages。资产负债表比较期通常是年初，不得当作同比。归因仅解释数值关系，top 加 other_components 加 residual 等于目标变化。财报原件是外部输入，候选页码及摘录需另行核实。
- 异常编号可用于 --evidence 一次提取多个主题。默认每主题至多三页，属于候选片段。收入与应收、研发与销售费率等阈值是研究线索。程序不自动判定造假或行业评级。未披露少数股东损益时保留未验证状态，若利润总额和所得税已勾稽，可引用独立校验的合并净利润，不能倒推出归属金额。

### 修正与复核

在根目录的代码子目录查 last.json，取 source.sha256 定位同名底稿文件夹。保留 extracted.json 原始结果。为单元格修正建立独立 JSON 数组，例如下方假设值，必须换成原件中实际字段。

```json
[{"sha256":"<原件完整SHA256>","table":"consolidated_资产负债表","row":"资产总计","column":"期末余额","before":"100","value":"110","page":87,"reason":"复核PDF原文确认"}]
```

用 --resume --corrections <修正.json> 复算。提交完整数组替代原修正集，空数组撤回。before 为原始字符串或 null，value 为原表单位下不带千分符的字符串。仅允许已有行、列，且哈希、原值、页码与理由匹配。结构错误需复核原页并修复解析器，不能靠填零通过。新修正仍导致恒等式失败时不保存。修正记录属于人工依据，勾稽通过不证明每一单元格准确。

### 关键数字出稿

在 Markdown 模板内用 `{{revenue_0}}`、`{{net_1}}`、`{{net_change}}` 等独立标记，支持的键见本次 metrics.json 内 facts。标记会带入期间、名称、方向（变化项）、数值与单位。缺失或被阻断的指标无法出稿。

```text
python scripts/analyze.py 002555 --root <目录> --render-report <模板.md>
python scripts/analyze.py 002555 --root <目录> --render-report <模板.md> --check-report <已保存的报告.md>
```

第一条将稿件写到标准输出，保存为 UTF-8，第二条重算后比对整份文本。正文中的手写数字、分析和未标记字段仍须人工验证。不要将初始模板和实际交付稿指向同一路径。

### 可复现基准

按 tests/benchmark_cases.json 的 adjunctUrl 从 https://static.cninfo.com.cn/ 准备 6 份原件，分别命名为六位证券代码加 .pdf，脚本先检查 SHA-256。原件放在仓库外。五份非金融报告各核对三项金额、单位和页码，银行只检验分流。另检查历史审计信号、恢复前后的一致性。参考答案取自对应报告的合并主表，样本不能代表全市场。

```text
python tests/benchmark.py <样本目录> --skill <旧版技能目录> --output <基准.json>
python tests/benchmark.py <样本目录> --output <复测.json>
```

parse_seconds 两版均使用独立进程提取主表。cold_seconds、warm_seconds 是统一入口第一次执行和恢复的本机耗时，不包含联网和模型推理。raw_chars 是完整主表 JSON 字符数，summary_chars 是程序默认摘要字符数。二者用途不同，不能用其比值推算实际 Token 或费用。

## 原有命令与验收

以下命令从技能目录运行。将示例输出目录替换为工作区按证券代码划分的目录。日期区间指公告披露日。不要把本地财报、密钥或研究底稿提交到仓库。

```text
python scripts/fetch_cninfo.py periodic 2023-04-27~2023-04-28 <目录> 三七互娱 --code 002555
python scripts/fetch_events.py 2023-04-27~2023-04-28 三七互娱 <目录> --code 002555
python scripts/parse_pdf.py <年报.pdf> statements --require-parent --json <年报.json>
python scripts/financials.py <本年.json> <上年.json>
python -B -m unittest discover -s tests -v
```

- **公告**　两个命令按本次查询分别写 `reports.json` 与 `events.json`，保留旧版 `index.json`。不同查询需留档时分目录。报告索引仅保存选中的版本，按代码和报告期分组，修订全文优先，同级取较新记录。核对摘要排除、撤销和仅有更正公告的情况。文件名含报告期和版本标识，索引保存下载状态、URL、SHA-256。只使用本次成功查询且状态为 ok 的文件。分页不全或身份不明须缩小区间或核查原公告。可用 `--column` 指定巨潮市场参数，默认 sse，未覆盖实测全部交易所。
- **校验**　逐列核对合并及已披露的母公司三表，容差为左侧绝对值的 0.02%。命令退出 2 表示不平，3 表示待复核。缺项、口径或单位不明不自动补零。母公司空白项目可能导致整体未验证，合并口径单独查看 consolidated_status。JSON 的 metrics 返回小数比率和以元计的简化 FCF 金额字符串，空值不得视作零。通过校验仍须核查原件与附注。
- **跨年**　核实同一主体后，用 financials.py 对照相邻年报。REVIEW 表示需查重述、单位或合并范围，并非已判断错报。模块另提供 ttm、runway_months 和 scenario_per_share 供底稿调用。
- **测试**　如设置环境变量 REPORT_PDF_DIR，另会校验该目录内的样本定期报告，要求合并三表可复算并披露资本开支。数据不随技能分发。
- **PDF**　按 SKILL.md 命令渲染。verify_pdf.py 默认检查模板章节、页码、A4 和文本边界，非模板文件可追加 --generic。自动检查不替代人工检查图形和跨页表格。

## 致谢与免责声明

- 底层财报排雷框架启发自唐朝《手把手教你读财报》，2026 现行准则映射、7 类股票路由、自动化工具链与两段式工作流为当代实战扩展。
- 本技能输出的所有内容均为研究级财务分析与初步适配度参考，**不构成任何持牌投资顾问建议或收益保证**。投资有风险，决策请独立判断。
