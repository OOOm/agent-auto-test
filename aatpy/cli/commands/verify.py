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

    violations += _custom_snippet_violations(root)
    return {"data": {"violations": violations, "checked": len(manifest)}, "exitCode": EXIT["CONTENT"] if violations else EXIT["OK"]}


def _custom_snippet_violations(root: Path) -> list[dict]:
    """custom 断言靠 snippet 落地：空 snippet 会让 gen 生成空函数，必须在 verify 拦住。"""
    plan_path = root / "plan.json"
    if not plan_path.exists():
        return []
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []  # plan 读不出来是 plan lint 的事，这里只管 snippet
    out = []
    for case in (plan or {}).get("cases") or []:
        a = case.get("assert") or {}
        if a.get("type") == "custom" and not str(a.get("snippet") or "").strip():
            out.append({"rule": "spec.custom-snippet", "file": "plan.json",
                        "message": f"custom 断言没有 snippet：{case.get('id')}",
                        "fixHint": "把人工写好的断言代码放进 assert.snippet（gen 会原样插进 tests/）"})
    return out


def render(d):
    if not d["violations"]:
        return f"检查通过：{d['checked']} 个生成物，0 违规。"
    return "发现问题：\n" + "\n".join(f"  [{v['rule']}] {v['file']}：{v['message']}\n      修复：{v['fixHint']}" for v in d["violations"])
