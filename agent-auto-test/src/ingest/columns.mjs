/**
 * 列名同义词表：用例表的列名是"人写的"，各团队写法差别很大。
 * 这张表是解析器的唯一可调项——新公司新写法只改这里，不动解析逻辑。
 *
 * 匹配规则：先精确、再前缀、最后包含；分数相同时取更长的同义词（更具体）。
 * 一列只能映射到一个字段；同一字段被多列命中时保留分数高的，其余进警告。
 */
export const FIELD_SYNONYMS = {
  id: ['用例编号', '编号', '用例id', 'caseid', 'case id', '序号', '用例序号', '用例号', 'tc编号'],
  title: ['用例标题', '标题', '用例名称', '测试点', '功能点', '用例描述', '标题描述', '场景', 'title'],
  module: ['所属模块', '模块', '功能模块', '子模块', '菜单位置', '菜单', '业务模块'],
  precondition: ['前置条件', '预置条件', '前提条件', '前置', '准备工作', 'precondition'],
  steps: ['操作步骤', '测试步骤', '步骤', '执行步骤', '测试过程', '操作', 'step', 'steps'],
  expected: ['预期结果', '期望结果', '预期', '结果', '测试结果', 'expected'],
  priority: ['优先级', '重要级别', '级别', '优先', 'priority', '严重程度'],
  type: ['用例类型', '类型', '测试类型', '用例类别', 'category'],
  date: ['更新日期', '修改日期', '日期', '更新时间', 'update date'],
  author: ['编制人', '作者', '编写人', 'owner', 'designer', '责任人'],
};

/** 表头规范化：去空白/全角空格/括号/冒号/星号，统一小写。 */
export function normalizeHeader(text) {
  if (text === null || text === undefined) return '';
  return String(text)
    .replace(/[\s\u3000]+/g, '')
    .replace(/[（(][^）)]*[）)]/g, '')
    .replace(/[【】[\]*:：]/g, '')
    .toLowerCase();
}

export function matchField(headerText) {
  const norm = normalizeHeader(headerText);
  if (!norm) return null;

  let best = null;
  for (const [field, synonyms] of Object.entries(FIELD_SYNONYMS)) {
    for (const syn of synonyms) {
      const s = normalizeHeader(syn);
      if (!s) continue;
      let score = 0;
      if (norm === s) score = 100;
      else if (norm.startsWith(s)) score = 60;
      else if (norm.includes(s)) score = 40;
      if (!score) continue;
      score += Math.min(s.length, 8);
      if (!best || score > best.score) best = { field, score, synonym: syn };
    }
  }
  return best;
}

/** 一行表头的识别结果：{ mapping: {字段: 列下标}, unmatched: [{index, text}], score } */
export function matchHeaderRow(cells) {
  const mapping = {};
  const unmatched = [];
  const byField = new Map();

  cells.forEach((text, index) => {
    const hit = matchField(text);
    if (!hit) {
      if (normalizeHeader(text)) unmatched.push({ index, text: String(text).trim() });
      return;
    }
    const prev = byField.get(hit.field);
    if (prev && prev.score >= hit.score) {
      unmatched.push({ index, text: String(text).trim() });
      return;
    }
    if (prev) unmatched.push({ index: prev.index, text: String(prev.text).trim() });
    byField.set(hit.field, { index, score: hit.score, text });
  });

  for (const [field, info] of byField) mapping[field] = info.index;

  return { mapping, unmatched, score: byField.size, fields: [...byField.keys()] };
}

const PRIORITY_ALIASES = {
  高: 'P0',
  中: 'P1',
  低: 'P2',
  紧急: 'P0',
  严重: 'P0',
  p0: 'P0',
  p1: 'P1',
  p2: 'P2',
  p3: 'P3',
  0: 'P0',
  1: 'P1',
  2: 'P2',
  3: 'P3',
};

export function normalizePriority(raw) {
  const text = String(raw ?? '').trim().toLowerCase();
  if (!text) return '';
  return PRIORITY_ALIASES[text] ?? String(raw).trim();
}

/** 步骤拆分：先按换行，再按"1. / 1、/ 1) / ①"这类字面编号。 */
export function splitSteps(raw) {
  const text = String(raw ?? '').replace(/\r\n?/g, '\n').trim();
  if (!text) return [];

  const lines = text.split('\n').map((l) => l.trim()).filter(Boolean);
  if (lines.length > 1) return lines.map(stripNumbering).filter(Boolean);

  const numbered = text.split(/\s*(?=(?:\d{1,2}[.、)）]|[①②③④⑤⑥⑦⑧⑨⑩]))/).map((s) => s.trim()).filter(Boolean);
  if (numbered.length > 1) return numbered.map(stripNumbering).filter(Boolean);

  return [text];
}

function stripNumbering(line) {
  return line.replace(/^(?:\d{1,2}[.、)）]|[①②③④⑤⑥⑦⑧⑨⑩])\s*/, '').trim();
}

/**
 * 配置里追加同义词：`.aat/config.json` → sources.columns
 * 存在的字段追加到最前（优先匹配），不覆盖默认表。
 */
export function applySynonymOverrides(overrides) {
  for (const [field, synonyms] of Object.entries(overrides ?? {})) {
    if (!Array.isArray(synonyms)) continue;
    const current = FIELD_SYNONYMS[field] ?? [];
    const extra = synonyms.filter((s) => typeof s === 'string' && s.trim() && !current.includes(s));
    if (!extra.length) continue;
    FIELD_SYNONYMS[field] = [...extra, ...current];
  }
}
