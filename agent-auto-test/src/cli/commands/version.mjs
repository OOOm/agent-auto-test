/**
 * aat version —— 版本与"当前到底能用什么"。
 *
 * 契约见 docs/02-CLI-CONTRACT.md。这一条也被 SKILL.md 用作"命令是否就绪"的探针：
 * implemented 为空或没有你要的子命令，就走手工兜底。
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { SKILL_ROOT } from '../../core/paths.mjs';
import { implemented, PLANNED } from '../registry.mjs';

export const meta = {
  name: 'version',
  summary: '打印版本与已实现命令',
  usage: 'aat version [--json]',
};

const VERSION = (() => {
  // skill 自带 package.json（安装到 ~/.dsh/skills 或 ~/.codebuddy/skills 时父目录没有）
  for (const p of [join(SKILL_ROOT, 'package.json'), join(SKILL_ROOT, '..', 'package.json')]) {
    try {
      const v = JSON.parse(readFileSync(p, 'utf8')).version;
      if (v) return v;
    } catch { /* 试下一个 */ }
  }
  return '0.0.0';
})();

export async function run() {
  return {
    data: {
      name: 'agent-auto-test',
      version: VERSION,
      implemented: implemented(),
      planned: PLANNED,
    },
  };
}

export function render(d) {
  return [
    `${d.name} ${d.version}`,
    '',
    `已实现：${d.implemented.join(', ')}`,
    `未实现：${d.planned.join(', ')}（按 docs/06-ROADMAP.md 的 M1–M3 推进，未实现时以退出码 2 拒绝）`,
  ].join('\n');
}
