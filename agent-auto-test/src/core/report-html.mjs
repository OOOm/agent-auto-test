/**
 * HTML 报告渲染（纯函数，零依赖、零 IO）。
 *
 * 边界：这里只把「已经算好的视图模型」变成 HTML 字符串；
 * 读盘、复制证据、拼路径都在 cli 层做完（docs/08：core 不认识项目目录）。
 *
 * 安全：所有动态值过 escapeHtml；不产出任何 <script>、不产出内联事件处理器；
 * href/src 只接受 cli 传进来的白名单相对路径（evidence/…）。
 */

/** HTML 转义：文本与属性共用，先转 & 再转其余 */
export function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

const clip = (s, n) => {
  const t = String(s ?? '');
  return t.length > n ? `${t.slice(0, n)}…（已截断，共 ${t.length} 字符）` : t;
};

const stripId = (title, id) => {
  const t = String(title ?? '');
  const prefix = String(id ?? '');
  if (!prefix || !t.startsWith(prefix)) return t;
  return t.slice(prefix.length).replace(/^\s*[:：]?\s*/, '');
};

const fmtTime = (ts) => {
  try {
    return new Date(ts).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false });
  } catch {
    return String(ts ?? '');
  }
};

const statusText = (s) => ({ passed: '通过', failed: '失败', skipped: '跳过', timedOut: '超时' }[s] ?? '未知');
const statusClass = (s) => ({ passed: 'ok', failed: 'bad', skipped: 'skip', timedOut: 'bad' }[s] ?? 'skip');
const classBadge = (c) => ({ A: 'bad', B: 'warn', C: 'skip' }[c] ?? 'warn');

