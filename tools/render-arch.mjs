#!/usr/bin/env node
/**
 * 生成架构图（SVG，零依赖）。
 *
 *   node tools/render-arch.mjs            → docs/assets/*.svg + architecture.html
 *
 * 为什么生成而不是手画：docs/08 改一次层，图就得跟着改；
 * 手画的图必然和代码脱钩，最后没人信。
 */
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = join(dirname(fileURLToPath(import.meta.url)), '..');
const OUT = join(repoRoot, 'docs/assets');
const VERSION = JSON.parse(readFileSync(join(repoRoot, 'package.json'), 'utf8')).version;
mkdirSync(OUT, { recursive: true });

const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/** 估算中文串宽度（CJK 1em，其余 0.55em） */
const textWidth = (s, size) => {
  let w = 0;
  for (const ch of s) w += /[\u3000-\u9fff\uff00-\uffef]/.test(ch) ? size : size * 0.56;
  return w;
};

function box(x, y, w, h, { title, sub, fill = '#ffffff', stroke = '#c9d1d9', titleSize = 15, subSize = 12.5, accent = '#1f6feb' } = {}) {
  const cx = x + w / 2;
  const hasSub = Boolean(sub);
  const ty = hasSub ? y + h / 2 - 4 : y + h / 2 + 5;
  return `
  <g>
    <rect x="${x}" y="${y}" width="${w}" height="${h}" rx="8" fill="${fill}" stroke="${stroke}" stroke-width="1.2"/>
    <text x="${cx}" y="${ty}" text-anchor="middle" font-size="${titleSize}" font-weight="600" fill="${accent}">${esc(title)}</text>
    ${hasSub ? `<text x="${cx}" y="${ty + 19}" text-anchor="middle" font-size="${subSize}" fill="#57606a">${esc(sub)}</text>` : ''}
  </g>`;
}

const arrow = (x1, y1, x2, y2, { dashed = false, color = '#8b949e' } = {}) => `
  <line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${color}" stroke-width="1.4"
        ${dashed ? 'stroke-dasharray="4 3"' : ''} marker-end="url(#arrow)"/>`;

const label = (x, y, text, { size = 12.5, fill = '#57606a', anchor = 'start', weight = 400 } = {}) =>
  `<text x="${x}" y="${y}" font-size="${size}" fill="${fill}" text-anchor="${anchor}" font-weight="${weight}">${esc(text)}</text>`;

const sectionTitle = (x, y, num, text) =>
  `${label(x, y, num, { size: 13, fill: '#8b949e', weight: 700 })}${label(x + 26, y, text, { size: 16, fill: '#1f2328', weight: 600 })}`;

const DEFS = `
  <defs>
    <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="#8b949e"/>
    </marker>
    <marker id="arrowRed" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="#cf222e"/>
    </marker>
  </defs>`;

const FONT = `-apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif`;

