#!/usr/bin/env node
/**
 * aat —— 命令入口。契约见 docs/02-CLI-CONTRACT.md，架构见 docs/08-IMPLEMENTATION.md。
 *
 * 这个文件只做四件事：读表、兜底、渲染、收口退出码。
 * 不准在这里写业务判断，也不准在别处调 process.exit()。
 */
import { parse } from '../src/cli/args.mjs';
import { load, implemented, PLANNED } from '../src/cli/registry.mjs';
import { render, table } from '../src/cli/render.mjs';
import { AatError, EXIT } from '../src/core/errors.mjs';
import { createLogger } from '../src/core/audit.mjs';
import { loadConfig } from '../src/core/config.mjs';
import { projectRoot } from '../src/core/paths.mjs';

function help() {
  const rows = [
    ['version', '打印版本与已实现命令'],
    ['doctor', '环境自检，逐项 probe（退出码 3 = 有阻塞缺件）'],
    ['init', '把测试工程模板拷进项目'],
    ['ingest', '解析 Excel/Word 用例与手册'],
    ['log', '查审计日志：list / show <run-id> / decisions'],
  ];
  const planned = PLANNED.map((p) => `· ${p}（未实现）`).join('\n');
  return [
    'aat —— AI 辅助 Web 端到端测试',
    '',
    '用法：aat <command> [options]',
    '',
    table(['命令', '说明'], rows),
    '',
    `未实现（运行 exit 2）：\n${planned}`,
    '',
    '全局参数：--json  --cwd <dir>  --dry-run  --no-log  --help',
    '退出码：0 成功 / 1 内容不达标 / 2 用法错误 / 3 环境不满足 / 4 需人工介入',
  ].join('\n');
}

function commandHelp(meta) {
  return [
    `${meta.name} —— ${meta.summary}`,
    '',
    `用法：${meta.usage}`,
    '',
    '全局参数：--json  --cwd <dir>  --dry-run  --no-log  --help',
  ].join('\n');
}

async function main(argv) {
  let payload = null;
  let exitCode = EXIT.OK;
  let ctx = null;
  let mod = null;
  let logger = null;

  try {
    const { command, flags, positional } = parse(argv);
    if (!command) {
      process.stdout.write(`${help()}\n`);
      return flags.help ? EXIT.OK : EXIT.USAGE;
    }

    const root = projectRoot(flags.cwd);
    const { config } = loadConfig(root);
    ctx = { flags, positional, sub: positional[1] ?? null, command, root, config, argv };

    mod = await load(command); // 未知/未实现的命令在这里抛 usage.*
    if (flags.help) {
      process.stdout.write(`${commandHelp(mod.meta)}\n`);
      return EXIT.OK;
    }

    if (!flags.noLog) {
      logger = createLogger({
        root,
        command,
        argv,
        redact: Boolean(config.guards?.redactLogs),
      });
      ctx.log = logger;
    }

    const started = Date.now();
    const result = await mod.run(ctx);
    payload = result?.data ?? null;
    exitCode = result?.exitCode ?? EXIT.OK;
    logger?.end(exitCode, { durationMs: Date.now() - started });
  } catch (err) {
    const e = err instanceof AatError
      ? err
      : new AatError('internal.unexpected', String(err?.message ?? err), {
        detail: { stack: String(err?.stack ?? '').split('\n').slice(0, 6) },
        fix: '这是 bug，请把 .aat/logs/ 下的日志附上提 issue',
      });
    payload = e.detail ?? null;
    exitCode = e.exitCode;
    logger?.end(exitCode, { error: e.code });
    console.error(`${e.code}: ${e.message}`);
    if (e.fix) console.error(`修复：${e.fix}`);
  }

  if (ctx) render(ctx, mod, payload);
  return exitCode;
}

main(process.argv.slice(2)).then(
  (code) => { process.exitCode = code; },
  (err) => {
    // main 已经兜住业务错误；走到这里说明兜底本身坏了
    console.error(`internal.bootstrap: ${err?.message ?? err}`);
    process.exitCode = EXIT.CONTENT;
  },
);
