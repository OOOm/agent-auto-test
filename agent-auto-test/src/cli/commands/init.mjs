/**
 * aat init —— 把测试工程模板拷进项目。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：
 *   跳过已存在文件并列出；--force 才覆盖；检测到已有 playwright 配置时拒绝（提示 --merge）。
 */
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { content, usage } from '../../core/errors.mjs';
import { SKILL_ROOT, toRel } from '../../core/paths.mjs';

export const meta = {
  name: 'init',
  summary: '把 scaffold 拷进项目',
  usage: 'aat init [--dir <路径>] [--force] [--dry-run] [--json]',
};

const SCAFFOLD = join(SKILL_ROOT, 'assets', 'scaffold');

function walk(dir, base = dir, out = []) {
  for (const name of readdirSync(dir).sort()) {
    const abs = join(dir, name);
    if (statSync(abs).isDirectory()) walk(abs, base, out);
    else out.push(abs.slice(base.length + 1));
  }
  return out;
}

function hasPlaywrightConfig(dir) {
  let names = [];
  try { names = readdirSync(dir); } catch { return false; }
  return names.some((n) => /^playwright\.config\.(ts|js|mjs|cjs)$/.test(n));
}

export async function run(ctx) {
  const target = resolve(ctx.root, ctx.flags.dir ?? '.');
  const files = walk(SCAFFOLD);

  if (hasPlaywrightConfig(target)) {
    throw content(`目标目录已有测试工程（playwright.config.*）：${target}`, {
      code: 'already-initialized',
      fix: '换一个空目录，或加 --merge 手工合并（v0.1 不自动改别人的工程）',
    });
  }
  if (ctx.flags.merge) {
    throw usage('--merge 在 v0.1 还没实现', {
      code: 'merge-unsupported',
      fix: '先手动把 assets/scaffold/ 的文件合并进去；或换空目录跑 aat init',
    });
  }

  const copied = [];
  const skipped = [];
  for (const rel of files) {
    const to = join(target, rel);
    if (existsSync(to) && !ctx.flags.force) { skipped.push(rel); continue; }
    copied.push(rel);
  }

  if (!ctx.flags.dryRun) {
    mkdirSync(target, { recursive: true });
    for (const rel of copied) {
      const to = join(target, rel);
      mkdirSync(join(to, '..'), { recursive: true });
      cpSync(join(SCAFFOLD, rel), to);
    }
  }

  return {
    data: { target: toRel(ctx.root, target), copied, skipped, dryRun: Boolean(ctx.flags.dryRun) },
  };
}

export function render(d) {
  const head = d.dryRun
    ? `试运行：将拷 ${d.copied.length} 个文件到 ${d.target}`
    : `已初始化：${d.target}（拷入 ${d.copied.length} 个文件）`;
  const lines = [head];
  if (d.skipped.length) lines.push(`跳过已存在：${d.skipped.join(', ')}`);
  if (!d.dryRun && d.copied.length) lines.push('下一步：cd 进目录后 npm i，再跑 aat doctor');
  return lines.join('\n');
}
