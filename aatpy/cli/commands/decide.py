"""decide —— 落一条决策（唯一写入口）。"""
import json
from pathlib import Path

from aatpy.core.decide import DecideError, write_decision
from aatpy.core.errors import EXIT, usage

meta = {"name": "decide", "summary": "落一条决策", "usage": "aatpy decide --kind <k> --file <json> [--run <id>] [--json]"}


def _latest(root: Path) -> str | None:
    d = root / ".aat" / "runs"
    if not d.is_dir():
        return None
    ids = sorted(p.name for p in d.iterdir() if (p / "results.json").exists())
    return ids[-1] if ids else None


def _load_payload(root: Path, file: str) -> dict:
    """读决策输入文件；缺文件/坏 JSON 是用法问题（usage.*），不是内部 bug。"""
    path = Path(file)
    if not path.is_absolute():
        path = root / path
    if not path.is_file():
        raise usage(f"决策文件不存在：{path}", code="usage.bad-file",
                    fix="把决策写成 JSON 文件再传入：aatpy decide --kind triage --file decision.json"
                        "（相对路径按项目根解析）")
    try:
        # Windows PowerShell 的 `Set-Content -Encoding UTF8` 会带 BOM：按 utf-8-sig 读，别在这里卡住
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as err:
        raise usage(f"决策文件不是合法 JSON：{path}（第 {err.lineno} 行第 {err.colno} 列：{err.msg}）",
                    code="usage.bad-json",
                    fix="修好 JSON（字符串用双引号、不能有注释/尾逗号）再重跑")
    except OSError as err:
        raise usage(f"决策文件读不出来：{path}（{err}）", code="usage.bad-file",
                    fix="检查路径与文件权限；先落成一个可读的 JSON 文件")
    if not isinstance(payload, dict):
        raise usage(f"决策文件顶层必须是 JSON 对象：{path}", code="usage.bad-json",
                    fix="顶层写成 {...}，至少含 rationale 与业务字段")
    return payload


def _unwrap_decision_file(doc: dict) -> dict:
    """输入文件平铺 payload 字段即可；抄了 decision 记录形状的（{payload:{...},rationale,evidence}）也认。

    模型很容易照着 `.aat/decisions/*.json` / `decide --json` 的输出写输入文件；
    以前这种文件会被当成 payload 本体落盘 → 决策里没有 caseId/class → triage 静默不定性。
    """
    inner = doc.get("payload")
    if not isinstance(inner, dict):
        return doc
    if not any(k in doc for k in ("rationale", "evidence", "kind", "decisionId", "supersedes")):
        return doc  # 只是一个碰巧叫 payload 的业务字段
    merged = dict(inner)
    for key in ("rationale", "evidence", "supersedes"):
        if key not in merged and key in doc:
            merged[key] = doc[key]
    return merged


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    kind = flags.get("kind")
    file = flags.get("file")
    if not kind or not file:
        raise usage("缺 --kind 或 --file", code="usage.missing-arg", fix="aatpy decide --kind triage --file decision.json")

    payload = _unwrap_decision_file(_load_payload(root, file))

    try:
        doc = write_decision(
            root, kind, payload,
            rationale=payload.get("rationale", ""),
            evidence=payload.get("evidence") or [],
            run_id=flags.get("run") or _latest(root),
        )
    except DecideError as e:
        raise usage(str(e), code=e.code, fix=e.fix)
    return {"data": doc, "exitCode": EXIT["OK"]}


def render(d):
    return f"已记录：{d['decisionId']}\n  kind：{d['kind']}\n  文件：{d['path']}"
