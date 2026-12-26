"""gen 的共享工具：清单/新鲜度校验 + Node 生成的校验辅助。

pytest 执行器栈已于 0.11 移除：现在只有 Node 执行器
（`runner.kind=playwright-node` + `browser.driver=cli`）。

- 只读已 lock 的 plan（hash 不一致就拒绝）
- 幂等写出 gen 清单；被手改过的不覆盖、不删除
- manifest 记 sha256，verify / run 靠它发现手改与过期
"""
import hashlib
import json
import re
from pathlib import Path

from aatpy.core.errors import UnsupportedAssert, content
from aatpy.core.plan import NTH_ACTIONS, NTH_ASSERTS, plan_hash

SLUG_STRIP = re.compile(r"[^\w\u4e00-\u9fff]+")

# 断言后截图 label（报告 caption 用「断言后」+ 这个 label）
SHOT_AFTER_LABEL = "断言后：全部断言通过"


def step_nth(step: dict, case_id: str, index: int | None = None, stage: str = "") -> int | None:
    """校验并取 steps[].nth（1-based）；没有该键返回 None。stage 传 "preSteps " 以区分预步骤。"""
    if "nth" not in step:
        return None
    nth = step.get("nth")
    where = f"用例 {case_id}" + (f" {stage}第 {index + 1} 步" if index is not None else "")
    if isinstance(nth, bool) or not isinstance(nth, int) or nth < 1:
        raise UnsupportedAssert(
            f"{where} 的 nth 必须是 ≥1 的整数（1-based）：{nth!r}",
            fix='写整数，如 "nth": 2；1 表示第一个匹配')
    if step.get("action") not in NTH_ACTIONS or not step.get("anchorId"):
        raise UnsupportedAssert(
            f"{where} 的 action={step.get('action')} 不支持 nth"
            f"（只有 fill/click/select/check/upload/hover 且带 anchorId 的步骤可用）",
            fix="给这一步加 anchorId，或删掉 nth")
    return nth


def assert_nth(assertion: dict, case_id: str) -> int | None:
    """校验并取 asserts[].nth（1-based）；没有该键返回 None。"""
    if "nth" not in assertion:
        return None
    nth = assertion.get("nth")
    kind = assertion.get("type")
    if isinstance(nth, bool) or not isinstance(nth, int) or nth < 1:
        raise UnsupportedAssert(
            f"用例 {case_id} 的 {kind} 断言 nth 必须是 ≥1 的整数（1-based）：{nth!r}",
            fix='写整数，如 "nth": 2；1 表示第一个匹配')
    if kind not in NTH_ASSERTS:
        raise UnsupportedAssert(
            f"用例 {case_id} 的 {kind} 断言不支持 nth（只有 visible/hidden/text/value 支持）",
            fix="count/rowCount 是整组计数，不接受 nth；删掉 nth，或用 text/value 断言第 N 个")
    return nth


def slug(text: str) -> str:
    s = SLUG_STRIP.sub("-", str(text or "feature")).strip("-")
    return s or "feature"


def is_smoke(case: dict) -> bool:
    """plan 的 tags 里含 @smoke 就算冒烟；tag 重复也只算一次。"""
    tags = case.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    return any(str(t).strip().lstrip("@").lower() == "smoke" for t in tags)


