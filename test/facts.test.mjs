/**
 * 事实卡构建（离线）：locator 优先级、去重、completeness、低稳定度标注。
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { locatorFor, inferRole, buildFacts } from '../agent-auto-test/src/core/facts.mjs';

test('locator 优先级：testid > role+name > label > id > placeholder > 文本 > 标签兜底', () => {
  assert.match(locatorFor({ tag: 'button', testid: 'submit-btn', text: '登录' }).expr, /getByTestId\('submit-btn'\)/);
  assert.equal(locatorFor({ tag: 'button', text: '登录' }).expr, "getByRole('button', { name: '登录' })");
  assert.equal(locatorFor({ tag: 'input', label: '用户名', type: 'text' }).expr, "getByRole('textbox', { name: '用户名' })");
  assert.equal(locatorFor({ tag: 'div', id: 'panel' }).expr, "locator('#panel')");
  assert.equal(locatorFor({ tag: 'input', placeholder: '按标题筛选', type: 'text' }).expr, "getByRole('textbox', { name: '按标题筛选' })");
  assert.equal(locatorFor({ tag: 'span', text: '暂无数据' }).expr, "getByText('暂无数据')");
  assert.equal(locatorFor({ tag: 'div' }).expr, "locator('div')");
});

test('role 推断：input 按 type 分，a/select/textarea 按标签', () => {
  assert.equal(inferRole({ tag: 'input', type: 'password' }), 'textbox');
  assert.equal(inferRole({ tag: 'input', type: 'checkbox' }), 'checkbox');
  assert.equal(inferRole({ tag: 'input', type: 'submit' }), 'button');
  assert.equal(inferRole({ tag: 'a' }), 'link');
  assert.equal(inferRole({ tag: 'select' }), 'combobox');
  assert.equal(inferRole({ tag: 'div', role: 'dialog' }), 'dialog');
});

test('去重：同一条 locator 只留一个锚点', () => {
  const doc = buildFacts({
    page: 'p',
    url: 'http://x/',
    elements: [
      { tag: 'button', text: '保存' },
      { tag: 'button', text: '保存' },
      { tag: 'button', text: '取消' },
    ],
  });
  assert.equal(doc.anchors.length, 2);
  assert.deepEqual(doc.anchors.map((a) => a.id), ['anchor-p-1', 'anchor-p-2']);
});

test('completeness：低稳定度锚点会拉低完整度并进 unstable', () => {
  const doc = buildFacts({
    page: 'p',
    url: 'http://x/',
    elements: [
      { tag: 'button', text: '确定' },
      { tag: 'section' },
      { tag: 'aside' },
    ],
  });
  assert.equal(doc.anchors.length, 3);
  assert.equal(doc.unstable.length, 2);
  assert.ok(doc.completeness < 0.5, `completeness=${doc.completeness}`);
});

test('产物形状满足 facts schema 的必要字段', () => {
  const doc = buildFacts({ page: 'p', url: 'http://x/', elements: [{ tag: 'button', text: 'x' }] });
  for (const k of ['schemaVersion', 'generatedAt', 'page', 'url', 'anchors', 'completeness']) {
    assert.ok(k in doc, `缺 ${k}`);
  }
  assert.ok(doc.anchors[0].id.startsWith('anchor-p-'));
});
