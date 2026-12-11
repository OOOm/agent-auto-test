#!/usr/bin/env node
/**
 * skill 自检：把"文档里写了但实际不存在"这类问题在安装前拦住。
 * 纯 Node 内置模块，零依赖，Windows 上同样能跑。
 *
 *   node tools/verify-skill.mjs [--json]
 *
 * 退出码：0 通过 / 1 有 error / 2 用法错误
 */
import { existsSync, readFileSync, statSync } from 'node:fs';
import { basename, dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, '..');
const skillDir = join(repoRoot, 'agent-auto-test');
const json = process.argv.includes('--json');

const results = [];
const record = (level, code, message, fix) => results.push({ level, code, message, fix });

function readFrontmatter(text) {
  const m = /^---\r?\n([\s\S]*?)\r?\n---/.exec(text);
  if (!m) return null;
  const out = {};
  let key = null;
  for (const line of m[1].split(/\r?\n/)) {
    const kv = /^([A-Za-z_][\w-]*):\s*(.*)$/.exec(line);
    if (kv) {
      key = kv[1];
      out[key] = kv[2];
    } else if (key && line.trim()) {
      out[key] += ' ' + line.trim();
    }
  }
  return out;
}

// 1) SKILL.md 存在且 frontmatter 合法
const skillMdPath = join(skillDir, 'SKILL.md');
if (!existsSync(skillMdPath)) {
  record('error', 'skill.missing', 'agent-auto-test/SKILL.md 不存在', '确认目录结构');
} else {
  const text = readFileSync(skillMdPath, 'utf8');
  const fm = readFrontmatter(text);
  const dirName = basename(skillDir);

  if (!fm) {
    record('error', 'frontmatter.missing', 'SKILL.md 缺 YAML frontmatter', '在首行加 --- name/description ---');
  } else {
    if (fm.name !== dirName) {
      record('error', 'frontmatter.name-mismatch', `frontmatter name="${fm.name}" 与目录名 "${dirName}" 不一致`, '两者必须一致');
    }
    const desc = (fm.description ?? '').trim();
    if (desc.length < 60) {
      record('error', 'frontmatter.description-short', `description 仅 ${desc.length} 字符，触发条件写不清`, '写清适用场景与触发说法');
    } else {
      record('info', 'frontmatter.ok', `name=${fm.name}，description ${desc.length} 字符`);
    }
  }

  // 2) SKILL.md 里引用的文件必须真实存在
  const refs = new Set();
  for (const m of text.matchAll(/(?:references|assets)\/[A-Za-z0-9._\-\/]+/g)) {
    refs.add(m[0].replace(/[.。，、）)]+$/, ''));
  }
  for (const rel of [...refs].sort()) {
    const abs = join(skillDir, rel);
    const exists = existsSync(abs);
    const isDir = exists && statSync(abs).isDirectory();
    const isScaffoldDir = rel.replace(/\/$/, '') === 'assets/scaffold';
    if (!exists && !isScaffoldDir) {
      record('error', 'ref.broken', `SKILL.md 引用了不存在的 ${rel}`, '补文件或改引用');
    } else if (exists && !isDir) {
      record('info', 'ref.ok', rel);
    }
  }

  // 3) 命令入口（M0 未实现时只是 warn，不阻塞）
  if (existsSync(join(skillDir, 'bin/aat.mjs'))) {
    record('info', 'bin.ok', 'bin/aat.mjs 存在（已实现的子命令以 `aat version` 为准，其余按契约以退出码 2 拒绝）');
  } else {
    record('warn', 'bin.pending', 'bin/aat.mjs 尚未实现（M0），SKILL.md 将走"手工兜底"', '见 docs/06-ROADMAP.md');
  }
}

// 4) 脚手架必备文件
const scaffoldRequired = [
  'package.json',
  'playwright.config.ts',
  'tests/auth.setup.ts',
  'support/env.ts',
  'support/data.ts',
  'scripts/summarize.mjs',
  '.env.example',
  '.gitignore',
];
for (const rel of scaffoldRequired) {
  const abs = join(skillDir, 'assets/scaffold', rel);
  if (!existsSync(abs)) record('error', 'scaffold.missing', `assets/scaffold/${rel} 缺失`, '从 scaffold/ 重新同步');
}
if (results.every((r) => r.code !== 'scaffold.missing')) {
  record('info', 'scaffold.ok', `${scaffoldRequired.length} 个必备文件齐全`);
}

// 5) 第三方素材声明
for (const rel of ['references/vendor/playwright-cli/LICENSE', 'references/vendor/playwright-cli/NOTICE.md']) {
  if (!existsSync(join(skillDir, rel))) record('error', 'vendor.missing', `缺少 ${rel}`, '恢复收录时一并补声明');
}

// 6) 设计文档完整性
const docs = ['00-ARCHITECTURE', '01-WORKFLOW', '02-CLI-CONTRACT', '03-DATA-MODEL', '04-AUDIT-LOG', '05-ADAPTERS', '06-ROADMAP', '07-INPUTS', '08-IMPLEMENTATION', '09-USAGE'];
const missingDocs = docs.filter((d) => !existsSync(join(repoRoot, 'docs', `${d}.md`)));
if (missingDocs.length) record('error', 'docs.missing', `缺少设计文档：${missingDocs.join(', ')}`, '补 docs/');

// 6.5) 版本号：根 package.json 与 skill 自带的必须一致（安装后只带后者）
try {
  const rootV = JSON.parse(readFileSync(join(repoRoot, 'package.json'), 'utf8')).version;
  const skillV = JSON.parse(readFileSync(join(skillDir, 'package.json'), 'utf8')).version;
  if (rootV !== skillV) {
    record('error', 'version.mismatch', `版本不一致：根 ${rootV}，skill ${skillV}`, '两处改成同一版本号');
  }
} catch {
  record('error', 'version.missing', '缺少 package.json（根或 skill 内）', 'skill 目录需要有 package.json，安装后靠它报版本');
}

// 7) 禁止出现在 SKILL.md 的反模式（防止有人"顺手"把 sleep 写回指南里）
if (existsSync(skillMdPath)) {
  const text = readFileSync(skillMdPath, 'utf8');
  for (const bad of ['waitForTimeout(', 'networkidle']) {
    if (text.includes(bad) && !/禁止|不许|出现即判/.test(text)) {
      record('warn', 'skill.antipattern', `SKILL.md 出现 ${bad} 且未见禁止性说明`, '确认是作为反例出现');
    }
  }
}

const errors = results.filter((r) => r.level === 'error');
const warns = results.filter((r) => r.level === 'warn');

if (json) {
  console.log(JSON.stringify({ ok: errors.length === 0, errors: errors.length, warns: warns.length, results }, null, 2));
} else {
  for (const r of results) {
    const mark = r.level === 'error' ? '✗' : r.level === 'warn' ? '!' : '·';
    console.log(`${mark} [${r.code}] ${r.message}${r.fix ? `\n    改法：${r.fix}` : ''}`);
  }
  console.log(`\n${errors.length ? '失败' : '通过'}：${errors.length} error / ${warns.length} warn / ${results.length} 项检查`);
}

process.exit(errors.length ? 1 : 0);
