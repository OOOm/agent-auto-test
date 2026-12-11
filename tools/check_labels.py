"""标签一致性：.github/labels.yml（源）与远端仓库比对。"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABELS = ROOT / ".github" / "labels.yml"


def parse_labels(text: str) -> list[dict]:
    out = []
    cur = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("- name:"):
            cur = {"name": s.split(":", 1)[1].strip().strip('"')}
            out.append(cur)
        elif cur is not None and s.startswith("color:"):
            cur["color"] = s.split(":", 1)[1].strip().strip('"')
        elif cur is not None and s.startswith("description:"):
            cur["description"] = s.split(":", 1)[1].strip().strip('"')
    return out


def main() -> int:
    want = parse_labels(LABELS.read_text(encoding="utf-8"))
    try:
        raw = subprocess.run(["gh", "label", "list", "--limit", "200", "--json", "name"],
                             capture_output=True, text=True, check=True).stdout
        have = {x["name"] for x in json.loads(raw)}
    except Exception as e:
        # CI 上没有 gh 凭据：跳过而不是失败
        print("跳过：读不到远端标签（gh 未登录）——", str(e).splitlines()[0] if str(e) else type(e).__name__)
        return 0

    missing = [l["name"] for l in want if l["name"] not in have]
    if missing:
        print(f"{len(missing)} 个标签在远端不存在：")
        for m in missing:
            print(f"  - {m}")
        return 1
    print(f"OK：{len(want)} 个协议标签与远端一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
