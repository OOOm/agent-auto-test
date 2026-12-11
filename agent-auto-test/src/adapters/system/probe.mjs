/**
 * 系统层适配器：所有"要起子进程 / 读本机状态"的活都放这里。
 *
 * 为什么单独成一层：`core` 与 `cli` 都不该碰 `child_process`（docs/08 的依赖规则），
 * 但 doctor 要问 npm 版本、run 要取 git 提交——这类事属于"外部技术栈"，归 adapters。
 */
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

const NPM = process.platform === 'win32' ? 'npm.cmd' : 'npm';

/** npm 版本；拿不到就 null（由调用方决定算不算阻塞） */
export function npmVersion() {
  try {
    return execFileSync(NPM, ['--version'], { encoding: 'utf8', timeout: 8000, stdio: ['ignore', 'pipe', 'ignore'] }).trim();
  } catch {
    return null;
  }
}

/**
 * git 提交信息：不依赖 git 二进制（公司机器常见没装 git CLI），
 * 直接读 .git/HEAD 与 refs；拿不到就返回空。
 */
export function gitInfo(root) {
  try {
    const gitDir = join(root, '.git');
    if (!existsSync(gitDir)) return { commit: '', dirty: null };
    const head = readFileSync(join(gitDir, 'HEAD'), 'utf8').trim();
    let sha = '';
    if (head.startsWith('ref: ')) {
      const ref = head.slice(5).trim();
      const refFile = join(gitDir, ref);
      sha = existsSync(refFile) ? readFileSync(refFile, 'utf8').trim() : '';
    } else {
      sha = head;
    }
    let dirty = null;
    try {
      dirty = execFileSync('git', ['status', '--porcelain'], { cwd: root, encoding: 'utf8', timeout: 5000, stdio: ['ignore', 'pipe', 'ignore'] }).trim().length > 0;
    } catch { /* git 不在也没有工作区信息 */ }
    return { commit: sha.slice(0, 7), dirty };
  } catch {
    return { commit: '', dirty: null };
  }
}
