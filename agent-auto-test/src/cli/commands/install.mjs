/**
 * aat install —— 把 skill 装到某个客户端的 skill 目录。
 *
 * 用途：clone 仓库后 `node agent-auto-test/bin/aat.mjs install --dsh` 一条命令装好，
 * 不必手动拷目录。本项目不发布 npm（package.json private + prepublishOnly 守卫）。
 *
 * 契约见 docs/09-USAGE.md「装到哪个客户端」。
 */
import { cpSync, existsSync, rmSync } from 'node:fs';
import { homedir } from 'node:os';
import { join, resolve } from 'node:path';
import { usage, content } from '../../core/errors.mjs';
import { SKILL_ROOT } from '../../core/paths.mjs';

export const meta = {
  name: 'install',
  summary: '把 skill 装到 CodeBuddy / DSH 的 skill 目录',
  usage: 'aat install (--dsh | --codebuddy | --to <skills 目录>) [--force] [--json]',
};

const TARGETS = {
  dsh: () => join(homedir(), '.dsh', 'skills'),
  codebuddy: () => join(homedir(), '.codebuddy', 'skills'),
};

export async function run(ctx) {
  const pick = ctx.flags.dsh ? 'dsh' : ctx.flags.codebuddy ? 'codebuddy' : null;
  const root = pick ? TARGETS[pick]() : (ctx.flags.to ? resolve(ctx.root, ctx.flags.to) : null);
  if (!root) {
    throw usage('要装到哪里？', {
      code: 'target-required',
      fix: 'aat install --dsh（DeepSeek Harness）或 --codebuddy，或 --to <skills 目录>',
    });
  }

  const dest = join(root, 'agent-auto-test');
  if (existsSync(dest) && !ctx.flags.force) {
    throw content(`已存在：${dest}`, {
      code: 'already-installed',
      fix: '要覆盖加 --force；想保留旧版就直接用（版本见 aat version）',
      detail: { dest },
    });
  }

  if (ctx.flags.dryRun) {
    return { data: { dest, dryRun: true } };
  }

  if (existsSync(dest)) rmSync(dest, { recursive: true, force: true });
  cpSync(SKILL_ROOT, dest, { recursive: true });

  return {
    data: {
      dest,
      target: pick ?? 'custom',
      bin: join(dest, 'bin', 'aat.mjs'),
      restart: '重开一个会话（客户端只在启动时扫描 skill 目录）',
    },
  };
}

export function render(d) {
  if (d.dryRun) return `[dry-run] 将把 skill 装到 ${d.dest}`;
  return [
    `已安装：${d.dest}`,
    `命令行：node ${d.bin} version`,
    '',
    d.restart,
    '之后在对话里直接说需求即可，例如：用 agent-auto-test 给某页面写一套 E2E，先跑冒烟',
  ].join('\n');
}
