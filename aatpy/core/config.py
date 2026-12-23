"""项目配置（.aat/config.json）。缺省值与 Node 版一致，但不写死 reporter/trace。"""
import json
import math
from pathlib import Path

from aatpy.core.errors import content

DEFAULTS = {
    "schemaVersion": 1,
    "browser": {"driver": "cli", "channel": "chrome", "cli": "npx -y @playwright/cli",
                "cliSession": "default"},
    "runner": {"kind": "playwright-node", "testDir": "tests", "options": {}},
    "report": {"kind": "markdown", "outDir": "test-report"},
    "guards": {"maxP0": 8},
    "evidence": {"shotWaitMs": 3000, "shotStabilize": "load+frames", "shotFullPage": True},
}

# v0.9.18 / #184：runner.options 的三个 test/动作/导航超时（秒，Node-only）
RUNNER_TIMEOUT_KEYS = ("timeout", "actionTimeout", "navigationTimeout")
MAX_RUNNER_TIMEOUT_SECONDS = 86400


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


def _evidence_cfg(config: dict | None) -> dict:
    ev = (config or {}).get("evidence") if isinstance(config, dict) else None
    return ev if isinstance(ev, dict) else {}


def shot_wait_ms(config: dict | None) -> int:
    """截图前等待预算（ms）：`evidence.shotWaitMs`，旧配置缺该键时回退 3000。

    0 或非法值归一成 0（跳过等待）；由执行器透传成 `AAT_SHOT_WAIT_MS`。
    兼容 `shotReadyTimeoutMs`（0.8.1 变更说明里的键名）作别名。
    """
    ev = _evidence_cfg(config)
    default = DEFAULTS["evidence"]["shotWaitMs"]
    raw = ev.get("shotWaitMs", ev.get("shotReadyTimeoutMs", default))
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 0


def shot_stabilize(config: dict | None) -> str:
    """截图前稳定等待策略：`off` / `load` / `load+frames`（默认）。非法值回退默认。"""
    raw = _evidence_cfg(config).get("shotStabilize", DEFAULTS["evidence"]["shotStabilize"])
    return raw if raw in ("off", "load", "load+frames") else DEFAULTS["evidence"]["shotStabilize"]


def shot_full_page(config: dict | None) -> bool:
    """是否整页截图（`evidence.shotFullPage`，默认 true；iframe 页面整页效果不好时可 false）。"""
    raw = _evidence_cfg(config).get("shotFullPage", DEFAULTS["evidence"]["shotFullPage"])
    if isinstance(raw, str):
        return raw.strip().lower() not in ("false", "0", "no", "off")
    return bool(raw)


def shot_env(config: dict | None) -> dict:
    """evidence 配置 → 截图层环境变量（pytest / Node 两套执行器共用同一份，不各写一套）。"""
    return {"AAT_SHOT_WAIT_MS": str(shot_wait_ms(config)),
            "AAT_SHOT_STABILIZE": shot_stabilize(config),
            "AAT_SHOT_FULL_PAGE": "true" if shot_full_page(config) else "false"}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(root: Path) -> dict:
    """读项目配置。坏 JSON 不再静默回退默认值——那会让流程带着错配置继续跑。"""
    p = Path(root) / ".aat" / "config.json"
    if not p.exists():
        return DEFAULTS
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as err:
        raise content(f".aat/config.json 不是合法 JSON：{p}（第 {err.lineno} 行第 {err.colno} 列：{err.msg}）",
                      code="content.config-bad",
                      fix="修好 .aat/config.json（字符串用双引号、不能有注释/尾逗号）；或删掉它用默认配置")
    except OSError as err:
        raise content(f".aat/config.json 读不出来：{p}（{err}）", code="content.config-bad",
                      fix="检查文件权限；或删掉它用默认配置")
    if not isinstance(data, dict):
        raise content(f".aat/config.json 顶层必须是 JSON 对象：{p}", code="content.config-bad",
                      fix="顶层写成 {...}，键见 docs/02-CLI-CONTRACT.md")
    return _merge(DEFAULTS, data)
