/**
 * HTML 报告渲染（纯函数，离线）：
 * 转义、确定性、证据降级、闸门横幅。
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { renderHtml, escapeHtml } from '../agent-auto-test/src/core/report-html.mjs';

const run = (over = {}) => ({
  schemaVersion: 1,
  runId: '20261211-100000-a3f1',
  startedAt: '2026-12-11T10:00:00+08:00',
  durationMs: 1200,
  fingerprint: { node: 'v24', runner: '1.66.0', browser: 'chrome', gitCommit: 'abc1234', os: 'darwin-arm64' },
  summary: { total: 2, passed: 1, failed: 1, skipped: 0, flaky: 0 },
  evidence: { enabled: true, source: 'runner' },
  cases: [
    { id: 'CASE-01', title: 'CASE-01 正常', status: 'passed', durationMs: 10, retries: 0 },
    { id: 'CASE-02', title: 'CASE-02 挂', status: 'failed', durationMs: 20, retries: 0,
      error: { message: 'expect failed', stackFirstLine: 'at x', signature: 'sig' } },
  ],
  ...over,
});

const plan = { feature: '演示', notCovered: [{ what: '审批流', reason: '需人工' }] };
const triage = { items: [{ caseId: 'CASE-02', class: 'B', confidence: 0.8, rationale: '接口返回 200 但 data=null', ruleHits: ['api-business-error'], action: '保留红' }], stillUndetermined: [] };

test('escapeHtml：五个字符都转', () => {
  assert.equal(escapeHtml(`<a href="x">'&'</a>`), '&lt;a href=&quot;x&quot;&gt;&#39;&amp;&#39;&lt;/a&gt;');
});

test('恶意标题不能逃出 <title>/<h1>', () => {
  const html = renderHtml({
    run: run(), triage, plan: { ...plan, feature: '</title><script>alert(1)</script>' }, problems: [], checkRequested: false,
    evidence: { enabled: false, byCase: {} },
  });
  assert.ok(!html.includes('<script>alert(1)</script>'), '脚本被原样输出');
  assert.ok(html.includes('&lt;/title&gt;&lt;script&gt;'), '应当转义后出现');
});

test('恶意用例标题不会产生可执行属性', () => {
  const r = run();
  r.cases[1].title = '<img src=x onerror=alert(1)>';
  const html = renderHtml({ run: r, triage, plan, problems: [], checkRequested: false, evidence: { enabled: false, byCase: {} } });
  assert.ok(!/<img[^>]*onerror=/.test(html), '出现了可执行属性');
});

test('事件 URL 只当文本，不变成 javascript: 链接', () => {
  const html = renderHtml({
    run: run(), triage, plan, problems: [], checkRequested: false,
    evidence: { enabled: true, byCase: { 'CASE-02': { shots: [], events: { src: 'evidence/events/CASE-02.jsonl', total: 2, errors: 1, items: [
      { kind: 'console', type: 'error', text: '<script>x</script>' },
      { kind: 'request', method: 'GET', url: 'javascript:alert(1)' },
    ] } } } },
  });
  assert.ok(!/href="javascript:/i.test(html), 'URL 不应成为链接目标');
  assert.ok(html.includes('javascript:alert(1)'), '但应作为文本展示');
  assert.ok(!html.includes('<script>x</script>'));
});

test('同输入两次渲染完全一致（不写时间戳）', () => {
  const input = { run: run(), triage, plan, problems: ['缺证据'], checkRequested: true, evidence: { enabled: false, byCase: {} } };
  assert.equal(renderHtml(input), renderHtml(input));
});

test('无证据时写明原因，不伪造空图', () => {
  const html = renderHtml({ run: run({ evidence: { enabled: false } }), triage, plan, problems: [], checkRequested: false, evidence: { enabled: false, byCase: {} } });
  assert.match(html, /本轮没有证据/);
  assert.ok(!html.includes('<img'), '不应出现任何图片');
});

test('闸门不过时页面显著标注并列出问题', () => {
  const html = renderHtml({ run: run(), triage: null, plan, problems: ['有 1 条失败未定性'], checkRequested: true, evidence: { enabled: false, byCase: {} } });
  assert.match(html, /交付闸门：未通过（1 项）/);
  assert.match(html, /有 1 条失败未定性/);
});

test('没传 --check 时明确说明退出码不代表闸门', () => {
  const html = renderHtml({ run: run(), triage, plan, problems: [], checkRequested: false, evidence: { enabled: false, byCase: {} } });
  assert.match(html, /未传 --check/);
});

test('事件流超过 200 条：明确说截断，并给完整文件链接', () => {
  const items = Array.from({ length: 250 }, (_, i) => ({ kind: 'console', type: 'log', text: `line ${i}` }));
  const html = renderHtml({
    run: run(), triage, plan, problems: [], checkRequested: false,
    evidence: { enabled: true, byCase: { 'CASE-02': { events: { src: 'evidence/events/CASE-02.jsonl', total: 250, errors: 0, items } } } },
  });
  assert.match(html, /页内只渲染前 200 条/);
  assert.match(html, /href="evidence\/events\/CASE-02\.jsonl"/);
});

test('失败用例即使没有证据，错误详情也要出现', () => {
  const html = renderHtml({
    run: run(), triage, plan, problems: [], checkRequested: false,
    evidence: { enabled: false, byCase: {} },
  });
  assert.match(html, /<h2>失败详情<\/h2>/);
  assert.match(html, /CASE-02 错误详情/);
  assert.match(html, /expect failed/);
});

test('trace 给了可复制命令；缺失时不产生链接', () => {
  const withTrace = renderHtml({
    run: run(), triage, plan, problems: [], checkRequested: false,
    evidence: { enabled: true, byCase: { 'CASE-02': { trace: { src: 'evidence/traces/CASE-02/trace.zip', exists: true } } } },
  });
  assert.match(withTrace, /show-trace evidence\/traces\/CASE-02\/trace\.zip/);

  const missing = renderHtml({
    run: run(), triage, plan, problems: [], checkRequested: false,
    evidence: { enabled: true, byCase: { 'CASE-02': { trace: { src: 'evidence/traces/CASE-02/trace.zip', exists: false } } } },
  });
  assert.match(missing, /这一轮没有 trace/);
  assert.ok(!missing.includes('href="evidence/traces/CASE-02/trace.zip"'));
});
