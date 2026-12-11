/**
 * aat decide —— 模型唯一的写入口。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：
 *   必填齐全、引用可解析（anchorId 在 facts 里、caseId 在 plan 里、evidence 文件真实存在）、
 *   rationale ≥ 20 字符。通过则写 .aat/decisions/<kind>-<id>.json 并返回 inputsHash。
 */
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join, resolve, relative, isAbsolute } from 'node:path';
import { content, usage } from '../../core/errors.mjs';
import { decisionsDir, ensureDir, factsDir, logsDir, runsDir, toRel } from '../../core/paths.mjs';
import { sha256 } from '../../core/audit.mjs';
import { statSync } from 'node:fs';
import { validate, loadSchema, checkVersion } from '../../core/validate.mjs';

export const meta = {
  name: 'decide',
  summary: '落一条决策（唯一写入口）',
  usage: 'aat decide --kind <scope|case|triage|patch|stop> --file <json> [--run <run-id>] [--json]',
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
      const doc = checkVersion(JSON.parse(readFileSync(join(dir, f), 'utf8')));
      for (const a of doc.anchors ?? []) ids.add(a.id);
    } catch { /* 坏文件交给 recon 抱怨 */ }
  }
  return ids;
}

function planCaseIds(root) {
  const file = join(root, 'plan.json');
  if (!existsSync(file)) return { ok: false, reason: '没有 plan.json' };
  try {
    const doc = checkVersion(JSON.parse(readFileSync(file, 'utf8')));
    return { ok: true, ids: new Set((doc.cases ?? []).map((c) => c.id)) };
  } catch (e) {
    // 版本过新是环境问题（exit 3），不要降级成"内容不达标"（exit 1）
    if (e?.code?.startsWith('env.')) throw e;
    return { ok: false, reason: `plan.json 不可用：${e.message}` };
  }
}

const collectRefs = (obj, key, out = [], bad = []) => {
  if (!obj || typeof obj !== 'object') return out;
  if (Array.isArray(obj)) { obj.forEach((v) => collectRefs(v, key, out, bad)); return out; }
  for (const [k, v] of Object.entries(obj)) {
    if (k === key) {
      if (typeof v === 'string') out.push(v);
      else bad.push(v);          // 数字/数组/对象一律算非法引用
    } else collectRefs(v, key, out, bad);
  }
  return out;
};

