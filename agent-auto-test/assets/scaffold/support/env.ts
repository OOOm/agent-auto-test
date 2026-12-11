import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

/**
 * 极简 .env 加载：不引第三方依赖，Windows 上也不需要额外命令。
 * 规则：已存在的环境变量优先（CI 里传的不会被 .env 覆盖）。
 */
function loadDotEnv(): void {
  const file = resolve(process.cwd(), '.env');
  if (!existsSync(file)) return;
  for (const rawLine of readFileSync(file, 'utf8').split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith('#')) continue;
    const eq = line.indexOf('=');
    if (eq === -1) continue;
    const key = line.slice(0, eq).trim();
    let value = line.slice(eq + 1).trim();
    if (
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    ) {
      value = value.slice(1, -1);
    }
    if (!key || process.env[key] !== undefined) continue;
    process.env[key] = value;
  }
}

loadDotEnv();

/** 必填项：缺了直接抛错，不要用空字符串悄悄跑出一条假绿。 */
export function required(name: string): string {
  const value = process.env[name]?.trim();
  if (!value) {
    throw new Error(
      `缺少环境变量 ${name}：请复制 .env.example 为 .env 并填写，或在 CI 里注入。`,
    );
  }
  return value;
}

export const credentials = {
  get user() {
    return required('E2E_USER');
  },
  get pass() {
    return required('E2E_PASS');
  },
};

export const isDemoMode = !process.env.E2E_BASE_URL?.trim();

/** 唯一前缀：并发跑、重复跑都不会撞数据。 */
export const runTag = `RUN-${Date.now().toString(36)}`;
