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
        payload = json.loads(path.read_text(encoding="utf-8"))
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


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    kind = flags.get("kind")
    file = flags.get("file")
    if not kind or not file:
        raise usage("缺 --kind 或 --file", code="usage.missing-arg", fix="aatpy decide --kind triage --file decision.json")

    payload = _load_payload(root, file)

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
