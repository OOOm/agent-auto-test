#!/usr/bin/env node
/**
 * aat —— agent-auto-test 的命令入口。契约见 docs/02-CLI-CONTRACT.md。
 *
 * 退出码：0 成功 / 1 内容不达标 / 2 用法错误 / 3 环境不满足 / 4 需人工介入
 *
 * 当前可用：ingest（含 --probe）、version
 * 未实现：其余子命令一律退出码 2 并显式说明 —— 宁可明显坏，不许假装好。
 */
import { existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { ingest, probe } from '../src/ingest/index.mjs';
import { createLogger } from '../src/core/audit.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const pkg = { name: 'agent-auto-test', version: '0.1.0' };

const IMPLEMENTED = ['ingest', 'version'];
const PLANNED = ['doctor', 'init', 'recon', 'decide', 'plan', 'gen', 'verify', 'run', 'triage', 'report', 'log'];

const EXIT = { ok: 0, content: 1, usage: 2, env: 3, human: 4 };

function parseArgs(argv) {
  const flags = {};
  const positional = [];
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--json') flags.json = true;
    else if (arg === '--probe') flags.probe = true;
    else if (arg === '--no-log') flags.noLog = true;
    else if (arg === '--help' || arg === '-h') flags.help = true;
    else if (arg.startsWith('--')) {
      const key = arg.slice(2);
      const next = argv[i + 1];
      if (next === undefined || next.startsWith('--')) flags[key] = true;
      else { flags[key] = next; i += 1; }
    } else positional.push(arg);
  }
  return { flags, positional };
}

function out(flags, payload, render) {
  if (flags.json) {
    process.stdout.write(`${JSON.stringify(payload)}\n`);
  } else {
    process.stdout.write(`${render(payload)}\n`);
  }
}

function clip(text, width) {
  const s = String(text ?? '');
  return s.length <= width ? s.padEnd(width) : `${s.slice(0, width - 1)}…`;
}

function renderProbe(report) {
  const lines = [];
  lines.push(`扫描目录：${report.source}`);
  lines.push('');
  if (!report.files.length) {
    lines.push('没找到 .xlsx / .docx。目录对吗？');
  }
  for (const f of report.files) {
    if (f.error) {
      lines.push(`✗ ${f.path}`);
      lines.push(`    解析失败：${f.error}`);
      continue;
    }
    if (f.kind === 'cases') {
      lines.push(`■ ${f.path}  (${(f.bytes / 1024).toFixed(1)} KB, sha256 ${f.sha256})`);
      const okSheets = f.sheets.filter((s) => s.ok);
      lines.push(`  sheet 共 ${f.sheets.length} 个，识别为用例表 ${okSheets.length} 个`);
      for (const s of f.sheets) {
        if (!s.ok) {
          lines.push(`  · ${s.name}：未识别表头，跳过`);
          continue;
        }
        lines.push(`  · ${s.name}：表头在第 ${s.headerRow} 行，${s.rowCount} 条用例`);
        lines.push(`      认到的列：${s.fields.join(', ')}`);
        if (s.unmapped.length) lines.push(`      未识别列：${s.unmapped.join('、')}（不影响其他列；需要时在 .aat/config.json 里补同义词）`);
      }
    } else {
      lines.push(`■ ${f.path}  (${(f.bytes / 1024).toFixed(1)} KB, sha256 ${f.sha256})`);
      lines.push(`  标题：${f.title || '(无)'}`);
      lines.push(`  章节：${f.outline.length} 个，步骤：${f.stats.steps}，表格：${f.stats.tables}，图片：${f.stats.images}`);
      for (const s of f.outline.slice(0, 12)) {
        lines.push(`    ${'  '.repeat(Math.max(0, s.level - 1))}- ${s.heading}`);
      }
      const q = f.quotedTexts.slice(0, 8);
      if (q.length) lines.push(`  可能的文案（断言期望值候选）：${q.join(' / ')}`);
    }
  }
  if (report.skipped.length) {
    lines.push('');
    for (const s of report.skipped) lines.push(`! 跳过 ${s.path}：${s.reason}`);
  }
  lines.push('');
  lines.push('确认无误后跑：aat ingest --source <同目录>');
  return lines.join('\n');
}

