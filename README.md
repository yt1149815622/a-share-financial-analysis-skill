# a-share-financial-analysis-skill

面向 AI Agent（Antigravity / Claude Code / Codex / OpenCode 等）的 **A 股财报排雷与投资初判技能**。

以唐朝《手把手教你读财报》的排雷与三表勾稽功底为底层框架，全面升级适配 **2026 现行中国企业会计准则（CAS 14/21/22、研发单列、KAM）**、**7 类股票分类路由**、**近期异动与宏观风格联动**，并内置完全自包含的巨潮一手取数、PDF 原生直读解析与排版 A4 PDF 交付脚本。

## 核心特点

- **先分类，再选尺子**：自动将标的归入 7 类（成熟消费白马 / 高股息红利公用 / 强周期 / 重资产制造 / AI 与前沿科技 / 金融拦截 / 纯题材警告），拒绝一刀切误杀。
- **两段式交付（快排雷、省成本）**：
  - **模式 A（默认）**：只给股票名即自动联网抓一手巨潮财报与公告，输出紧凑的《一页纸结论速览》与 5 档研究级适配度评级，有硬伤几十秒直接排除；
  - **模式 B（按需）**：确认值得深研（或直接指定完整报告）时，展开深度附注核查、同行横向对标，并一键渲染经排版验收的 A4 PDF 报告。
- **PDF 原生直读，零 Markdown 中转**：内置 `scripts/parse_pdf.py` 直接读取 A 股定期报告原生文字层（约 0.5 秒扫完一本年报），带坐标列对齐与资产负债表恒等式自动校验；仅对扫描页或异常页按需转图复核。
- **跨平台自包含**：脚本位于技能内置 `scripts/` 目录，支持 Windows / macOS / Linux。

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

## 目录结构

```text
a-share-financial-analysis/
├── SKILL.md                    # 技能主入口与两段式执行规范
├── scripts/                    # 自包含跨平台工具链
│   ├── fetch_cninfo.py         # 巨潮一手定期报告抓取
│   ├── fetch_events.py         # 近半年异动/减持/问询公告抓取
│   ├── parse_pdf.py            # PDF 原生直读（主表抽取/审计报告/附注搜索/按页转图）
│   ├── md_to_html.py           # 报告 Markdown 转打印级 HTML
│   ├── html_to_pdf.mjs         # 跨平台浏览器渲染带页码 A4 PDF
│   ├── verify_pdf.py           # PDF 页数、页脚与横向溢出校验
│   └── requirements.txt        # Python 依赖（pypdfium2 + pillow）
├── resources/                  # 实战速查卡、2026 新准则对照、报告模板
└── references/                 # 10 张按需加载的深度能力卡与术语词典
```

## 致谢与免责声明

- 底层财报排雷框架启发自唐朝《手把手教你读财报》，2026 现行准则映射、7 类股票路由、自动化工具链与两段式工作流为当代实战扩展。
- 本技能输出的所有内容均为研究级财务分析与初步适配度参考，**不构成任何持牌投资顾问建议或收益保证**。投资有风险，决策请独立判断。