// ─────────────────────────────────────────────────────────────
// 1. 分层
// ─────────────────────────────────────────────────────────────
function layersSvg() {
  const W = 1240;
  const parts = [];
  parts.push(sectionTitle(60, 44, '01', '分层：依赖只能向下'));

  parts.push(box(60, 62, 1120, 76, {
    title: '模型（CodeBuddy 里的 AI）—— 只做决策，不写 locator、不改生成物',
    sub: 'SKILL.md · references/ · plan.json（人确认的清单）',
    fill: '#f6f8fa', accent: '#1f2328',
  }));
  parts.push(arrow(620, 138, 620, 168));

  const layers = [
    ['bin/aat.mjs', '查表 · 兜底 · 渲染 · 收口退出码（全仓唯一 process.exit 出口）', 64],
    ['cli/', '命令注册表（implemented 由表算出）· 参数解析 · 人读渲染', 64],
    ['core/', 'errors · paths · config · audit · validate · facts · plan · gen · verify · triage · report（纯逻辑，不碰子进程）', 84],
    ['adapters/', 'browser（lib=playwright-core / cli=@playwright/cli）· runner（@playwright/test）· report（markdown）', 84],
    ['schemas/', '6 份 JSON Schema：facts / plan / run / triage / decision / log', 56],
  ];
  let y = 168;
  for (const [title, sub, h] of layers) {
    parts.push(box(60, y, 1120, h, { title, sub, fill: '#ffffff' }));
    y += h + 12;
  }

  // 产物行
  const outY = y + 24;
  parts.push(label(60, outY - 8, '产物（谁写谁负责，.aat/ 不进版本库）', { size: 13, fill: '#57606a', weight: 600 }));
  const outs = [
    ['.aat/facts/*.json', 'recon 写：带编号的锚点'],
    ['plan.json', '人确认：测什么（唯一真相）'],
    ['tests/ · support/', 'gen 写：不许手改'],
    ['test-report/', 'report 写：三段式报告'],
  ];
  const bw = 268;
  outs.forEach(([t, s], i) => {
    parts.push(box(60 + i * (bw + 16), outY, bw, 58, { title: t, sub: s, fill: '#f6f8fa', accent: '#0a3069', titleSize: 13.5, subSize: 11.5 }));
  });

  const H = outY + 58 + 34;
  return { svg: `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" font-family='${FONT}'>
${DEFS}
<rect width="${W}" height="${H}" fill="#ffffff"/>
${parts.join('\n')}
</svg>`, W, H };
}

// ─────────────────────────────────────────────────────────────
// 2. 一条命令的数据流
// ─────────────────────────────────────────────────────────────
function flowSvg() {
  const W = 1240;
  const parts = [];
  parts.push(sectionTitle(60, 44, '02', '一条命令的数据流'));

  const steps = ['argv', 'args\n解析', 'config\n读取', '命令模块', 'core / adapters', 'schema\n校验', 'audit.end\n+ 渲染', '退出码'];
  const bw = 128;
  const gap = 16;
  const y = 80;
  steps.forEach((s, i) => {
    const x = 60 + i * (bw + gap);
    const [title, sub] = s.split('\n');
    parts.push(box(x, y, bw, 66, { title: title, sub: sub ?? '', fill: i === 3 ? '#eef4ff' : '#ffffff', titleSize: 13.5, subSize: 11.5 }));
    if (i < steps.length - 1) parts.push(arrow(x + bw + 2, y + 33, x + bw + gap - 2, y + 33));
  });

  parts.push(label(60, y + 104, '失败一律走 AatError：code 前缀决定退出码（usage 2 / content 1 / env 3 / human 4 / internal 1），诊断进 stderr。', { size: 13 }));
  parts.push(label(60, y + 126, '--json 时 stdout 只写一行 JSON（成功是 data，失败是 {error:{code,message,fix,detail}}），消费方永远能 JSON.parse。', { size: 13 }));

  const H = y + 160;
  return { svg: `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" font-family='${FONT}'>
${DEFS}
<rect width="${W}" height="${H}" fill="#ffffff"/>
${parts.join('\n')}
</svg>`, W, H };
}

