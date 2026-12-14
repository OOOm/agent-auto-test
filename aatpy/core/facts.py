"""事实卡（recon 的产物）读取。"""
import json
from pathlib import Path

from aatpy.core.errors import content


def load_facts(root: Path) -> list[dict]:
    """读 .aat/facts/*.json。坏文件不再静默跳过：跳过等于用残缺事实继续生成。"""
    d = Path(root) / ".aat" / "facts"
    if not d.is_dir():
        return []
    out, bad = [], []
    for f in sorted(d.glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeDecodeError) as err:
            bad.append((f, str(err)))
            continue
        if isinstance(data, dict) and "anchors" in data:
            out.append(data)
        elif isinstance(data, list):
            out.extend(x for x in data if isinstance(x, dict))
    if bad:
        names = "、".join(str(f) for f, _ in bad)
        raise content(f"事实卡读不出来（坏 JSON）：{names}", code="content.facts-bad",
                      fix="重新跑 aatpy recon --url <url> 覆盖坏文件；或删掉这些事实卡再重跑",
                      detail={"files": [str(f) for f, _ in bad]})
    return out
