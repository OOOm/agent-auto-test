"""项目配置（.aat/config.json）。缺省值与 Node 版一致，但不写死 reporter/trace。"""
import json
from pathlib import Path

DEFAULTS = {
    "schemaVersion": 1,
    "browser": {"driver": "lib", "channel": "chrome"},
    "runner": {"kind": "pytest", "testDir": "tests", "options": {}},
    "report": {"kind": "markdown", "outDir": "test-report"},
    "guards": {"maxP0": 8},
}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(root: Path) -> dict:
    p = Path(root) / ".aat" / "config.json"
    if not p.exists():
        return DEFAULTS
    try:
        return _merge(DEFAULTS, json.loads(p.read_text(encoding="utf-8")))
    except json.JSONDecodeError:
        return DEFAULTS
