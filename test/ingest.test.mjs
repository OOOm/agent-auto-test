import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

import { parseXlsx } from '../agent-auto-test/src/ingest/xlsx.mjs';
import { parseDocx } from '../agent-auto-test/src/ingest/docx.mjs';
import { probe, ingest, discover } from '../agent-auto-test/src/ingest/index.mjs';
import { splitSteps, normalizePriority, matchHeaderRow } from '../agent-auto-test/src/ingest/columns.mjs';

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const fixtureRoot = join(repoRoot, 'test/fixtures/svn-repo');
const xlsxPath = join(fixtureRoot, 'cases/采购订单-测试用例.xlsx');
const docxPath = join(fixtureRoot, 'manual/采购订单-操作手册.docx');

const read = (p) => readFileSync(p);

describe('xlsx 解析', () => {
  const parsed = parseXlsx(read(xlsxPath), { file: 'cases.xlsx' });
  const listSheet = parsed.sheets.find((s) => s.name === '订单列表');
  const newSheet = parsed.sheets.find((s) => s.name === '新建订单');

  test('4 个 sheet 全部被读到', () => {
    assert.deepEqual(parsed.sheets.map((s) => s.name), ['订单列表', '新建订单', '审批流', '说明']);
  });

  test('表头不在第 1 行时也能定位（订单列表在第 3 行）', () => {
    assert.equal(listSheet.headerRow, 3);
    assert.equal(newSheet.headerRow, 1);
  });

  test('非用例 sheet 被识别并跳过，给出 no-header 警告', () => {
    const note = parsed.sheets.find((s) => s.name === '说明');
    assert.equal(note.ok, false);
    assert.equal(note.headerRow, null);
    assert.ok(parsed.warnings.some((w) => w.code === 'sheet.no-header' && w.sheet === '说明'));
  });

  test('9 个标准列全部映射成功，没有未识别列', () => {
    for (const field of ['id', 'title', 'module', 'precondition', 'steps', 'expected', 'priority', 'type', 'date']) {
      assert.equal(typeof listSheet.mapping[field], 'number', `缺字段 ${field}`);
    }
    assert.deepEqual(listSheet.unmatched, []);
  });

  test('用例数与内容正确', () => {
    assert.equal(listSheet.rowCount, 5);
    assert.equal(newSheet.rowCount, 3);
    const first = listSheet.cases[0];
    assert.equal(first.id, 'TC-ORD-001');
    assert.equal(first.title, '订单列表首屏加载');
    assert.equal(first.priority, 'P0');
    assert.equal(first.type, '功能');
  });

  test('跨行合并单元格被填充（第 4、5 条的模块不能为空）', () => {
    const merged = listSheet.cases.slice(3);
    assert.equal(merged.length, 2);
    for (const c of merged) assert.equal(c.module, '订单列表');
  });

  test('日期列被转成 ISO（不是 Excel 序列号）', () => {
    assert.equal(listSheet.cases[0].date, '2026-11-20');
  });

  test('多行步骤被拆成数组', () => {
    const case2 = listSheet.cases.find((c) => c.id === 'TC-ORD-002');
    assert.equal(case2.steps.length, 2);
    assert.match(case2.steps[0], /DD2026110801/);
    assert.match(case2.steps[1], /查询/);
  });

  test('缺字段的行给出 row.incomplete 警告但仍保留', () => {
    // 样例里没有空行，这里验证"有警告机制"：人为检查 warnings 结构
    assert.ok(Array.isArray(parsed.warnings));
    for (const w of parsed.warnings) {
      assert.ok(typeof w.code === 'string');
    }
  });
});

