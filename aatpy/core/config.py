"""项目配置（.aat/config.json）。缺省值与 Node 版一致，但不写死 reporter/trace。"""
import json
from pathlib import Path

from aatpy.core.errors import content

DEFAULTS = {
    "schemaVersion": 1,
    "browser": {"driver": "cli", "channel": "chrome", "cli": "npx -y @playwright/cli",
                "cliSession": "default"},
    "runner": {"kind": "playwright-node", "testDir": "tests", "options": {}},
    "report": {"kind": "markdown", "outDir": "test-report"},
    "guards": {"maxP0": 8},
    "evidence": {"shotWaitMs": 3000},
}


def shot_wait_ms(config: dict | None) -> int:
    """截图前等待预算（ms）：`evidence.shotWaitMs`，旧配置缺该键时回退 3000。

    0 或非法值归一成 0（跳过等待）；由执行器透传成 `AAT_SHOT_WAIT_MS`。
    """
    evidence = (config or {}).get("evidence") if isinstance(config, dict) else None
    default = DEFAULTS["evidence"]["shotWaitMs"]
    raw = evidence.get("shotWaitMs", default) if isinstance(evidence, dict) else default
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 0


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
        data = json.loads(p.read_text(encoding="utf-8"))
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
