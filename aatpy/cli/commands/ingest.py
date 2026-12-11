"""ingest —— 解析 SVN 工作副本里的 Excel/Word，产出 .aat/sources/*.json。

契约见 docs/02-CLI-CONTRACT.md：
  --probe 只探测不落盘（流程要求：先看它认到了什么，再决定要不要落盘）
  退出码 1 只用于"一条用例都没解析出来"；部分 sheet 失败记 warning 仍退 0
"""
from pathlib import Path
import os

from aatpy.core.audit import sha256
from aatpy.core.errors import EXIT, usage
from aatpy.ingest.index import ingest as run_ingest
from aatpy.ingest.index import probe as run_probe

meta = {
    "name": "ingest",
    "summary": "解析 Excel/Word 用例与手册",
    "usage": "aatpy ingest --source <目录> [--probe] [--out .aat/sources] [--json]",
}


def _resolve(root: Path, source: str) -> Path:
    p = Path(source)
    return (p if p.is_absolute() else root / p).resolve()


def _log_write(log, root: Path, path: Path) -> None:
    if log is None or not path.exists():
        return
    data = path.read_bytes()
    log.event("file.write", {
        "path": os.path.relpath(str(path.resolve()), str(root)).replace(os.sep, "/"),
        "bytes": len(data),
        "sha256": sha256(data),
    })


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    source = flags.get("source")
    if not source:
        raise usage("缺 --source", code="usage.missing-arg",
                    fix="aatpy ingest --source <svn 工作副本下的用例/手册目录>")

    path = _resolve(root, source)
    if not path.exists():
        raise usage(f"目录不存在：{path}", code="usage.bad-path",
                    fix="确认路径；svn update 由人做，命令不碰凭据")

    if flags.get("probe"):
        report = run_probe(str(path), cwd=str(root))
        return {"data": {"probe": True, **report}}

    out = flags.get("out") or ".aat/sources"
    result = run_ingest(str(path), out=out, cwd=str(root))

    # Node 版落 .aat/sources/{cases,manual,index}.json；Python 版同路径同结构，
    # 另外把 cases.json 复制成 .aat/ingest.json 作为本批任务约定的单一入口文件。
    out_dir = (root / result["outDir"]).resolve()
    for name in ("cases.json", "manual.json", "index.json"):
        _log_write(ctx.get("log"), root, out_dir / name)
    cases_file = out_dir / "cases.json"
    if cases_file.exists():
        alias = root / ".aat" / "ingest.json"
        alias.parent.mkdir(parents=True, exist_ok=True)
        alias.write_bytes(cases_file.read_bytes())
        _log_write(ctx.get("log"), root, alias)

    return {
        "data": {"probe": False, **result},
        "exitCode": EXIT["OK"] if result["totals"].get("cases") else EXIT["CONTENT"],
    }


def render(d) -> str:
    if d.get("probe"):
        lines = [f"扫描目录：{d['source']}", ""]
        for f in d.get("files") or []:
            size = ""
            if f.get("bytes"):
                size = f"({f['bytes'] / 1024:.1f} KB, sha256 {str(f.get('sha256', ''))[:8]}…)"
            lines.append(f"■ {f['path']}  {size}")
            if f.get("kind") == "cases":
                if "error" in f:
                    lines.append(f"  解析失败：{f['error']}")
                else:
                    ok = sum(1 for s in f.get("sheets") or [] if s.get("ok"))
                    lines.append(f"  sheet 共 {len(f.get('sheets') or [])} 个，识别为用例表 {ok} 个")
                    for s in f.get("sheets") or []:
                        if s.get("ok"):
                            lines.append(f"  · {s['name']}：表头在第 {s['headerRow']} 行，{s['rowCount']} 条用例；"
                                         f"认到的列：{', '.join(s.get('fields') or [])}")
                        else:
                            lines.append(f"  · {s['name']}：未识别表头，跳过")
            else:
                lines.append(f"  标题：{f.get('title', '')}")
                if "error" in f:
                    lines.append(f"  解析失败：{f['error']}")
                else:
                    stats = f.get("stats") or {}
                    lines.append(f"  章节：{stats.get('sections', 0)}，步骤：{stats.get('steps', 0)}，"
                                 f"表格：{stats.get('tables', 0)}，图片：{stats.get('images', 0)}")
                    quotes = f.get("quotedTexts") or []
                    if quotes:
                        lines.append(f"  可能的文案（断言期望值候选）：{' / '.join(quotes[:6])}")
            lines.append("")
        if d.get("skipped"):
            lines.append(f"跳过：{', '.join(s['path'] for s in d['skipped'])}")
        return "\n".join(lines)

    t = d.get("totals") or {}
    out = [
        f"已落盘：{d.get('outDir')}",
        f"  用例 {t.get('cases', 0)} 条 / sheet {t.get('sheets', 0)} 个 / 文件 {t.get('files', 0)} 个",
    ]
    if t.get("manualFiles") or t.get("manuals"):
        out.append(f"  手册 {t.get('manualFiles') or t.get('manuals')} 份")
    if d.get("warnings"):
        out.append(f"  警告 {len(d['warnings'])} 条（见 index.json）")
    return "\n".join(out)
