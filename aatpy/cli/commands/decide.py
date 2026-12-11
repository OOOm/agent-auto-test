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


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    kind = flags.get("kind")
    file = flags.get("file")
    if not kind or not file:
        raise usage("缺 --kind 或 --file", code="usage.missing-arg", fix="aatpy decide --kind triage --file decision.json")

    payload = json.loads((root / file).read_text(encoding="utf-8")) if not Path(file).is_absolute() \
        else json.loads(Path(file).read_text(encoding="utf-8"))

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
