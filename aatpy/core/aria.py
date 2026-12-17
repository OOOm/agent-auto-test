"""browser.aria：opt-in 的 ARIA 语义适配层配置校验与组合初始化脚本。

只被 recon / gen 读取；run / verify / doctor 不读该配置（改配置后需重跑 gen）。
"""
from pathlib import Path

from aatpy.core.errors import content

ARIA_PRESET_NAMES = ("gwt",)

_ARIA_KEYS = ("enabled", "presets")
_TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates" / "aria"


def _bad(field: str, message: str) -> Exception:
    return content(
        f"{field} 非法：{message}（.aat/config.json）",
        code="content.config-bad",
        fix=f"按 docs/02-CLI-CONTRACT.md 的 browser.aria 说明修改 {field}"
            '（形状 {"enabled": true, "presets": ["gwt"]}），或删掉 browser.aria 关闭语义适配',
    )


def aria_init_script(config: dict) -> str | None:
    """返回启用时唯一的组合初始化脚本（preset(s) 在前、core 在后）；禁用时 None。

    读取并严格校验 config['browser']['aria']；非法 raise content(..., code='content.config-bad')。
    配置缺省 / null / enabled=false = 关（但只要是对象就做结构校验）。
    """
    browser = config.get("browser") if isinstance(config, dict) else None
    if not isinstance(browser, dict) or "aria" not in browser:
        return None
    aria = browser.get("aria")
    if aria is None:
        return None
    if not isinstance(aria, dict):
        raise _bad("browser.aria", "必须是对象或 null")
    for key in aria:
        if key not in _ARIA_KEYS:
            raise _bad(f"browser.aria.{key}", "未知键（只支持 enabled / presets）")
    enabled = aria.get("enabled", False)
    if not isinstance(enabled, bool):
        raise _bad("browser.aria.enabled", "只接受 JSON 布尔值 true / false（不接受字符串或数字）")
    raw_presets = aria.get("presets", [])
    if not isinstance(raw_presets, list):
        raise _bad("browser.aria.presets", "必须是字符串数组")
    presets: list[str] = []
    for item in raw_presets:
        if not isinstance(item, str):
            raise _bad("browser.aria.presets", "元素必须都是字符串")
        if item not in ARIA_PRESET_NAMES:
            raise _bad("browser.aria.presets", "包含当前不支持的 preset（唯一支持：gwt）")
        if item not in presets:
            presets.append(item)
    if not enabled:
        return None

    parts = []
    for name in presets:
        parts.append((_TEMPLATE_DIR / "presets" / f"{name}.js").read_text(encoding="utf-8").strip())
    parts.append((_TEMPLATE_DIR / "core.js").read_text(encoding="utf-8").strip())
    return ";\n".join(parts)
