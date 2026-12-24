"""浏览器会话命名与标识：跨命令续用同一个 `@playwright/cli` 命名会话。

它和工作目录会话（`session new/adopt`，见 docs/archive/10-PARALLEL.md）不是一回事：

- 工作目录会话：给「一次任务」一个独立目录（`.aat/session.json`）；
- 浏览器会话：给 `do` / `login` / `recon` 的 CLI 驱动一个命名浏览器
  （`@playwright/cli -s=<name>`），同名的跨进程复用，默认 `default`。

`browserSessionId` 由会话名确定性派生（`bs-` + sha256(name)[:12]），
同名会话跨命令稳定，用来把 `.aat/logs/<runId>.jsonl` 与 `.aat/explore/`、
`.aat/facts/`、`.aat/login/` 串起来。
"""
import hashlib
import re

from aatpy.core.errors import content, usage

DEFAULT_SESSION = "default"
SESSION_MAX_LEN = 64
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_NAME_FIX = "给会话名，如 --session login；省略时用 browser.cliSession 或 default"


def browser_session_id(name: str) -> str:
    """会话名 → 稳定审计标识：`bs-` + sha256(name)[:12]。"""
    return "bs-" + hashlib.sha256(str(name or "").encode("utf-8")).hexdigest()[:12]


def _usage_name(value) -> str:
    """校验 `--session` 的取值；不合格直接 usage.bad-value（exit 2）。"""
    if isinstance(value, bool) or not isinstance(value, str):
        raise usage("--session 需要一个会话名", code="usage.bad-value", fix=_NAME_FIX)
    if not value.strip():
        raise usage("--session 不能是空字符串", code="usage.bad-value", fix=_NAME_FIX)
    if _CONTROL.search(value):
        raise usage("--session 不能包含控制字符", code="usage.bad-value", fix=_NAME_FIX)
    if len(value) > SESSION_MAX_LEN:
        raise usage(f"--session 会话名最长 {SESSION_MAX_LEN} 个字符，实际 {len(value)}",
                    code="usage.bad-value", fix=_NAME_FIX)
    return value


def _config_name(config) -> str | None:
    """读 `browser.cliSession`；存在但不是合法非空会话名 → content.config-bad。"""
    browser = (config or {}).get("browser")
    if not isinstance(browser, dict) or "cliSession" not in browser:
        return None
    value = browser.get("cliSession")
    if isinstance(value, bool) or not isinstance(value, str) or not value.strip() \
            or _CONTROL.search(value) or len(value) > SESSION_MAX_LEN:
        raise content("`.aat/config.json` 的 `browser.cliSession` 必须是非空字符串（会话名）",
                      code="content.config-bad",
                      fix='把 .aat/config.json 的 browser.cliSession 改成会话名（如 "default"），或删掉它用默认会话')
    return value


def resolve_session(flags: dict, config: dict, *, fallback: str | None = None
                    ) -> tuple[str, str, str]:
    """解析浏览器会话：返回 `(session_name, browser_session_id, source)`。

    优先级：`flags['session']` → `fallback` → `config['browser']['cliSession']` → `DEFAULT_SESSION`。
    `source ∈ {"flag", "question", "config", "default"}`（fallback 非空时 source="question"）。
    配置里的 `browser.cliSession` 恰好是默认名时仍记 `default`（配置没有改变默认会话）。
    """
    flags = flags or {}
    config_name = _config_name(config)
    if "session" in flags and flags.get("session") is not None:
        name = _usage_name(flags["session"])
        return name, browser_session_id(name), "flag"
    if fallback:
        name = _usage_name(fallback)
        return name, browser_session_id(name), "question"
    if config_name is not None and config_name != DEFAULT_SESSION:
        return config_name, browser_session_id(config_name), "config"
    return DEFAULT_SESSION, browser_session_id(DEFAULT_SESSION), "default"