function headerBlock({ run, plan }) {
  const f = run.fingerprint ?? {};
  const dirty = f.gitDirty === true ? '（工作区有未提交改动）' : '';
  const rows = [
    ['run-id', `\`${run.runId}\``],
    ['功能', plan?.feature ?? '-'],
    ['提交', `${f.gitCommit || '-'}${dirty}`],
    ['环境', `${f.os ?? '-'} · ${f.browser ?? '-'} · node ${f.node ?? '-'} · runner ${f.runner ?? '-'}`],
    ['基地址指纹', f.baseUrlHash ?? '-'],
    ['命令', run.command ?? '-'],
    ['开始时间', fmtTime(run.startedAt)],
    ['耗时', run.durationMs ? `${(run.durationMs / 1000).toFixed(1)} s` : '-'],
  ];
  const total = run.summary?.total ?? 0;
  const passed = run.summary?.passed ?? 0;
  const rate = total ? `${((passed / total) * 100).toFixed(0)}%` : '0%';
  const meta = rows.map(([k, v]) => `<div class="meta"><span>${escapeHtml(k)}</span><b>${escapeHtml(v).replace(/`([^`]+)`/g, '<code>$1</code>')}</b></div>`).join('');
  const nums = [
    ['总数', total], ['通过', passed], ['失败', run.summary?.failed ?? 0],
    ['跳过', run.summary?.skipped ?? 0], ['抖动', run.summary?.flaky ?? 0],
  ].map(([k, v]) => `<div class="num"><b>${escapeHtml(v)}</b><span>${escapeHtml(k)}</span></div>`).join('');
  return { meta, nums, rate };
}

function gateBlock({ problems, checkRequested }) {
  const ok = problems.length === 0;
  const banner = `<div class="banner ${ok ? 'ok' : 'bad'}">交付闸门：${ok ? '通过' : `未通过（${problems.length} 项）`}</div>`;
  const note = checkRequested ? '' : '<p class="hint">未传 --check：退出码不反映闸门状态，页面仅展示。</p>';
  const list = ok
    ? '<p class="hint">六项交付校验通过。</p>'
    : `<ol class="problems">${problems.map((p) => `<li>${escapeHtml(p)}</li>`).join('')}</ol>`;
  return `${banner}${note}${list}`;
}

function resultsTable({ run, evidence }) {
  const cases = run.cases ?? [];
  if (!cases.length) return '<p class="hint">这一轮没有任何用例。</p>';
  const rows = cases.map((c) => {
    const ev = evidence.byCase?.[c.id];
    const chips = [];
    if (ev?.shots?.length) chips.push(`<a href="#evidence-${escapeHtml(c.id)}">截图 ${ev.shots.length}</a>`);
    if (ev?.events) chips.push(`<a href="#evidence-${escapeHtml(c.id)}">事件流</a>`);
    if (ev?.trace?.exists) chips.push(`<a href="#evidence-${escapeHtml(c.id)}">trace</a>`);
    return `<tr>
      <td><code>${escapeHtml(c.id)}</code></td>
      <td>${escapeHtml(clip(stripId(c.title, c.id), 80))}</td>
      <td><span class="pill ${statusClass(c.status)}">${escapeHtml(statusText(c.status))}</span></td>
      <td class="num-cell">${Number(c.durationMs ?? 0)} ms</td>
      <td class="num-cell">${Number(c.retries ?? 0)}</td>
      <td>${chips.join(' · ') || '—'}</td>
    </tr>`;
  }).join('');
  return `<table class="grid"><thead><tr><th>#</th><th>标题</th><th>状态</th><th>耗时</th><th>重试</th><th>证据</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function triageBlock({ run, triage }) {
  const failed = (run.cases ?? []).filter((c) => c.status === 'failed');
  if (!failed.length) return '<p class="hint">无失败用例。</p>';
  if (!triage?.items?.length) {
    return '<p class="bad-text">有失败用例但没有归因记录 —— 交付闸门会拒绝这样的报告。先跑 aat triage --apply。</p>';
  }
  const rows = triage.items.map((it) => `<tr>
    <td><code>${escapeHtml(it.caseId)}</code></td>
    <td><span class="pill ${classBadge(it.class)}">${escapeHtml(it.class ?? '未定性')}</span></td>
    <td class="num-cell">${it.confidence != null ? escapeHtml(it.confidence) : '-'}</td>
    <td>${escapeHtml(clip(it.rationale ?? '', 400))}</td>
    <td>${escapeHtml((it.ruleHits ?? []).join(', ') || '-')}</td>
    <td>${escapeHtml(clip(it.action ?? '-', 160))}</td>
  </tr>`).join('');
  const und = triage.stillUndetermined ?? [];
  const warn = und.length ? `<p class="bad-text">仍有未定性：${escapeHtml(und.join(', '))}</p>` : '';
  return `${warn}<table class="grid"><thead><tr><th>用例</th><th>定性</th><th>置信度</th><th>依据</th><th>规则命中</th><th>建议动作</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function notCoveredBlock({ plan }) {
  const items = plan?.notCovered ?? [];
  if (!items.length) return '<p class="bad-text">（空 —— 交付闸门会拒绝这样的报告）</p>';
  return `<ul>${items.map((n) => `<li><b>${escapeHtml(n.what ?? '')}</b>：${escapeHtml(n.reason ?? '')}</li>`).join('')}</ul>`;
}

const MAX_EVENTS_RENDER = 200;

function eventsBlock(ev) {
  if (!ev) return '';
  const items = ev.items ?? [];
  const shown = items.slice(0, MAX_EVENTS_RENDER);
  const rows = shown.map((e) => {
    const kind = `${e.kind ?? ''}${e.type ? `/${e.type}` : ''}`;
    const detail = e.kind === 'request' || e.kind === 'response'
      ? `${e.method ?? ''} ${e.url ?? ''}${e.status ? ` → ${e.status}` : ''}`
      : (e.text ?? '');
    const bad = e.kind === 'pageerror' || (e.kind === 'console' && e.type === 'error');
    return `<tr class="${bad ? 'row-bad' : ''}"><td class="num-cell">${Number(e.t ?? 0)}</td><td>${escapeHtml(kind)}</td><td class="text">${escapeHtml(clip(detail, 200))}</td></tr>`;
  }).join('');
  if (!items.length) return '<p class="hint">本轮没有网络/控制台事件。</p>';
  const truncated = items.length > shown.length || Boolean(ev.truncated);
  const fullLink = ev.src
    ? `<p class="hint">完整事件流：<a href="${escapeHtml(ev.src)}">${escapeHtml(ev.src.split('/').pop())}</a>（${escapeHtml(items.length)} 条）</p>`
    : '';
  const trunc = truncated
    ? `<p class="hint">页内只渲染前 ${MAX_EVENTS_RENDER} 条，其余请看上面的完整文件。</p>`
    : '';
  return `<details><summary>事件流（${escapeHtml(items.length)} 条 · ${escapeHtml(ev.errors ?? 0)} 个错误）</summary>
    <table class="grid tight"><thead><tr><th>t(ms)</th><th>类型</th><th>内容</th></tr></thead><tbody>${rows}</tbody></table>${trunc}${fullLink}</details>`;
}

function failuresBlock({ run }) {
  const failed = (run.cases ?? []).filter((c) => c.status === 'failed');
  if (!failed.length) return '<p class="hint">无失败用例。</p>';
  return failed.map((c) => `<details class="err" open>
    <summary>${escapeHtml(c.id)} 错误详情</summary>
    <p class="text">${escapeHtml(clip(c.error?.message ?? '（没有错误信息）', 500))}</p>
    ${c.error?.stackFirstLine ? `<pre><code>${escapeHtml(clip(c.error.stackFirstLine, 800))}</code></pre>` : ''}
    ${c.error?.signature ? `<p class="hint">指纹：${escapeHtml(clip(c.error.signature, 200))}</p>` : ''}
  </details>`).join('');
}

function evidenceBlock({ run, evidence }) {
  if (!evidence.enabled) {
    return '<p class="hint">本轮没有证据：runner 未声明证据能力，或生成物里没有 shot()。换栈后如无证据，报告会明确写出，闸门也不把它当通过。</p>';
  }
  const cases = (run.cases ?? []).filter((c) => evidence.byCase?.[c.id]);
  if (!cases.length) return '<p class="hint">本轮没有采集到证据文件。</p>';

  return cases.map((c) => {
    const ev = evidence.byCase[c.id];
    const figs = (ev.shots ?? []).map((s) => `<figure>
      <a href="${escapeHtml(s.src)}"><img src="${escapeHtml(s.src)}" loading="lazy" alt="${escapeHtml(`${c.id} ${s.label}`)}"></a>
      <figcaption>${s.step === 99 ? escapeHtml(clip(s.label, 90)) : `第 ${Number(s.step)} 步 · ${escapeHtml(clip(s.label, 80))}`}</figcaption>
    </figure>`).join('');

    const failureShot = ev.failureShot?.exists
      ? `<h4>失败截图</h4><figure><a href="${escapeHtml(ev.failureShot.src)}"><img src="${escapeHtml(ev.failureShot.src)}" loading="lazy" alt="${escapeHtml(`${c.id} 失败截图`)}"></a><figcaption>失败时的页面</figcaption></figure>`
      : '';

    const trace = ev.trace?.exists
      ? `<h4>Trace</h4>
         <p><a href="${escapeHtml(ev.trace.src)}">下载 trace.zip</a></p>
         <pre><code>npx playwright show-trace ${escapeHtml(ev.trace.src)}</code></pre>
         <p class="hint">项目还在本机时，也可以 <code>aat replay ${escapeHtml(run.runId)}</code>。</p>`
      : '<p class="hint">这一轮没有 trace。</p>';

    const err = c.error
      ? `<details class="err"><summary>错误详情</summary>
           <p class="text">${escapeHtml(clip(c.error.message, 500))}</p>
           <pre><code>${escapeHtml(clip(c.error.stackFirstLine, 800))}</code></pre>
           <p class="hint">指纹：${escapeHtml(clip(c.error.signature, 200))}</p>
         </details>`
      : '';

    return `<section class="case" id="evidence-${escapeHtml(c.id)}">
      <h3>${escapeHtml(c.id)} · ${escapeHtml(clip(stripId(c.title, c.id), 100))} <span class="pill ${statusClass(c.status)}">${escapeHtml(statusText(c.status))}</span></h3>
      ${(ev.shots ?? []).length ? `<h4>步骤截图</h4><div class="shots">${figs}</div>` : '<p class="hint">没有步骤截图。</p>'}
      ${failureShot}
      ${ev.events ? `<h4>事件流</h4>${eventsBlock(ev.events)}` : ''}
      ${trace}
    </section>`;
  }).join('');
}

const CSS = `
:root{--fg:#1f2328;--muted:#57606a;--line:#d8dee4;--bg:#fff;--soft:#f6f8fa;--ok:#1a7f37;--bad:#cf222e;--warn:#9a6700;--blue:#0969da}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:40px 28px 80px}
h1{font-size:26px;margin:0 0 6px}
h2{font-size:19px;margin:36px 0 12px;padding-bottom:6px;border-bottom:1px solid var(--line)}
h3{font-size:16px;margin:24px 0 8px}
h4{font-size:13px;margin:18px 0 8px;color:var(--muted);letter-spacing:.02em}
.meta{display:flex;gap:10px;font-size:13px;color:var(--muted);margin:2px 0}
.meta span{min-width:88px}
.meta b{color:var(--fg);font-weight:500}
.nums{display:flex;gap:28px;margin:22px 0 8px}
.num b{display:block;font-size:26px;line-height:1.2}
.num span{font-size:12px;color:var(--muted)}
.banner{margin:18px 0 8px;padding:10px 14px;border-radius:8px;font-weight:600}
.banner.ok{background:#eaffea;border:1px solid #b7e4b7;color:var(--ok)}
.banner.bad{background:#fff5f5;border:1px solid #ffc9c9;color:var(--bad)}
.problems{margin:8px 0 0 20px;color:var(--bad)}
table.grid{width:100%;border-collapse:collapse;font-size:13.5px;margin:10px 0}
table.grid th,table.grid td{border:1px solid var(--line);padding:7px 10px;text-align:left;vertical-align:top}
table.grid th{background:var(--soft);font-weight:600;white-space:nowrap}
table.grid.tight td,table.grid.tight th{padding:4px 8px}
.num-cell{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.text{white-space:pre-wrap;overflow-wrap:anywhere}
.row-bad td{background:#fff5f5}
.pill{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;font-weight:600;border:1px solid}
.pill.ok{color:var(--ok);border-color:#b7e4b7;background:#eaffea}
.pill.bad{color:var(--bad);border-color:#ffc9c9;background:#fff5f5}
.pill.warn{color:var(--warn);border-color:#e6d08a;background:#fff8e5}
.pill.skip{color:var(--muted);border-color:var(--line);background:var(--soft)}
.shots{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px}
figure{margin:0}
figure img{width:100%;border:1px solid var(--line);border-radius:8px;display:block}
figcaption{font-size:12px;color:var(--muted);margin-top:4px}
details{margin:8px 0;border:1px solid var(--line);border-radius:8px;padding:8px 12px;background:#fcfcfd}
summary{cursor:pointer;font-weight:600;font-size:13.5px}
pre{background:var(--soft);border:1px solid var(--line);border-radius:6px;padding:10px 12px;overflow:auto}
code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.9em}
.hint{color:var(--muted);font-size:13px}
.bad-text{color:var(--bad);font-weight:600}
footer{margin-top:48px;padding-top:14px;border-top:1px solid var(--line);color:var(--muted);font-size:12px}
@media print{.wrap{padding:0}section.case{break-inside:avoid}}
`;

/**
 * @param {{run:object,triage:object,plan:object,problems:string[],checkRequested:boolean,evidence:object}} input
 * @returns {string} 完整 HTML 文档
 */
export function renderHtml({ run, triage, plan, problems = [], checkRequested = false, evidence = { enabled: false, byCase: {} } }) {
  const { meta, nums, rate } = headerBlock({ run, plan });
  const title = `测试报告 · ${plan?.feature ?? ''} ${run.runId ?? ''}`.trim();

  return `<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>${escapeHtml(title)}</title>
<style>${CSS}</style></head>
<body><div class="wrap">
<h1>测试报告 · ${escapeHtml(plan?.feature ?? run.runId ?? '')}</h1>
${meta}
<div class="nums">${nums}</div>
<p class="hint">通过率 ${escapeHtml(rate)}</p>

<h2>交付闸门</h2>
${gateBlock({ problems, checkRequested })}

<h2>结果</h2>
${resultsTable({ run, evidence })}

<h2>失败归因</h2>
${triageBlock({ run, triage })}

<h2>这一轮没测什么</h2>
${notCoveredBlock({ plan })}

<h2>失败详情</h2>
${failuresBlock({ run })}

<h2>证据</h2>
${evidenceBlock({ run, evidence })}

<footer>
run-id <code>${escapeHtml(run.runId ?? '')}</code> · runner ${escapeHtml(run.fingerprint?.runner ?? '-')} ·
由 <code>aat report --html</code> 生成 · 归档请整体打包 <code>test-report/</code> 目录（HTML + evidence/）·
只为真实存在的证据文件生成链接，不会出现死链
</footer>
</div></body></html>`;
}
