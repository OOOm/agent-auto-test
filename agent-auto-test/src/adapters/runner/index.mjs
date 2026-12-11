/**
 * Runner 工厂：`runner.kind` → 具体实现。
 *
 * 没有实现的栈必须明确拒绝（exit 2），不许拿别的 adapter 顶替——
 * "假装支持"比不支持更危险（docs/08 能力降级原则）。
 */
import { usage } from '../../core/errors.mjs';
import { createRunner as createPlaywright } from './playwright-test.mjs';

export const KINDS = ['playwright-test'];

export function createRunner(ctx) {
  const kind = ctx.config.runner?.kind ?? 'playwright-test';
  if (kind === 'playwright-test') return createPlaywright(ctx);
  throw usage(`runner.kind=${kind} 还没有实现`, {
    code: 'runner-unsupported',
    fix: `当前支持：${KINDS.join(', ')}；换栈步骤见 docs/05-ADAPTERS.md`,
    detail: { kind, supported: KINDS },
  });
}
