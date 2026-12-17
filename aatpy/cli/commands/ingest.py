"""ingest —— 解析 SVN 工作副本里的 Excel/Word，产出 .aat/sources/*.json。

契约见 docs/02-CLI-CONTRACT.md：
  --probe 只探测不落盘（流程要求：先看它认到了什么，再决定要不要落盘）
  退出码 1 只用于"一条用例都没解析出来"；部分 sheet 失败记 warning 仍退 0
"""
from pathlib import Path
import os
import sys

from aatpy.core.audit import sha256
from aatpy.core.errors import EXIT, content, usage
from aatpy.ingest.index import ingest as run_ingest
from aatpy.ingest.index import probe as run_probe
from aatpy.ingest.index import stale_inputs

meta = {
    "name": "ingest",
    "summary": "解析 Excel/Word 用例与手册",
    "usage": "aatpy ingest --source <目录> [--probe] [--sheet <名>] [--out .aat/sources] [--json]",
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

    sheet = flags.get("sheet")
    if sheet is not None and (isinstance(sheet, bool) or not str(sheet).strip()):
        raise usage("--sheet 需要一个 sheet 名（可用逗号分隔多个）", code="usage.bad-value",
                    fix="aatpy ingest --source <dir> --probe --sheet 用例")

    if flags.get("probe"):
        try:
            report = run_probe(str(path), cwd=str(root), sheet=sheet)
        except ValueError as err:
            raise content(f"输入源读不出来：{path}（{err}）", code="content.source-bad",
                          fix="确认 --source 是存在的目录/文件且没有被并发移动；svn update 后重跑")
        return {"data": {"probe": True, **report}}

    # #168 C1：在覆盖旧 index 之前，对比旧 index 记录的 sha256 与当前磁盘源文件（非阻断）。
    stale = stale_inputs(root)
    if stale:
        print("warning: Excel 已变更，请重新 ingest：" + "、".join(stale) +
              "（.aat/sources/index.json 记录的 sha256 与当前文件不一致；"
              "本次 ingest 会按最新文件刷新 .aat/sources）", file=sys.stderr)

    out = flags.get("out") or ".aat/sources"
    try:
        result = run_ingest(str(path), out=out, cwd=str(root), sheet=sheet)
    except ValueError as err:
        raise content(f"输入源读不出来：{path}（{err}）", code="content.source-bad",
                      fix="确认 --source 是存在的目录/文件且没有被并发移动；svn update 后重跑")

    # 与 Node 版一致：只落 .aat/sources/{cases,manual,index}.json。
    # 不再额外复制 .aat/ingest.json —— 没有消费方，多一份副本只会漂移。
    out_dir = (root / result["outDir"]).resolve()
    for name in ("cases.json", "manual.json", "index.json"):
        _log_write(ctx.get("log"), root, out_dir / name)

    if not result["totals"].get("cases"):
        # 退出码 1 还不够：stderr 必须给出"下一步怎么修"，否则用户只看到一份空清单
        raise content(
            f"没有解析出任何用例：{result.get('outDir')}（{result['totals'].get('files', 0)} 个文件 / "
            f"{result['totals'].get('sheets', 0)} 个 sheet，0 条用例）",
            code="content.no-cases",
            fix="检查：①表头是否在 sheet 前几行且列名与模板一致 "
                "②列名对不上时在 .aat/config.json 的 sources.columns 补同义词 "
                "③是否还是旧格式（.xls/.doc 请另存为 .xlsx/.docx）",
            detail={"warnings": result.get("warnings") or [], "skipped": result.get("skipped") or []},
        )

    data = {"probe": False, **result}
    if stale:
        data["staleInputs"] = stale
    return {"data": data, "exitCode": EXIT["OK"]}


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
            lines.append(f"跳过 {len(d['skipped'])} 个旧格式文件（.xls/.doc）："
                         f"{', '.join(s['path'] for s in d['skipped'])}")
        return "\n".join(lines)

    t = d.get("totals") or {}
    out = [
        f"已落盘：{d.get('outDir')}",
        f"  用例 {t.get('cases', 0)} 条 / sheet {t.get('sheets', 0)} 个 / 文件 {t.get('files', 0)} 个",
    ]
    if t.get("manualFiles") or t.get("manuals"):
        out.append(f"  手册 {t.get('manualFiles') or t.get('manuals')} 份")
    if d.get("skipped"):
        out.append(f"  跳过 {len(d['skipped'])} 个旧格式文件（.xls/.doc）")
    if d.get("warnings"):
        out.append(f"  警告 {len(d['warnings'])} 条（见 index.json）")
    if d.get("staleInputs"):
        out.append(f"  过期提示：Excel 已变更（{'、'.join(d['staleInputs'])}）；"
                   "本次 ingest 已按最新文件刷新 .aat/sources")
    return "\n".join(out)
