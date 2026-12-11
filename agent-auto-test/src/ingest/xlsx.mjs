/**
 * xlsx 解析：工作簿 → 每个 sheet 一张"用例表"。
 *
 * 约定（来自真实用例表的形态）：
 *   - 一个 sheet 一个模块，模块名默认取 sheet 名
 *   - 表头不一定在第 1 行（上面常有标题行、编制人行）
 *   - 有跨行合并单元格（"所属模块"合并两行很常见）
 *   - 列名不统一 → 走 columns.mjs 的同义词表
 */
import { readZip, readText, findEntry } from './zip.mjs';
import { parseXml, child, children, findAll, first, localName, leafText } from './xml.mjs';
import { matchHeaderRow, normalizePriority, splitSteps } from './columns.mjs';

const HEADER_SCAN_ROWS = 12;
const MIN_HEADER_FIELDS = 2;

export function parseXlsx(buf, { file = '(inline)', moduleFromSheet = true } = {}) {
  const files = readZip(buf);
  const workbookXml = readText(files, 'xl/workbook.xml');
  if (!workbookXml) throw new Error(`${file}: 缺少 xl/workbook.xml，不是有效的 xlsx`);

  const relsXml = readText(files, 'xl/_rels/workbook.xml.rels') ?? '';
  const relTarget = new Map();
  for (const rel of findAll(parseXml(relsXml), 'Relationship')) {
    relTarget.set(rel.attrs.Id, rel.attrs.Target);
  }

  const shared = parseSharedStrings(readText(files, 'xl/sharedStrings.xml'));
  const dateStyles = parseStyles(readText(files, 'xl/styles.xml'));

  const wb = parseXml(workbookXml);
  const sheetNodes = findAll(wb, 'sheet');

  const sheets = [];
  const warnings = [];

  for (const sheetNode of sheetNodes) {
    const name = sheetNode.attrs.name ?? '(未命名)';
    const rid = sheetNode.attrs['r:id'] ?? sheetNode.attrs.rid;
    const target = normalizeTarget(relTarget.get(rid));
    const xml = target ? readText(files, target) : null;

    if (!xml) {
      warnings.push({ code: 'sheet.unreadable', sheet: name, message: `找不到 sheet 数据：${target ?? rid}` });
      continue;
    }

    const sheet = parseSheet(xml, { name, shared, dateStyles, file });
    if (moduleFromSheet) sheet.module = name;
    sheets.push(sheet);
    warnings.push(...sheet.warnings);
  }

  return { file, sheets, warnings };
}

