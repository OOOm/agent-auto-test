"""统一 WaitPolicy（ADR-010 §2.3 / §4 D 切）：唯一超时校验/解析模块。

现有 6 个「超时入口」收敛为 3 层 + 1 个外部硬限（全部对外仍保持旧行为）：

| 层 | 入口（现有字段 / flag） | 单位 | 范围 | 说明 |
|---|---|---|---|---|
| **step** | `steps[].timeout`（动作级） | 毫秒 | 1–600000 | 只覆盖该 action；8 个动作；两栈都生效 |
| **case** | `cases[].timeoutMs` | 毫秒 | 1–3600000 | Node-only：pytest 的 `gen` 直接报错（不再 warning） |
| **global** | `runner.options.timeout`（配置, 秒） | 秒 | 0 < 秒 ≤ 86400 | Node-only；缺省不写 config（Playwright 默认 30s） |
| **global** | `run --timeout`（CLI, 秒） | 秒 | 0 < 秒 ≤ 86400 | Node-only；本轮覆盖 test 级；不改 config/生成物 |
| **global** | Playwright 默认 30s | — | — | 以上都没有时的最后兜底（`DEFAULT_TEST_TIMEOUT_MS`） |
| **外部硬限** | `env.node-timeout`（子进程, 1800s） | 秒 | — | **不是测试超时**；多用例 × 长 timeout 可能先撞它 |

优先级（`resolve_test_timeout_ms` 唯一实现）：
    case.timeoutMs > run --timeout > runner.options.timeout > 30s 默认
`steps[].timeout` 只覆盖该 action，不参与 case / test 级的解析；`run --timeout`
也永远不覆盖 step。`env.node-timeout` 位于三层之外，不参与优先级。

本模块只做校验/解析（纯函数；`parse_run_timeout_flag` 抛 `RunTimeoutUsageError`，
由 CLI 命令层映射成现有 `usage.bad-value`）。错误文案/边界/错误码与旧实现一致：

- `case_timeout_ms` / `step_options` 非法 → `UnsupportedAssert`（gen 命令层映射
  `content.assert-unsupported`）
- `runner_timeout_ms` 非法 → `content.config-bad`
- `parse_run_timeout_flag` 非法 → 调用方 `usage.bad-value`
- `pytest` + `cases[].timeoutMs` → `UnsupportedAssert`（gen 命令层映射
  `content.assert-unsupported`）

`gen.case_timeout_ms` / `gen.step_options` / `config.runner_timeout_ms` 保留为
兼容 wrapper（直接 re-export 本模块同名函数），旧 import 不受影响。
"""
from __future__ import annotations

import math

from aatpy.core.errors import UnsupportedAssert, content

# 三层 + 外部硬限的机器可读契约（测试/文档对齐用；不是用户 surface）
WAIT_LAYERS = ("step", "case", "global")
EXTERNAL_HARD_LIMIT = "env.node-timeout"
DEFAULT_TEST_TIMEOUT_MS = 30000

# v0.9.18 / #184：steps[].waitUntil / steps[].timeout 的契约（与 Node 版 lint 同词表）
WAIT_UNTIL_VALUES = ("domcontentloaded", "load", "networkidle")
STEP_TIMEOUT_ACTIONS = frozenset({
    "goto", "fill", "click", "select", "check", "upload", "hover", "waitForResponse",
})
MAX_STEP_TIMEOUT_MS = 600000

# v0.9.19 / #189：cases[].timeoutMs 的契约
MAX_CASE_TIMEOUT_MS = 3600000

# v0.9.18 / #184：runner.options 的三个 test/动作/导航超时（秒，Node-only）
RUNNER_TIMEOUT_KEYS = ("timeout", "actionTimeout", "navigationTimeout")
MAX_RUNNER_TIMEOUT_SECONDS = 86400


class RunTimeoutUsageError(ValueError):
    """`run --timeout` 的用法错误（CLI 层转成 `usage.bad-value`）。"""

    def __init__(self, message: str, fix: str = ""):
        super().__init__(message)
        self.fix = fix