function renderIngest(r) {
  const lines = [];
  lines.push(`已写入：${r.outDir}/`);
  lines.push(`  cases.json   用例 ${r.totals.cases} 条（${r.totals.caseSheets}/${r.totals.sheets} 个 sheet 识别为用例表）`);
  lines.push(`  manual.json  手册 ${r.totals.manuals} 份，章节 ${r.totals.manualSections} 个`);
  lines.push(`  index.json   输入 ${r.inputs.length} 个文件（含 sha256，可复核）`);
  if (r.warnings.length) {
    lines.push('');
    lines.push(`警告 ${r.warnings.length} 条：`);
    for (const w of r.warnings.slice(0, 15)) lines.push(`  - [${w.code}] ${w.file}: ${w.message}`);
    if (r.warnings.length > 15) lines.push(`  … 还有 ${r.warnings.length - 15} 条，见 index.json`);
  }
  if (r.skipped.length) {
    lines.push('');
    for (const s of r.skipped) lines.push(`! 跳过 ${s.path}：${s.reason}`);
  }
  return lines.join('\n');
}

function help() {
  return [
    'aat —— AI 辅助端到端测试的工具入口',
    '',
    '用法：',
    '  aat ingest --source <目录> [--probe] [--out .aat/sources] [--json]',
    '  aat version',
    '',
    `已实现：${IMPLEMENTED.join(', ')}`,
    `未实现：${PLANNED.join(', ')}（见 docs/06-ROADMAP.md，未实现时会以退出码 2 拒绝）`,
    '',
    '退出码：0 成功 / 1 内容不达标 / 2 用法错误 / 3 环境不满足 / 4 需人工介入',
  ].join('\n');
}

function main() {
  const [command, ...rest] = process.argv.slice(2);
  const { flags } = parseArgs(rest);

  if (!command || command === 'help' || flags.help) {
    process.stdout.write(`${help()}\n`);
    return EXIT.ok;
  }

  if (command === 'version') {
    out(flags, { name: pkg.name, version: pkg.version, implemented: IMPLEMENTED, planned: PLANNED }, (p) =>
      `${p.name} ${p.version}`);
    return EXIT.ok;
  }

  if (command === 'ingest') {
    const source = typeof flags.source === 'string' ? flags.source : null;
    if (!source) {
      process.stderr.write('用法：aat ingest --source <目录> [--probe] [--json]\n');
      return EXIT.usage;
    }

    const cwd = typeof flags.cwd === 'string' ? resolve(flags.cwd) : process.cwd();
    if (!existsSync(resolve(cwd, source))) {
      process.stderr.write(`目录不存在：${source}\n`);
      return EXIT.usage;
    }

    const logger = flags.noLog ? null : createLogger({ cwd });
    try {
      if (flags.probe) {
        const report = probe({ source, cwd });
        logger?.event('source.probe', { source, files: report.files.length, skipped: report.skipped.length });
        out(flags, report, renderProbe);
        logger?.end(EXIT.ok, { files: report.files.length });
        return EXIT.ok;
      }

      const result = ingest({ source, cwd, out: typeof flags.out === 'string' ? flags.out : '.aat/sources' });
      logger?.event('source.scan', { source, inputs: result.inputs.map((i) => ({ path: i.path, sha256: i.sha256 })) });
      logger?.event('parse.result', {
        totals: result.totals,
        warnings: result.warnings.length,
        skipped: result.skipped.length,
      });
      out(flags, result, renderIngest);
      const exitCode = result.totals.cases === 0 ? EXIT.content : EXIT.ok;
      logger?.end(exitCode, result.totals);
      return exitCode;
    } catch (err) {
      logger?.event('error', { message: err.message });
      logger?.end(EXIT.env, { error: err.message });
      process.stderr.write(`解析失败：${err.message}\n`);
      return EXIT.env;
    }
  }

  if (PLANNED.includes(command)) {
    process.stderr.write(
      `子命令 ${command} 尚未实现（当前只有 ${IMPLEMENTED.join(', ')}）。\n` +
      `请按 SKILL.md 的「手工兜底」执行，或在 docs/06-ROADMAP.md 查计划。\n`,
    );
    return EXIT.usage;
  }

  process.stderr.write(`未知子命令：${command}\n\n${help()}\n`);
  return EXIT.usage;
}

process.exit(main());
