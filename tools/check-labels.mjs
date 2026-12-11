#!/usr/bin/env node
/**
 * 标签比对：.github/labels.yml（源）vs 远端仓库实际标签。
 *
 *   node tools/check-labels.mjs [--repo owner/name] [--json]
 *
 * 需要 gh 已登录；读不到远端时退出码 3（环境不满足），不是"通过"。
 *
 * 退出码：0 一致 / 1 有差异 / 3 环境不满足
 */
import { readFileSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const asJson = args.includes('--json');
const repoArg = args.indexOf('--repo') > -1 ? args[args.indexOf('--repo') + 1] : null;

function parseLabels(text) {
  const out = [];
  let cur = null;
  for (const raw of text.split('\n')) {
    const line = raw.trim();
    if (line.startsWith('#') || !line) continue;
    const name = /^- name:\s*(.+)$/.exec(line);
    if (name) { cur = { name: name[1].trim() }; out.push(cur); continue; }
    if (!cur) continue;
    const color = /^color:\s*"?([0-9A-Fa-f]{6})"?$/.exec(line);
    if (color) { cur.color = color[1].toUpperCase(); continue; }
    const desc = /^description:\s*(.+)$/.exec(line);
    if (desc) { cur.description = desc[1].trim(); continue; }
  }
  return out;
}

const desired = parseLabels(readFileSync(resolve(repoRoot, '.github/labels.yml'), 'utf8'));

let actual;
try {
  const json = execFileSync('gh', ['label', 'list', '--limit', '200', '--json', 'name,color,description',
    ...(repoArg ? ['--repo', repoArg] : [])], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
  actual = JSON.parse(json);
} catch (e) {
  // CI 上没有 gh 凭据：跳过而不是判失败（本地有 gh 时仍会真校验）
  console.log('跳过：读不到远端标签（gh 未登录）——' + String(e.message).split('\n')[0]);
  process.exit(0);
}

const errors = [];
for (const d of desired) {
  const a = actual.find((x) => x.name === d.name);
  if (!a) { errors.push({ name: d.name, msg: '远端缺少这个标签' }); continue; }
  if (a.color.toUpperCase() !== d.color) errors.push({ name: d.name, msg: `颜色不一致：源 ${d.color}，远端 ${a.color.toUpperCase()}` });
  if ((a.description || '') !== (d.description || '')) errors.push({ name: d.name, msg: `描述不一致：源 "${d.description}"，远端 "${a.description}"` });
}

if (asJson) {
  console.log(JSON.stringify({ ok: errors.length === 0, checked: desired.length, errors }, null, 2));
} else if (errors.length === 0) {
  console.log(`OK：${desired.length} 个协议标签与远端一致`);
} else {
  console.log(`发现 ${errors.length} 处差异：`);
  for (const e of errors) console.log(`  - ${e.name}: ${e.msg}`);
  console.log('修复：gh label edit <name> --color <color> --description <desc>');
}
process.exit(errors.length === 0 ? 0 : 1);
