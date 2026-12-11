/**
 * 路径规则：所有落盘路径都从项目根算出来，日志里只记相对路径。
 *
 * 设计见 docs/08-IMPLEMENTATION.md「产物与路径」。
 */
import { resolve, relative, join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { existsSync, mkdirSync } from 'node:fs';

const here = dirname(fileURLToPath(import.meta.url));

/** skill 安装目录（agent-auto-test/） */
export const SKILL_ROOT = resolve(here, '..', '..');

/** 项目根：--cwd > process.cwd() */
export function projectRoot(cwd) {
  return resolve(cwd ?? process.cwd());
}

export const aatDir = (root) => join(root, '.aat');
export const logsDir = (root) => join(root, '.aat', 'logs');
export const factsDir = (root) => join(root, '.aat', 'facts');
export const decisionsDir = (root) => join(root, '.aat', 'decisions');
export const runsDir = (root) => join(root, '.aat', 'runs');
export const sourcesDir = (root) => join(root, '.aat', 'sources');

export function ensureDir(dir) {
  if (!existsSync(dir)) mkdirSync(dir, { recursive: true });
  return dir;
}

/** 绝对路径 → 相对项目根、正斜杠（日志与报告里统一用这个） */
export function toRel(root, p) {
  const rel = relative(root, resolve(p));
  return rel.split('\\').join('/');
}

/** 相对项目根 → 绝对（产物读取用） */
export const toAbs = (root, p) => resolve(root, p);
