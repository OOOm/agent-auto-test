#!/usr/bin/env node
/**
 * 把 playwright 的 results.json 压成一份人能读的 summary.md。
 * 目的：让"这一轮测了什么、挂了哪些、哪些没测"变成一段确定的文字，
 * 而不是每次由模型现编。
 *
 * 用法：npx playwright test && node scripts/summarize.mjs
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';

const resultsPath = resolve('test-report/results.json');
const outPath = resolve('test-report/summary.md');

if (!existsSync(resultsPath)) {
  console.error(`找不到 ${resultsPath}：先跑一次 npx playwright test。`);
  process.exit(1);
}

const report = JSON.parse(readFileSync(resultsPath, 'utf8'));

const rows = [];

function walk(suite, trail = []) {
  const path = [...trail, suite.title].filter(Boolean);
  for (const spec of suite.specs ?? []) {
    const test = spec.tests?.[0];
    const results = test?.results ?? [];
    const last = results[results.length - 1];
    const status = last?.status ?? 'unknown';
    const error = last?.errors?.[0]?.message ?? '';
    rows.push({
      title: spec.title,
      file: spec.file,
      line: spec.line,
      status,
      retries: Math.max(0, results.length - 1),
      error: String(error).split('\n')[0].slice(0, 160),
      tags: spec.tags ?? [],
      group: path.join(' › '),
    });
  }
  for (const child of suite.suites ?? []) walk(child, path);
}

for (const suite of report.suites ?? []) walk(suite);

const count = (s) => rows.filter((r) => r.status === s).length;
const total = rows.length;
const passed = count('passed');
const failed = count('failed');
const timedOut = count('timedOut');
const skipped = count('skipped');
const flaky = rows.filter((r) => r.status === 'passed' && r.retries > 0).length;

const now = new Date();
const stamp = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(
  now.getDate(),
).padStart(2, '0')} ${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;

const lines = [];
lines.push('# 测试执行摘要');
lines.push('');
lines.push(`- 生成时间：${stamp}`);
lines.push(`- 目标地址：${process.env.E2E_BASE_URL || '（本地演示页）'}`);
lines.push('');
lines.push('| 指标 | 数量 |');
lines.push('|---|---|');
lines.push(`| 用例总数 | ${total} |`);
lines.push(`| 通过 | ${passed} |`);
lines.push(`| 失败 | ${failed + timedOut} |`);
lines.push(`| 跳过 | ${skipped} |`);
lines.push(`| 重试后通过（抖动嫌疑） | ${flaky} |`);
lines.push('');

const broken = rows.filter((r) => r.status === 'failed' || r.status === 'timedOut');
lines.push('## 失败清单');
lines.push('');
if (!broken.length) {
  lines.push('无。');
} else {
  lines.push('| 用例 | 文件:行 | 报错首行 |');
  lines.push('|---|---|---|');
  for (const r of broken) {
    lines.push(`| ${r.title} | ${r.file}:${r.line} | ${r.error.replace(/\|/g, '\\|')} |`);
  }
}
lines.push('');

const skippedRows = rows.filter((r) => r.status === 'skipped');
if (skippedRows.length) {
  lines.push('## 被跳过 / 未执行的用例');
  lines.push('');
  lines.push(...skippedRows.map((r) => `- ${r.group ? r.group + ' › ' : ''}${r.title}`));
  lines.push('');
}

lines.push('## 明细');
lines.push('');
lines.push('| 结果 | 用例 | 分组 |');
lines.push('|---|---|---|');
for (const r of rows) {
  const mark = r.status === 'passed' ? (r.retries > 0 ? '⚠️ 重试通过' : '✅') : r.status === 'skipped' ? '⏭️' : '❌';
  lines.push(`| ${mark} | ${r.title} | ${r.group} |`);
}
lines.push('');
lines.push('> 未覆盖项要由写测试的人补在这份文件末尾：这一轮**没测什么**，比测了什么更重要。');
lines.push('');

mkdirSync(dirname(outPath), { recursive: true });
writeFileSync(outPath, lines.join('\n'), 'utf8');

console.log(lines.slice(0, 16).join('\n'));
console.log(`\n完整摘要：${outPath}`);