function normalizeTarget(target) {
  if (!target) return null;
  const clean = target.replace(/\\/g, '/').replace(/^\//, '');
  return clean.startsWith('xl/') ? clean : `xl/${clean}`;
}

function parseSharedStrings(xml) {
  if (!xml) return [];
  const root = parseXml(xml);
  return findAll(root, 'si').map((si) =>
    children(si, 't').map((t) => leafText(t)).join('') || leafText(si),
  );
}

/** 日期样式判定：内置格式号 + 自定义格式里出现 y/m/d/h/s（排除引号与方括号里的字面量）。 */
function parseStyles(xml) {
  if (!xml) return [];
  const root = parseXml(xml);
  const builtinDateIds = new Set([14, 15, 16, 17, 18, 19, 20, 21, 22, 45, 46, 47]);

  const custom = new Map();
  for (const nf of findAll(root, 'numFmt')) {
    custom.set(Number(nf.attrs.numFmtId), nf.attrs.formatCode ?? '');
  }

  const cellXfs = first(root, 'cellXfs');
  if (!cellXfs) return [];

  return children(cellXfs, 'xf').map((xf) => {
    const id = Number(xf.attrs.numFmtId ?? 0);
    if (builtinDateIds.has(id)) return true;
    const code = custom.get(id);
    if (!code) return false;
    const bare = code.replace(/"[^"]*"/g, '').replace(/\[[^\]]*\]/g, '');
    return /[ymdhs]/i.test(bare);
  });
}

function excelSerialToDate(serial) {
  // Excel 1900 系统：序列号 1 = 1900-01-01，且包含 1900-02-29 这个不存在的闰日
  const ms = Math.round((serial - 25569) * 86400 * 1000);
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return null;
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
}

function parseSheet(xml, { name, shared, dateStyles, file }) {
  const root = parseXml(xml);
  const warnings = [];
  const grid = new Map(); // "r:c" → value（1 基）

  for (const row of findAll(root, 'row')) {
    const r = Number(row.attrs.r);
    for (const c of children(row, 'c')) {
      const ref = c.attrs.r ?? '';
      const m = /^([A-Z]+)(\d+)$/.exec(ref);
      if (!m) continue;
      const col = colToIndex(m[1]);
      const rowIdx = Number(m[2]) || r;
      const value = cellValue(c, { shared, dateStyles });
      if (value === null || value === '') continue;
      grid.set(`${rowIdx}:${col}`, value);
    }
  }

  for (const merge of findAll(root, 'mergeCell')) {
    const range = merge.attrs.ref ?? '';
    const m = /^([A-Z]+)(\d+):([A-Z]+)(\d+)$/.exec(range);
    if (!m) continue;
    const c1 = colToIndex(m[1]);
    const r1 = Number(m[2]);
    const c2 = colToIndex(m[3]);
    const r2 = Number(m[4]);
    const head = grid.get(`${r1}:${c1}`);
    if (head === undefined) continue;
    for (let r = r1; r <= r2; r += 1) {
      for (let c = c1; c <= c2; c += 1) {
        if (!grid.has(`${r}:${c}`)) grid.set(`${r}:${c}`, head);
      }
    }
  }

  const maxRow = maxKey(grid, 0);
  const maxCol = maxKey(grid, 1);

  // 1) 找表头行
  let headerRow = null;
  let header = null;
  const scanTo = Math.min(maxRow, HEADER_SCAN_ROWS);
  for (let r = 1; r <= scanTo; r += 1) {
    const cells = [];
    for (let c = 1; c <= maxCol; c += 1) cells.push(grid.get(`${r}:${c}`) ?? '');
    const hit = matchHeaderRow(cells);
    if (hit.score >= MIN_HEADER_FIELDS && (!header || hit.score > header.score)) {
      headerRow = r;
      header = hit;
    }
  }

  if (!headerRow) {
    return {
      name,
      ok: false,
      headerRow: null,
      mapping: {},
      unmatched: [],
      rowCount: 0,
      cases: [],
      warnings: [{ code: 'sheet.no-header', sheet: name, message: '未识别到用例表头（命中列 < 2），按非用例 sheet 跳过' }],
    };
  }

  // 2) 取行
  const cases = [];
  const seenIds = new Set();
  for (let r = headerRow + 1; r <= maxRow; r += 1) {
    const pick = (field) => {
      const idx = header.mapping[field];
      return idx === undefined ? '' : String(grid.get(`${r}:${idx + 1}`) ?? '').trim();
    };

    const id = pick('id');
    const title = pick('title');
    const stepsRaw = pick('steps');
    const expected = pick('expected');

    if (!id && !title && !stepsRaw && !expected) continue;

    const rowWarnings = [];
    if (!id) rowWarnings.push('缺用例编号');
    if (!title) rowWarnings.push('缺用例标题');
    if (!expected) rowWarnings.push('缺预期结果');
    if (id && seenIds.has(id)) rowWarnings.push(`用例编号重复：${id}`);
    if (id) seenIds.add(id);

    if (rowWarnings.length) {
      warnings.push({ code: 'row.incomplete', sheet: name, row: r, message: rowWarnings.join('；') });
    }

    const steps = splitSteps(stepsRaw);
    if (!steps.length && !expected) continue;

    cases.push({
      rowId: r,
      id,
      title,
      module: header.mapping.module === undefined ? name : pick('module') || name,
      precondition: pick('precondition'),
      steps,
      expected,
      priority: normalizePriority(pick('priority')),
      type: pick('type'),
      date: pick('date'),
      author: pick('author'),
      warnings: rowWarnings,
    });
  }

  return {
    name,
    ok: cases.length > 0,
    headerRow,
    mapping: header.mapping,
    unmatched: header.unmatched,
    fields: header.fields,
    rowCount: cases.length,
    cases,
    warnings: [
      ...warnings,
      ...(header.unmatched.length
        ? [{
            code: 'header.unmatched',
            sheet: name,
            message: `未识别的列：${header.unmatched.map((u) => u.text).join('、')}`,
          }]
        : []),
    ],
  };
}

function maxKey(grid, dim) {
  let max = 0;
  for (const key of grid.keys()) {
    const v = Number(key.split(':')[dim]);
    if (v > max) max = v;
  }
  return max;
}

function colToIndex(letters) {
  let n = 0;
  for (const ch of letters) n = n * 26 + (ch.charCodeAt(0) - 64);
  return n;
}

function cellValue(cell, { shared, dateStyles }) {
  const type = cell.attrs.t ?? 'n';

  if (type === 'inlineStr') {
    const is = child(cell, 'is');
    return is ? children(is, 't').map((t) => leafText(t)).join('') || leafText(is) : '';
  }

  const vNode = child(cell, 'v');
  const raw = vNode ? leafText(vNode).trim() : '';
  if (!raw) return '';

  if (type === 's') {
    const idx = Number(raw);
    return Number.isFinite(idx) ? (shared[idx] ?? '') : '';
  }
  if (type === 'b') return raw === '1' ? 'TRUE' : 'FALSE';
  if (type === 'str' || type === 'e') return raw;

  const num = Number(raw);
  if (!Number.isFinite(num)) return raw;

  const styleIdx = Number(cell.attrs.s ?? 0);
  if (dateStyles[styleIdx]) {
    const iso = excelSerialToDate(num);
    if (iso) return iso;
  }
  return raw;
}
