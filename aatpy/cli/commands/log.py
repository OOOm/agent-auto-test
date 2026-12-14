"""log —— 查审计日志：list / show <run-id> / decisions。"""
import json
from pathlib import Path

from aatpy.core.errors import EXIT, content, usage

meta = {"name": "log", "summary": "查审计日志", "usage": "aatpy log [list|show <run-id>|decisions] [--session <名|id>] [--kind <k>] [--json]"}


def _events(file: Path) -> list[dict]:
    out = []
    for line in file.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            out.append({"event": "parse.error", "raw": line})
    return out


def _first_non_empty(events: list[dict], key: str):
    for e in events:
        value = e.get(key)
        if value:
            return value
    return None


def _runs(root: Path) -> list[dict]:
    d = root / ".aat" / "logs"
    if not d.is_dir():
        return []
    runs = []
    for f in sorted(d.glob("*.jsonl")):
        if f.name == "decisions.jsonl":
            continue
        ev = _events(f)
        start = next((e for e in ev if e.get("event") == "command.start"), {})
        end = next((e for e in reversed(ev) if e.get("event") == "command.end"), None)
        runs.append({
            "runId": f.stem,
            "command": start.get("cmd") or start.get("command") or (start.get("argv") or ["?"])[0],
            "startedAt": start.get("ts", ""),
            "exitCode": (end or {}).get("exitCode"),
            "events": len(ev),
            "incomplete": end is None,
            "browserSessionId": _first_non_empty(ev, "browserSessionId"),
            "browserSession": _first_non_empty(ev, "browserSession"),
            "browserActions": sum(1 for e in ev if e.get("event") == "browser.action"),
            "humanInterventions": sum(1 for e in ev if e.get("event") == "human.intervention"),
        })
    return runs


def _decisions(root: Path) -> list[dict]:
    d = root / ".aat" / "decisions"
    if not d.is_dir():
        return []
    out = []
    for f in sorted(d.glob("*.json")):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        out.append({k: doc.get(k) for k in ("decisionId", "kind", "createdAt", "payload", "rationale")})
    return out


def run(ctx):
    root = Path(ctx["root"])
    sub = ctx.get("sub") or "list"

    if sub == "list":
        runs = _runs(root)
        session = ctx["flags"].get("session")
        if session is not None:
            if isinstance(session, bool) or not isinstance(session, str) or not session.strip():
                raise usage("--session 需要一个会话名或 browserSessionId", code="usage.bad-value",
                            fix="如 aatpy log list --session login 或 --session bs-0123456789ab")
            runs = [r for r in runs
                    if r.get("browserSessionId") == session or r.get("browserSession") == session]
        return {"data": {"runs": runs}, "exitCode": EXIT["OK"]}

    if sub == "show":
        run_id = ctx["positional"][2] if len(ctx["positional"]) > 2 else ctx["flags"].get("run")
        if not run_id:
            raise usage("缺 run-id", code="usage.missing-arg", fix="aatpy log show <run-id>（run-id 用 aatpy log list 查）")
        f = root / ".aat" / "logs" / f"{run_id}.jsonl"
        if not f.exists():
            raise content(f"没有这个 run-id：{run_id}", code="content.run-not-found",
                          fix="aatpy log list 看现有 run-id；日志默认在 .aat/logs/")
        return {"data": {"runId": run_id, "events": _events(f)}, "exitCode": EXIT["OK"]}

    if sub == "decisions":
        items = _decisions(root)
        kind = ctx["flags"].get("kind")
        if kind:
            items = [d for d in items if d.get("kind") == kind]
        return {"data": {"decisions": items}, "exitCode": EXIT["OK"]}

    raise usage(f"未知子命令 log {sub}", code="usage.unknown-subcommand", fix="用 list / show / decisions")


def render(d):
    if "runs" in d:
        if not d["runs"]:
            return "还没有任何命令记录（.aat/logs/ 是空的）。"
        lines = [f"{len(d['runs'])} 次运行：", ""]
        for r in d["runs"][-15:]:
            mark = "未收口" if r["incomplete"] else f"exit {r['exitCode']}"
            tail = ""
            if r.get("browserSessionId"):
                tail = f"  session={r['browserSessionId']} actions={r.get('browserActions', 0)} human={r.get('humanInterventions', 0)}"
            lines.append(f"  {r['runId']}  {r['command']:<10} {mark:<10} {r['events']} 条事件  {r['startedAt']}{tail}")
        return "\n".join(lines)
    if "decisions" in d:
        if not d["decisions"]:
            return "还没有决策记录。"
        return "\n".join(f"  {x['decisionId']}  [{x['kind']}]  {(x['rationale'] or '')[:40]}" for x in d["decisions"])
    lines = [f"run {d['runId']}：{len(d['events'])} 条事件", ""]
    for e in d["events"]:
        extra = e.get("error") or e.get("path") or e.get("step") or ""
        bits = [f"{k}={e[k]}" for k in ("action", "target", "kind", "phase", "mode", "browserSessionId")
                if e.get(k)]
        if bits:
            extra = (extra + " " if extra else "") + " ".join(bits)
        lines.append(f"  seq={e.get('seq', '-'):<3} {e.get('event', '?'):<16} {extra}")
    return "\n".join(lines)
