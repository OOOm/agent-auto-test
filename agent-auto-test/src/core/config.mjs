/**
 * 配置：.aat/config.json + AAT_* 环境变量 + 默认值。
 *
 * 优先级：命令行参数 > 环境变量 > 配置文件 > 默认值。
 * 设计见 docs/02-CLI-CONTRACT.md 与 docs/08-IMPLEMENTATION.md。
 */
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { ensureDir, aatDir } from './paths.mjs';

export const DEFAULTS = Object.freeze({
  schemaVersion: 1,
  baseUrl: '',
  browser: { channel: 'chrome', cli: '' },
  runner: { kind: 'playwright-test', testDir: 'tests' },
  report: { kind: 'markdown', outDir: 'test-report' },
  guards: {
    maxP0: 8,
    forbidPatterns: ['waitForTimeout', 'networkidle', '.catch(() => {})'],
    redactLogs: false,
  },
});

const isObj = (v) => v && typeof v === 'object' && !Array.isArray(v);

function merge(base, extra) {
  const out = { ...base };
  for (const [k, v] of Object.entries(extra ?? {})) {
    out[k] = isObj(v) && isObj(base[k]) ? merge(base[k], v) : v;
  }
  return out;
}

export const configPath = (root) => join(aatDir(root), 'config.json');

/** 读配置；文件不存在时返回默认值，不报错（doctor 会提示"还没 init"） */
export function loadConfig(root, env = process.env) {
  let fromFile = {};
  let exists = false;
  const p = configPath(root);
  if (existsSync(p)) {
    exists = true;
    try {
      fromFile = JSON.parse(readFileSync(p, 'utf8'));
    } catch (e) {
      fromFile = {};
      fromFile.__parseError = e.message;
    }
  }
  const cfg = merge(DEFAULTS, fromFile);

  if (env.AAT_BASE_URL !== undefined) cfg.baseUrl = env.AAT_BASE_URL;
  if (env.AAT_BROWSER_CHANNEL !== undefined) cfg.browser.channel = env.AAT_BROWSER_CHANNEL;
  if (env.AAT_BROWSER_CLI !== undefined) cfg.browser.cli = env.AAT_BROWSER_CLI;
  if (env.AAT_RUNNER_KIND !== undefined) cfg.runner.kind = env.AAT_RUNNER_KIND;
  if (env.AAT_REDACT_LOGS !== undefined) cfg.guards.redactLogs = env.AAT_REDACT_LOGS !== '0';

  return { config: cfg, exists, path: p, parseError: fromFile.__parseError ?? null };
}

export function saveConfig(root, cfg) {
  ensureDir(aatDir(root));
  const p = configPath(root);
  writeFileSync(p, `${JSON.stringify(cfg, null, 2)}\n`, 'utf8');
  return p;
}
