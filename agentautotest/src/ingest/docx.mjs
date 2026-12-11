/**
 * docx 解析：操作手册 → 章节树 + 步骤 + 表格 + 图片 + 引号里的文案。
 *
 * 为什么这些字段：操作手册对写测试的价值不在"读了就懂"，而在它有
 *   - 菜单路径（决定前置步骤）
 *   - 字段说明表（决定填什么、哪些必填）
 *   - 提示文案（「订单号不能为空」这类，直接就是断言期望值）
 *   - 权限表（决定权限矩阵用例）
 * 所以解析时就把这些结构单独拎出来，而不是只返回一大段纯文本。
 */
import { readZip, readText, findEntry } from './zip.mjs';
import { parseXml, child, children, findAll, first, attr, localName } from './xml.mjs';

const HEADING_STYLE = /^(?:heading|标题)\s*(\d)$/i;

export function parseDocx(buf, { file = '(inline)' } = {}) {
  const files = readZip(buf);
  const xml = readText(files, 'word/document.xml');
  if (!xml) throw new Error(`${file}: 缺少 word/document.xml，不是有效的 docx`);

  const styles = parseStyles(readText(files, 'word/styles.xml'));
  const rels = parseRels(readText(files, 'word/_rels/document.xml.rels'));

  const root = parseXml(xml);
  const body = first(root, 'body');
  if (!body) throw new Error(`${file}: document.xml 里没有 body`);

  const notes = [];
  const sections = [];
  let current = null;
  const stack = []; // 标题栈：{level, text}

  const startSection = (level, heading) => {
    while (stack.length && stack[stack.length - 1].level >= level) stack.pop();
    stack.push({ level, text: heading });
    const section = {
      level,
      heading,
      path: stack.map((s) => s.text),
      paragraphs: [],
      steps: [],
      tables: [],
      images: [],
    };
    sections.push(section);
    current = section;
    return section;
  };

  const ensureSection = () => current ?? startSection(0, '(文档开头)');

  const counters = new Map(); // numId:ilvl → 已出现次数

  for (const node of body.children) {
    const tag = localName(node);

    if (tag === 'p') {
      const text = paragraphText(node).replace(/\u00a0/g, ' ').trim();
      const styleId = attr(child(child(node, 'pPr'), 'pStyle'), 'val');
      const level = headingLevel(styleId, styles);

      if (level !== null) {
        if (text) startSection(level, text);
        continue;
      }

      if (!text) continue;
      const section = ensureSection();

      // 编号可能在段落自己身上，也可能挂在段落样式（"List Number"）上
      const ownNumPr = child(child(node, 'pPr'), 'numPr');
      const num = ownNumPr
        ? {
            numId: attr(child(ownNumPr, 'numId'), 'val') ?? '0',
            ilvl: attr(child(ownNumPr, 'ilvl'), 'val') ?? '0',
            source: 'paragraph',
          }
        : resolveNumbering(styleId, styles);

      const literal = /^(\d{1,2})[.、)）]\s*(.+)$/s.exec(text);

      if (num || literal) {
        let marker = literal ? `${literal[1]}.` : '';
        let stepText = literal ? literal[2].trim() : text;

        if (num) {
          const key = `${num.numId}:${num.ilvl}`;
          const n = (counters.get(key) ?? 0) + 1;
          counters.set(key, n);
          marker = `${n}.`;
          stepText = stripNumbering(text);
        }

        section.steps.push({ marker, text: stepText, source: num ? 'list' : 'literal' });
      } else {
        section.paragraphs.push(text);
      }
      continue;
    }

    if (tag === 'tbl') {
      const table = parseTable(node, rels);
      const section = ensureSection();
      section.tables.push(table);
      continue;
    }
  }

  // 图片：整篇统计一次（关系表在 rels 里，正文用 r:embed 引用）
  const images = [];
  for (const blip of findAll(root, 'blip')) {
    const embed = attr(blip, 'embed');
    const target = rels.get(embed);
    if (!target) continue;
    const path = target.replace(/^\/?word\//, '').replace(/\\/g, '/');
    const entry = findEntry(files, `word/${path}`) ?? findEntry(files, path);
    images.push({ relId: embed, path: `word/${path}`, bytes: entry ? entry.length : 0, embedded: Boolean(entry) });
  }

  const quotedTexts = extractQuotedText(sections);
  const allTables = sections.flatMap((s) => s.tables.map((t) => ({ ...t, section: s.heading })));

  if (!sections.length) {
    notes.push({ code: 'docx.empty', message: '没有解析到任何章节（可能整篇没有标题样式）' });
  }

  return {
    file,
    title: findTitle(sections),
    outline: sections.map((s) => ({ level: s.level, heading: s.heading, path: s.path })),
    sections,
    tables: allTables,
    images,
    quotedTexts,
    stats: {
      sections: sections.length,
      steps: sections.reduce((n, s) => n + s.steps.length, 0),
      tables: allTables.length,
      images: images.length,
      quotedTexts: quotedTexts.length,
    },
    warnings: notes,
  };
}

