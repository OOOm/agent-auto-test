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

/** 显示宽度：CJK/全角算 2 列，其余 1 列（否则中文表格永远对不齐） */
export function width(str) {
  let w = 0;
  for (const ch of String(str ?? '')) {
    const c = ch.codePointAt(0);
    w += (c >= 0x1100 && c <= 0x115f)
      || (c >= 0x2e80 && c <= 0xa4cf)
      || (c >= 0xac00 && c <= 0xd7a3)
      || (c >= 0xf900 && c <= 0xfaff)
      || (c >= 0xfe30 && c <= 0xfe6f)
      || (c >= 0xff00 && c <= 0xff60)
      || (c >= 0xffe0 && c <= 0xffe6) ? 2 : 1;
  }
  return w;
}

/** 简单表格：列宽按显示宽度自适应 */
export function table(headers, rows) {
  const body = rows.map((r) => r.map((c) => String(c ?? '')));
  const widths = headers.map((h, i) => Math.max(width(h), ...body.map((r) => width(r[i]))));
  const pad = (s, w) => s + ' '.repeat(Math.max(0, w - width(s)));
  return [headers, headers.map((_, i) => '─'.repeat(widths[i])), ...body]
    .map((r) => r.map((c, i) => pad(String(c ?? ''), widths[i])).join('  ').trimEnd())
    .join('\n');
}

export const kv = (pairs) => pairs.map(([k, v]) => `${k}：${v}`).join('\n');