// ─────────────────────────────────────────────────────────────
// 3. 阶段链路与硬停
// ─────────────────────────────────────────────────────────────
function stagesSvg() {
  const W = 1240;
  const parts = [];
  parts.push(sectionTitle(60, 44, '03', '八个阶段：plan 是唯一必须人确认的关，四处硬停'));

  const stages = [
    ['ingest', '可选：导入 Excel/Word', false],
    ['doctor', '环境体检', true],
    ['recon', '看清页面 → 事实卡', true],
    ['plan', '清单 + 人确认', false],
    ['gen', '按清单渲染', false],
    ['run', '执行', true],
    ['triage', '失败归因', true],
    ['report', '交付闸门', false],
  ];
  const bw = 128;
  const gap = 12;
  stages.forEach(([name, sub, stop], i) => {
    const x = 60 + i * (bw + gap);
    parts.push(box(x, 78, bw, 74, {
      title: name,
      sub,
      fill: stop ? '#fff5f5' : '#ffffff',
      stroke: stop ? '#cf222e' : '#c9d1d9',
      accent: stop ? '#a40e26' : '#1f6feb',
      titleSize: 14,
      subSize: 11,
    }));
    if (i < stages.length - 1) parts.push(arrow(x + bw + 1, 115, x + bw + gap - 1, 115));
  });

  parts.push(label(60, 180, '硬停（红框）：doctor 缺件 exit 3 · recon 需登录 exit 4 · run 需人工 exit 4 · triage 仍有未定性 exit 1。停下转述给人，不许自己想办法。', { size: 13, fill: '#a40e26' }));
  parts.push(label(60, 204, '人确认：plan 是唯一必须人过的关；report 强制写「这一轮没测什么」，不写不出报告。', { size: 13 }));
  parts.push(label(60, 228, '闭环反馈：triage 的结论回写 plan（用例错 → 改用例；产品坏 → 保留红），下一轮才不重复踩。', { size: 13 }));

  const H = 262;
  return { svg: `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" font-family='${FONT}'>
${DEFS}
<rect width="${W}" height="${H}" fill="#ffffff"/>
${parts.join('\n')}
</svg>`, W, H };
}

const a = layersSvg();
const b = flowSvg();
const c = stagesSvg();

writeFileSync(join(OUT, 'arch-layers.svg'), a.svg);
writeFileSync(join(OUT, 'arch-flow.svg'), b.svg);
writeFileSync(join(OUT, 'arch-stages.svg'), c.svg);

// 一页看全：可直接打开/打印
const page = `<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>agent-auto-test · 架构图</title>
<style>
  body{margin:0;background:#fff;color:#1f2328;
       font:15px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
  .wrap{max-width:1320px;margin:0 auto;padding:40px 32px 80px}
  h1{font-size:26px;margin:0 0 6px}
  .sub{color:#57606a;font-size:13px;margin-bottom:28px}
  figure{margin:0 0 12px;padding:20px 16px;border:1px solid #e3e6ea;border-radius:12px}
  img{display:block;width:100%;height:auto}
  figcaption{margin-top:12px;color:#57606a;font-size:13px}
  @media print{body{padding:0}.wrap{padding:12px}figure{break-inside:avoid;border:0;padding:0 0 8px}}
</style></head>
<body><div class="wrap">
  <h1>agent-auto-test · 架构图</h1>
  <div class="sub">v${VERSION} · 生成于 tools/render-arch.mjs · 与 docs/08-IMPLEMENTATION.md 同源</div>
  <figure><img src="arch-layers.svg" alt="分层架构">
    <figcaption><b>分层</b>：模型只做决策；<code>bin</code> 只做查表与收口；<code>core</code> 不碰子进程；<code>adapters</code> 是唯一接触外部技术栈的地方。<code>tools/check-layers.mjs</code> 把这条规则变成可执行检查。</figcaption></figure>
  <figure><img src="arch-flow.svg" alt="一条命令的数据流">
    <figcaption><b>数据流</b>：退出码由 <code>code</code> 前缀推导，命令不自己 <code>process.exit()</code>；<code>--json</code> 与失败路径都保证 stdout 可解析。</figcaption></figure>
  <figure><img src="arch-stages.svg" alt="阶段链路">
    <figcaption><b>阶段</b>：红框是硬停；<code>plan</code> 是唯一必须人过的关；<code>report</code> 不写"没测什么"就不出报告。</figcaption></figure>
</div></body></html>`;
writeFileSync(join(OUT, 'architecture.html'), page);

console.log(`已生成：docs/assets/{arch-layers,arch-flow,arch-stages}.svg + architecture.html`);
console.log(`  尺寸：${a.W}×${a.H} / ${b.W}×${b.H} / ${c.W}×${c.H}`);
