/**
 * 用例规范检查（静态，离线）。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：禁模式、每条 test 至少 1 个 expect、
 * P0 必须带 @smoke、test.skip 必须带原因、.auth/ 必须被 gitignore、生成物被手改要红。
 */
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { createHash } from 'node:crypto';

const sha = (s) => `sha256:${createHash('sha256').update(s).digest('hex')}`;

function walk(dir, out = []) {
  if (!existsSync(dir)) return out;
  for (const name of readdirSync(dir).sort()) {
    const abs = join(dir, name);
    if (statSync(abs).isDirectory()) walk(abs, out);
    else if (/\.(spec|setup|test)\.ts$/.test(name)) out.push(abs);
  }
  return out;
}

/** 粗略切出每个 test(...) 块（够用：本项目的 spec 由 gen 生成，结构固定） */
function testBlocks(text) {
  const blocks = [];
  const re = /test(?:\.skip|\.only)?\(\s*(['"`])([\s\S]*?)\1\s*,/g;
  let m;
  while ((m = re.exec(text))) {
    const start = m.index;
    const next = text.indexOf('\ntest', start + 1);
    const end = next > -1 ? next : text.length;
    blocks.push({ title: m[2], body: text.slice(start, end), index: start });
  }
  return blocks;
}

/**
 * @returns {{rule:string, file:string, message:string, fixHint:string}[]}
 */
export function verify({ root, plan, config, genManifest } = {}) {
  const violations = [];
  const push = (rule, file, message, fixHint) => violations.push({ rule, file, message, fixHint });
  const forbid = config?.guards?.forbidPatterns ?? ['waitForTimeout', 'networkidle'];

  // 1. 禁模式 + 断言数 + 标签 + skip 原因
  const files = [...walk(join(root, 'tests')), ...walk(join(root, 'support'))];
  let testCount = 0;
  for (const abs of files) {
    const rel = abs.slice(root.length + 1).split('\\').join('/');
    const text = readFileSync(abs, 'utf8');
    for (const p of forbid) {
      if (text.includes(p)) push('guard.forbidden', rel, `出现了禁用的写法：${p}`, '用 Web-first 断言代替固定等待/网络空闲');
    }
    for (const b of testBlocks(text)) {
      testCount += 1;
      if (!/expect\s*\(/.test(b.body)) push('test.no-expect', rel, `用例「${b.title}」没有断言`, '没有断言的用例不算用例；删掉或补断言');
    }
    for (const m of text.matchAll(/test\.skip\(\s*(['"`])([\s\S]*?)\1/g)) {
      if (!/\/\/|原因|reason|TODO/i.test(m[0])) push('test.skip-reason', rel, `test.skip「${m[2]}」没写原因`, '写清为什么跳过：依赖谁、什么时候恢复');
    }
  }

  // 2. P0 必须带 @smoke（按 plan 判）
  if (plan) {
    const generated = files.find((f) => f.includes('.spec.ts'));
    const text = generated ? readFileSync(generated, 'utf8') : '';
    for (const c of plan.cases ?? []) {
      if (c.priority !== 'P0') continue;
      const hasTag = (c.tags ?? []).includes('@smoke');
      const inSpec = text.includes(`'${c.id} `);
      if (!hasTag && inSpec) {
        push('smoke.missing-tag', generated.slice(root.length + 1), `P0 用例 ${c.id} 没有 @smoke 标签`, '在 plan 里加 tags: ["@smoke"]，再 aat gen');
      }
    }
  }

  // 3. .auth/ 必须在 .gitignore 里
  const gi = join(root, '.gitignore');
  if (existsSync(gi)) {
    const text = readFileSync(gi, 'utf8');
    if (!/\.auth\/?/.test(text)) push('gitignore.auth', '.gitignore', '.auth/ 没被忽略（登录态会被提交）', '在 .gitignore 加 .auth/');
  } else if (existsSync(join(root, '.auth'))) {
    push('gitignore.missing', '.gitignore', '有 .auth/ 但没有 .gitignore', '加 .gitignore 并写入 .auth/');
  }

  // 4. 生成物被手改
  if (genManifest?.files) {
    for (const f of genManifest.files) {
      const abs = join(root, f.path);
      if (!existsSync(abs)) { push('gen.missing', f.path, '生成物不见了', '重新跑 aat gen'); continue; }
      const now = sha(readFileSync(abs, 'utf8'));
      if (now !== f.sha256) {
        push('gen.hand-edited', f.path, '生成物被手改过（sha256 与 gen 记录不一致）', '改 plan 后重跑 aat gen；不要手改生成物');
      }
    }
  }

  return { violations, stats: { files: files.length, tests: testCount } };
}
