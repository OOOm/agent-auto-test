"""文档真值生成：从代码/仓库单一来源算 status，写进 README 固定标记块。

    python3 tools/gen_status.py          # 写回 README 的 AAT:STATUS 块（幂等）
    python3 tools/gen_status.py --check  # 只比较；不一致 exit 1（显示 actual/expected）

事实源：
- version:  aatpy.__version__
- commands: aatpy.cli.registry.implemented()
- flags:    aatpy.cli.args.allowed_flags() - GLOBAL_FLAGS（与 check_drift 同一口径）
- asserts/actions: aatpy.core.vocab.ASSERTS / ACTIONS
- events:   aatpy.core.audit.EVENTS
- tests:    unittest 实际 Ran 数（复用 check_docs.count_tests）
- test files: tests-py/test_*.py
- docs:    docs/*.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

START = "<!-- AAT:STATUS:START -->"
END = "<!-- AAT:STATUS:END -->"
LABELS = ("版本", "命令", "flags", "断言", "动作", "事件", "测试", "测试文件", "docs")

_BLOCK_RE = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)


def collect(root: Path = ROOT, *, version: str | None = None, tests: int | None = None) -> dict:
    """算 status。tests=None 表示调用方没提供真实测试数（不拿它当 0）。"""
    import aatpy
    from aatpy.cli.args import GLOBAL_FLAGS, allowed_flags
    from aatpy.cli.registry import implemented
    from aatpy.core.audit import EVENTS
    from aatpy.core.vocab import ACTIONS, ASSERTS

    root = Path(root)
    commands = implemented()
    return {
        "version": version if version is not None else aatpy.__version__,
        "commands": len(commands),
        "flags": sum(len(set(allowed_flags(c)) - GLOBAL_FLAGS) for c in commands),
        "asserts": len(ASSERTS),
        "actions": len(ACTIONS),
        "events": len(EVENTS),
        "tests": tests,
        "test_files": len(list((root / "tests-py").glob("test_*.py"))),
        "docs": len(list((root / "docs").glob("*.md"))),
    }


def count_tests(root: Path = ROOT) -> int | None:
    """真实测试数：与 tools/check_docs.count_tests 同一实现（会跑 unittest，约 106s）。"""
    import check_docs  # 延迟导入，避免 check_docs 顶部 import gen_status 时成环

    return check_docs.count_tests(root, enabled=True)


def discover_test_count(root: Path = ROOT) -> int:
    """快速数 unittest 会收集到的用例数（无需跑测试；自测里校验 README 当前值）。"""
    suite = unittest.TestLoader().discover(str(Path(root) / "tests-py"))
    return suite.countTestCases()


def _expected_rows(data: dict) -> list[tuple[str, str | None]]:
    return [
        ("版本", f"v{data['version']}"),
        ("命令", str(data["commands"])),
        ("flags", str(data["flags"])),
        ("断言", str(data["asserts"])),
        ("动作", str(data["actions"])),
        ("事件", str(data["events"])),
        ("测试", None if data.get("tests") is None else str(data["tests"])),
        ("测试文件", str(data["test_files"])),
        ("docs", str(data["docs"])),
    ]


def render_block(data: dict) -> str:
    if data.get("tests") is None:
        raise ValueError("tests 未知：先得到真实 unittest 数再生成 status 块")
    lines = [
        START,
        "<!-- 由 tools/gen_status.py 生成，别手改；更新：python3 tools/gen_status.py -->",
        "| 项 | 值 |",
        "|---|---|",
    ]
    lines += [f"| {label} | {value} |" for label, value in _expected_rows(data)]
    lines.append(END)
    return "\n".join(lines)


def parse_block(text: str) -> list[tuple[str, str]] | None:
    """解析 README 里的 status 表；没有标记块 → None。"""
    m = _BLOCK_RE.search(text)
    if m is None:
        return None
    rows: list[tuple[str, str]] = []
    for line in m.group(0).splitlines():
        s = line.strip()
        if not (s.startswith("|") and s.endswith("|")):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) != 2:
            continue
        label, value = cells
        if label in ("项", "") or set(label) <= set("-: "):
            continue
        rows.append((label, value))
    return rows


def block_errors(text: str, data: dict) -> list[dict]:
    """只比较 README 的 status 块；tests 未知时跳过测试数（其余仍校验）。"""
    rows = parse_block(text)
    if rows is None:
        return [{"file": "README.md",
                 "msg": (f"缺少 {START} … {END} 的 status 块（actual=无，expected=生成的块）；"
                         "运行 python3 tools/gen_status.py")}]
    expected = _expected_rows(data)
    actual = dict(rows)
    actual_labels = [label for label, _ in rows]
    want_labels = [label for label, _ in expected]
    errors: list[dict] = []
    missing = [label for label in want_labels if label not in actual_labels]
    extra = [label for label in actual_labels if label not in want_labels]
    if missing:
        errors.append({"file": "README.md",
                       "msg": f"status 块缺少字段 {missing}（actual={actual_labels}，expected={want_labels}）"})
    if extra:
        errors.append({"file": "README.md",
                       "msg": f"status 块多出字段 {extra}（actual={actual_labels}，expected={want_labels}）"})
    if not missing and not extra and actual_labels != want_labels:
        errors.append({"file": "README.md",
                       "msg": f"status 块字段顺序不对（actual={actual_labels}，expected={want_labels}）"})
    for label, want in expected:
        if label not in actual:
            continue
        got = actual[label]
        if want is None:
            continue
        if got != want:
            errors.append({"file": "README.md",
                           "msg": f"status 块 `{label}` actual={got} expected={want}"})
    return errors


def apply_to_text(text: str, data: dict) -> str:
    """替换已有 status 块；没有就插在标题附近（首个 # 标题之后）。"""
    block = render_block(data)
    if _BLOCK_RE.search(text):
        return _BLOCK_RE.sub(lambda _m: block, text, count=1)
    if START in text or END in text:
        raise ValueError("README 的 AAT:STATUS 标记不完整，请先修复标记对")
    lines = text.splitlines(keepends=True)
    if lines and lines[0].startswith("# "):
        head = lines[0]
        if not head.endswith("\n"):
            head += "\n"
        tail = lines[1:]
        while tail and not tail[0].strip():
            tail = tail[1:]
        return head + "\n" + block + "\n\n" + "".join(tail)
    return block + "\n\n" + text


