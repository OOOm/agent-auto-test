"""文档自检：编号、链接、正文引用、过时说法、口径一致、测试计数 + 漂移检查。

与旧 check-docs.mjs 同规则；因为现在只有 Python 一种实现，扫描面是 aatpy/ + tests-py/。
漂移检查（命令/参数/断言/动作/事件/SKILL/计数/版本）由 `tools/check_drift.py` 提供，
在 `main()` 里一并执行——CI 既有的 `python tools/check_docs.py` 步骤因此自动成为漂移门禁。
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import check_drift  # noqa: E402  （tools/ 与脚本同目录；check_drift 自己把仓库根放进 sys.path）

STALE = [
    (re.compile(r"六个阶段"), "工作流是八个阶段（docs/01）"),
    (re.compile(r"npm (?:i|install|add)(?:\s+-{1,2}[\w-]+)*\s+playwright-cli(?![@\w-])"), "install 应写 @playwright/cli"),
    (re.compile(r"不计入交付"), "ingest 已转正为正式交付物（R1）"),
    (re.compile(r"自检 0 error / 0 warn"), "改为可执行检查：python tools/check_docs.py"),
    (re.compile(r"脱敏（硬规则）|脱敏硬规则"), "DECISION-003：默认不脱敏，--redact 可选"),
    # 退出码 4 现已由 login 产出（human.captcha-required / human.login-timeout）
    (re.compile(r"当前无命令产出|当前没有命令会返回|当前无命令会抛|没有命令会抛|已定义但?没有命令产出|没有命令会返回"),
     "退出码 4 现已由 login（human.captcha-required / human.login-timeout）产出"),
    (re.compile(r"run 尚在迁移"), "run 已支持 CLI 驱动登录态交接与 Node 执行器；不存在的「迁移中」说法要删"),
    (re.compile(r"需要登录后才能看的页面暂时探不了|需要登录后才能看的页面，暂时探不了"),
     "登录后页面已可用：recon --auth-state / login --save-only 已支持"),
]

# 旧栈漂移的"危险词"：docs/ 与 README 里一律不许出现（P1-7/P2-5）。
# 注意：`@playwright/test` 现在是 Node 执行器的真实依赖（v0.8.0 起），不再是危险词；
# `playwright-test`（连字符旧名）仅在「裸写」时危险：探针名/契约 token 以 `playwright-test`
# 或 "playwright-test" 形式出现是合法的（doctor 探针名）。
DANGER = [
    (re.compile(r"(?<![`\"])playwright-test(?![`\"])"),
     "连字符旧名；依赖写 `@playwright/test`（探针名仅限代码/引号格式）"),
    (re.compile(r"\.mjs\b"), "旧 Node 实现文件；Python 版没有 .mjs"),
    (re.compile(r"check-layers"), "已删除的旧检查脚本；分层检查不再存在"),
    (re.compile(r"bin/aat\b"), "不存在的 Node CLI 入口；应写 python -m aatpy"),
    (re.compile(r"SKILL\.md"), "不存在的独立 skill 文件；内嵌技能说明是 install.py 的 SKILL_MD"),
]
CONSISTENT = ["README.md", "SUMMARY.md", "docs/02-CLI-CONTRACT.md", "docs/06-ROADMAP.md"]
RUNTIME_ARTIFACTS = {"summary.md"}


def md_basenames(root: Path = ROOT) -> set[str]:
    out = set()
    for p in Path(root).rglob("*.md"):
        parts = set(p.relative_to(root).parts)
        if parts & {"node_modules", "missions", ".git", "dist", "test-report"}:
            continue
        out.add(p.name)
    return out


def walk(roots, exts):
    out = []
    for r in roots:
        if not r.exists():
            continue
        for p in r.rglob("*"):
            if p.is_file() and p.suffix in exts and "node_modules" not in p.parts:
                out.append(p)
    return out


def count_tests(root: Path = ROOT, enabled: bool = True) -> int | None:
    """跑一次 unittest 拿真实数量（文档里的数字必须和它对得上）。"""
    if not enabled:
        return None
    try:
        proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests-py"],
                              cwd=root, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=300)
    except Exception:
        return None
    m = re.search(r"Ran (\d+) tests?", proc.stderr or "")
    return int(m.group(1)) if m else None


def count_test_files(root: Path = ROOT) -> int:
    return len(list((Path(root) / "tests-py").glob("test_*.py")))


def check_counts(errors: list, root: Path, actual: int | None) -> None:
    """文档里的测试数量与测试文件数必须是真实值（曾漂到 251，实际 308）。"""
    files = list((Path(root) / "docs").glob("*.md")) + [Path(root) / "README.md"]
    test_files = count_test_files(root)
    for f in files:
        if not f.is_file():
            continue
        text = f.read_text(encoding="utf-8")
        if actual is not None:
            for m in re.finditer(r"(\d+)\s*(?:项 unittest|项测试|测试)", text):
                if int(m.group(1)) != actual:
                    errors.append({"file": f.name, "msg": f"测试数写成 {m.group(1)}，实际 {actual}"})
        for m in re.finditer(r"(\d+)\s*个测试文件", text):
            if int(m.group(1)) != test_files:
                errors.append({"file": f.name, "msg": f"测试文件数写成 {m.group(1)}，实际 {test_files}"})


def run_checks(root: Path = ROOT, *, run_tests: bool = True):
    """执行全部文档检查。返回 (errors, checked, drift_counts)；不打印、不退出。"""
    root = Path(root)
    docs = root / "docs"
    errors: list[dict] = []
    checked = {"files": 0, "links": 0, "refs": 0, "scanned": 0, "danger": 0}

    files = sorted(p.name for p in docs.glob("*.md")) if docs.is_dir() else []
    numbers = []
    for name in files:
        m = re.match(r"^(\d{2})-[A-Za-z0-9-]+\.md$", name)
        if not m:
            errors.append({"file": f"docs/{name}", "msg": "文件名不符合 NN-NAME.md"})
            continue
        numbers.append(int(m.group(1)))
        first = (docs / name).read_text(encoding="utf-8").split("\n")[0].strip()
        hm = re.match(r"^#\s+(\d{2})\s*·", first)
        if not hm:
            errors.append({"file": f"docs/{name}", "msg": f'首行不是 "# NN · 标题"：{first[:40]}'})
        elif hm.group(1) != m.group(1):
            errors.append({"file": f"docs/{name}", "msg": f"标题编号 {hm.group(1)} 与文件名 {m.group(1)} 不一致"})
        checked["files"] += 1

    numbers.sort()
    for i, n in enumerate(numbers):
        if n != i:
            errors.append({"file": "docs/", "msg": f"编号不连续：期望 {i:02d}，实际 {n:02d}"})

    names = md_basenames(root)
    for name in files:
        text = (docs / name).read_text(encoding="utf-8")
        for m in re.finditer(r"\]\(([^)\s]+)\)", text):
            target = m.group(1)
            if re.match(r"^(https?:|mailto:|#)", target):
                continue
            path_part = target.split("#")[0]
            if not path_part:
                continue
            checked["links"] += 1
            if not (docs / path_part).exists():
                errors.append({"file": f"docs/{name}", "msg": f"链接指向不存在的文件：{target}"})
        for m in re.finditer(r"`([A-Za-z0-9._-]+\.md)`", text):
            ref = m.group(1)
            checked["refs"] += 1
            if ref not in names and ref not in RUNTIME_ARTIFACTS:
                errors.append({"file": f"docs/{name}", "msg": f"正文引用了不存在的文档：{ref}"})

    scan = [docs / n for n in files]
    scan += walk([root / "aatpy", root / "tests-py", root / ".github"], {".md", ".html", ".py"})
    scan += [root / n for n in ("README.md", "SUMMARY.md", "DELIVERY-PROFILE.md")]
    for p in scan:
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        checked["scanned"] += 1
        for rx, why in STALE:
            idx = next((i for i, line in enumerate(text.split("\n")) if rx.search(line)), None)
            if idx is not None:
                errors.append({"file": str(p.relative_to(root)), "msg": f"过时说法（第 {idx + 1} 行）：{why}"})

    danger_files = [root / "README.md"] + sorted(docs.rglob("*.md"))
    for p in danger_files:
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        checked["danger"] += 1
        for rx, why in DANGER:
            for i, line in enumerate(text.split("\n")):
                m = rx.search(line)
                if m:
                    errors.append({"file": str(p.relative_to(root)),
                                   "msg": f"危险词 `{m.group(0)}`（第 {i + 1} 行）：{why}"})
                    break

    for f in CONSISTENT:
        p = root / f
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8")
        if not re.search(r"已实现|已转正|转正", text):
            errors.append({"file": f, "msg": "没有写明 ingest 已实现/转正（与其他文件口径不一致）"})
        if re.search(r"试验品|随时可能删除|可能扔", text):
            errors.append({"file": f, "msg": '仍把 ingest 称作试验品（与"已转正"冲突）'})

    actual = count_tests(root, enabled=run_tests)
    check_counts(errors, root, actual)

    drift_counts, drift_errors = check_drift.check(root)
    errors.extend(drift_errors)
    checked["drift"] = drift_counts
    return errors, checked, drift_counts


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    errors, checked, drift = run_checks(ROOT)
    if args.json:
        print(json.dumps({"ok": not errors, "checked": checked, "drift": drift, "errors": errors},
                         ensure_ascii=False, indent=2))
    elif not errors:
        print(f"OK：{checked['files']} 篇文档 · {checked['links']} 条链接 · "
              f"{checked['refs']} 处正文引用 · 扫描 {checked['scanned']} 个文件 · "
              f"危险词扫描 {checked['danger']} 个文件 · "
              f"漂移检查（命令 {drift['commands']} · 参数 {drift['flags']} · 断言 {drift['asserts']} · "
              f"动作 {drift['actions']} · 事件 {drift['events']} · SKILL 同步） · 0 问题")
    else:
        print(f"发现 {len(errors)} 个问题：")
        for e in errors:
            print(f"  - {e['file']}: {e['msg']}")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
