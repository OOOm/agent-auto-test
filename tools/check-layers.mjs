#!/usr/bin/env node
/**
 * 分层检查：docs/08-IMPLEMENTATION.md 的依赖表能不能被机器判定。
 *
 *   node tools/check-layers.mjs [--json]
 *
 * 规则（字面执行，不猜意图）：
 *   core      → 只能 import core/ 与 node 内置；不得出现 child_process、playwright
 *   adapters  → 只能 import core/
 *   cli       → 可以 import core/、adapters/、cli/
 *   ingest    → 只能 import core/ 与自身
 *   bin       → 只能 import cli/registry、cli/render、cli/args 与 core/{errors,audit,config,paths}
 *
 * 退出码：0 合规 / 1 违规
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, resolve, dirname, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const SKILL = join(repoRoot, 'agent-auto-test');
const asJson = process.argv.includes('--json');

const ALLOW = {
  core: { prefixes: ['src/core/'], builtins: true, forbid: ['node:child_process', 'child_process', 'playwright', 'playwright-core', '@playwright/cli', '@playwright/test'] },
  adapters: { prefixes: ['src/core/', 'src/adapters/'], builtins: true, forbid: [] },
  cli: { prefixes: ['src/core/', 'src/adapters/', 'src/ingest/', 'src/cli/'], builtins: true, forbid: ['node:child_process', 'child_process', 'playwright', 'playwright-core', '@playwright/cli', '@playwright/test'] },
  ingest: { prefixes: ['src/core/', 'src/ingest/'], builtins: true, forbid: [] },
  bin: { prefixes: ['src/cli/registry.mjs', 'src/cli/render.mjs', 'src/cli/args.mjs', 'src/core/errors.mjs', 'src/core/audit.mjs', 'src/core/config.mjs', 'src/core/paths.mjs'], builtins: true, forbid: [] },
};

function walk(dir, out = []) {
  for (const name of readdirSync(dir).sort()) {
    const abs = join(dir, name);
    if (statSync(abs).isDirectory()) walk(abs, out);
    else if (name.endsWith('.mjs')) out.push(abs);
  }
  return out;
}

const layerOf = (rel) => {
  if (rel === 'bin/aat.mjs') return 'bin';
  if (rel.startsWith('src/core/')) return 'core';
  if (rel.startsWith('src/adapters/')) return 'adapters';
  if (rel.startsWith('src/cli/')) return 'cli';
  if (rel.startsWith('src/ingest/')) return 'ingest';
  return null;
};

/** 去掉注释与模板字符串，避免把"生成的代码里出现的 import"当成真依赖 */
function stripNonCode(text) {
  return text
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/^\s*\/\/.*$/gm, '')
    .replace(/`(?:\\.|[^`\\])*`/g, '``');
}

const files = [...walk(join(SKILL, 'bin')), ...walk(join(SKILL, 'src'))];
const errors = [];
let checked = 0;

for (const abs of files) {
  const rel = relative(SKILL, abs).split(sep).join('/');
  const layer = layerOf(rel);
  if (!layer) continue;
  checked += 1;
  const text = stripNonCode(readFileSync(abs, 'utf8'));

  // 硬规则 2：process.exit 只能出现在 bin（与有没有 import 无关）
  if (layer !== 'bin' && /\bprocess\.exit\s*\(/.test(text)) {
    errors.push({ file: rel, msg: `${layer} 层不允许调用 process.exit（退出码只能由 bin 收口）` });
  }

  for (const m of text.matchAll(/(?:import\s[^'"]*from\s*|import\s+|import\s*\(\s*|require\s*\(\s*|export\s[^'"]*from\s*)['"]([^'"]+)['"]/g)) {
    const spec = m[1];
    if (ALLOW[layer].forbid.includes(spec)) {
      errors.push({ file: rel, msg: `${layer} 层禁止使用 ${spec}` });
      continue;
    }
    if (!spec.startsWith('.')) continue; // node 内置或裸模块，交给 forbid 规则
    const target = relative(SKILL, resolve(dirname(abs), spec)).split(sep).join('/');
    const ok = ALLOW[layer].prefixes.some((p) => target === p || target.startsWith(p.endsWith('/') ? p : `${p}`));
    if (!ok) errors.push({ file: rel, msg: `${layer} 层不该 import ${target}（spec=${spec}）` });
  }
}

if (asJson) {
  console.log(JSON.stringify({ ok: errors.length === 0, checked, errors }, null, 2));
} else if (errors.length === 0) {
  console.log(`OK：${checked} 个模块文件，依赖方向合规`);
} else {
  console.log(`发现 ${errors.length} 处分层违规：`);
  for (const e of errors) console.log(`  - ${e.file}: ${e.msg}`);
}
process.exit(errors.length === 0 ? 0 : 1);