def sha256(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


MANIFEST_SCOPE = ("tests/", "support/")


def read_manifest(root: Path) -> dict:
    """宽容读 `.aat/gen.json`（gen 侧）：files/stale 映射 + planHash。

    文件缺失 / 坏 JSON / 形状不对 → 当作没有旧清单（与旧 gen 的 previous={} 兼容）。
    """
    out = {"files": {}, "stale": {}, "planHash": None}
    path = Path(root) / ".aat" / "gen.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return out
    if not isinstance(doc, dict):
        return out
    try:
        out["files"] = {f["path"]: f["sha256"] for f in (doc.get("files") or [])}
    except Exception:
        out["files"] = {}
    try:
        out["stale"] = {f["path"]: f["sha256"] for f in (doc.get("stale") or [])}
    except Exception:
        out["stale"] = {}
    plan_hash_value = doc.get("planHash")
    if isinstance(plan_hash_value, str):
        out["planHash"] = plan_hash_value
    return out


def _cleanup_scope(path: str) -> bool:
    """只允许清理 tests/ 或 support/ 下的相对路径（拒绝 .. / 绝对 / 反斜杠）。"""
    if not isinstance(path, str) or "\\" in path:
        return False
    parts = path.split("/")
    return (len(parts) >= 2 and parts[0] in ("tests", "support")
            and all(part not in ("", ".", "..") for part in parts))


def _prune_empty_dirs(root: Path, top: str, start: Path) -> None:
    """删除 tests/ 或 support/ 下的空子目录（保留顶层的 tests/、support/）。"""
    stop = root / top
    cur = start
    while cur != stop and stop in cur.parents:
        try:
            cur.rmdir()
        except OSError:
            return
        cur = cur.parent


def cleanup_old_outputs(root: Path, files: list[dict], previous: dict,
                        dry_run: bool = False) -> dict:
    """清理上一版清单里已不在本次 files 的 tests/ 与 support/ 生成物。

    - 磁盘 sha256 == 上版记录（含上版 stale 记录里的旧生成内容）→ 删除（dry-run 只预测）
    - 磁盘被手改 → 保留，记入 stale（写进新版 gen.json，verify 报 gen.hand-edited）
    - 磁盘不存在 → 不管（可能用户已删）
    - tests/、support/ 之外的路径永不删除（如 playwright.config.ts）

    previous 是 read_manifest() 的结果。返回
    {"removed": [...], "wouldRemove": [...], "stale": [{"path","sha256"}]}。
    """
    root = Path(root)
    now = {f["path"] for f in files}
    candidates: dict[str, str] = {}
    for mapping in (previous.get("files") or {}, previous.get("stale") or {}):
        for path, digest in mapping.items():
            if path not in now and path not in candidates:
                candidates[path] = digest
    removed, would_remove, stale = [], [], []
    for path in sorted(candidates):
        if not _cleanup_scope(path):
            continue
        abs_path = root / path
        if not abs_path.is_file():
            continue
        try:
            body = abs_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            stale.append({"path": path, "sha256": candidates[path]})
            continue
        if sha256(body) != candidates[path]:
            stale.append({"path": path, "sha256": candidates[path]})
            continue
        if dry_run:
            would_remove.append(path)
            continue
        try:
            abs_path.unlink()
        except OSError:
            stale.append({"path": path, "sha256": candidates[path]})
            continue
        removed.append(path)
        _prune_empty_dirs(root, path.split("/", 1)[0], abs_path.parent)
    return {"removed": removed, "wouldRemove": would_remove, "stale": stale}


def check_run_freshness(root: Path, plan: dict | None) -> None:
    """run 前置新鲜度校验（在写 run 目录 / 启动执行器前调用）。

    - `.aat/plan.lock.json` 存在且 hash != plan_hash(plan) → content.plan-changed
    - `.aat/gen.json` 存在：清单文件缺失 / sha256 不符 / planHash 不符（旧清单无该字段则跳过）
      → content.not-generated；清单里的 stale 旧生成物仍在磁盘 → content.not-generated
    - lock 或 gen.json 缺失 → 不报（保持旧行为，兼容没有生成物的旧 fixture）
    - lock/gen.json 存在但 plan 读不出来 → 无法证明新鲜，同样按对应错误码失败
    """
    root = Path(root)
    lock_path = root / ".aat" / "plan.lock.json"
    if lock_path.exists():
        if plan is None:
            raise content(
                "plan.json 缺失或读不出来，无法校验 .aat/plan.lock.json 的新鲜度",
                code="content.plan-changed",
                fix="修复 plan.json 后重新 aatpy plan lock → aatpy gen")
        try:
            lock_doc = json.loads(lock_path.read_text(encoding="utf-8"))
            locked = lock_doc.get("hash") if isinstance(lock_doc, dict) else None
        except (json.JSONDecodeError, OSError):
            locked = None
        current = plan_hash(plan)
        if locked != current:
            raise content(
                f"plan 在 lock 之后被改过（locked {locked} / current {current}）："
                "重新 aatpy plan lock → aatpy gen 后再 run",
                code="content.plan-changed",
                fix="重新 aatpy plan lock → aatpy gen")

    manifest_path = root / ".aat" / "gen.json"
    if not manifest_path.exists():
        return
    try:
        doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise TypeError("清单不是对象")
        entries = doc.get("files") or []
        files = {f["path"]: f["sha256"] for f in entries}
        stale = {f["path"]: f["sha256"] for f in (doc.get("stale") or [])}
    except (json.JSONDecodeError, OSError, KeyError, TypeError, AttributeError) as err:
        raise content(f"生成物清单读不出来：{manifest_path}（{err}）", code="content.not-generated",
                      fix="重跑 aatpy gen") from None
    if not files:
        raise content("生成物清单是空的：gen 没有写出任何文件", code="content.not-generated",
                      fix="重跑 aatpy gen")

    stale_left = sorted(path for path in stale if (root / path).exists())
    if stale_left:
        raise content(
            "旧生成物仍在磁盘上且可能被手改（gen 没有删）：" + "、".join(stale_left),
            code="content.not-generated",
            fix="按 gen 的 stale-hand-edited 提示处理旧文件（删除或还原），再重跑 aatpy gen")

    bad = []
    for path, recorded in files.items():
        abs_path = root / path
        if not abs_path.is_file():
            bad.append(f"{path}（缺失）")
            continue
        try:
            body = abs_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            bad.append(f"{path}（读不出来）")
            continue
        if sha256(body) != recorded:
            bad.append(f"{path}（sha256 不符）")
    if bad:
        raise content(
            "生成物与 .aat/gen.json 不一致：" + "、".join(bad) + "；生成物可能已过期或被手改",
            code="content.not-generated",
            fix="重跑 aatpy gen")

    recorded_plan_hash = doc.get("planHash")
    if isinstance(recorded_plan_hash, str):
        if plan is None:
            raise content(
                "plan.json 缺失或读不出来，无法校验 .aat/gen.json 的 planHash",
                code="content.not-generated",
                fix="修复 plan.json 后重跑 aatpy gen")
        current = plan_hash(plan)
        if recorded_plan_hash != current:
            raise content(
                f"plan 在 gen 之后被改过（gen.planHash {recorded_plan_hash} / current {current}）："
                "生成物已过期",
                code="content.not-generated",
                fix="重跑 aatpy gen")


def assert_lock_matches(root: Path, plan: dict) -> dict:
    """plan 与 .aat/plan.lock.json 的 hash 一致则返回解析后的 lock dict（供 anchor-stale 复用）。"""
    lock_path = Path(root) / ".aat" / "plan.lock.json"
    if not lock_path.exists():
        raise ValueError("plan 还没有冻结：先跑 aat plan lock")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    locked = lock.get("hash")
    current = plan_hash(plan)
    if locked != current:
        raise ValueError(f"plan 在 lock 之后被改过（locked {locked} / current {current}）：重新 aat plan lock")
    return lock


def _skip_reason(f: dict, abs_path: Path, previous: dict, force: bool) -> str | None:
    """这一条该写还是跳过；返回跳过原因，None 表示要写（写盘与 dry-run 共用）。"""
    if abs_path.exists() and not force:
        prev = abs_path.read_text(encoding="utf-8")
        if prev == f["content"]:
            return "已存在且内容一致"
        recorded = previous.get(f["path"])
        ours = recorded is not None and recorded == sha256(prev)
        if not f.get("generated") and not ours:
            return "已存在且内容不同（可能是手改；确认可覆盖就加 --force）"
    return None


def _file_record(f: dict) -> dict:
    return {"path": f["path"], "sha256": sha256(f["content"]), "bytes": len(f["content"].encode("utf-8"))}


def preview_files(root: Path, files: list[dict], previous: dict | None = None, force: bool = False) -> dict:
    """dry-run：只算清单与 hash，不碰盘。"""
    previous = previous or {}
    written, skipped = [], []
    for f in files:
        reason = _skip_reason(f, Path(root) / f["path"], previous, force)
        if reason:
            skipped.append({"path": f["path"], "reason": reason})
        else:
            written.append(_file_record(f))
    return {"written": written, "skipped": skipped}


def write_files(root: Path, files: list[dict], previous: dict | None = None, force: bool = False) -> dict:
    previous = previous or {}
    written, skipped = [], []
    for f in files:
        abs_path = Path(root) / f["path"]
        reason = _skip_reason(f, abs_path, previous, force)
        if reason:
            skipped.append({"path": f["path"], "reason": reason})
            continue
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_text(f["content"], encoding="utf-8")
        written.append(_file_record(f))
    return {"written": written, "skipped": skipped}
