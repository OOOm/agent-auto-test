#!/usr/bin/env node
/**
 * 把 docs/*.md 渲染成一个单文件 HTML（零依赖、无外链、可离线打开）。
 *
 *   node tools/build-doc.mjs [--out <path>]
 *
 * 为什么生成而不是手写：文档改了 HTML 会漂移。这里的唯一输入是 docs/ 下的 md，
 * 生成的 HTML 里明确写出"由哪些文件、多少行生成"，看的人一眼知道是否过期。
 */
import { readdirSync, readFileSync, writeFileSync, statSync } from 'node:fs';
import { join, resolve, dirname, basename } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '..');
const docsDir = join(repoRoot, 'docs');
const outArgIndex = process.argv.indexOf('--out');
const outPath = outArgIndex > -1
  ? resolve(process.argv[outArgIndex + 1])
  : join(docsDir, 'agent-auto-test-设计文档.html');

const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

function inline(text) {
  const codes = [];
  let out = text.replace(/`([^`]+)`/g, (_, code) => {
    codes.push(code);
    return `\u0000C${codes.length - 1}\u0000`;
  });

  out = esc(out);
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/(?<![\w*])\*([^*\n]+)\*(?![\w*])/g, '<em>$1</em>');
  out = out.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, label, href) => {
    const external = /^https?:/i.test(href);
    return `<a href="${esc(href)}"${external ? ' target="_blank" rel="noreferrer"' : ''}>${label}</a>`;
  });
  out = out.replace(/\u0000C(\d+)\u0000/g, (_, i) => `<code>${esc(codes[Number(i)])}</code>`);
  return out;
}

function slugify(text, index) {
  const ascii = text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  return `h-${index}${ascii ? `-${ascii}` : ''}`;
}

function renderMarkdown(md, docKey) {
  const lines = md.replace(/\r\n?/g, '\n').split('\n');
  const blocks = [];
  let i = 0;
  let headingIndex = 0;

  while (i < lines.length) {
    const line = lines[i];

    if (!line.trim()) { i += 1; continue; }

    // 代码块
    const fence = /^\s*```(\w*)\s*$/.exec(line);
    if (fence) {
      const lang = fence[1];
      const buf = [];
      i += 1;
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) { buf.push(lines[i]); i += 1; }
      i += 1;
      blocks.push(
        `<figure class="code"><pre><code${lang ? ` class="lang-${esc(lang)}"` : ''}>${esc(buf.join('\n'))}</code></pre></figure>`,
      );
      continue;
    }

    // 标题
    const h = /^(#{1,6})\s+(.*)$/.exec(line);
    if (h) {
      const level = h[1].length;
      const text = h[2].trim();
      const id = slugify(text, headingIndex++);
      if (level === 1) {
        blocks.push(`<h1 id="${id}" data-doc="${docKey}">${inline(text)}</h1>`);
      } else {
        const tag = `h${Math.min(level, 4)}`;
        blocks.push(`<${tag} id="${id}">${inline(text)}</${tag}>`);
      }
      i += 1;
      continue;
    }

    // 分隔线
    if (/^---+$/.test(line.trim())) { blocks.push('<hr />'); i += 1; continue; }

    // 表格
    if (/^\|/.test(line.trim())) {
      const rows = [];
      while (i < lines.length && /^\|/.test(lines[i].trim())) {
        rows.push(lines[i].trim());
        i += 1;
      }
      const cells = (row) => row.replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, '|'));
      const head = cells(rows[0]);
      const bodyRows = rows.slice(2).map(cells);
      const colCount = Math.max(head.length, ...bodyRows.map((r) => r.length));
      const headCells = Array.from({ length: colCount }, (_, c) => `<th>${inline(head[c] ?? '')}</th>`).join('');
      const bodyHtml = bodyRows.map((r) => {
        const tds = Array.from({ length: colCount }, (_, c) => `<td>${inline(r[c] ?? '')}</td>`).join('');
        return `<tr>${tds}</tr>`;
      }).join('\n');
      blocks.push(
        `<div class="table-wrap"><table><thead><tr>${headCells}</tr></thead><tbody>${bodyHtml}</tbody></table></div>`,
      );
      continue;
    }

    // 引用
    if (/^>\s?/.test(line)) {
      const buf = [];
      while (i < lines.length && /^>\s?/.test(lines[i])) {
        buf.push(lines[i].replace(/^>\s?/, ''));
        i += 1;
      }
      blocks.push(`<blockquote>${inline(buf.join(' '))}</blockquote>`);
      continue;
    }

    // 列表
    if (/^\s*(?:[-*+]|\d+\.)\s+/.test(line)) {
      const items = [];
      const ordered = /^\s*\d+\.\s+/.test(line);
      while (i < lines.length && /^\s*(?:[-*+]|\d+\.)\s+/.test(lines[i])) {
        const raw = lines[i];
        const indent = raw.match(/^\s*/)[0].length;
        const text = raw.replace(/^\s*(?:[-*+]|\d+\.)\s+/, '');
        items.push({ indent, text });
        i += 1;
        // 列表项内的续行（缩进 ≥ 2 且不是新条目）
        while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*(?:[-*+]|\d+\.)\s+/.test(lines[i])) {
          items[items.length - 1].text += ` ${lines[i].trim()}`;
          i += 1;
        }
      }
      const base = Math.min(...items.map((it) => it.indent));
      const html = items.map((it) => {
        const depth = Math.min(2, Math.floor((it.indent - base) / 2));
        return `<li class="d${depth}">${inline(it.text)}</li>`;
      }).join('\n');
      blocks.push(ordered ? `<ol>${html}</ol>` : `<ul>${html}</ul>`);
      continue;
    }

    // 段落（合并连续非空行）
    const buf = [];
    while (i < lines.length && lines[i].trim() && !/^\s*(?:```|#{1,6}\s|>|\||[-*+]\s|\d+\.\s|---)/.test(lines[i])) {
      buf.push(lines[i].trim());
      i += 1;
    }
    if (!buf.length) { buf.push(lines[i].trim()); i += 1; }
    blocks.push(`<p>${inline(buf.join(' '))}</p>`);
  }

  return blocks.join('\n');
}

// ---- 读取文档 ----
const files = readdirSync(docsDir)
  .filter((f) => f.endsWith('.md'))
  .sort();

const docTitles = {
  '00-ARCHITECTURE': '00 · 架构',
  '01-WORKFLOW': '01 · 工作流',
  '02-CLI-CONTRACT': '02 · CLI 契约',
  '03-DATA-MODEL': '03 · 数据模型',
  '04-AUDIT-LOG': '04 · 审计日志',
  '05-ADAPTERS': '05 · 适配器与换栈',
  '06-ROADMAP': '06 · 路线图',
  '07-INPUTS': '07 · 输入源（Excel/Word）',
};

const docs = files.map((file) => {
  const key = basename(file, '.md');
  const md = readFileSync(join(docsDir, file), 'utf8');
  return {
    key,
    file,
    title: docTitles[key] ?? key,
    lines: md.split('\n').length,
    html: renderMarkdown(md, key),
    toc: [...md.matchAll(/^##\s+(.+)$/gm)].map((m) => m[1].trim()),
  };
});

const generatedAt = new Date();
const stamp = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  dateStyle: 'medium',
  timeStyle: 'short',
}).format(generatedAt);

const totalLines = docs.reduce((n, d) => n + d.lines, 0);

// ---- 侧栏 ----
const nav = docs.map((doc) => `
  <div class="nav-group">
    <a class="nav-title" href="#doc-${doc.key}">${esc(doc.title)}</a>
    <ul class="nav-sub">${doc.toc.map((t, idx) => `<li><a href="#toc-${doc.key}-${idx}">${esc(t)}</a></li>`).join('')}</ul>
  </div>`).join('');

// 给每个 h2 补锚点 id，供侧栏跳转
const docsHtml = docs.map((doc) => {
  let idx = 0;
  const html = doc.html.replace(/<h2 id="[^"]*">/g, () => `<h2 id="toc-${doc.key}-${idx++}">`);
  return `<section class="doc" id="doc-${doc.key}">
    <div class="doc-meta"><span>${esc(doc.file)}</span><span>${doc.lines} 行</span></div>
    ${html}
  </section>`;
}).join('\n');

const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>agent-auto-test · 设计文档</title>
<style>
  :root {
    --bg: #ffffff;
    --bg-soft: #fafaf9;
    --ink: #1f2328;
    --ink-2: #4b5563;
    --ink-3: #6b7280;
    --line: #e5e7eb;
    --line-soft: #f0f1f2;
    --accent: #0b6b5b;
    --accent-soft: #e8f3f0;
    --code-bg: #f6f8fa;
    --nav-w: 288px;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; }
  body {
    background: var(--bg);
    color: var(--ink);
    font: 15px/1.75 -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB",
          "Microsoft YaHei", "Source Han Sans SC", "Noto Sans CJK SC", sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }

  .layout { display: flex; align-items: flex-start; }

  /* ---- 侧栏 ---- */
  aside {
    position: sticky; top: 0;
    flex: 0 0 var(--nav-w); width: var(--nav-w);
    height: 100vh; overflow-y: auto;
    background: var(--bg-soft);
    border-right: 1px solid var(--line);
    padding: 26px 18px 60px;
  }
  .brand { font-size: 15px; font-weight: 700; letter-spacing: .02em; }
  .brand small { display: block; font-weight: 400; color: var(--ink-3); font-size: 12px; margin-top: 4px; }
  .nav-group { margin-top: 20px; }
  .nav-title {
    display: block; font-size: 13px; font-weight: 600; color: var(--ink);
    padding: 5px 8px; border-radius: 6px;
  }
  .nav-title:hover { background: var(--accent-soft); text-decoration: none; }
  .nav-sub { list-style: none; margin: 2px 0 0; padding: 0 0 0 8px; border-left: 1px solid var(--line); }
  .nav-sub a {
    display: block; font-size: 12.5px; color: var(--ink-3);
    padding: 3px 8px; border-radius: 5px; line-height: 1.5;
  }
  .nav-sub a:hover { color: var(--ink); background: #f1f2f3; text-decoration: none; }

  /* ---- 正文 ---- */
  main { flex: 1 1 auto; min-width: 0; padding: 0 56px 120px; }
  .page-head {
    max-width: 900px; margin: 0 auto; padding: 54px 0 26px;
    border-bottom: 1px solid var(--line);
  }
  .page-head h1 { margin: 0 0 10px; font-size: 27px; letter-spacing: -.01em; }
  .page-head .lead { margin: 0; color: var(--ink-2); font-size: 15px; }
  .status {
    margin-top: 22px; display: grid; gap: 10px;
    grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  }
  .card {
    border: 1px solid var(--line); border-left: 3px solid var(--line);
    border-radius: 8px; padding: 10px 13px; background: #fff;
  }
  .card b { display: block; font-size: 12.5px; letter-spacing: .02em; }
  .card span { display: block; font-size: 12.5px; color: var(--ink-3); line-height: 1.55; margin-top: 3px; }
  .card.done { border-left-color: #0b6b5b; }
  .card.done b { color: #0b6b5b; }
  .card.spike { border-left-color: #b58100; }
  .card.spike b { color: #8a6200; }
  .card.todo { border-left-color: #b42318; }
  .card.todo b { color: #b42318; }
  .card.ask { border-left-color: #4b5563; }
  .card.ask b { color: #374151; }
  .facts { margin-top: 18px; display: flex; flex-wrap: wrap; gap: 8px; }
  .pill {
    font-size: 12px; color: var(--ink-2); background: #f4f5f6;
    border: 1px solid var(--line-soft); border-radius: 999px; padding: 3px 10px;
  }
  .pill b { color: var(--ink); font-weight: 600; }

  .doc { max-width: 900px; margin: 0 auto; padding-top: 44px; }
  .doc-meta {
    display: flex; gap: 12px; font-size: 12px; color: var(--ink-3);
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    padding-bottom: 10px; border-bottom: 1px dashed var(--line);
  }
  .doc h1 { font-size: 24px; margin: 28px 0 14px; letter-spacing: -.01em; }
  .doc h2 {
    font-size: 19px; margin: 42px 0 14px; padding-bottom: 8px;
    border-bottom: 1px solid var(--line);
  }
  .doc h3 {
    font-size: 16px; margin: 30px 0 10px; padding-left: 10px;
    border-left: 3px solid var(--accent); line-height: 1.4;
  }
  .doc h4 { font-size: 14.5px; margin: 22px 0 8px; color: var(--ink-2); }
  .doc p { margin: 12px 0; }
  .doc ul, .doc ol { margin: 12px 0; padding-left: 22px; }
  .doc li { margin: 5px 0; }
  .doc li.d1 { margin-left: 18px; }
  .doc li.d2 { margin-left: 36px; }
  .doc strong { font-weight: 650; }
  .doc hr { border: 0; border-top: 1px solid var(--line); margin: 34px 0; }
  .doc blockquote {
    margin: 16px 0; padding: 10px 16px; color: var(--ink-2);
    background: var(--bg-soft); border-left: 3px solid var(--line);
  }
  .doc code {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
    font-size: 12.8px; background: var(--code-bg);
    border: 1px solid var(--line-soft); border-radius: 5px; padding: 1px 5px;
    word-break: break-word;
  }
  .doc figure.code { margin: 16px 0; }
  .doc pre {
    margin: 0; padding: 14px 16px; overflow-x: auto;
    background: var(--code-bg); border: 1px solid var(--line-soft); border-radius: 8px;
    line-height: 1.6;
  }
  .doc pre code {
    background: none; border: 0; padding: 0; font-size: 12.6px; white-space: pre;
  }
  .table-wrap { margin: 16px 0; overflow-x: auto; }
  .doc table { width: 100%; border-collapse: collapse; font-size: 13.4px; }
  .doc th, .doc td {
    border: 1px solid var(--line); padding: 8px 11px; text-align: left; vertical-align: top;
  }
  .doc th { background: #f7f8f9; font-weight: 600; white-space: nowrap; }
  .doc tbody tr:nth-child(even) { background: #fcfcfc; }
  .doc td code { font-size: 12.2px; }

  .to-top {
    position: fixed; right: 26px; bottom: 26px; z-index: 10;
    display: none; align-items: center; justify-content: center;
    width: 40px; height: 40px; border-radius: 50%;
    background: #fff; border: 1px solid var(--line); color: var(--ink-2);
    box-shadow: 0 2px 10px rgb(0 0 0 / 8%); cursor: pointer; font-size: 16px;
  }
  .to-top.show { display: flex; }

  @media (max-width: 1000px) {
    aside { display: none; }
    main { padding: 0 22px 90px; }
    .page-head { padding-top: 34px; }
  }
  @media print {
    aside, .to-top { display: none; }
    main { padding: 0; }
    .doc { page-break-before: always; }
    .doc pre, .doc table { page-break-inside: avoid; }
  }
</style>
</head>
<body>
<div class="layout">
  <aside>
    <div class="brand">agent-auto-test<small>AI 辅助 Web 端到端测试 · 设计文档</small></div>
    ${nav}
  </aside>

  <main>
    <header class="page-head">
      <h1>agent-auto-test 设计文档</h1>
      <p class="lead">
        AI 辅助的 Web 端到端测试 skill。<strong>模型只做决策，执行全部走命令，过程可审计</strong>；
        模块按 cli / core / adapters / schemas 分层，换测试栈只换适配器。
      </p>
      <div class="status">
        <div class="card done"><b>已完成</b><span>docs 00–09 · 12 个子命令 · references 6 篇 + 微软官方原文 · 测试工程 7/7 绿</span></div>
        <div class="card done"><b>已转正</b><span>Excel/Word 解析器（R1）：23 项单测通过，作为正式交付物维护</span></div>
        <div class="card todo"><b>v0.2</b><span>契约测试实现 · pytest 换栈演练 · log prune/recurring · Windows 便携包</span></div>
        <div class="card ask"><b>等你拍板</b><span>列识别从严还是从宽 · 是否在 ingest 层做机械去重</span></div>
      </div>
      <div class="facts">
        <span class="pill"><b>${docs.length}</b> 篇文档</span>
        <span class="pill"><b>${totalLines}</b> 行</span>
        <span class="pill">生成于 <b>${esc(stamp)}</b></span>
        <span class="pill">源文件：<b>docs/*.md</b></span>
        <span class="pill">单文件 · 无外链 · 可离线</span>
      </div>
    </header>
    ${docsHtml}
  </main>
</div>
<button class="to-top" id="toTop" title="回到顶部">↑</button>
<script>
  const btn = document.getElementById('toTop');
  addEventListener('scroll', () => btn.classList.toggle('show', scrollY > 600), { passive: true });
  btn.addEventListener('click', () => scrollTo({ top: 0, behavior: 'smooth' }));

  const links = [...document.querySelectorAll('.nav-sub a')];
  const targets = links.map((a) => document.querySelector(a.getAttribute('href'))).filter(Boolean);
  const spy = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      links.forEach((a) => a.classList.remove('active'));
      const hit = links.find((a) => a.getAttribute('href') === '#' + e.target.id);
      if (hit) { hit.style.background = '#eef0f1'; hit.style.color = '#1f2328'; }
    }
  }, { rootMargin: '0px 0px -75% 0px' });
  targets.forEach((t) => spy.observe(t));
</script>
</body>
</html>
`;

const checkMode = process.argv.includes('--check');
const strip = (t) => t.replace(/<span class="pill">生成于 <b>[^<]*<\/b><\/span>/, '<span class="pill">生成于 <b>·</b></span>');
if (checkMode) {
  let prev;
  try { prev = readFileSync(outPath, 'utf8'); } catch { prev = null; }
  if (prev === null) { console.error(`未找到 ${outPath}，先跑 node tools/build-doc.mjs`); process.exit(1); }
  if (strip(prev) !== strip(html)) {
    console.error('文档 HTML 已过期：md 改过但没重新生成。跑 node tools/build-doc.mjs 修正。');
    process.exit(1);
  }
  console.log(`OK：${outPath} 与 docs/*.md 同步（忽略生成时间戳）`);
  process.exit(0);
}

writeFileSync(outPath, html, 'utf8');
const kb = (statSync(outPath).size / 1024).toFixed(0);
console.log(`已生成：${outPath}`);
console.log(`  ${docs.length} 篇 / 源 ${totalLines} 行 / 输出 ${kb} KB`);
for (const d of docs) console.log(`  - ${d.file}  ${d.lines} 行  ${d.toc.length} 个二级标题`);
