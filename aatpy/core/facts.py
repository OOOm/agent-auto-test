"""事实卡（recon 的产物）读取。"""
import json
from pathlib import Path


def load_facts(root: Path) -> list[dict]:
    d = Path(root) / ".aat" / "facts"
    if not d.is_dir():
        return []
    out = []
    for f in sorted(d.glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict) and "anchors" in data:
            out.append(data)
        elif isinstance(data, list):
            out.extend(x for x in data if isinstance(x, dict))
    return out
