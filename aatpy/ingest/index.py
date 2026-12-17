"""输入源解析编排：SVN 工作副本目录 → 结构化 .aat/sources/*.json。

与 Node 版 `src/ingest/index.mjs` 同结构。只做「抽取 + 报告」，不做任何判断：
  - 认不出表头 → 报 warning，不猜
  - 列名没对上 → 列出未识别列，等人在 config 里补同义词
  - 行缺字段  → 记 row.incomplete，仍保留该行（人来决定补还是删）
"""
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aatpy.core.audit import sha256
from aatpy.core.config import load_config as load_project_config
from aatpy.ingest.columns import apply_synonym_overrides
from aatpy.ingest.docx import parse_docx
from aatpy.ingest.xlsx import parse_xlsx

SKIP_DIRS = {".svn", ".git", "node_modules", ".aat", "__pycache__", ".idea"}
CASE_EXT = {".xlsx"}
OLD_OFFICE = {".xls", ".doc"}


def _rel(cwd: Path, path) -> str:
    """相对 cwd 的路径（正斜杠）。Windows 跨盘符时相对路径无解，回退绝对路径。

    `os.path.relpath` 在 `D:\\` 与 `C:\\` 之间会抛 ValueError（path is on mount ...），
    而 Windows 正是本项目的主目标平台——不能让 `--source D:\\...` + `--cwd C:\\...`
    变成 internal 错误，所以退回绝对路径（仍然正斜杠）。
    """
    try:
        rel = os.path.relpath(str(path), str(cwd))
    except ValueError:
        rel = str(path)
    return rel.replace(os.sep, "/") or "."


def _stamp() -> str:
    """ISO 8601 UTC（毫秒 + Z），与 Node 的 `new Date().toISOString()` 一致。"""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _mtime_iso(path: Path) -> str:
    """文件的 mtime（ISO 8601 UTC，毫秒 + Z），与 Node 的 `mtime.toISOString()` 对齐。

    用 st_mtime_ns 四舍五入到整毫秒，而不是先转 float——float 只有微秒级精度，
    在毫秒边界附近会和 Node 差 1ms。
    """
    ms = (path.stat().st_mtime_ns + 500_000) // 1_000_000
    stamp = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=ms)
    return stamp.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def discover(dir_path) -> dict:
    root = Path(dir_path)
    if not root.exists():
        raise ValueError(f"目录不存在：{root}")

    found = []
    skipped = []

    # --source 也允许直接给单个文件（Node 版只吃目录，这里是显式扩展）
    if root.is_file():
        ext = root.suffix.lower()
        if ext in CASE_EXT or ext == ".docx":
            found.append({"path": str(root), "ext": ext})
        elif ext in OLD_OFFICE:
            skipped.append({"path": str(root), "ext": ext,
                            "reason": "旧版二进制格式（97-2003），请另存为 .xlsx/.docx"})
        return {"found": found, "skipped": skipped}

    for current, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            if name.startswith("~$"):  # Office 锁文件
                continue
            full = Path(current) / name
            ext = full.suffix.lower()
            if ext in CASE_EXT or ext == ".docx":
                found.append({"path": str(full), "ext": ext})
            elif ext in OLD_OFFICE:
                skipped.append({"path": str(full), "ext": ext,
                                "reason": "旧版二进制格式（97-2003），请另存为 .xlsx/.docx"})

    # 与 Node 版 `found.sort((a, b) => a.path.localeCompare(b.path))` 对齐：
    # 先按小写路径、再按原串（稳定排序），避免 "B.xlsx" 排在 "a.xlsx" 前面。
    found.sort(key=lambda item: (item["path"].lower(), item["path"]))
    return {"found": found, "skipped": skipped}


def load_config(cwd) -> dict:
    """与其它命令共用一份配置解析：坏 JSON 由 core.config 报 content.config-bad。"""
    cfg = load_project_config(Path(cwd))
    sources = cfg.get("sources") if isinstance(cfg, dict) else None
    if isinstance(sources, dict):
        apply_synonym_overrides(sources.get("columns"))
    return cfg if isinstance(cfg, dict) else {}


