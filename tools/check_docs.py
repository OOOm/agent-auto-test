"""文档自检：编号、链接、正文引用、过时说法、口径一致。

与旧 check-docs.mjs 同规则；因为现在只有 Python 一种实现，扫描面是 aatpy/ + tests-py/。
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"

STALE = [
    (re.compile(r"六个阶段"), "工作流是八个阶段（docs/01）"),
    (re.compile(r"npm (?:i|install|add)(?:\s+-{1,2}[\w-]+)*\s+playwright-cli(?![@\w-])"), "install 应写 @playwright/cli"),
    (re.compile(r"不计入交付"), "ingest 已转正为正式交付物（R1）"),
    (re.compile(r"自检 0 error / 0 warn"), "改为可执行检查：python tools/check_docs.py"),
    (re.compile(r"脱敏（硬规则）|脱敏硬规则"), "DECISION-003：默认不脱敏，--redact 可选"),
]

# 旧栈漂移的"危险词"：docs/ 与 README 里一律不许出现（P1-7/P2-5）。
DANGER = [
    (re.compile(r"playwright-test"), "旧 Node 测试栈已删除；Python 版用 pytest"),
    (re.compile(r"@playwright/test"), "旧 Node 依赖已删除；Python 版用 pytest"),
    (re.compile(r"\.mjs\b"), "旧 Node 实现文件；Python 版没有 .mjs"),
    (re.compile(r"check-layers"), "已删除的旧检查脚本；分层检查不再存在"),
    (re.compile(r"bin/aat\b"), "不存在的 Node CLI 入口；应写 python -m aatpy"),
    (re.compile(r"SKILL\.md"), "不存在的独立 skill 文件；SKILL.md 由 aatpy install 生成"),
]
DANGER_FILES = [ROOT / "README.md"] + sorted(DOCS.rglob("*.md"))
CONSISTENT = ["README.md", "SUMMARY.md", "docs/02-CLI-CONTRACT.md", "docs/06-ROADMAP.md"]
RUNTIME_ARTIFACTS = {"summary.md"}


def md_basenames() -> set[str]:
    out = set()
    for p in ROOT.rglob("*.md"):
        parts = set(p.relative_to(ROOT).parts)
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


def count_tests() -> int | None:
    """跑一次 unittest 拿真实数量（文档里的数字必须和它对得上）。"""
    import subprocess
    try:
        proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests-py"],
                              cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=300)
    except Exception:
        return None
    import re as _re
    m = _re.search(r"Ran (\d+) tests?", proc.stderr or "")
    return int(m.group(1)) if m else None


def check_counts(errors: list) -> None:
    """文档里的"N 项 unittest"必须是真实数量（曾漂到 251，实际 308）。"""
    actual = count_tests()
    if actual is None:
        return
    import re as _re
    for f in list((ROOT / "docs").glob("*.md")) + [ROOT / "README.md"]:
        if not f.is_file():
            continue
        for m in _re.finditer(r"(\d+)\s*(?:项 unittest|项测试)", f.read_text(encoding="utf-8")):
            if int(m.group(1)) != actual:
                errors.append({"file": f.name, "msg": f"测试数写成 {m.group(1)}，实际 {actual}"})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    errors, checked = [], {"files": 0, "links": 0, "refs": 0, "scanned": 0, "danger": 0}
    files = sorted(p.name for p in DOCS.glob("*.md"))
    numbers = []
    for name in files:
        m = re.match(r"^(\d{2})-[A-Za-z0-9-]+\.md$", name)
        if not m:
            errors.append({"file": f"docs/{name}", "msg": "文件名不符合 NN-NAME.md"})
            continue
        numbers.append(int(m.group(1)))
        first = (DOCS / name).read_text(encoding="utf-8").split("\n")[0].strip()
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

    names = md_basenames()
    for name in files:
        text = (DOCS / name).read_text(encoding="utf-8")
        for m in re.finditer(r"\]\(([^)\s]+)\)", text):
            target = m.group(1)
            if re.match(r"^(https?:|mailto:|#)", target):
                continue
            path_part = target.split("#")[0]
            if not path_part:
                continue
            checked["links"] += 1
            if not (DOCS / path_part).exists():
                errors.append({"file": f"docs/{name}", "msg": f"链接指向不存在的文件：{target}"})
        for m in re.finditer(r"`([A-Za-z0-9._-]+\.md)`", text):
            ref = m.group(1)
            checked["refs"] += 1
            if ref not in names and ref not in RUNTIME_ARTIFACTS:
                errors.append({"file": f"docs/{name}", "msg": f"正文引用了不存在的文档：{ref}"})

    scan = [DOCS / n for n in files]
    scan += walk([ROOT / "aatpy", ROOT / "tests-py", ROOT / ".github"], {".md", ".html", ".py"})
    scan += [ROOT / n for n in ("README.md", "SUMMARY.md", "DELIVERY-PROFILE.md")]
    for p in scan:
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        checked["scanned"] += 1
        for rx, why in STALE:
            idx = next((i for i, line in enumerate(text.split("\n")) if rx.search(line)), None)
            if idx is not None:
                errors.append({"file": str(p.relative_to(ROOT)), "msg": f"过时说法（第 {idx + 1} 行）：{why}"})

    for p in DANGER_FILES:
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        checked["danger"] += 1
        for rx, why in DANGER:
            for i, line in enumerate(text.split("\n")):
                m = rx.search(line)
                if m:
                    errors.append({"file": str(p.relative_to(ROOT)),
                                   "msg": f"危险词 `{m.group(0)}`（第 {i + 1} 行）：{why}"})
                    break

    for f in CONSISTENT:
        p = ROOT / f
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8")
        if not re.search(r"已实现|已转正|转正", text):
            errors.append({"file": f, "msg": "没有写明 ingest 已实现/转正（与其他文件口径不一致）"})
        if re.search(r"试验品|随时可能删除|可能扔", text):
            errors.append({"file": f, "msg": '仍把 ingest 称作试验品（与"已转正"冲突）'})

    check_counts(errors)

    if args.json:
        print(json.dumps({"ok": not errors, "checked": checked, "errors": errors}, ensure_ascii=False, indent=2))
    elif not errors:
        print(f"OK：{checked['files']} 篇文档 · {checked['links']} 条链接 · "
              f"{checked['refs']} 处正文引用 · 扫描 {checked['scanned']} 个文件 · "
              f"危险词扫描 {checked['danger']} 个文件 · 0 问题")
    else:
        print(f"发现 {len(errors)} 个问题：")
        for e in errors:
            print(f"  - {e['file']}: {e['msg']}")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
