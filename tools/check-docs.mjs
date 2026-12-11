#!/usr/bin/env node
/**
 * 文档自检：把"文档说的一致"变成一条命令。
 *
 *   node tools/check-docs.mjs [--json]
 *
 * 检查五件事（都不需要网络）：
 *   1. docs/NN-*.md 编号从 00 起连续，且首行标题的编号与文件名一致
 *   2. 文档里的相对链接（markdown 链接 + 反引号里的 `NN-NAME.md`）都指向真实文件
 *   3. 已知的过时说法已经改掉（"六个阶段"、"npm i playwright-cli"、"不计入交付" 等），
 *      扫描面含 docs/、README、SUMMARY、SKILL.md、references/**、DELIVERY-PROFILE，以及生成的 HTML
 *   4. 同一个事实在不同文件里口径一致（ingest 已转正）
 *   5. 生成的 HTML 与 md 同步（调用 build-doc --check）
 *
 * 退出码：0 通过 / 1 有问题
 */
import { readdirSync, readFileSync, existsSync } from 'node:fs';
import { join, resolve, dirname, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const docsDir = join(repoRoot, 'docs');
const asJson = process.argv.includes('--json');

const errors = [];
const checked = { files: 0, links: 0, refs: 0, scanned: 0 };

/** 逐段比对大小写的存在性判断（macOS 不敏感、Linux 敏感，必须统一成精确匹配） */
function existsExact(abs) {
  const parts = relative(repoRoot, abs).split(sep).filter(Boolean);
  let cur = repoRoot;
  for (const part of parts) {
    let names;
    try { names = readdirSync(cur); } catch { return false; }
    if (!names.includes(part)) return false;
    cur = join(cur, part);
  }
  return true;
}

const rel = (p) => p.split('\\').join('/').replace(`${repoRoot}/`, '');

// ---- 1. 编号与标题 ----
const files = readdirSync(docsDir).filter((f) => f.endsWith('.md')).sort();
const numbers = [];
for (const f of files) {
  const m = /^(\d{2})-[A-Za-z0-9-]+\.md$/.exec(f);
  if (!m) { errors.push({ file: `docs/${f}`, msg: '文件名不符合 NN-NAME.md' }); continue; }
  numbers.push(Number(m[1]));
  const first = readFileSync(join(docsDir, f), 'utf8').split('\n')[0].trim();
  const hm = /^#\s+(\d{2})\s*·/.exec(first);
  if (!hm) errors.push({ file: `docs/${f}`, msg: `首行不是 "# NN · 标题"：${first.slice(0, 40)}` });
  else if (hm[1] !== m[1]) errors.push({ file: `docs/${f}`, msg: `标题编号 ${hm[1]} 与文件名 ${m[1]} 不一致` });
  checked.files += 1;
}
numbers.sort((a, b) => a - b);
numbers.forEach((n, i) => {
  if (n !== i) errors.push({ file: 'docs/', msg: `编号不连续：期望 ${String(i).padStart(2, '0')}，实际 ${String(n).padStart(2, '0')}` });
});

// ---- 2. 链接与纯文本引用 ----
const RUNTIME_ARTIFACTS = new Set(['summary.md']);   // aat report 的产物，不是仓库文档

function collectMdBasenames(dir, out = new Set()) {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    if (e.name.startsWith('.') || e.name === 'node_modules' || e.name === 'missions') continue;
    const abs = join(dir, e.name);
    if (e.isDirectory()) collectMdBasenames(abs, out);
    else if (e.name.endsWith('.md')) out.add(e.name);
  }
  return out;
}
const MD_BASENAMES = collectMdBasenames(repoRoot);
for (const f of files) {
  const text = readFileSync(join(docsDir, f), 'utf8');
  // markdown 链接
  for (const m of text.matchAll(/\]\(([^)\s]+)\)/g)) {
    const target = m[1];
    if (/^(https?:|mailto:|#)/.test(target)) continue;
    const [pathPart] = target.split('#');
    if (!pathPart) continue;
    checked.links += 1;
    if (!existsExact(resolve(docsDir, pathPart))) {
      errors.push({ file: `docs/${f}`, msg: `链接指向不存在的文件：${target}` });
    }
  }
  // 反引号里引用的**文档**文件名（"见 `04-AUDIT-LOG.md`" 这种）。
  // 只看 .md：plan.json / cases.json 这类是运行时产物，不是文档。
  // 用「仓库里实际存在的 .md 文件名集合」判断，大小写敏感——否则 macOS 的大小写不敏感
  // 文件系统会让 CI（Linux）与本地结论不一致。
  for (const m of text.matchAll(/`([A-Za-z0-9._-]+\.md)`/g)) {
    const name = m[1];
    checked.refs += 1;
    if (!MD_BASENAMES.has(name) && !RUNTIME_ARTIFACTS.has(name)) {
      errors.push({ file: `docs/${f}`, msg: `正文引用了不存在的文档：${name}` });
    }
  }
}

// ---- 3. 过时说法（扫描面比文档更广）----
function walkMd(dir, out = []) {
  for (const name of readdirSync(dir, { withFileTypes: true })) {
    if (name.name.startsWith('.') || name.name === 'node_modules') continue;
    const abs = join(dir, name.name);
    if (name.isDirectory()) walkMd(abs, out);
    else if (/\.(md|html)$/.test(name.name)) out.push(abs);
  }
  return out;
}
const scanFiles = [
  ...files.map((f) => join(docsDir, f)),
  ...walkMd(join(repoRoot, 'agent-auto-test')).filter((p) => !relative(repoRoot, p).split(sep).includes('vendor')),
  ...walkMd(join(repoRoot, '.github')),
  join(repoRoot, 'README.md'),
  join(repoRoot, 'SUMMARY.md'),
  join(repoRoot, 'DELIVERY-PROFILE.md'),
  join(repoRoot, 'docs/agent-auto-test-设计文档.html'),
].filter((p) => existsSync(p));

const STALE = [
  { re: /六个阶段/, why: '工作流是八个阶段（docs/01）' },
  { re: /npm (?:i|install|add)(?:\s+-{1,2}[\w-]+)*\s+playwright-cli(?![@\w-])/, why: 'install 应写 @playwright/cli' },
  { re: /不计入交付/, why: 'ingest 已转正为正式交付物（R1）' },
  { re: /自检 0 error \/ 0 warn/, why: '改为可执行检查：node tools/check-docs.mjs' },
  { re: /脱敏（硬规则）|脱敏硬规则/, why: 'DECISION-003：默认不脱敏，--redact 可选' },
];
for (const abs of scanFiles) {
  const text = readFileSync(abs, 'utf8');
  checked.scanned += 1;
  for (const { re, why } of STALE) {
    const line = text.split('\n').findIndex((l) => re.test(l));
    if (line >= 0) errors.push({ file: rel(abs), msg: `过时说法（第 ${line + 1} 行）：${why}` });
  }
}

// ---- 4. 口径一致：ingest 是正式交付物 ----
const CONSISTENT = ['README.md', 'SUMMARY.md', 'docs/02-CLI-CONTRACT.md', 'docs/06-ROADMAP.md'];
for (const f of CONSISTENT) {
  const abs = join(repoRoot, f);
  const text = readFileSync(abs, 'utf8');
  if (!/已实现|已转正|转正/.test(text)) {
    errors.push({ file: f, msg: '没有写明 ingest 已实现/转正（与其他文件口径不一致）' });
  }
  if (/试验品|随时可能删除|可能扔/.test(text)) {
    errors.push({ file: f, msg: '仍把 ingest 称作试验品（与"已转正"冲突）' });
  }
}

// ---- 5. 生成的 HTML 是否与 md 同步（HTML 是构建产物，不入库；存在时必须是最新的）----
const htmlPath = join(docsDir, 'agent-auto-test-设计文档.html');
if (existsSync(htmlPath)) {
  try {
    execFileSync(process.execPath, [join(repoRoot, 'tools/build-doc.mjs'), '--check'], { stdio: 'pipe' });
  } catch (e) {
    const msg = `${e.stderr?.toString?.() ?? ''}${e.stdout?.toString?.() ?? ''}`.trim().split('\n').slice(-2).join(' ');
    errors.push({ file: 'docs/agent-auto-test-设计文档.html', msg: `与 md 不同步：${msg}` });
  }
}

// ---- 报告 ----
if (asJson) {
  console.log(JSON.stringify({ ok: errors.length === 0, checked, errors }, null, 2));
} else if (errors.length === 0) {
  console.log(`OK：${checked.files} 篇文档 · ${checked.links} 条链接 · ${checked.refs} 处正文引用 · 扫描 ${checked.scanned} 个文件 · 0 问题`);
} else {
  console.log(`发现 ${errors.length} 个问题：`);
  for (const e of errors) console.log(`  - ${e.file}: ${e.msg}`);
}
process.exit(errors.length === 0 ? 0 : 1);
