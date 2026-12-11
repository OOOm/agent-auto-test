/**
 * 命令注册表：一个命令一个模块，模块导出 { meta, run }。
 *
 * `implemented` 由这里算出来，不再手写常量（docs/08 的 R7）。
 * 未实现的命令保留在 PLANNED 里：运行后明确 exit 2 并说明，绝不假装成功。
 */
import { usage } from '../core/errors.mjs';

const MODULES = {
  version: () => import('./commands/version.mjs'),
  install: () => import('./commands/install.mjs'),
  doctor: () => import('./commands/doctor.mjs'),
  init: () => import('./commands/init.mjs'),
  log: () => import('./commands/log.mjs'),
  ingest: () => import('./commands/ingest.mjs'),
  recon: () => import('./commands/recon.mjs'),
  decide: () => import('./commands/decide.mjs'),
  plan: () => import('./commands/plan.mjs'),
  gen: () => import('./commands/gen.mjs'),
  verify: () => import('./commands/verify.mjs'),
  run: () => import('./commands/run.mjs'),
  triage: () => import('./commands/triage.mjs'),
  report: () => import('./commands/report.mjs'),
  replay: () => import('./commands/replay.mjs'),
};

/** 已规划、尚未实现（顺序即 docs/02 的命令清单顺序） */
export const PLANNED = [];

export const implemented = () => Object.keys(MODULES).sort();
export const isPlanned = (name) => PLANNED.includes(name);

export async function load(name) {
  if (!(name in MODULES)) {
    if (isPlanned(name)) {
      throw usage(`子命令 ${name} 尚未实现（当前可用：${implemented().join(', ')}）`, {
        code: 'not-implemented',
        fix: `见 docs/06-ROADMAP.md 的 M1–M3，或在 SKILL.md 末尾按「手工兜底」执行并声明"这不是命令产物"`,
        detail: { command: name, implemented: implemented(), planned: PLANNED },
      });
    }
    throw usage(`未知子命令：${name}`, {
      code: 'unknown-command',
      fix: `可用命令：${implemented().join(', ')}；完整规划见 docs/02-CLI-CONTRACT.md`,
      detail: { command: name, implemented: implemented() },
    });
  }
  return MODULES[name]();
}