/** 最近一轮的 run-id（triage 决策要绑到具体一轮上，#27） */
function latestRunId(root) {
  try {
    const dir = runsDir(root);
    return readdirSync(dir).filter((d) => existsSync(join(dir, d, 'results.json'))).sort().at(-1) ?? null;
  } catch {
    return null;
  }
}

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
  // 定性必须绑定到具体一轮：否则下一轮 --apply 会把上一轮的判断当本轮用（#27）
  if (kind === 'triage') {
    const runId = ctx.flags.run ?? latestRunId(ctx.root);
    if (runId) {
      if (!payload.runId) payload.runId = runId;
      // 兼容 `{ "payload": { "caseId": ... } }` 的嵌套写法
      if (payload.payload && typeof payload.payload === 'object' && !payload.payload.runId) {
        payload.payload.runId = runId;
      }
    }
  }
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
  const evidenceHashes = [];
  for (const e of evidence) {
    if (typeof e !== 'string' || isAbsolute(e)) {
      throw usage(`evidence 必须是相对项目根的路径：${String(e)}`, {
        code: 'evidence-bad',
        fix: '例如 .aat/runs/<run-id>/results.json；绝对路径一律拒绝',
      });
    }
    const abs = resolve(ctx.root, e);
    const relToRoot = relative(ctx.root, abs);
    if (relToRoot.startsWith('..') || isAbsolute(relToRoot)) {
      throw usage(`evidence 越出项目根：${e}`, { code: 'evidence-outside', fix: '只引用项目内的文件' });
    }
    if (!existsSync(abs) || !statSync(abs).isFile()) {
      throw usage(`evidence 不是项目内的文件：${e}`, {
        code: 'evidence-missing',
        fix: '指向真实存在的文件，例如 .aat/runs/<run-id>/results.json',
      });
    }
    evidenceHashes.push({ path: e, sha256: sha256(readFileSync(abs)) });
  }

  const anchors = knownAnchors(ctx.root);
  const badAnchors = [];
  const anchorRefs = collectRefs(payload, 'anchorId', [], badAnchors);
  if (badAnchors.length) {
    throw usage(`anchorId 必须是字符串：${JSON.stringify(badAnchors[0])}`, {
      code: 'anchor-bad-type',
      fix: '写 facts 里的 id 字符串，例如 "anchor-index-2"',
    });
  }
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

  const badCases = [];
  const caseRefs = collectRefs(payload, 'caseId', [], badCases);
  if (badCases.length) {
    throw usage(`caseId 必须是字符串：${JSON.stringify(badCases[0])}`, {
      code: 'case-bad-type',
      fix: '写 plan 里的 CASE-nn 字符串，例如 "CASE-07"',
    });
  }
  if (kind === 'case' || kind === 'triage') {
    if (!caseRefs.length) {
      throw usage(`${kind} 决策必须带 caseId`, {
        code: 'case-required',
        fix: '在 payload 里写 caseId: "CASE-07"',
      });
    }
    if (kind === 'triage' && !['A', 'B', 'C', '未定性'].includes(payload.class ?? payload.payload?.class)) {
      throw usage('triage 决策必须带 class ∈ A | B | C | 未定性', {
        code: 'class-required',
        fix: '写清定性：A 用例错 / B 产品坏 / C 环境抖 / 未定性',
      });
    }
  }
  if (caseRefs.length) {
    const known = planCaseIds(ctx.root);
    if (!known.ok) {
      throw content(`无法校验 caseId：${known.reason}`, {
        code: 'plan-unavailable',
        fix: '先写 plan.json（并 aat plan lock）；case/triage 决策必须能对上清单',
      });
    }
    const missing = caseRefs.filter((id) => !known.ids.has(id));
    if (missing.length) {
      throw usage(`caseId 不在 plan.json 里：${missing.join(', ')}`, { code: 'case-unknown', fix: '先在 plan.json 里登记这条用例' });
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
  const inputsHash = `sha256:${sha256(JSON.stringify([...inputs, ...evidenceHashes]))}`;

  const seq = readdirSync(existsSync(decisionsDir(ctx.root)) ? decisionsDir(ctx.root) : ctx.root)
    .filter((f) => f.startsWith(`${kind}-`)).length + 1;
  const decisionId = `${kind}-${String(seq).padStart(2, '0')}-${Math.random().toString(16).slice(2, 6)}`;
  const { rationale: _r, evidence: _e, supersedes: _s, payload: inner, ...rest } = payload;
  const doc = {
    schemaVersion: 1,
    decisionId,
    kind,
    createdAt: new Date().toISOString(),
    inputsHash,
    payload: inner ?? rest,      // 文件里可以直接写 payload:{...}，也可以平铺
    rationale,
    evidence,
    supersedes: _s ?? null,
  };

  const { valid, errors } = validate(doc, loadSchema('decision'));
  if (!valid) {
    throw usage(`决策不符合 schema：${errors.map((e) => `${e.path} ${e.msg}`).join('；')}`, {
      code: 'decision-invalid',
      fix: '检查 payload 结构（见 docs/03-DATA-MODEL.md 的 decision 一节）',
    });
  }

  const out = join(decisionsDir(ctx.root), `${decisionId}.json`);
  if (!ctx.flags.dryRun) {
    ensureDir(decisionsDir(ctx.root));
    writeFileSync(out, `${JSON.stringify(doc, null, 2)}\n`, 'utf8');
    ensureDir(logsDir(ctx.root));
    writeFileSync(join(logsDir(ctx.root), 'decisions.jsonl'),
      `${JSON.stringify({ ts: doc.createdAt, decisionId, kind, rationale, inputsHash })}\n`, { flag: 'a' });
    ctx.log?.event('decision.record', { decisionId, kind, inputsHash, path: toRel(ctx.root, out) });
  }

  return { data: { decisionId, inputsHash, path: toRel(ctx.root, out), kind, dryRun: Boolean(ctx.flags.dryRun) } };
}

export function render(d) {
  if (d.dryRun) return `[dry-run] 未写盘：${d.kind} 决策 ${d.decisionId}`;
  return `已记录决策 ${d.decisionId}\n  文件：${d.path}\n  inputsHash：${d.inputsHash}\n${d.kind === 'triage' ? '  下一步：aat triage --apply' : ''}`;
}
