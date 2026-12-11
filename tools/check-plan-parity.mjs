/**
 * Node 版与 Python 版对同一份 plan 必须得出同样的结论：
 *   - lint 的 rule 集合（按 caseId 分组）
 *   - plan lock 的 hash
 * 任一不一致 → exit 1（防止两个实现漂移）。
 */
import { spawnSync } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const AAT = 'agent-auto-test/bin/aat.mjs';
const PY = process.platform === 'win32' ? 'python' : 'python3';

const plan = (over = {}) => ({
  schemaVersion: 1,
  feature: '对拍',
  notCovered: [{ what: 'search paging boundary permission flow validation render', reason: '对拍用' }],
  cases: [{ id: 'CASE-01', title: '可用', priority: 'P0', category: 'render',
    steps: [{ action: 'goto', value: '/' }], assert: { type: 'visible', anchorId: 'anchor-1' } }],
  ...over,
});

const withFacts = (root) => {
  mkdirSync(join(root, '.aat/facts'), { recursive: true });
  writeFileSync(join(root, '.aat/facts/index.json'), JSON.stringify({
    page: 'index', url: 'http://x/', anchors: [{ id: 'anchor-1', locator: "getByRole('button')", stability: 'high' }],
  }));
};

const CASES = {
  good: plan(),
  '缺断言': plan({ cases: [{ id: 'CASE-01', title: 't', priority: 'P0', steps: [] }] }),
  '坏 id 与优先级': plan({ cases: [{ id: 'X', title: 't', priority: 'P9', steps: [], assert: { type: 'visible', anchorId: 'anchor-1' } }] }),
  '未知锚点': plan({ cases: [{ id: 'CASE-01', title: 't', priority: 'P0', steps: [{ action: 'click', anchorId: 'anchor-9' }], assert: { type: 'visible', anchorId: 'anchor-1' } }] }),
  'P0 超限': plan({ cases: Array.from({ length: 9 }, (_, i) => ({ id: `CASE-${String(i + 1).padStart(2, '0')}`, title: 't', priority: 'P0', category: 'render', steps: [], assert: { type: 'visible', anchorId: 'anchor-1' } })) }),
  'count 缺 expected': plan({ cases: [{ id: 'CASE-01', title: 't', priority: 'P1', category: 'render', steps: [], assert: { type: 'count', anchorId: 'anchor-1' } }] }),
  "浮点边缘": { __raw: `{"schemaVersion":1,"feature":"浮点","ratio":1.0,"tiny":1e-5,"big":1e21,"neg":-0.0,
    "notCovered":[{"what":"search paging boundary permission flow validation render","reason":"对拍"}],
    "cases":[{"id":"CASE-01","title":"可用","priority":"P0","category":"render","steps":[{"action":"goto","value":"/"}],
    "assert":{"type":"visible","anchorId":"anchor-1"}}]}` },
  '浮点与中文': plan({ feature: '中文·浮点', ratio: 1.0, cases: [{ id: 'CASE-01', title: '可用', priority: 'P0', category: 'render', steps: [{ action: 'goto', value: '/' }], assert: { type: 'visible', anchorId: 'anchor-1' } }] }),
};

const runJson = (cmd, args, cwd) => {
  const r = spawnSync(cmd, args, { cwd, encoding: 'utf8', env: { ...process.env, PYTHONPATH: process.cwd() } });
  if (r.status !== 0 && !r.stdout.trim()) return { error: `exit ${r.status}: ${r.stderr.split('\n')[0]}` };
  try { return JSON.parse(r.stdout.trim().split('\n').at(-1)); } catch { return { error: `非 JSON 输出: ${r.stdout.slice(0, 80)}` }; }
};

let bad = 0;
for (const [name, p] of Object.entries(CASES)) {
  const root = mkdtempSync(join(tmpdir(), 'aat-parity-'));
  try {
    withFacts(root);
    // __raw：原样写盘，否则 JSON.stringify 会把 1.0 变成 1，浮点分支永远测不到
    writeFileSync(join(root, 'plan.json'), p.__raw ?? JSON.stringify(p));
    const node = runJson(process.execPath, [join(process.cwd(), AAT), 'plan', 'lint', '--json'], root);
    const py = runJson(PY, ['-m', 'aatpy', 'plan', 'lint', '--json'], root);
    const rules = (x) => (x.violations ?? []).map((v) => `${v.rule}@${v.caseId ?? '-'}`).sort();
    const a = JSON.stringify(rules(node)), b = JSON.stringify(rules(py));
    // 有违规时 lock 会拒绝（两版都该拒绝），只有干净清单才比 hash
    const clean = !(node.violations ?? []).length && !(py.violations ?? []).length;
    const hashA = clean ? runJson(process.execPath, [join(process.cwd(), AAT), 'plan', 'lock', '--json'], root).hash : null;
    const hashB = clean ? runJson(PY, ['-m', 'aatpy', 'plan', 'lock', '--json'], root).hash : null;
    const ok = a === b && (clean ? Boolean(hashA) && hashA === hashB : true);
    if (!ok) {
      bad += 1;
      console.error(`✖ ${name}\n  node lint: ${a}\n  py   lint: ${b}\n  node hash: ${hashA}\n  py   hash: ${hashB}`);
    } else {
      console.log(`✔ ${name}`);
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
}
if (bad) { console.error(`\n${bad} 个用例两版不一致`); process.exit(1); }
console.log('\nNode / Python 对同一份 plan 结论一致');
