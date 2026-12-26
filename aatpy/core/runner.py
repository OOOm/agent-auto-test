"""执行结果的共享辅助：用例编号归一、trace 挂回。

pytest 执行器栈已移除；这里只保留 Node 执行器也会用的 `CASE_RE` /
`collect_traces`。Node 的 `run_node` 负责拼命令、读 Playwright JSON 报告。
"""
import re

# Node 生成的 test title 以 CASE-01 开头；老结果里也可能写成 test_case_01。
CASE_RE = re.compile(r"CASE[-_]?(\d+)", re.IGNORECASE)


def collect_traces(output_dir, cases: list[dict]) -> None:
    """把 Playwright 的 trace.zip 按 CASE 号挂回 cases[].artifacts.trace。"""
    from pathlib import Path as _P
    base = _P(output_dir)
    if not base.is_dir():
        return
    by_id = {c["id"]: c for c in cases}
    for zip_path in base.rglob("trace.zip"):
        m = CASE_RE.search(str(zip_path))
        if not m:
            continue
        case = by_id.get(f"CASE-{m.group(1)}")
        if not case:
            continue
        case.setdefault("artifacts", {})["trace"] = str(zip_path)
