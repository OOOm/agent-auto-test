/**
 * 事实卡构建：把"页面上有哪些可操作元素"变成带编号的锚点。
 *
 * 关键约束（SKILL.md 铁律 2）：plan 只能引用 anchors[].id，**不能自己拼 locator**。
 * 所以 locator 的生成规则必须集中在这一个文件里，recon 之外不许产生表达式。
 */

import { createHash } from 'node:crypto';

const ROLE_BY_TAG = {
  a: 'link',
  button: 'button',
  select: 'combobox',
  textarea: 'textbox',
  h1: 'heading',
  h2: 'heading',
  h3: 'heading',
  img: 'img',
  form: 'form',
  table: 'table',
  dialog: 'dialog',
};

const ROLE_BY_INPUT_TYPE = {
  text: 'textbox',
  email: 'textbox',
  password: 'textbox',
  search: 'searchbox',
  tel: 'textbox',
  url: 'textbox',
  number: 'spinbutton',
  checkbox: 'checkbox',
  radio: 'radio',
  submit: 'button',
  button: 'button',
  file: 'button',
};

export function inferRole(el) {
  if (el.role) return el.role;
  if (el.tag === 'input') return ROLE_BY_INPUT_TYPE[el.type] ?? 'textbox';
  return ROLE_BY_TAG[el.tag] ?? '';
}

const clean = (s) => String(s ?? '').replace(/\s+/g, ' ').trim().slice(0, 60);
const esc = (s) => clean(s).replace(/\\/g, '\\\\').replace(/'/g, "\\'");

/**
 * 生成 locator 表达式。优先级：testid > role+name > label > id > text > 标签兜底。
 * stability 说明这个表达式有多耐改版：
 *   high   —— 语义定位（role/name、label、testid），页面改结构也不影响
 *   medium —— 依赖 id 或文案
 *   low    —— 只能按标签兜底，改版必挂（plan lint 会要求人看）
 */
export function locatorFor(el) {
  if (el.testid) {
    return { expr: `getByTestId('${esc(el.testid)}')`, kind: 'high', role: inferRole(el), name: clean(el.name || el.ariaLabel || el.text) };
  }
  const role = inferRole(el);
  const name = clean(el.ariaLabel || el.label || el.text || el.placeholder || el.nameAttr || '');
  if (role && name) {
    return { expr: `getByRole('${role}', { name: '${esc(name)}' })`, kind: 'high', role, name };
  }
  if (el.label) return { expr: `getByLabel('${esc(el.label)}')`, kind: 'high', role, name: clean(el.label) };
  if (el.id) return { expr: `locator('#${esc(el.id)}')`, kind: 'medium', role, name };
  if (el.placeholder) return { expr: `getByPlaceholder('${esc(el.placeholder)}')`, kind: 'medium', role, name: clean(el.placeholder) };
  if (el.text) return { expr: `getByText('${esc(el.text)}')`, kind: 'medium', role, name: clean(el.text) };
  return { expr: `locator('${el.tag}')`, kind: 'low', role, name: '' };
}

/**
 * @param {{page:string,url:string,title?:string,elements:Array,snapshotFile?:string,requests?:Array,texts?:object}} input
 */
export function buildFacts(input) {
  const seen = new Set();
  const anchors = [];
  const unstable = [];
  // id 必须全局唯一（docs/03）：带上页面前缀，否则多页 facts 会互相覆盖
  const rawPage = String(input.page ?? 'page');
  const ascii = rawPage.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  // 中文/非 ASCII 页名 slug 后可能为空，全部撞成 "page" → 加短哈希保证跨页唯一
  const pageSlug = ascii || `p${createHash('sha1').update(rawPage).digest('hex').slice(0, 6)}`;

  for (const el of input.elements) {
    const loc = locatorFor(el);
    const dedupeKey = `${loc.expr}`;
    if (seen.has(dedupeKey)) continue;
    seen.add(dedupeKey);

    const id = `anchor-${pageSlug}-${anchors.length + 1}`;
    anchors.push({
      id,
      locator: loc.expr,
      role: loc.role || '',
      name: loc.name || '',
      source: input.snapshotFile ?? 'dom',
      locatorSource: 'inferred',
      stability: loc.kind,
      note: loc.kind === 'low' ? '只能按标签兜底，改版容易挂；plan 阶段需要人看' : '',
    });

    if (loc.kind === 'low') {
      unstable.push({ what: el.tag, why: '没有 role/name/id/testid，只能按标签定位', source: input.snapshotFile ?? 'dom' });
    }
  }

  const good = anchors.filter((a) => a.stability !== 'low').length;
  const total = anchors.length || 1;

  return {
    schemaVersion: 1,
    generatedAt: new Date().toISOString(),
    page: input.page,
    url: input.url,
    title: input.title ?? '',
    anchors,
    unstable,
    async: [],
    texts: input.texts ?? {},
    requests: input.requests ?? [],
    completeness: Number((good / total).toFixed(3)),
  };
}
