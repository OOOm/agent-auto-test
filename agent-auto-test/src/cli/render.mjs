/**
 * 输出渲染：--json 时只吐 JSON（诊断一律 stderr），否则走命令自己的 render()。
 *
 * 约定见 docs/08-IMPLEMENTATION.md：payload 为 null 时不输出任何东西（失败场景）。
 */

export function render(ctx, mod, payload) {
  if (payload === null || payload === undefined) return;
  if (ctx.flags.json) {
    process.stdout.write(`${JSON.stringify(payload)}\n`);
    return;
  }
  const text = mod?.render ? mod.render(payload, ctx) : JSON.stringify(payload, null, 2);
  if (text) process.stdout.write(`${text}\n`);
}

/** 简单表格：列宽按内容自适应 */
export function table(headers, rows) {
  const all = [headers, ...rows].map((r) => r.map((c) => String(c ?? '')));
  const widths = headers.map((_, i) => Math.max(...all.map((r) => [...r[i]].length)));
  const pad = (s, w) => s + ' '.repeat(Math.max(0, w - [...s].length));
  return [headers, headers.map((_, i) => '─'.repeat(widths[i])), ...rows]
    .map((r, idx) => r.map((c, i) => pad(String(c ?? ''), widths[i])).join('  ').trimEnd())
    .join('\n');
}

export const kv = (pairs) => pairs.map(([k, v]) => `${k}：${v}`).join('\n');
