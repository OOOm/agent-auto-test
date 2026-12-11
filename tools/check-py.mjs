/**
 * Python 版的离线检查：语法编译 + unittest。
 * 没有 Python 的环境直接跳过（Node 版 CI 不该因为缺 python 挂掉）。
 */
import { spawnSync } from 'node:child_process';

const python = process.platform === 'win32' ? 'python' : 'python3';
const probe = spawnSync(python, ['--version'], { encoding: 'utf8' });
if (probe.status !== 0) {
  console.log('跳过：本机没有 python3，Python 版检查未运行');
  process.exit(0);
}
const ver = (probe.stdout || probe.stderr).trim();
const m = /Python (\d+)\.(\d+)/.exec(ver);
if (!m || Number(m[1]) < 3 || (Number(m[1]) === 3 && Number(m[2]) < 10)) {
  console.log(`跳过：需要 Python 3.10+，本机是 ${ver}（新版会在 3.10 以下直接拒绝运行）`);
  process.exit(0);
}
console.log(`${python} ${ver}`);

const steps = [
  ['语法编译', ['-m', 'compileall', '-q', 'aatpy']],
  ['unittest', ['-m', 'unittest', 'discover', '-s', 'tests-py']],
];
// 两版一致性：同一份 plan 必须得出同样的 lint 结论与 lock hash
steps.push(['node/python 对拍', null]);
for (const [name, args] of steps) {
  const r = args
    ? spawnSync(python, args, { encoding: 'utf8' })
    : spawnSync(process.execPath, ['tools/check-plan-parity.mjs'], { encoding: 'utf8' });
  if (r.status !== 0) {
    console.error(`✖ ${name} 失败\n${r.stdout}\n${r.stderr}`);
    process.exit(1);
  }
  console.log(`✔ ${name}`);
}