function paragraphText(node) {
  // 段落里的文本分散在多个 w:r/w:t；w:tab 与 w:br 要还原成空白/换行
  let out = '';
  const walk = (n) => {
    for (const c of n.children) {
      const name = localName(c);
      if (name === 't') out += c.text;
      else if (name === 'tab') out += '\t';
      else if (name === 'br' || name === 'cr') out += '\n';
      else if (name === 'instrText') { /* 域代码不参与正文 */ }
      else walk(c);
    }
  };
  walk(node);
  return out;
}

function headingLevel(styleId, styles) {
  if (!styleId) return null;
  const info = styles.get(styleId);
  const name = info?.name ?? styleId;
  if (/^title$/i.test(name) || /^title$/i.test(styleId)) return 0;
  const m = HEADING_STYLE.exec(name) ?? HEADING_STYLE.exec(styleId);
  if (m) return Math.min(Number(m[1]), 9);
  if (info?.outlineLvl !== undefined) return Math.min(info.outlineLvl + 1, 9);
  return null;
}

function parseStyles(xml) {
  const map = new Map();
  if (!xml) return map;
  const root = parseXml(xml);
  for (const style of findAll(root, 'style')) {
    const id = attr(style, 'styleId') ?? attr(style, 'Id');
    if (!id) continue;
    const name = attr(child(style, 'name'), 'val') ?? id;
    const outline = attr(child(child(style, 'pPr'), 'outlineLvl'), 'val');
    const numPr = child(child(style, 'pPr'), 'numPr');
    map.set(id, {
      name,
      outlineLvl: outline === undefined ? undefined : Number(outline),
      basedOn: attr(child(style, 'basedOn'), 'val'),
      numId: numPr ? attr(child(numPr, 'numId'), 'val') : undefined,
      ilvl: numPr ? (attr(child(numPr, 'ilvl'), 'val') ?? '0') : undefined,
    });
  }
  return map;
}

/** 沿 basedOn 链找样式上的编号定义（Word 的"List Number"就是这么挂的）。 */
function resolveNumbering(styleId, styles) {
  let id = styleId;
  for (let depth = 0; depth < 5 && id; depth += 1) {
    const info = styles.get(id);
    if (!info) return null;
    if (info.numId) return { numId: info.numId, ilvl: info.ilvl ?? '0', source: 'style' };
    id = info.basedOn;
  }
  return null;
}

function parseRels(xml) {
  const map = new Map();
  if (!xml) return map;
  for (const rel of findAll(parseXml(xml), 'Relationship')) {
    map.set(attr(rel, 'Id'), attr(rel, 'Target') ?? '');
  }
  return map;
}

function parseTable(node, rels) {
  const rows = children(node, 'tr').map((tr) =>
    children(tr, 'tc').map((tc) => {
      const parts = children(tc, 'p').map((p) => paragraphText(p).trim()).filter(Boolean);
      return parts.join(' ');
    }),
  );

  const nonEmpty = rows.filter((r) => r.some((c) => c));
  const header = nonEmpty[0] ?? [];
  const body = nonEmpty.slice(1).filter((r) => r.some((c) => c));

  return {
    header,
    rows: body,
    columnCount: Math.max(0, ...rows.map((r) => r.length)),
    hasImages: findAll(node, 'blip').length > 0,
  };
}

/** 把「」/“”/"..." 里的短语当作可能的产品文案（提示语、菜单名、按钮名）。 */
function extractQuotedText(sections) {
  const seen = new Map();
  const push = (text, from) => {
    const clean = text.trim();
    if (!clean || clean.length > 40) return;
    if (!seen.has(clean)) seen.set(clean, { text: clean, sections: new Set() });
    seen.get(clean).sections.add(from);
  };

  for (const section of sections) {
    const texts = [
      ...section.paragraphs,
      ...section.steps.map((s) => s.text),
      ...section.tables.flatMap((t) => [...t.header, ...t.rows.flat()]),
    ];
    for (const text of texts) {
      for (const m of text.matchAll(/[「“"]([^「」“”"]{1,40})[」”"]/g)) push(m[1], section.heading);
    }
  }

  return [...seen.values()].map((v) => ({ text: v.text, sections: [...v.sections] }));
}

function findTitle(sections) {
  const level0 = sections.find((s) => s.level === 0);
  if (level0 && level0.heading !== '(文档开头)') return level0.heading;
  return sections[0]?.heading ?? '';
}

function stripNumbering(text) {
  return text.replace(/^(?:\d{1,2}[.、)）]|[①-⑩])\s*/, '').trim();
}