def _unmapped_samples(sheet: dict) -> dict:
    """每个未识别列收前 3 个非空值样本（来自 cases[].unmappedValues）；没有则 {}。"""
    out: dict[str, list[str]] = {}
    for item in sheet.get("unmatched") or []:
        key = item.get("text")
        if key is None:
            continue
        samples: list[str] = []
        for case in sheet.get("cases") or []:
            value = (case.get("unmappedValues") or {}).get(key)
            if value:
                samples.append(value)
                if len(samples) >= 3:
                    break
        out[key] = samples
    return out


def _sheet_list(raw) -> list[str] | None:
    """--sheet 的取值：字符串可逗号分隔（`--sheet 用例,说明`）→ 名字列表；空 → None。"""
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip()
    if not text:
        return None
    return [x.strip() for x in text.split(",") if x.strip()] or None


def probe(source, cwd=None, sheet=None) -> dict:
    """probe：只探测不落盘，把"它认到了什么"摊给人看。sheet = 只看这些 sheet 名。"""
    cwd = Path(cwd or ".").resolve()
    load_config(cwd)
    root = (cwd / source).resolve()
    discovered = discover(root)
    found, skipped = discovered["found"], discovered["skipped"]
    files = []

    for item in found:
        buf = Path(item["path"]).read_bytes()
        rel = _rel(cwd, item["path"])
        meta = {"path": rel, "bytes": len(buf), "sha256": sha256(buf)[:16]}

        if item["ext"] == ".xlsx":
            try:
                parsed = parse_xlsx(buf, file=rel, only_sheet=_sheet_list(sheet))
                files.append({
                    **meta,
                    "kind": "cases",
                    "sheets": [{
                        "name": s["name"],
                        "ok": s["ok"],
                        "headerRow": s["headerRow"],
                        "rowCount": s["rowCount"],
                        "fields": s.get("fields", []),
                        "unmapped": [u["text"] for u in s.get("unmatched", [])],
                        "unmappedSamples": _unmapped_samples(s),
                    } for s in parsed["sheets"]],
                    "warnings": parsed["warnings"],
                })
            except Exception as err:  # 单文件解析失败不拖垮整轮探测
                files.append({**meta, "kind": "cases", "error": str(err)})
        else:
            try:
                parsed = parse_docx(buf, file=rel)
                files.append({
                    **meta,
                    "kind": "manual",
                    "title": parsed["title"],
                    "outline": parsed["outline"],
                    "stats": parsed["stats"],
                    "tables": [{"section": t["section"], "header": t["header"], "rows": len(t["rows"])}
                               for t in parsed["tables"]],
                    "quotedTexts": [q["text"] for q in parsed["quotedTexts"]],
                    "warnings": parsed["warnings"],
                })
            except Exception as err:
                files.append({**meta, "kind": "manual", "error": str(err)})

    return {"source": _rel(cwd, root) or ".", "files": files, "skipped": skipped}


