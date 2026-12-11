"""verify —— 用例规范检查 + 生成物手改检测。"""
import json
import re
from pathlib import Path

from aatpy.core.errors import EXIT

meta = {"name": "verify", "summary": "检查生成物与规范", "usage": "aatpy verify [--json]"}

FORBIDDEN = [("wait_for_timeout", "禁止硬等：用 expect 自动等待"),
             ("networkidle", "禁止 networkidle：用具体断言"),
             (".catch(", "禁止吞异常")]
EXPECT_RE = re.compile(r"\bexpect\(")


def run(ctx):
    root = Path(ctx["root"])
    violations = []

    manifest_path = root / ".aat" / "gen.json"
    manifest = {}
    if manifest_path.exists():
        manifest = {f["path"]: f["sha256"] for f in json.loads(manifest_path.read_text(encoding="utf-8")).get("files", [])}

    from aatpy.core.gen import sha256
    for path, recorded in manifest.items():
        abs_path = root / path
        if not abs_path.exists():
            violations.append({"rule": "gen.missing", "file": path, "message": "生成物不见了", "fixHint": "重跑 aat gen"})
            continue
        content = abs_path.read_text(encoding="utf-8")
        if sha256(content) != recorded:
            violations.append({"rule": "gen.hand-edited", "file": path, "message": "生成物被手改过（sha256 与 gen 记录不一致）",
                               "fixHint": "改 plan 后重跑 aat gen；确要手改就把它从生成物里移出去"})
        for token, why in FORBIDDEN:
            if token in content:
                violations.append({"rule": "spec.forbidden", "file": path, "message": f"出现禁用写法 {token}", "fixHint": why})
        if path.startswith("tests/") and not EXPECT_RE.search(content):
            violations.append({"rule": "spec.no-assert", "file": path, "message": "用例里没有 expect 断言", "fixHint": "没有断言的用例不算用例"})

    return {"data": {"violations": violations, "checked": len(manifest)}, "exitCode": EXIT["CONTENT"] if violations else EXIT["OK"]}


def render(d):
    if not d["violations"]:
        return f"检查通过：{d['checked']} 个生成物，0 违规。"
    return "发现问题：\n" + "\n".join(f"  [{v['rule']}] {v['file']}：{v['message']}\n      修复：{v['fixHint']}" for v in d["violations"])
