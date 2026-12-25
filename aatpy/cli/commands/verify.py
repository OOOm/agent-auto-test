"""verify —— 用例规范检查 + 生成物手改检测。"""
import json
import re
from pathlib import Path

from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, content
from aatpy.core.queries import EXPECT_MARKERS

meta = {"name": "verify", "summary": "检查生成物与规范", "usage": "aatpy verify [--json]"}

FORBIDDEN = [("wait_for_timeout", "禁止硬等：用 expect 自动等待"),
             ("networkidle", "禁止 networkidle：用具体断言"),
             (".catch(", "禁止吞异常")]
EXPECT_RE = re.compile("|".join(r"\b" + re.escape(m) for m in EXPECT_MARKERS))


def run(ctx):
    root = Path(ctx["root"])
    violations = []

    manifest_path = root / ".aat" / "gen.json"
    if not manifest_path.exists():
        # 没有生成物可查时退出 0 是假绿：用户会以为"检查过了"
        raise content("没有生成物清单（.aat/gen.json）：还没跑过 gen", code="content.not-generated",
                      fix="先跑 aatpy gen（由 plan + facts 生成 tests/ 与清单），再 aatpy verify")
    try:
        manifest_doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = {f["path"]: f["sha256"] for f in (manifest_doc.get("files") or [])}
        stale = {f["path"]: f["sha256"] for f in (manifest_doc.get("stale") or [])}
    except (json.JSONDecodeError, OSError) as err:
        raise content(f"生成物清单读不出来：{manifest_path}（{err}）", code="content.not-generated",
                      fix="清单损坏：重新跑 aatpy gen 覆盖 .aat/gen.json")
    except (KeyError, TypeError, AttributeError) as err:
        raise content(f"生成物清单格式不对：{manifest_path}（{err}）", code="content.not-generated",
                      fix="清单被改坏：重新跑 aatpy gen 覆盖 .aat/gen.json")
    if not manifest:
        raise content("生成物清单是空的：gen 没有写出任何文件", code="content.not-generated",
                      fix="先跑 aatpy gen；gen 若报错，按它的 fix 先解决")

    # guards.forbidPatterns：项目自定义禁用写法。文档写了就必须生效，
    # 否则"我在配置里禁了 waitForTimeout"只是自我安慰。
    guards = load_config(root).get("guards") or {}
    patterns = guards.get("forbidPatterns") if isinstance(guards, dict) else None
    config_forbidden = [p for p in patterns if isinstance(p, str) and p] if isinstance(patterns, list) else []

    from aatpy.core.gen import sha256
    for path, recorded in manifest.items():
        abs_path = root / path
        if not abs_path.exists():
            violations.append({"rule": "gen.missing", "file": path, "message": "生成物不见了", "fixHint": "重跑 aat gen"})
            continue
        body = abs_path.read_text(encoding="utf-8")
        if sha256(body) != recorded:
            violations.append({"rule": "gen.hand-edited", "file": path, "message": "生成物被手改过（sha256 与 gen 记录不一致）",
                               "fixHint": "改 plan 后重跑 aat gen；确要手改就把它从生成物里移出去"})
        for token, why in FORBIDDEN:
            scan = body
            if token == "networkidle":
                # v0.9.18 / #184：只放行 goto 的两种合法 waitUntil 写法，其它位置仍禁用
                scan = re.sub(r"""waitUntil\s*:\s*["']networkidle["']""", "", scan)
                scan = re.sub(r"""wait_until\s*=\s*["']networkidle["']""", "", scan)
            if token in scan:
                violations.append({"rule": "spec.forbidden", "file": path, "message": f"出现禁用写法 {token}", "fixHint": why})
        for pattern in config_forbidden:
            if pattern in body:
                violations.append({"rule": "spec.forbidden", "file": path,
                                   "message": f"出现禁用写法 {pattern}（guards.forbidPatterns）",
                                   "fixHint": "这是项目在 .aat/config.json 的 guards.forbidPatterns 里禁掉的写法；"
                                              "改成显式等待/具体断言，确需保留就先删掉这条配置并写明理由"})
        if path.startswith("tests/") and not EXPECT_RE.search(body):
            violations.append({"rule": "spec.no-assert", "file": path, "message": "用例里没有 expect 断言", "fixHint": "没有断言的用例不算用例"})

    # gen 切换 feature 后：旧清单里被手改过、gen 没删的 tests/support 旧文件。
    # 它们已不在 files 清单里，但仍留在磁盘上（还可能被测试收集器跑到）→ 必须让 verify 看见。
    for path in sorted(stale):
        if (root / path).exists():
            violations.append({"rule": "gen.hand-edited", "file": path,
                               "message": "旧生成物已不在本次清单里，但文件仍在（可能被手改过；gen 未删除）",
                               "fixHint": "确认无用后手动删除，或把它改回旧生成内容后重跑 aat gen"})

    violations += _custom_snippet_violations(root)
    return {"data": {"violations": violations, "checked": len(manifest)}, "exitCode": EXIT["CONTENT"] if violations else EXIT["OK"]}


def _custom_snippet_violations(root: Path) -> list[dict]:
    """custom 断言靠 snippet 落地：空 snippet 会让 gen 生成空函数，必须在 verify 拦住。

    `assert` 可以是单对象或数组，逐条检查（数组内多条 custom 各自独立）。
    """
    from aatpy.core.plan import case_asserts

    plan_path = root / "plan.json"
    if not plan_path.exists():
        return []
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, OSError):
        return []  # plan 读不出来是 plan lint 的事，这里只管 snippet
    out = []
    for case in (plan or {}).get("cases") or []:
        if not isinstance(case, dict):
            continue
        cid = case.get("id")
        customs = [one for one in case_asserts(case) if one.get("type") == "custom"]
        for idx, one in enumerate(customs, start=1):
            if not str(one.get("snippet") or "").strip():
                suffix = f"（第 {idx} 条）" if len(customs) > 1 else ""
                out.append({"rule": "spec.custom-snippet", "file": "plan.json",
                            "message": f"custom 断言没有 snippet：{cid}{suffix}",
                            "fixHint": "把人工写好的断言代码放进 assert.snippet（gen 会原样插进 tests/）"})
    return out


def render(d):
    if not d["violations"]:
        return f"检查通过：{d['checked']} 个生成物，0 违规。"
    return "发现问题：\n" + "\n".join(f"  [{v['rule']}] {v['file']}：{v['message']}\n      修复：{v['fixHint']}" for v in d["violations"])
