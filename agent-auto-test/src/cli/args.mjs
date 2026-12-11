/**
 * argv 解析：全局 flag + 子命令 flag，不做语义判断（那是命令自己的事）。
 *
 * 约定见 docs/02-CLI-CONTRACT.md：
 *   --json / --cwd <dir> / --dry-run / --no-log / --help 是所有命令通用
 *   其余 --key value 或 --key=value 原样收进 flags（camelCase）
 */
const BOOL = new Set(['json', 'dry-run', 'no-log', 'help', 'probe', 'force', 'smoke', 'apply', 'check', 'follow', 'resume', 'html']);

const camel = (s) => s.replace(/-([a-z])/g, (_, c) => c.toUpperCase());

export function parse(argv) {
  const flags = {};
  const positional = [];
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--') { positional.push(...argv.slice(i + 1)); break; }
    if (arg.startsWith('--')) {
      const body = arg.slice(2);
      const eq = body.indexOf('=');
      if (eq > -1) {
        flags[camel(body.slice(0, eq))] = body.slice(eq + 1);
        continue;
      }
      const key = camel(body);
      if (BOOL.has(body)) { flags[key] = true; continue; }
      const next = argv[i + 1];
      if (next === undefined || next.startsWith('--')) { flags[key] = true; continue; }
      flags[key] = next;
      i += 1;
      continue;
    }
    if (arg === '-h') { flags.help = true; continue; }
    positional.push(arg);
  }
  return { command: positional[0] ?? null, sub: positional[1] ?? null, flags, positional };
}