def case_timeout_ms(case: dict, case_id: str) -> int | None:
    """校验并取 cases[].timeoutMs（1..3600000）；没有该键返回 None。"""
    if "timeoutMs" not in case:
        return None
    t = case.get("timeoutMs")
    if isinstance(t, bool) or not isinstance(t, int) or t < 1 or t > MAX_CASE_TIMEOUT_MS:
        raise UnsupportedAssert(
            f"用例 {case_id} 的 timeoutMs 必须是 1–{MAX_CASE_TIMEOUT_MS} 的整数毫秒：{t!r}",
            fix=f'写整数毫秒，如 "timeoutMs": 240000（1–{MAX_CASE_TIMEOUT_MS}）')
    return t


def step_options(step: dict, case_id: str, index: int | None = None, stage: str = "") -> dict:
    """校验并取 steps[].waitUntil / steps[].timeout（lint 已拒的值绕过 lint 到 gen 时抛）。

    只返回给出的键（缺省 {}）；不改变旧 plan 的渲染。stage 传 "preSteps " 以区分预步骤。
    """
    action = step.get("action")
    where = f"用例 {case_id}" + (f" {stage}第 {index + 1} 步" if index is not None else "")
    out: dict = {}
    if "waitUntil" in step:
        wu = step.get("waitUntil")
        if action != "goto":
            raise UnsupportedAssert(
                f"{where} 的 waitUntil 只有 goto 支持（当前 action={action!r}）",
                fix='waitUntil 只用于 goto：{"action":"goto","value":"/x","waitUntil":"domcontentloaded"}')
        if not isinstance(wu, str) or wu not in WAIT_UNTIL_VALUES:
            raise UnsupportedAssert(
                f"{where} 的 waitUntil 必须是 {'|'.join(WAIT_UNTIL_VALUES)} 之一：{wu!r}",
                fix=f'waitUntil 只能是 {"|".join(WAIT_UNTIL_VALUES)}（字符串）')
        out["waitUntil"] = wu
    if "timeout" in step:
        t = step.get("timeout")
        if isinstance(t, bool) or not isinstance(t, int) or t < 1 or t > MAX_STEP_TIMEOUT_MS:
            raise UnsupportedAssert(
                f"{where} 的 timeout 必须是 1–{MAX_STEP_TIMEOUT_MS} 的整数毫秒：{t!r}",
                fix=f'写整数毫秒，如 "timeout": 15000（1–{MAX_STEP_TIMEOUT_MS}）')
        if action not in STEP_TIMEOUT_ACTIONS:
            raise UnsupportedAssert(
                f"{where} 的 action={action!r} 不支持 timeout（只有 "
                f"{'/'.join(sorted(STEP_TIMEOUT_ACTIONS))} 支持）",
                fix="去掉这一步的 timeout")
        out["timeout"] = t
    return out


def step_force(step: dict, case_id: str, index: int | None = None, stage: str = "") -> bool:
    """#192：校验并取 steps[].force —— 仅 click 的 opt-in 逃生口；缺省 False。

    force 跳过 Playwright 的全部 actionability（可能误点）；waitStable 不提供：
    Playwright 没有只跳过 stable 的 API，写 waitStable 直接报错并指引 force。
    """
    where = f"用例 {case_id}" + (f" {stage}第 {index + 1} 步" if index is not None else "")
    if "waitStable" in step:
        raise UnsupportedAssert(
            f"{where} 不支持 waitStable：Playwright 没有只跳过 stable 的 API",
            fix='用 "force": true（会跳过全部 actionability，慎用），或先看 #187 的遮挡诊断')
    if "force" not in step:
        return False
    force = step.get("force")
    if not isinstance(force, bool):
        raise UnsupportedAssert(
            f"{where} 的 force 必须是布尔值：{force!r}",
            fix='写 true/false，如 "force": true（仅 click）')
    if step.get("action") != "click":
        raise UnsupportedAssert(
            f"{where} 的 force 只支持 click（当前 action={step.get('action')!r}）",
            fix='force 字段只用于 click 步骤（true/false）；其它动作去掉 force')
    return force


