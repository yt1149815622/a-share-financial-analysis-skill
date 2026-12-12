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

## 使用与验收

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
