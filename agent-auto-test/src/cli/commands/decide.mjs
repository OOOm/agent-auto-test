/**
 * aat decide —— 模型唯一的写入口。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：
 *   必填齐全、引用可解析（anchorId 在 facts 里、caseId 在 plan 里、evidence 文件真实存在）、
 *   rationale ≥ 20 字符。通过则写 .aat/decisions/<kind>-<id>.json 并返回 inputsHash。
 */
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { content, usage } from '../../core/errors.mjs';
import { decisionsDir, ensureDir, factsDir, logsDir, toRel } from '../../core/paths.mjs';
import { sha256 } from '../../core/audit.mjs';
import { validate, loadSchema } from '../../core/validate.mjs';

export const meta = {
  name: 'decide',
  summary: '落一条决策（唯一写入口）',
  usage: 'aat decide --kind <scope|case|triage|patch|stop> --file <json> [--json]',
};

const KINDS = ['scope', 'case', 'triage', 'patch', 'stop'];
const MIN_RATIONALE = 20;

function readJson(file) {
  if (!existsSync(file)) throw usage(`找不到决策文件：${file}`, { code: 'bad-path', fix: '用 --file 指向一个 JSON 文件' });
  try {
    return JSON.parse(readFileSync(file, 'utf8'));
  } catch (e) {
    throw usage(`决策文件不是合法 JSON：${e.message}`, { code: 'bad-json', fix: '检查引号与逗号' });
  }
}

function knownAnchors(root) {
  const dir = factsDir(root);
  if (!existsSync(dir)) return null;
  const ids = new Set();
  for (const f of readdirSync(dir).filter((x) => x.endsWith('.json'))) {
    try {
      const doc = JSON.parse(readFileSync(join(dir, f), 'utf8'));
      for (const a of doc.anchors ?? []) ids.add(a.id);
    } catch { /* 坏文件交给 recon 抱怨 */ }
  }
  return ids;
}

function planCaseIds(root) {
  const file = join(root, 'plan.json');
  if (!existsSync(file)) return null;
  try {
    const doc = JSON.parse(readFileSync(file, 'utf8'));
    return new Set((doc.cases ?? []).map((c) => c.id));
  } catch {
    return null;
  }
}

const collectRefs = (obj, key, out = []) => {
  if (!obj || typeof obj !== 'object') return out;
  if (Array.isArray(obj)) { obj.forEach((v) => collectRefs(v, key, out)); return out; }
  for (const [k, v] of Object.entries(obj)) {
    if (k === key && typeof v === 'string') out.push(v);
    else collectRefs(v, key, out);
  }
  return out;
};