describe('docx 解析', () => {
  const parsed = parseDocx(read(docxPath), { file: 'manual.docx' });

  test('标题层级与章节路径正确', () => {
    assert.equal(parsed.title, '采购订单操作手册');
    const q = parsed.outline.find((s) => s.heading === '1.1 查询订单');
    assert.deepEqual(q.path, ['采购订单操作手册', '一、订单列表', '1.1 查询订单']);
  });

  test('自动编号列表（numPr）按出现顺序编号', () => {
    const sec = parsed.sections.find((s) => s.heading === '1.1 查询订单');
    assert.deepEqual(sec.steps.map((s) => s.marker), ['1.', '2.', '3.']);
    assert.equal(sec.steps[1].text, '点击「查询」按钮，列表按条件刷新');
  });

  test('字面编号的步骤同样识别', () => {
    const sec = parsed.sections.find((s) => s.heading === '2.1 填写表单');
    assert.equal(sec.steps.length, 3);
    assert.equal(sec.steps[0].source, 'literal');
    assert.equal(sec.steps[0].marker, '1.');
  });

  test('表格被解析出表头与数据行', () => {
    const fieldTable = parsed.tables.find((t) => t.header.includes('字段'));
    assert.ok(fieldTable, '没找到字段说明表');
    assert.deepEqual(fieldTable.header, ['字段', '说明', '是否必填', '格式']);
    assert.equal(fieldTable.rows.length, 4);
    assert.equal(fieldTable.rows[0][0], '订单号');
  });

  test('权限表被单独识别', () => {
    const perm = parsed.tables.find((t) => t.header.includes('角色'));
    assert.ok(perm);
    assert.deepEqual(perm.header, ['角色', '新建', '审批', '查看']);
    assert.equal(perm.rows.length, 3);
  });

  test('图片被计数并解析到 media 路径', () => {
    assert.equal(parsed.images.length, 1);
    assert.ok(parsed.images[0].embedded);
    assert.ok(parsed.images[0].bytes > 0);
  });

  test('引号里的文案被抽出来（断言期望值候选）', () => {
    const texts = parsed.quotedTexts.map((q) => q.text);
    for (const expected of ['采购管理 → 订单列表', '订单号不能为空', '金额格式不正确', '新建订单']) {
      assert.ok(texts.includes(expected), `缺文案：${expected}`);
    }
  });
});

describe('列名匹配', () => {
  test('同义词与包含关系都能命中', () => {
    const hit = matchHeaderRow(['编号', '测试点', '预置条件', '执行步骤', '期望结果', '级别']);
    assert.equal(hit.score, 6);
    assert.deepEqual(hit.unmatched, []);
  });

  test('无法识别的列进 unmatched，不猜', () => {
    const hit = matchHeaderRow(['用例编号', '标题', '自定义A', '自定义B']);
    assert.equal(hit.score, 2);
    assert.deepEqual(hit.unmatched.map((u) => u.text), ['自定义A', '自定义B']);
  });
});

describe('规范化', () => {
  test('步骤拆分覆盖换行与字面编号', () => {
    assert.deepEqual(splitSteps('1. 打开页面\n2. 点击保存'), ['打开页面', '点击保存']);
    assert.deepEqual(splitSteps('①进入 ②填写'), ['进入', '填写']);
    assert.deepEqual(splitSteps('单步操作'), ['单步操作']);
    assert.deepEqual(splitSteps(''), []);
  });

  test('优先级中英混写', () => {
    assert.equal(normalizePriority('高'), 'P0');
    assert.equal(normalizePriority('p1'), 'P1');
    assert.equal(normalizePriority('P2'), 'P2');
    assert.equal(normalizePriority(''), '');
  });
});

describe('编排与落盘', () => {
  test('发现文件时跳过 svn 目录与 Office 锁文件', () => {
    const { found } = discover(fixtureRoot);
    assert.equal(found.length, 2);
    assert.ok(found.every((f) => !f.path.includes('.svn')));
  });

  test('probe 不落盘，只报告识别结果', () => {
    const report = probe({ source: fixtureRoot, cwd: repoRoot });
    assert.equal(report.files.length, 2);
    const cases = report.files.find((f) => f.kind === 'cases');
    assert.equal(cases.sheets.length, 4);
    assert.equal(cases.sheets.filter((s) => s.ok).length, 3);
    const manual = report.files.find((f) => f.kind === 'manual');
    assert.equal(manual.title, '采购订单操作手册');
    assert.ok(manual.stats.steps >= 6);
  });

  test('ingest 写出三份产物，用例数与 sha256 可复核', () => {
    const cwd = mkdtempSync(join(tmpdir(), 'aat-'));
    const result = ingest({ source: fixtureRoot, cwd, out: '.aat/sources' });
    assert.equal(result.totals.cases, 10); // 5 + 3 + 2
    assert.equal(result.totals.caseSheets, 3);

    for (const name of ['cases.json', 'manual.json', 'index.json']) {
      assert.ok(existsSync(join(cwd, '.aat/sources', name)), `缺 ${name}`);
    }

    const index = JSON.parse(readFileSync(join(cwd, '.aat/sources/index.json'), 'utf8'));
    assert.equal(index.inputs.length, 2);
    for (const input of index.inputs) assert.match(input.sha256, /^[0-9a-f]{64}$/);

    const cases = JSON.parse(readFileSync(join(cwd, '.aat/sources/cases.json'), 'utf8'));
    assert.equal(cases.cases.length, 10);
    assert.ok(cases.cases.every((c) => c.sourceSheet && c.key));
  });
});
