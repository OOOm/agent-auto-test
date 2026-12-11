#!/usr/bin/env node
/**
 * 文档自检：把"文档说的一致"变成一条命令。
 *
 *   node tools/check-docs.mjs [--json]
 *
 * 检查四件事（都不需要网络）：
 *   1. docs/NN-*.md 编号从 00 起连续，且首行标题的编号与文件名一致
 *   2. 文档之间的相对链接都指向真实文件
 *   3. 已知的过时说法已经改掉（"六个阶段"、"npm i playwright-cli" 等）
 *   4. 同一个事实在不同文件里口径一致（ingest 是否转正）
 *
 * 退出码：0 通过 / 1 有问题
 */
import { readdirSync, readFileSync, existsSync } from 'node:fs';
import { join, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const docsDir = join(repoRoot, 'docs');
const asJson = process.argv.includes('--json');

const errors = [];
const checked = { files: 0, links: 0 };

const rel = (p) => p.replace(`${repoRoot}/`, '');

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

// ---- 2. 相对链接 ----
for (const f of files) {
  const text = readFileSync(join(docsDir, f), 'utf8');
  for (const m of text.matchAll(/\]\(([^)\s]+)\)/g)) {
    const target = m[1];
    if (/^(https?:|mailto:|#)/.test(target)) continue;
    const [pathPart] = target.split('#');
    if (!pathPart) continue;
    checked.links += 1;
    const abs = resolve(docsDir, pathPart);
    if (!existsSync(abs)) errors.push({ file: `docs/${f}`, msg: `链接指向不存在的文件：${target}` });
  }
}

// ---- 3. 过时说法 ----
const scanFiles = [
  ...files.map((f) => `docs/${f}`),
  'README.md',
  'SUMMARY.md',
];
const STALE = [
  { re: /六个阶段/, why: '工作流是八个阶段（docs/01）' },
  { re: /npm (?:i|install|install -D|i -D)\s+playwright-cli(?![@\w-])/, why: 'install 应写 @playwright/cli' },
  { re: /不计入交付/, why: 'ingest 已转正为正式交付物（R1）' },
  { re: /自检 0 error \/ 0 warn/, why: '改为可执行检查：node tools/check-docs.mjs' },
];
for (const f of scanFiles) {
  const abs = join(repoRoot, f);
  if (!existsSync(abs)) { errors.push({ file: f, msg: '文件不存在' }); continue; }
  const text = readFileSync(abs, 'utf8');
  for (const { re, why } of STALE) {
    const hit = text.split('\n').findIndex((line) => re.test(line));
    if (hit >= 0) errors.push({ file: f, msg: `过时说法（第 ${hit + 1} 行）：${why}` });
  }
}

// ---- 4. 口径一致：ingest 是正式交付物 ----
const CONSISTENT = ['README.md', 'SUMMARY.md', 'docs/02-CLI-CONTRACT.md', 'docs/06-ROADMAP.md'];
for (const f of CONSISTENT) {
  const text = readFileSync(join(repoRoot, f), 'utf8');
  if (!/已实现|已转正|转正/.test(text)) {
    errors.push({ file: f, msg: '没有写明 ingest 已实现/转正（与其他文件口径不一致）' });
  }
}

// ---- 报告 ----
if (asJson) {
  console.log(JSON.stringify({ ok: errors.length === 0, checked, errors }, null, 2));
} else if (errors.length === 0) {
  console.log(`OK：${checked.files} 篇文档 · ${checked.links} 条链接 · 0 问题`);
} else {
  console.log(`发现 ${errors.length} 个问题：`);
  for (const e of errors) console.log(`  - ${e.file}: ${e.msg}`);
}
process.exit(errors.length === 0 ? 0 : 1);
