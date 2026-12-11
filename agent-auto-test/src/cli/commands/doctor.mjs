/**
 * aat doctor —— 环境自检。每项独立探测，互不阻塞；缺件时给一句可执行的 fix。
 *
 * 契约见 docs/02-CLI-CONTRACT.md：blocking 非空 → 退出码 3（硬停，模型不许自己装东西）。
 * 所有探针都不能"假装成功"：探测不到就 ok:false 或 ok:null（跳过并说明）。
 */
import { arch, platform } from 'node:os';
import { existsSync, mkdirSync, rmSync, statfsSync } from 'node:fs';
import { join, relative } from 'node:path';
import { npmVersion } from '../../adapters/system/probe.mjs';
import { resolvePlaywrightCore } from '../../adapters/browser/playwright-lib.mjs';
import { createRequire } from 'node:module';
import { request as httpRequest } from 'node:http';
import { request as httpsRequest } from 'node:https';
import { EXIT } from '../../core/errors.mjs';
import { aatDir, SKILL_ROOT } from '../../core/paths.mjs';
import { table } from '../render.mjs';

export const meta = {
  name: 'doctor',
  summary: '环境自检，逐项 probe',
  usage: 'aat doctor [--json]',
};

function probeNode() {
  const major = Number(process.version.replace(/^v/, '').split('.')[0]);
  return {
    name: 'node',
    ok: major >= 20,
    blocking: true,
    detail: `${process.version} (${platform()}-${arch()})`,
    fix: major >= 20 ? '' : '装 Node 20 或更新版本；公司内网用离线安装包，别用 nvm 自动下载',
  };
}

function probeNpm() {
  const v = npmVersion();
  return v
    ? { name: 'npm', ok: true, blocking: true, detail: `npm ${v}`, fix: '' }
    : {
      name: 'npm',
      ok: false,
      blocking: true,
      detail: 'npm 不可用',
      fix: '确认 Node 安装包含 npm；公司机器常见是 PATH 没带 npm',
    };
}

function resolvePkg(root, name) {
  const require = createRequire(join(root, 'package.json'));
  try { return require.resolve(name); } catch { /* 继续找 */ }
  try {
    const req2 = createRequire(join(SKILL_ROOT, 'package.json'));
    return req2.resolve(name);
  } catch { return null; }
}

export function probeBrowserCore(ctx, resolve = resolvePlaywrightCore) {
  const driver = ctx.config.browser?.driver ?? 'lib';
  if (driver === 'cli') {
    return { name: 'browser-core', ok: true, blocking: false, detail: 'driver=cli，不需要 playwright-core', fix: '' };
  }
  try {
    const entry = resolve(ctx.root);
    return { name: 'browser-core', ok: true, blocking: true, detail: relative(ctx.root, entry) || entry, fix: '' };
  } catch (e) {
    return {
      name: 'browser-core',
      ok: false,
      blocking: true,
      detail: '找不到 playwright-core（recon 会崩）',
      fix: e.fix ?? '在项目里 npm i -D @playwright/test，或把 browser.driver 改成 cli',
    };
  }
}

function probePlaywrightTest(ctx) {
  const hit = resolvePkg(ctx.root, '@playwright/test');
  return {
    name: 'playwright-test',
    ok: Boolean(hit),
    blocking: true,
    detail: hit ?? '未找到 @playwright/test',
    fix: hit ? '' : `在项目里装：npm i -D @playwright/test（公司机器走内网源，见 references/company-env.md）`,
  };
}

function findOnPath(bin) {
  const pathEnv = process.env.PATH ?? '';
  const exts = platform() === 'win32' ? ['.cmd', '.exe', '.bat', ''] : [''];
  for (const dir of pathEnv.split(platform() === 'win32' ? ';' : ':')) {
    if (!dir) continue;
    for (const ext of exts) {
      const p = join(dir, bin + ext);
      if (existsSync(p)) return p;
    }
  }
  return null;
}

function probePlaywrightCli(ctx) {
  const driver = ctx.config.browser?.driver ?? 'lib';
  const cfg = ctx.config.browser?.cli;
  if (!cfg && driver !== 'cli') {
    // DECISION-005：lib 驱动不依赖 CLI，这一项只作提示，不算阻塞
    const hit = findOnPath('playwright-cli');
    return {
      name: 'playwright-cli',
      ok: hit ? true : null,
      blocking: false,
      detail: hit ? `${hit}（driver=lib，非必需）` : `未安装（driver=lib，非必需）`,
      fix: hit ? '' : '要切到 cli 驱动时再装：npm i -D @playwright/cli',
    };
  }
  if (cfg) {
    return {
      name: 'playwright-cli',
      ok: existsSync(cfg),
      blocking: true,
      detail: existsSync(cfg) ? `${cfg}（来自配置）` : `${cfg} 不存在`,
      fix: existsSync(cfg) ? '' : '改 .aat/config.json 的 browser.cli，或删掉它改用 PATH 里的 playwright-cli',
    };
  }
  const hit = findOnPath('playwright-cli')
    ?? [join(ctx.root, 'node_modules/.bin/playwright-cli'), join(SKILL_ROOT, 'node_modules/.bin/playwright-cli')]
      .find((p) => existsSync(p));
  return {
    name: 'playwright-cli',
    ok: Boolean(hit),
    blocking: true,
    detail: hit ?? '未找到 playwright-cli',
    fix: hit ? '' : `装真包（不是 playwright-cli）：npm i -D @playwright/cli`,
  };
}

