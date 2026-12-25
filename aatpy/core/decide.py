"""决策落盘：唯一写入口，校验后写 .aat/decisions/<id>.json。

规则（docs/02/03）：
- kind ∈ scope|case|triage|patch|stop
- rationale ≥ 20 字符（没有理由的决策等于没决策）
- triage 必须带 evidence（相对项目根的路径），且自动绑定当前 run
"""
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from aatpy.core.redact import redact_record, redact_text

KINDS = ("scope", "case", "triage", "patch", "stop")
MIN_RATIONALE = 20


class DecideError(Exception):
    def __init__(self, message, code="usage.bad-decision", fix=""):
        super().__init__(message)
        self.code = code
        self.fix = fix


def _next_id(root: Path, kind: str, case_id: str | None) -> str:
    d = root / ".aat" / "decisions"
    d.mkdir(parents=True, exist_ok=True)
    n = len(list(d.glob("*.json"))) + 1
    tail = hashlib.sha256(f"{kind}:{case_id}:{n}".encode()).hexdigest()[:4]
    return f"{kind}-{case_id or 'run'}-{tail}"


def write_decision(root: Path, kind: str, payload: dict, rationale: str, evidence: list[str], run_id: str | None) -> dict:
    root = Path(root)
    if kind not in KINDS:
        raise DecideError(f"未知 kind：{kind}", fix=f"用 {' | '.join(KINDS)}")
    rationale = (rationale or "").strip()
    if len(rationale) < MIN_RATIONALE:
        raise DecideError(f"rationale 太短（{len(rationale)} 字符，至少 {MIN_RATIONALE}）",
                          fix='写清"看到了什么、为什么这么判断"')

    if kind == "triage":
        if not evidence:
            raise DecideError("triage 决策必须带 evidence（没有证据的定性等于猜）", code="usage.evidence-required",
                              fix="把截图/trace/results.json 的相对路径写进 evidence[]")
        if run_id and not payload.get("runId"):
            payload["runId"] = run_id
        if payload.get("payload") and isinstance(payload["payload"], dict) and not payload["payload"].get("runId"):
            payload["payload"]["runId"] = run_id
        eff = payload["payload"] if isinstance(payload.get("payload"), dict) else payload
        if not str(eff.get("caseId") or "").strip():
            raise DecideError("triage 决策缺 caseId（要定性哪条用例？）", code="usage.bad-decision",
                              fix='把 caseId/class/action 写在 --file JSON 的顶层（不是再包一层）：'
                                  ' {"caseId":"CASE-01","class":"C","action":"…"}')
        if str(eff.get("class") or "") not in ("A", "B", "C", "未定性"):
            raise DecideError(f"triage 的 class 只能是 A/B/C/未定性（收到：{eff.get('class')!r}）",
                              code="usage.bad-decision",
                              fix="class 写 A（用例/锚点）、B（断言/产品）、C（环境）或 未定性（先挂起问人）")

    for e in evidence:
        if not isinstance(e, str) or Path(e).is_absolute():
            raise DecideError(f"evidence 必须是相对项目根的路径：{e}", code="usage.evidence-bad")
        if not (root / e).is_file():
            raise DecideError(f"evidence 不是项目内的文件：{e}", code="usage.evidence-missing")

    # P1-12：决策会原样落到 .aat/decisions/ 并回显到 --json stdout。复用证据层
    # 同一套规则（URL 去 userinfo/凭据参数 + password|token|secret 字段打码），
    # 不新写一套；业务字段（caseId、phone 等）保持原样（DECISION-003）。
    payload = redact_record(payload)
    rationale = redact_text(rationale)

    case_id = payload.get("caseId")
    decision_id = _next_id(root, kind, case_id)
    doc = {
        "schemaVersion": 1,
        "decisionId": decision_id,
        "kind": kind,
        "createdAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "inputsHash": "sha256:" + hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        "payload": payload,
        "rationale": rationale,
        "evidence": evidence,
        "supersedes": None,
    }
    out = root / ".aat" / "decisions" / f"{decision_id}.json"
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {**doc, "path": str(out.relative_to(root).as_posix())}


def load_decisions(root: Path) -> list[dict]:
    d = Path(root) / ".aat" / "decisions"
    if not d.is_dir():
        return []
    out = []
    for f in sorted(d.glob("*.json")):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            continue
    return out


def latest_scope_decision(root: Path) -> dict | None:
    """最新一条 kind=scope 决策（读 .aat/decisions/*.json；坏 JSON/非 scope 跳过）。

    按 createdAt 取最新（同一秒按 mtime/文件名兜底），不是按 decisionId 的 hash 后缀猜顺序。
    createdAt 缺失/不可解析时退回文件 mtime；文件读不出来就继续下一条，不抛错。
    """
    d = Path(root) / ".aat" / "decisions"
    if not d.is_dir():
        return None
    best, best_key = None, None
    for f in sorted(d.glob("*.json")):
        try:
            obj = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(obj, dict) or obj.get("kind") != "scope":
            continue
        created = obj.get("createdAt")
        ts = None
        if isinstance(created, str):
            try:
                ts = datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()
            except (ValueError, OverflowError):
                ts = None
        try:
            mtime = f.stat().st_mtime
        except OSError:
            continue
        if ts is None:
            ts = mtime
        # createdAt 只有秒级精度：同秒内用 mtime 再排，最后用文件名兜底。
        key = (ts, mtime, f.name)
        if best_key is None or key > best_key:
            best, best_key = obj, key
    return best