export async function run(ctx) {
  const kind = ctx.flags.kind;
  if (!KINDS.includes(kind)) {
    throw usage(`--kind 必须是 ${KINDS.join(' | ')} 之一`, {
      code: 'bad-kind',
      fix: `aat decide --kind case --file decision.json`,
    });
  }
  const file = ctx.flags.file;
  if (!file) throw usage('缺 --file', { code: 'missing-arg', fix: 'aat decide --kind <k> --file decision.json' });

  const payload = readJson(resolve(ctx.root, file));
  const rationale = String(payload.rationale ?? '').trim();
  if (rationale.length < MIN_RATIONALE) {
    throw usage(`rationale 太短（${rationale.length} 字符，至少 ${MIN_RATIONALE}）`, {
      code: 'rationale-too-short',
      fix: '写清"看到了什么、为什么这么判断"，例如「接口返回 200 但 data=null，手工复现同样失败」',
      detail: { rationale },
    });
  }

  const evidence = Array.isArray(payload.evidence) ? payload.evidence : [];
  if (kind === 'triage' && evidence.length === 0) {
    throw usage('triage 决策必须带 evidence（没有证据的定性等于猜）', {
      code: 'evidence-required',
      fix: '把 trace / requests.json / 截图 的相对路径写进 evidence[]',
    });
  }
  for (const e of evidence) {
    if (!existsSync(resolve(ctx.root, e))) {
      throw usage(`evidence 指向的文件不存在：${e}`, {
        code: 'evidence-missing',
        fix: '写相对项目根的真实路径，例如 .aat/runs/<run-id>/trace.zip',
      });
    }
  }

  const anchors = knownAnchors(ctx.root);
  const anchorRefs = collectRefs(payload, 'anchorId');
  if (anchorRefs.length) {
    if (!anchors) {
      throw usage('还没有事实卡，无法校验 anchorId', {
        code: 'facts-missing',
        fix: '先跑 aat recon --url <url>',
      });
    }
    const missing = anchorRefs.filter((id) => !anchors.has(id));
    if (missing.length) {
      throw usage(`anchorId 不在事实卡里：${missing.join(', ')}`, {
        code: 'anchor-unknown',
        fix: '只引用 .aat/facts/*.json 里真实存在的 anchor.id，不许自己编',
      });
    }
  }

  const caseRefs = collectRefs(payload, 'caseId');
  if (caseRefs.length) {
    const ids = planCaseIds(ctx.root);
    if (ids) {
      const missing = caseRefs.filter((id) => !ids.has(id));
      if (missing.length) {
        throw usage(`caseId 不在 plan.json 里：${missing.join(', ')}`, { code: 'case-unknown', fix: '先在 plan.json 里登记这条用例' });
      }
    }
  }

  const inputs = [];
  for (const rel of ['.aat/facts', 'plan.json', '.aat/sources']) {
    const abs = join(ctx.root, rel);
    if (!existsSync(abs)) continue;
    if (rel.endsWith('.json')) {
      inputs.push({ path: rel, sha256: sha256(readFileSync(abs)) });
    } else {
      for (const f of readdirSync(abs).filter((x) => x.endsWith('.json')).sort()) {
        inputs.push({ path: `${rel}/${f}`, sha256: sha256(readFileSync(join(abs, f))) });
      }
    }
  }
  const inputsHash = `sha256:${sha256(JSON.stringify(inputs))}`;

  const seq = readdirSync(existsSync(decisionsDir(ctx.root)) ? decisionsDir(ctx.root) : ctx.root)
    .filter((f) => f.startsWith(`${kind}-`)).length + 1;
  const decisionId = `${kind}-${String(seq).padStart(2, '0')}-${Math.random().toString(16).slice(2, 6)}`;
  const doc = {
    schemaVersion: 1,
    decisionId,
    kind,
    createdAt: new Date().toISOString(),
    inputsHash,
    payload,
    rationale,
    evidence,
    supersedes: payload.supersedes ?? null,
  };

  const { valid, errors } = validate(doc, loadSchema('decision'));
  if (!valid) {
    throw usage(`决策不符合 schema：${errors.map((e) => `${e.path} ${e.msg}`).join('；')}`, {
      code: 'decision-invalid',
      fix: '检查 payload 结构（见 docs/03-DATA-MODEL.md 的 decision 一节）',
    });
  }

  const dir = ensureDir(decisionsDir(ctx.root));
  const out = join(dir, `${decisionId}.json`);
  writeFileSync(out, `${JSON.stringify(doc, null, 2)}\n`, 'utf8');

  const logFile = join(logsDir(ctx.root), 'decisions.jsonl');
  ensureDir(logsDir(ctx.root));
  writeFileSync(logFile, `${JSON.stringify({ ts: doc.createdAt, decisionId, kind, rationale, inputsHash })}\n`,
    { flag: 'a' });
  ctx.log?.event('decision.record', { decisionId, kind, inputsHash, path: toRel(ctx.root, out) });

  return { data: { decisionId, inputsHash, path: toRel(ctx.root, out), kind } };
}

export function render(d) {
  return `已记录决策 ${d.decisionId}\n  文件：${d.path}\n  inputsHash：${d.inputsHash}\n${d.kind === 'triage' ? '  下一步：aat triage --apply' : ''}`;
}
