"""准备步骤引用：把 login / recon 的 runId 关联进 `run` 结果与报告。

`run` 的 `results.json` 可选带 `setup` 字段（additive，旧 results 无此键仍可读）；
报告据此渲染「准备步骤」一节与“最近准备步骤引用”说明（N2）。

不变量（N2，行为不改）：
- `setup.login` 只读当前 `.aat/login/state.json`（有非空 `runId` 即收录，含 `mode=save-only`）；
  它代表项目最近一次成功 `login` 的产物；**不读/不校验本轮 `browser.authState`**，
  不校验登录态是否仍有效或与当前会话匹配，不查 `.aat/logs` 历史、不做 mtime 排序。
- `setup.recon` 只收录被 plan 引用到锚点（steps / 断言 anchorId）且有 `runId` 的 facts。
- 两类都无 → 返回 None，`results.json` 不写 `setup`；它是“最近准备步骤引用”，
  不是本轮实际使用了这些登录态/事实卡的证明。
"""
import json
from pathlib import Path

from aatpy.core.plan import case_asserts


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return None


def _plan_anchor_ids(plan: dict | None) -> set[str]:
    """plan 引用到的锚点：所有 case 的 steps[].anchorId + 所有断言（含数组）的 anchorId。"""
    ids: set[str] = set()
    for case in (plan or {}).get("cases") or []:
        if not isinstance(case, dict):
            continue
        for step in case.get("steps") or []:
            if isinstance(step, dict) and step.get("anchorId"):
                ids.add(step["anchorId"])
        for assertion in case_asserts(case):
            if assertion.get("anchorId"):
                ids.add(assertion["anchorId"])
    return ids


def collect_setup(root: Path, plan: dict | None) -> dict | None:
    """从 `.aat/login/state.json` 与 `.aat/facts/*.json` 汇总准备步骤引用。

    只收录有非空 `runId` 的条目；两类都为空时返回 None（`results.json` 不写 setup 键）。
    facts 只收录被 plan 引用到锚点的那些（按 page 排序）。
    login 只取当前 `state.json`（最近一次成功 login，含 save-only），不校验本轮
    `browser.authState`/登录态有效性，也不查 logs 历史；详见模块 docstring。
    """
    root = Path(root)
    out: dict = {}

    login = _read_json(root / ".aat" / "login" / "state.json")
    if isinstance(login, dict) and login.get("runId"):
        out["login"] = {k: login.get(k) for k in
                        ("runId", "browserSessionId", "browserSession", "save", "savedAt", "mode")}

    refs = _plan_anchor_ids(plan)
    recon = []
    facts_dir = root / ".aat" / "facts"
    if refs and facts_dir.is_dir():
        for path in sorted(facts_dir.glob("*.json")):
            doc = _read_json(path)
            if not isinstance(doc, dict) or not doc.get("runId"):
                continue
            anchor_ids = {a.get("id") for a in (doc.get("anchors") or []) if isinstance(a, dict)}
            if not (anchor_ids & refs):
                continue
            recon.append({
                "page": doc.get("page") or path.stem,
                "runId": doc.get("runId"),
                "browserSessionId": doc.get("browserSessionId"),
                "path": f".aat/facts/{path.name}",
            })
    recon.sort(key=lambda item: str(item.get("page") or ""))
    if recon:
        out["recon"] = recon
    return out or None
