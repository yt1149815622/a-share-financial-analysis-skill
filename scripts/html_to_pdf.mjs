// 用 Chrome DevTools Protocol 把本地 HTML 打成 A4 PDF（带页脚页码），并可选截取若干区域的预览图。
// Node >= 22 自带 WebSocket 与 fetch，无需任何依赖。
//
// 用法：
//   node tools/html_to_pdf.mjs --html <in.html> --pdf <out.pdf> [--png-dir <dir>] [--shots "<标题1>|<标题2>|..."]
//
// 说明：页脚通过 Page.printToPDF 的 footerTemplate 注入，因此必须走 CDP —— Chrome 命令行
// 的 --print-to-pdf 无法自定义页眉页脚（只能全有或全无）。

import { pathToFileURL } from 'node:url';
import { tmpdir } from 'node:os';
import { spawn, execSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';

function detectBrowser() {
  if (process.env.CHROME_PATH && existsSync(process.env.CHROME_PATH)) {
    return process.env.CHROME_PATH;
  }
  const candidates = process.platform === 'win32'
    ? [
        'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
        'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
        'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
        'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
      ]
    : process.platform === 'darwin'
      ? [
          '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
          '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
          '/Applications/Chromium.app/Contents/MacOS/Chromium',
        ]
      : [
          '/usr/bin/google-chrome',
          '/usr/bin/google-chrome-stable',
          '/usr/bin/chromium',
          '/usr/bin/chromium-browser',
        ];
  for (const p of candidates) {
    if (existsSync(p)) return p;
  }
  if (process.platform !== 'win32') {
    for (const cmd of ['google-chrome', 'chromium', 'chromium-browser']) {
      try {
        const found = execSync(`which ${cmd}`, { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim();
        if (found) return found;
      } catch { /* ignore */ }
    }
  }
  throw new Error('未找到可用的 Chrome / Edge / Chromium，请通过 --chrome 或 CHROME_PATH 指定可执行文件路径');
}

const argv = process.argv.slice(2);
const arg = (name, dflt) => {
  const i = argv.indexOf(`--${name}`);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : dflt;
};

const CHROME = arg('chrome', null) || detectBrowser();
const HTML = resolve(arg('html'));
const PDF = resolve(arg('pdf'));
const PNG_DIR = arg('png-dir', null);
const SHOTS = arg('shots', '').split('|').map((s) => s.trim()).filter(Boolean);
let PORT = Number(arg('port', '0'));
const DOC_TITLE = arg('title', '').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitForDevtools(userDataDir, timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      if (!PORT) PORT = Number(readFileSync(resolve(userDataDir, 'DevToolsActivePort'), 'utf8').split('\n')[0]);
      const r = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      if (r.ok) return await r.json();
    } catch { /* 还没起来 */ }
    await sleep(250);
  }
  throw new Error('Chrome DevTools 端点未就绪');
}

class Cdp {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.pending = new Map();
    this.events = [];
    ws.addEventListener('message', (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && this.pending.has(m.id)) {
        const { resolve: res, reject } = this.pending.get(m.id);
        this.pending.delete(m.id);
        m.error ? reject(new Error(`${m.error.message} (${JSON.stringify(m.error.data ?? '')})`)) : res(m.result);
      } else if (m.method) {
        this.events.push(m);
      }
    });
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((res, reject) => {
      this.pending.set(id, { resolve: res, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`CDP 超时: ${method}`));
        }
      }, 120000).unref();
    });
  }
  async waitEvent(method, timeoutMs = 60000) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      const i = this.events.findIndex((e) => e.method === method);
      if (i >= 0) return this.events.splice(i, 1)[0];
      await sleep(50);
    }
    return null;
  }
}

const FOOTER = `<div style="width:100%;box-sizing:border-box;padding:4px 15mm 0;font-size:8px;font-family:'Microsoft YaHei',sans-serif;color:#6b7683;display:flex;justify-content:space-between;border-top:1px solid #d8dee5;">
<span>${DOC_TITLE}</span><span>第 <span class="pageNumber"></span> 页 / 共 <span class="totalPages"></span> 页</span></div>`;