def step_timeout(step: dict, case_id: str, index: int | None = None) -> int | None:
    """只取并校验 steps[].timeout（毫秒）；没有该键返回 None。"""
    return step_options(step, case_id, index).get("timeout")


def runner_timeout_ms(config: dict | None) -> dict:
    """校验 runner.options.{timeout,actionTimeout,navigationTimeout}（秒）并转毫秒。

    只在给出该键时返回它（缺省 {} → 生成物逐字节不变）。非法值 → content.config-bad；
    pytest 栈只调用本函数做校验、不消费结果（文档写明 Node-only）。
    """
    opts = ((config or {}).get("runner") or {}).get("options") or {}
    if not isinstance(opts, dict):
        return {}
    out: dict = {}
    for key in RUNNER_TIMEOUT_KEYS:
        if key not in opts:
            continue
        raw = opts.get(key)
        if (isinstance(raw, bool) or not isinstance(raw, (int, float))
                or not math.isfinite(raw) or raw <= 0 or raw > MAX_RUNNER_TIMEOUT_SECONDS):
            raise content(
                f"runner.options.{key} 必须是 0 < 秒数 ≤ {MAX_RUNNER_TIMEOUT_SECONDS} 的数字：{raw!r}",
                code="content.config-bad",
                fix=f"把 .aat/config.json 的 runner.options.{key} 改成秒数（如 120），或删掉该键用默认")
        out[key] = int(round(raw * 1000))
    return out


def parse_run_timeout_flag(raw) -> int | None:
    """解析 `run --timeout <秒>` 为毫秒；缺省（None）返回 None。

    非法值抛 `RunTimeoutUsageError`（message/fix 与旧 run.py 的 usage 文案逐字一致），
    调用方负责转成 `usage.bad-value`。
    """
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, str):
        raise RunTimeoutUsageError("--timeout 需要一个秒数",
                                   fix="aatpy run --timeout 120（秒）")
    try:
        timeout_sec = float(raw.strip())
    except ValueError:
        raise RunTimeoutUsageError(f"--timeout 不是数字：{raw}",
                                   fix="aatpy run --timeout 120（秒）") from None
    if not math.isfinite(timeout_sec) or timeout_sec <= 0 or timeout_sec > MAX_RUNNER_TIMEOUT_SECONDS:
        raise RunTimeoutUsageError(
            f"--timeout 必须是 0 < 秒数 ≤ {MAX_RUNNER_TIMEOUT_SECONDS}：{raw}",
            fix="aatpy run --timeout 120（秒）")
    return int(round(timeout_sec * 1000))


def resolve_test_timeout_ms(case_ms: int | None = None, run_ms: int | None = None,
                            options_ms: int | None = None,
                            default: int = DEFAULT_TEST_TIMEOUT_MS) -> int:
    """唯一优先级：case.timeoutMs > run --timeout > runner.options.timeout > 30s。

    纯函数；参数都是已校验的毫秒（`None` 表示该层未给出）。step 级不参与这里。
    """
    for value in (case_ms, run_ms, options_ms):
        if value is not None:
            return value
    return default


def validate_pytest_case_timeouts(plan: dict) -> None:
    """pytest 栈不支持 `cases[].timeoutMs`：合法值直接报错（不再 warning 后忽略）。

    先逐例走 `case_timeout_ms` 校验，保证绕过 lint 的非法值仍报旧文案；只有合法值才
    以「pytest 不支持」拒绝。`gen` 命令层把它映射成 `content.assert-unsupported`。
    """
    for case in (plan or {}).get("cases") or []:
        if not isinstance(case, dict):
            continue
        cid = case.get("id")
        timeout_ms = case_timeout_ms(case, cid)
        if timeout_ms is not None:
            raise UnsupportedAssert(
                f"用例 {cid} 的 timeoutMs 只在 Node 执行器生效，pytest 栈不支持"
                "（慢步骤可用 steps[].timeout）",
                fix="删掉 cases[].timeoutMs（改用 steps[].timeout），"
                    "或把 runner.kind 改成 playwright-node")
