/**
 * recon 集成测试：真开浏览器，对本地演示页出事实卡。默认不跑。
 *
 *   AAT_E2E=1 node --test "test/integration/*.test.mjs"
 */
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync, existsSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const AAT = join(ROOT, 'agent-auto-test/bin/aat.mjs');
const PORT = 4271;
const BASE = `http://127.0.0.1:${PORT}`;
const RUN = process.env.AAT_E2E === '1';

let server;
let dir;

before(async () => {
  if (!RUN) return;
  dir = mkdtempSync(join(tmpdir(), 'aat-e2e-'));
  server = spawn(process.execPath, [join(ROOT, 'scaffold/fixtures/app/server.mjs')], {
    env: { ...process.env, DEMO_PORT: String(PORT) }, stdio: 'ignore',
  });
  // 等端口起（最多 10s）
  for (let i = 0; i < 50; i += 1) {
    const r = spawnSync(process.execPath, ['-e', `fetch('${BASE}/index.html').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))`], { timeout: 2000 });
    if (r.status === 0) return;
    await new Promise((r2) => setTimeout(r2, 200));
  }
  throw new Error('演示页没起来');
});

after(() => {
  server?.kill();
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const run = (args) => {
  const r = spawnSync(process.execPath, [AAT, ...args], { cwd: dir, encoding: 'utf8', timeout: 60000 });
  return { code: r.status, out: r.stdout, err: r.stderr };
};

test('登录页：能出事实卡，completeness ≥ 0.8', { skip: !RUN }, () => {
  const { code, out } = run(['recon', '--url', `${BASE}/index.html`, '--json']);
  assert.equal(code, 0);
  const data = JSON.parse(out);
  assert.ok(data.completeness >= 0.8, `completeness=${data.completeness}`);
  const facts = JSON.parse(readFileSync(join(dir, '.aat/facts/index.json'), 'utf8'));
  assert.ok(facts.anchors.length >= 3);
  const user = facts.anchors.find((a) => a.name === '用户名');
  assert.ok(user, '没找到用户名字段的锚点');
  assert.match(user.locator, /getByRole\('textbox'/);
});

test('需要登录的页面：人读模式也必须是退出码 4（不只是 --json）', { skip: !RUN }, () => {
  const { code, err } = run(['recon', '--url', `${BASE}/list.html`]);
  assert.equal(code, 4);
  assert.match(err, /human\.login-required/);
});

test('需要登录的页面：硬停（退出码 4），不把登录页当目标页', { skip: !RUN }, () => {
  const { code, out } = run(['recon', '--url', `${BASE}/list.html`, '--json']);
  assert.equal(code, 4);
  const data = JSON.parse(out);
  assert.equal(data.error.code, 'human.login-required');
  assert.match(data.error.detail.requested, /list\.html/);
  assert.match(data.error.detail.landed, /index\.html/);
  assert.equal(existsSync(join(dir, '.aat/facts/list.json')), false);
});
