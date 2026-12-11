#!/usr/bin/env node
/**
 * 脚手架同步检查：scaffold/（源）与 agent-auto-test/assets/scaffold/（aat init 的模板）必须一致。
 *
 *   node tools/check-scaffold-sync.mjs [--json]
 *
 * 两份工程靠人工同步，不同步的后果是：本地跑通 7/7，用户 init 出来的却少个文件。
 * 忽略：package-lock.json（生成物）、node_modules、test-results、.aat、.auth、.env、日志。
 *
 * 退出码：0 一致 / 1 有差异
 */
import { readdirSync, readFileSync, existsSync, statSync } from 'node:fs';
import { join, resolve, dirname, relative } from 'node:path';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const SRC = join(repoRoot, 'scaffold');
const DST = join(repoRoot, 'agent-auto-test/assets/scaffold');
const asJson = process.argv.includes('--json');

const IGNORE = new Set(['node_modules', 'test-results', 'test-report', 'playwright-report', '.aat', '.auth', '.git']);
// package-lock.json 不比对：模板不带锁，init 之后由用户的 `npm i` 生成自己的锁。
// .DS_Store 是 macOS 的目录元数据，不比对（否则本地一打开 Finder 就误报）。
const IGNORE_FILES = [/^package-lock\.json$/, /^\.env$/, /\.log$/, /^\.DS_Store$/];

function walk(root, base = root, out = new Map()) {
  for (const name of readdirSync(root).sort()) {
    if (IGNORE.has(name)) continue;
    const abs = join(root, name);
    const relPath = relative(base, abs).split('\\').join('/');
    if (statSync(abs).isDirectory()) walk(abs, base, out);
    else if (!IGNORE_FILES.some((re) => re.test(name))) {
      out.set(relPath, createHash('sha256').update(readFileSync(abs)).digest('hex'));
    }
  }
  return out;
}

const errors = [];
if (!existsSync(SRC)) errors.push({ file: 'scaffold/', msg: '源目录不存在' });
if (!existsSync(DST)) errors.push({ file: 'agent-auto-test/assets/scaffold/', msg: '模板目录不存在' });

let counts = { src: 0, dst: 0 };
if (errors.length === 0) {
  const a = walk(SRC);
  const b = walk(DST);
  counts = { src: a.size, dst: b.size };
  for (const [p, hash] of a) {
    if (!b.has(p)) errors.push({ file: `agent-auto-test/assets/scaffold/${p}`, msg: '模板里缺这个文件（源里有）' });
    else if (b.get(p) !== hash) errors.push({ file: p, msg: '内容不一致：请同步两份脚手架' });
  }
  for (const p of b.keys()) {
    if (!a.has(p)) errors.push({ file: `scaffold/${p}`, msg: '只在模板里存在（源里没有）' });
  }
}

if (asJson) {
  console.log(JSON.stringify({ ok: errors.length === 0, counts, errors }, null, 2));
} else if (errors.length === 0) {
  console.log(`OK：scaffold/ 与 assets/scaffold/ 一致（各 ${counts.src} 个文件；package-lock.json 不比对）`);
} else {
  console.log(`发现 ${errors.length} 处差异：`);
  for (const e of errors) console.log(`  - ${e.file}: ${e.msg}`);
}
process.exit(errors.length === 0 ? 0 : 1);
