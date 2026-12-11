/**
 * aat install：把 skill 装到客户端目录（离线）。
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync, existsSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const AAT = join(ROOT, 'agent-auto-test/bin/aat.mjs');
const run = (args, env = {}) => {
  const r = spawnSync(process.execPath, [AAT, ...args], { encoding: 'utf8', env: { ...process.env, ...env } });
  return { code: r.status, out: r.stdout.trim(), err: r.stderr.trim() };
};

test('install --to：装完能跑，版本号跟着走', () => {
  const dir = mkdtempSync(join(tmpdir(), 'aat-inst-'));
  try {
    const { code, out } = run(['install', '--to', dir, '--json', '--no-log']);
    assert.equal(code, 0, out);
    const { dest } = JSON.parse(out);
    assert.ok(existsSync(join(dest, 'SKILL.md')));
    assert.ok(existsSync(join(dest, 'bin/aat.mjs')));
    const expected = JSON.parse(readFileSync(join(ROOT, 'package.json'), 'utf8')).version;
    assert.equal(JSON.parse(readFileSync(join(dest, 'package.json'), 'utf8')).version, expected);

    // 装出来的副本自己能跑
    const v = spawnSync(process.execPath, [join(dest, 'bin/aat.mjs'), 'version', '--json'], { encoding: 'utf8' });
    assert.equal(JSON.parse(v.stdout).version, expected);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('install：重复装要拒绝，--force 才覆盖', () => {
  const dir = mkdtempSync(join(tmpdir(), 'aat-inst-'));
  try {
    assert.equal(run(['install', '--to', dir, '--no-log']).code, 0);
    const second = run(['install', '--to', dir, '--json', '--no-log']);
    assert.equal(second.code, 1);
    assert.match(second.err, /already-installed/);
    assert.equal(run(['install', '--to', dir, '--force', '--no-log']).code, 0);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('install --dsh：装到 $HOME/.dsh/skills', () => {
  const home = mkdtempSync(join(tmpdir(), 'aat-home-'));
  try {
    const { code, out } = run(['install', '--dsh', '--json', '--no-log'], { HOME: home });
    assert.equal(code, 0, out);
    assert.ok(existsSync(join(home, '.dsh/skills/agent-auto-test/SKILL.md')));
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('install 不给目标 → exit 2 并提示选项', () => {
  const { code, err } = run(['install', '--json', '--no-log']);
  assert.equal(code, 2);
  assert.match(err, /usage\.target-required/);
});

test('install --dry-run 不写盘', () => {
  const dir = mkdtempSync(join(tmpdir(), 'aat-inst-'));
  try {
    const { code, out } = run(['install', '--to', dir, '--dry-run', '--json', '--no-log']);
    assert.equal(code, 0);
    assert.equal(JSON.parse(out).dryRun, true);
    assert.equal(existsSync(join(dir, 'agent-auto-test')), false);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
