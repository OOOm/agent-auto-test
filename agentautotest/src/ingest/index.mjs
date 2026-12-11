/**
 * 输入源解析编排：SVN 工作副本目录 → 结构化 .aat/sources/*.json
 *
 * 只做「抽取 + 报告」，不做任何判断：
 *   - 认不出表头 → 报 warning，不猜
 *   - 列名没对上 → 列出未识别列，等人在 config 里补同义词
 *   - 行缺字段  → 记 row.incomplete，仍保留该行（人来决定补还是删）
 *
 * 这样后面 plan 阶段拿到的是"如实转录的用例池"，而不是被解析器"修过"的东西。
 */
import { existsSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { basename, extname, join, relative, resolve } from 'node:path';
import { parseXlsx } from './xlsx.mjs';
import { parseDocx } from './docx.mjs';
import { applySynonymOverrides } from './columns.mjs';
import { sha256 } from '../core/audit.mjs';

const SKIP_DIRS = new Set(['.svn', '.git', 'node_modules', '.aat', '__pycache__', '.idea']);
const CASE_EXT = new Set(['.xlsx']);
const OLD_OFFICE = new Set(['.xls', '.doc']);

export function discover(dir) {
  const found = [];
  const skipped = [];

  const walk = (current) => {
    for (const entry of readdirSync(current, { withFileTypes: true })) {
      if (entry.name.startsWith('~$')) continue; // Office 锁文件
      const full = join(current, entry.name);
      if (entry.isDirectory()) {
        if (SKIP_DIRS.has(entry.name)) continue;
        walk(full);
        continue;
      }
      const ext = extname(entry.name).toLowerCase();
      if (ext === '.xlsx' || ext === '.docx') found.push({ path: full, ext });
      else if (OLD_OFFICE.has(ext)) skipped.push({ path: full, ext, reason: '旧版二进制格式（97-2003），请另存为 .xlsx/.docx' });
    }
  };

  if (!existsSync(dir)) throw new Error(`目录不存在：${dir}`);
  walk(dir);
  found.sort((a, b) => a.path.localeCompare(b.path));
  return { found, skipped };
}

export function loadConfig(cwd = process.cwd()) {
  const file = join(cwd, '.aat', 'config.json');
  if (!existsSync(file)) return {};
  try {
    const cfg = JSON.parse(readFileSync(file, 'utf8'));
    if (cfg?.sources?.columns) applySynonymOverrides(cfg.sources.columns);
    return cfg;
  } catch (err) {
    throw new Error(`.aat/config.json 解析失败：${err.message}`);
  }
}

/** probe：只探测不落盘，把"它认到了什么"摊给人看。 */
export function probe({ source, cwd = process.cwd() }) {
  loadConfig(cwd);
  const root = resolve(cwd, source);
  const { found, skipped } = discover(root);
  const files = [];

  for (const item of found) {
    const buf = readFileSync(item.path);
    const rel = relative(cwd, item.path).replace(/\\/g, '/');
    const meta = { path: rel, bytes: buf.length, sha256: sha256(buf).slice(0, 16) };

    if (item.ext === '.xlsx') {
      try {
        const parsed = parseXlsx(buf, { file: rel });
        files.push({
          ...meta,
          kind: 'cases',
          sheets: parsed.sheets.map((s) => ({
            name: s.name,
            ok: s.ok,
            headerRow: s.headerRow,
            rowCount: s.rowCount,
            fields: s.fields ?? [],
            unmapped: (s.unmatched ?? []).map((u) => u.text),
          })),
          warnings: parsed.warnings,
        });
      } catch (err) {
        files.push({ ...meta, kind: 'cases', error: err.message });
      }
    } else {
      try {
        const parsed = parseDocx(buf, { file: rel });
        files.push({
          ...meta,
          kind: 'manual',
          title: parsed.title,
          outline: parsed.outline,
          stats: parsed.stats,
          tables: parsed.tables.map((t) => ({ section: t.section, header: t.header, rows: t.rows.length })),
          quotedTexts: parsed.quotedTexts.map((q) => q.text),
          warnings: parsed.warnings,
        });
      } catch (err) {
        files.push({ ...meta, kind: 'manual', error: err.message });
      }
    }
  }

  return { source: relative(cwd, root).replace(/\\/g, '/') || '.', files, skipped };
}

/** ingest：解析并落盘到 .aat/sources/。 */
export function ingest({ source, out = '.aat/sources', cwd = process.cwd() }) {
  loadConfig(cwd);
  const root = resolve(cwd, source);
  const { found, skipped } = discover(root);

  const caseFiles = [];
  const manualFiles = [];
  const warnings = [];
  const inputs = [];

  for (const item of found) {
    const buf = readFileSync(item.path);
    const rel = relative(cwd, item.path).replace(/\\/g, '/');
    const mtime = statSync(item.path).mtime.toISOString();
    const digest = sha256(buf);
    inputs.push({ path: rel, bytes: buf.length, sha256: digest, mtime, kind: item.ext === '.xlsx' ? 'cases' : 'manual' });

    try {
      if (item.ext === '.xlsx') {
        const parsed = parseXlsx(buf, { file: rel });
        caseFiles.push(parsed);
        for (const w of parsed.warnings) warnings.push({ file: rel, ...w });
      } else {
        const parsed = parseDocx(buf, { file: rel });
        manualFiles.push(parsed);
        for (const w of parsed.warnings) warnings.push({ file: rel, ...w });
      }
    } catch (err) {
      warnings.push({ file: rel, code: 'parse.failed', message: err.message });
    }
  }

  const cases = caseFiles.flatMap((f) =>
    f.sheets.filter((s) => s.ok).flatMap((s) =>
      s.cases.map((c) => ({
        ...c,
        sourceFile: f.file,
        sourceSheet: s.name,
        key: `${s.name}#${c.rowId}`,
      })),
    ),
  );

  const outDir = join(cwd, out);
  mkdirSync(outDir, { recursive: true });

  const stamp = new Date().toISOString();
  const casesDoc = {
    schemaVersion: 1,
    generatedAt: stamp,
    source: relative(cwd, root).replace(/\\/g, '/') || '.',
    totals: {
      files: caseFiles.length,
      sheets: caseFiles.reduce((n, f) => n + f.sheets.length, 0),
      caseSheets: caseFiles.reduce((n, f) => n + f.sheets.filter((s) => s.ok).length, 0),
      cases: cases.length,
    },
    cases,
    sheets: caseFiles.flatMap((f) => f.sheets.map((s) => ({
      file: f.file,
      name: s.name,
      ok: s.ok,
      headerRow: s.headerRow,
      fields: s.fields ?? [],
      rowCount: s.rowCount,
      unmapped: (s.unmatched ?? []).map((u) => u.text),
    }))),
  };

  const manualDoc = {
    schemaVersion: 1,
    generatedAt: stamp,
    source: relative(cwd, root).replace(/\\/g, '/') || '.',
    totals: {
      files: manualFiles.length,
      sections: manualFiles.reduce((n, f) => n + f.stats.sections, 0),
      steps: manualFiles.reduce((n, f) => n + f.stats.steps, 0),
      tables: manualFiles.reduce((n, f) => n + f.stats.tables, 0),
      quotedTexts: manualFiles.reduce((n, f) => n + f.stats.quotedTexts, 0),
    },
    manuals: manualFiles,
  };

  const indexDoc = {
    schemaVersion: 1,
    generatedAt: stamp,
    inputs,
    skipped,
    warnings,
  };

  writeFileSync(join(outDir, 'cases.json'), `${JSON.stringify(casesDoc, null, 2)}\n`, 'utf8');
  writeFileSync(join(outDir, 'manual.json'), `${JSON.stringify(manualDoc, null, 2)}\n`, 'utf8');
  writeFileSync(join(outDir, 'index.json'), `${JSON.stringify(indexDoc, null, 2)}\n`, 'utf8');

  return {
    outDir: relative(cwd, outDir).replace(/\\/g, '/'),
    totals: { ...casesDoc.totals, manuals: manualDoc.totals.files, manualSections: manualDoc.totals.sections },
    warnings,
    skipped,
    inputs,
  };
}

export { basename };