def ingest(source, out=".aat/sources", cwd=None, sheet=None) -> dict:
    """ingest：解析并落盘到 .aat/sources/。sheet = 只看这些 sheet 名。"""
    cwd = Path(cwd or ".").resolve()
    load_config(cwd)
    root = (cwd / source).resolve()
    discovered = discover(root)
    found, skipped = discovered["found"], discovered["skipped"]

    case_files = []
    manual_files = []
    warnings = []
    inputs = []

    for item in found:
        path = Path(item["path"])
        rel = _rel(cwd, path)
        buf = path.read_bytes()
        inputs.append({
            "path": rel,
            "bytes": len(buf),
            "sha256": sha256(buf),
            "mtime": _mtime_iso(path),
            "kind": "cases" if item["ext"] == ".xlsx" else "manual",
        })

        try:
            if item["ext"] == ".xlsx":
                parsed = parse_xlsx(buf, file=rel, only_sheet=_sheet_list(sheet))
                case_files.append(parsed)
                warnings.extend({"file": rel, **w} for w in parsed["warnings"])
            else:
                parsed = parse_docx(buf, file=rel)
                manual_files.append(parsed)
                warnings.extend({"file": rel, **w} for w in parsed["warnings"])
        except Exception as err:  # 坏文件记 warning，不终止整批
            warnings.append({"file": rel, "code": "parse.failed", "message": str(err)})

    cases = []
    for f in case_files:
        for sheet in f["sheets"]:
            if not sheet["ok"]:
                continue
            for case in sheet["cases"]:
                cases.append({
                    **case,
                    "sourceFile": f["file"],
                    "sourceSheet": sheet["name"],
                    "key": f"{sheet['name']}#{case['rowId']}",
                })

    out_dir = Path(cwd) / out
    out_dir.mkdir(parents=True, exist_ok=True)

    stamp = _stamp()
    cases_doc = {
        "schemaVersion": 1,
        "generatedAt": stamp,
        "source": _rel(cwd, root) or ".",
        "totals": {
            "files": len(case_files),
            "sheets": sum(len(f["sheets"]) for f in case_files),
            "caseSheets": sum(1 for f in case_files for s in f["sheets"] if s["ok"]),
            "cases": len(cases),
        },
        "cases": cases,
        "sheets": [{
            "file": f["file"],
            "name": s["name"],
            "ok": s["ok"],
            "headerRow": s["headerRow"],
            "fields": s.get("fields", []),
            "rowCount": s["rowCount"],
            "unmapped": [u["text"] for u in s.get("unmatched", [])],
        } for f in case_files for s in f["sheets"]],
    }

    manual_doc = {
        "schemaVersion": 1,
        "generatedAt": stamp,
        "source": _rel(cwd, root) or ".",
        "totals": {
            "files": len(manual_files),
            "sections": sum(f["stats"]["sections"] for f in manual_files),
            "steps": sum(f["stats"]["steps"] for f in manual_files),
            "tables": sum(f["stats"]["tables"] for f in manual_files),
            "quotedTexts": sum(f["stats"]["quotedTexts"] for f in manual_files),
        },
        "manuals": manual_files,
    }

    index_doc = {
        "schemaVersion": 1,
        "generatedAt": stamp,
        "inputs": inputs,
        "skipped": skipped,
        "warnings": warnings,
    }

    for name, doc in (("cases.json", cases_doc), ("manual.json", manual_doc), ("index.json", index_doc)):
        (out_dir / name).write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "outDir": _rel(cwd, out_dir),
        "totals": {
            **cases_doc["totals"],
            "manuals": len(manual_files),
            "manualSections": manual_doc["totals"]["sections"],
        },
        "warnings": warnings,
        "skipped": skipped,
        "inputs": inputs,
    }


def stale_inputs(root) -> list[str]:
    """ingest 用（#168 C1）：旧 .aat/sources/index.json inputs[].sha256 与按 inputs[].path 解析出的当前文件对比。

    返回不一致的 inputs[].path（原样字符串，按 index 顺序去重）；缺/坏 index、缺文件、读不了 → 跳过（不报错）。
    只读、宽容；不读 mtime、不修改 index、不读盘上 Excel 以外的东西。
    """
    root = Path(root)
    index_path = root / ".aat" / "sources" / "index.json"
    try:
        doc = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return []
    if not isinstance(doc, dict) or not isinstance(doc.get("inputs"), list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in doc["inputs"]:
        if not isinstance(item, dict):
            continue
        path, recorded = item.get("path"), item.get("sha256")
        if not isinstance(path, str) or not isinstance(recorded, str):
            continue
        p = Path(path)
        if not p.is_absolute():
            p = root / p
        if not p.is_file():
            continue                                  # 换机器 / 移走 / 目录 → 静默跳过
        try:
            current = hashlib.sha256(p.read_bytes()).hexdigest()
        except OSError:
            continue
        if recorded.startswith("sha256:"):
            recorded = recorded[len("sha256:"):]
        if recorded != current and path not in seen:
            seen.add(path)
            out.append(path)
    return out