def check_block(root: Path, errors: list, *, tests: int | None = None) -> dict:
    """供 check_docs 调用：只校验 README 的 generated status 块。"""
    root = Path(root)
    readme = root / "README.md"
    data = collect(root, tests=tests)
    if not readme.is_file():
        errors.append({"file": "README.md", "msg": "文件不存在（status 块校验需要它）"})
        return data
    errors.extend(block_errors(readme.read_text(encoding="utf-8"), data))
    return data


def check(root: Path = ROOT, *, tests: int | None = None) -> tuple[dict, list[dict]]:
    data = collect(root, tests=tests)
    readme = Path(root) / "README.md"
    if not readme.is_file():
        return data, [{"file": "README.md", "msg": "文件不存在（status 块校验需要它）"}]
    return data, block_errors(readme.read_text(encoding="utf-8"), data)


def _summary(data: dict) -> str:
    return (f"v{data['version']} · 命令 {data['commands']} · flags {data['flags']} · "
            f"断言 {data['asserts']} · 动作 {data['actions']} · 事件 {data['events']} · "
            f"测试 {data['tests'] if data['tests'] is not None else '?'} · "
            f"测试文件 {data['test_files']} · docs {data['docs']}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="README status 块真值生成（--check 只比较）")
    ap.add_argument("--check", action="store_true", help="只比较，不写回；不一致 exit 1")
    ap.add_argument("--root", default=str(ROOT), help="仓库根（默认当前仓库）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    root = Path(args.root)
    tests = count_tests(root)
    if tests is None:
        print("✖ 拿不到真实 unittest 测试数（unittest discover 未给出 Ran N tests）；不改 README")
        return 1
    data = collect(root, tests=tests)
    readme = root / "README.md"

    if args.check:
        errors: list[dict] = []
        check_block(root, errors, tests=tests)
        if args.json:
            print(json.dumps({"ok": not errors, "actual": data, "errors": errors},
                             ensure_ascii=False, indent=2))
        elif errors:
            print(f"✖ README status 块与代码不一致（{len(errors)} 处）：")
            for e in errors:
                print(f"  - {e['file']}: {e['msg']}")
            print(f"  expected（代码真值）：{_summary(data)}")
            print("  修复：python3 tools/gen_status.py")
        else:
            print(f"OK：README status 块与代码一致（{_summary(data)}）")
        return 0 if not errors else 1

    if not readme.is_file():
        print("✖ README.md 不存在")
        return 1
    old = readme.read_text(encoding="utf-8")
    try:
        new = apply_to_text(old, data)
    except ValueError as exc:
        print(f"✖ {exc}")
        return 1
    if new == old:
        print(f"OK：README status 块已是最新（{_summary(data)}）")
        return 0
    readme.write_text(new, encoding="utf-8")
    print(f"已更新 README status 块（{_summary(data)}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
