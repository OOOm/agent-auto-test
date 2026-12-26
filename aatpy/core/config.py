"""项目配置（.aat/config.json）。缺省值与 Node 版一致，但不写死 reporter/trace。"""
import json
from pathlib import Path

from aatpy.core.errors import content
from aatpy.core.wait import (MAX_RUNNER_TIMEOUT_SECONDS, RUNNER_TIMEOUT_KEYS,
                              runner_timeout_ms)

DEFAULTS = {
    "schemaVersion": 1,
    "browser": {"driver": "cli", "channel": "chrome", "cli": "npx -y @playwright/cli",
                "cliSession": "default"},
    "runner": {"kind": "playwright-node", "testDir": "tests", "options": {}},
    "report": {"kind": "markdown", "outDir": "test-report"},
    "guards": {"maxP0": 8},
    "evidence": {"shotWaitMs": 3000, "shotStabilize": "load+frames", "shotFullPage": True},
}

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


NODE_ONLY_FIX = ("把 .aat/config.json 改成默认 Node 栈：runner.kind=playwright-node、"
                 "browser.driver=cli。pytest 执行器栈已彻底移除，不再有旧栈回退。")


def ensure_node_only_stack(config: dict) -> None:
    """pytest 执行器栈已移除：gen/run/recon 只接受 Node 执行器 + CLI 驱动。"""
    runner_kind = (config.get("runner") or {}).get("kind") or "playwright-node"
    if runner_kind != "playwright-node":
        raise content(f"pytest 执行器栈已移除，不再支持 runner.kind={runner_kind!r}。",
                      code="content.config-bad", fix=NODE_ONLY_FIX)
    driver = (config.get("browser") or {}).get("driver") or "cli"
    if driver != "cli":
        raise content(f"pytest 浏览器驱动已移除，不再支持 browser.driver={driver!r}。",
                      code="content.config-bad", fix=NODE_ONLY_FIX)