async function main() {
  mkdirSync(dirname(PDF), { recursive: true });
  const userDataDir = mkdtempSync(resolve(tmpdir(), 'report-cdp-'));

  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--disable-extensions', '--hide-scrollbars', '--force-device-scale-factor=1',
    `--remote-debugging-port=${PORT}`, `--user-data-dir=${userDataDir}`, 'about:blank',
  ], { stdio: 'ignore', detached: false });

  let ws;
  try {
    await waitForDevtools(userDataDir);

    // 新建一个标签页（新版 Chrome 要求 PUT）
    let created;
    for (const method of ['PUT', 'GET']) {
      const r = await fetch(`http://127.0.0.1:${PORT}/json/new?url=about:blank`, { method });
      if (r.ok) { created = await r.json(); break; }
    }
    if (!created) throw new Error('无法创建标签页');

    ws = new WebSocket(created.webSocketDebuggerUrl);
    await new Promise((res, rej) => {
      ws.addEventListener('open', res, { once: true });
      ws.addEventListener('error', () => rej(new Error('WebSocket 连接失败')), { once: true });
    });
    const cdp = new Cdp(ws);

    await cdp.send('Page.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', {
      width: 900, height: 1200, deviceScaleFactor: 2, mobile: false,
    });

    const url = pathToFileURL(HTML).href;
    const nav = await cdp.send('Page.navigate', { url });
    if (nav.errorText || !await cdp.waitEvent('Page.loadEventFired')) throw new Error(nav.errorText || '加载超时');
    await sleep(1200); // 等字体与排版稳定

    // 1) 生成 PDF（边距与 CSS @page 保持一致：16mm / 15mm / 20mm）
    const IN = 25.4;
    const pdf = await cdp.send('Page.printToPDF', {
      landscape: false,
      printBackground: true,
      preferCSSPageSize: false,
      paperWidth: 8.27, paperHeight: 11.69,          // A4 (inch)
      marginTop: 16 / IN, marginBottom: 20 / IN, marginLeft: 15 / IN, marginRight: 15 / IN,
      displayHeaderFooter: true,
      headerTemplate: '<div></div>',
      footerTemplate: FOOTER,
      scale: 1,
    });
    writeFileSync(PDF, Buffer.from(pdf.data, 'base64'));
    console.log(`PDF: ${PDF}  ${Buffer.from(pdf.data, 'base64').length} bytes`);

    // 2) 可选：按标题定位截取预览图
    if (PNG_DIR && SHOTS.length) {
      mkdirSync(PNG_DIR, { recursive: true });
      const metrics = await cdp.send('Page.getLayoutMetrics');
      const pageW = Math.ceil(metrics.cssContentSize.width);
      for (const text of SHOTS) {
        const expr = `(() => {
          const t = ${JSON.stringify(text)};
          const el = [...document.querySelectorAll('h2,h3,h1')].find(e => e.textContent.includes(t));
          if (!el) return null;
          const r = el.getBoundingClientRect();
          return { y: r.top + window.scrollY };
        })()`;
        const { result } = await cdp.send('Runtime.evaluate', { expression: expr, returnByValue: true });
        if (!result.value) { console.log(`  跳过（未找到标题）: ${text}`); continue; }
        const shot = await cdp.send('Page.captureScreenshot', {
          format: 'png',
          captureBeyondViewport: true,
          clip: { x: 0, y: Math.max(0, result.value.y - 10), width: pageW, height: 1250, scale: 1 },
        });
        const safe = text.replace(/[^\w\u4e00-\u9fa5]+/g, '_').slice(0, 40);
        const out = resolve(PNG_DIR, `preview_${safe}.png`);
        writeFileSync(out, Buffer.from(shot.data, 'base64'));
        console.log(`PNG: ${out}`);
      }
    }
  } finally {
    try { if (ws) ws.close(); } catch { /* ignore */ }
    try { chrome.kill(); } catch { /* ignore */ }
    await sleep(400);
    try { rmSync(userDataDir, { recursive: true, force: true, maxRetries: 3 }); } catch { /* ignore */ }
  }
}

main().catch((e) => { console.error('FAILED:', e.message); process.exit(1); });
