/**
 * 错误模型：全仓退出码的唯一映射处。
 *
 * 设计见 docs/08-IMPLEMENTATION.md「错误模型」。
 *   code 用「前缀.细节」，前缀决定退出码；命令不自己写数字，也不自己 process.exit()。
 */
export const EXIT = Object.freeze({
  OK: 0,
  CONTENT: 1, // 内容不达标（用例失败、lint 不过、--check 不过）或内部错误
  USAGE: 2, // 用法错误
  ENV: 3, // 环境不满足（硬停）
  HUMAN: 4, // 需人工介入（硬停）
});

const BY_PREFIX = Object.freeze({
  usage: EXIT.USAGE,
  content: EXIT.CONTENT,
  env: EXIT.ENV,
  human: EXIT.HUMAN,
  internal: EXIT.CONTENT,
});

export const exitCodeFor = (code) => BY_PREFIX[String(code).split('.')[0]] ?? EXIT.CONTENT;

export class AatError extends Error {
  /**
   * @param {string} code 形如 `env.browser-missing`
   * @param {string} message 给人看的一句话
   * @param {{detail?: unknown, fix?: string}} [opts] detail 是可机器读的载荷，fix 是可执行的一句话
   */
  constructor(code, message, { detail = null, fix = '' } = {}) {
    super(message);
    this.name = 'AatError';
    this.code = code;
    this.exitCode = exitCodeFor(code);
    this.detail = detail;
    this.fix = fix;
  }
}

export const usage = (message, opts) => new AatError(`usage.${opts?.code ?? 'invalid'}`, message, opts);
export const env = (message, opts) => new AatError(`env.${opts?.code ?? 'missing'}`, message, opts);
export const human = (message, opts) => new AatError(`human.${opts?.code ?? 'required'}`, message, opts);
export const content = (message, opts) => new AatError(`content.${opts?.code ?? 'failed'}`, message, opts);