function probeBrowser(ctx) {
  const channel = ctx.config.browser?.channel ?? 'chrome';
  const candidates = {
    darwin: [
      '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
      '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    ],
    win32: [
      'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
      'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
    ],
    linux: ['/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/microsoft-edge'],
  }[platform()] ?? [];
  const found = candidates.filter((p) => existsSync(p));
  const ok = found.length > 0;
  const edge = found.some((p) => /edge/i.test(p));
  return {
    name: 'browser',
    ok,
    blocking: true,
    detail: ok ? found.join(' · ') : `未找到 Chrome/Edge（配置的 channel=${channel}）`,
    fix: ok
      ? ''
      : '装 Chrome 或 Edge（公司机器一般已有 Edge）；装完把 .aat/config.json 的 browser.channel 改成 msedge',
  };
}

function probeBaseUrl(ctx) {
  const url = ctx.config.baseUrl;
  if (!url) {
    return {
      name: 'baseUrl',
      ok: null,
      blocking: false,
      detail: '未配置（用脚手架自带演示页时可以不管）',
      fix: '在 .aat/config.json 里写 baseUrl，或设置环境变量 AAT_BASE_URL',
    };
  }
  return new Promise((resolveProbe) => {
    const u = new URL(url);
    const mod = u.protocol === 'https:' ? httpsRequest : httpRequest;
    const req = mod(url, { method: 'GET', timeout: 3000 }, (res) => {
      res.resume();
      resolveProbe({ name: 'baseUrl', ok: true, blocking: false, detail: `${url} → HTTP ${res.statusCode}`, fix: '' });
    });
    req.on('timeout', () => { req.destroy(); resolveProbe({ name: 'baseUrl', ok: false, blocking: false, detail: `${url} 超时`, fix: '确认在内网/VPN，或先把 baseUrl 改成演示页' }); });
    req.on('error', (e) => resolveProbe({ name: 'baseUrl', ok: false, blocking: false, detail: `${url} → ${e.code ?? e.message}`, fix: '确认地址与网络；证书问题请看 cert 这一项' }));
    req.end();
  });
}

function probeCert(ctx) {
  const url = ctx.config.baseUrl ?? '';
  if (!url.startsWith('https://')) {
    return { name: 'cert', ok: null, blocking: false, detail: '非 https，跳过', fix: '' };
  }
  return { name: 'cert', ok: null, blocking: false, detail: '与 baseUrl 连通性同批复用（v0.1 不单独验链）', fix: '' };
}

function probeWrite(ctx) {
  const dir = join(aatDir(ctx.root), '.doctor-probe');
  try {
    mkdirSync(dir, { recursive: true });
    rmSync(dir, { recursive: true, force: true });
    return { name: 'write', ok: true, blocking: true, detail: `${aatDir(ctx.root)} 可写`, fix: '' };
  } catch (e) {
    return {
      name: 'write',
      ok: false,
      blocking: true,
      detail: `${aatDir(ctx.root)} 不可写：${e.code ?? e.message}`,
      fix: '换一个可写目录（--cwd），或修目录权限',
    };
  }
}

function probeDisk(ctx) {
  try {
    const st = statfsSync(ctx.root);
    const freeGb = (st.bavail * st.bsize) / 1e9;
    return {
      name: 'disk',
      ok: freeGb >= 0.2,
      blocking: false,
      detail: `剩余 ${freeGb.toFixed(1)} GB`,
      fix: freeGb >= 0.2 ? '' : '清出至少 200 MB（trace 与截图会占空间）',
    };
  } catch {
    return { name: 'disk', ok: null, blocking: false, detail: '无法读取磁盘信息', fix: '' };
  }
}

export async function run(ctx) {
  const probes = [
    probeNode(),
    probeNpm(),
    probePlaywrightTest(ctx),
    probeBrowserCore(ctx),
    probePlaywrightCli(ctx),
    probeBrowser(ctx),
    await probeBaseUrl(ctx),
    probeCert(ctx),
    probeWrite(ctx),
    probeDisk(ctx),
  ];
  const blocking = probes.filter((p) => p.ok === false && p.blocking).map((p) => p.name);
  const data = {
    ok: blocking.length === 0,
    blocking,
    implemented: (await import('../registry.mjs')).implemented(),
    probes,
  };
  return { data, exitCode: blocking.length ? EXIT.ENV : EXIT.OK };
}

export function render(d) {
  const rows = d.probes.map((p) => [
    p.ok === true ? '✓' : p.ok === null ? '–' : '✗',
    p.name,
    p.detail,
    p.ok === false ? p.fix : '',
  ]);
  const head = d.ok
    ? '环境自检通过'
    : `环境自检未通过：${d.blocking.join(', ')}（退出码 3，先补这些再继续）`;
  return `${head}\n\n${table(['', '探针', '结果', '怎么修'], rows)}`;
}
