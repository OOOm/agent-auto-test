"""report —— 渲染交付物 + 交付闸门。"""
import base64
import json
import shutil
from pathlib import Path

from aatpy.core.compare import build_compare, render_markdown as render_compare_md, validate_run_doc
from aatpy.core.config import load_config
from aatpy.core.errors import EXIT, content, usage
from aatpy.core.plan import PlanError, load_plan
from aatpy.core.redact import redact_jsonl, redact_label, scrub_text, url_secrets
from aatpy.core.report import check, render_markdown
from aatpy.core.report_html import render as render_html
from aatpy.core.runner import CASE_RE

meta = {"name": "report", "summary": "渲染交付物 + --check + --compare（独立 compare.md）",
        "usage": "aatpy report [--run <id>] [--compare <baseRunId>] [--check] [--html] [--xlsx] [--standalone] [--json]"}


def _shot_data_uris(out_dir: Path, run_doc: dict) -> dict[str, str]:
    """单文件分享版用：报告目录 evidence/shots/<file> → data: URI（base64，截图内嵌）。"""
    urls: dict[str, str] = {}
    for case in run_doc.get("cases") or []:
        for sh in case.get("shotIndex") or []:
            file = sh.get("file")
            if not file or file in urls:
                continue
            path = out_dir / "evidence" / "shots" / str(file)
            if not path.is_file():
                continue
            low = str(file).lower()
            mime = "image/png" if low.endswith(".png") else ("image/jpeg" if low.endswith((".jpg", ".jpeg")) else "application/octet-stream")
            urls[str(file)] = f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")
    return urls


def _latest_run(root: Path) -> str | None:
    d = root / ".aat" / "runs"
    if not d.is_dir():
        return None
    ids = sorted(p.name for p in d.iterdir() if (p / "results.json").exists())
    return ids[-1] if ids else None


def _rel(root: Path, path: Path) -> str:
    """报告路径一律相对项目根；outDir 配成根外绝对路径时退回绝对路径。"""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def _scrub_obj(obj, secrets):
    if isinstance(obj, dict):
        return {k: _scrub_obj(v, secrets) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scrub_obj(v, secrets) for v in obj]
    if isinstance(obj, str):
        return scrub_text(obj, secrets)
    return obj


def _read_compare_run(path: Path, label: str, run_id: str) -> dict:
    """compare 的 base/current results 读取：缺文件用 run-not-found；坏 JSON/根/ cases 用 run-bad-json。"""
    if not path.is_file():
        raise content(f"没有这次运行的结果：{run_id}", code="content.run-not-found",
                      fix="去掉 --compare 用最近一次；run-id 用 aatpy log list 查，或先跑 aatpy run")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        raise content(f"{label}运行结果不是合法 JSON：{run_id}", code="content.run-bad-json",
                      fix="修复或换一次 run；results.json 应为一个 JSON 对象且 cases 为数组")
    if not validate_run_doc(doc):
        raise content(f"{label}运行结果形状无效（根须为对象，cases 须为数组）：{run_id}",
                      code="content.run-bad-json",
                      fix="修复或换一次 run；results.json 应为一个 JSON 对象且 cases 为数组")
    return doc


def _copy_shots_index(src_path: Path, dst_path: Path, secrets) -> None:
    """N7-A：复制 evidence/shots/index.jsonl 时清洗 label（旧 run 再洗；坏行跳过）。

    源 `.aat/runs/<id>/shots/index.jsonl` 保持 raw（不重写）；归档副本只接受
    **JSON 对象且 `label` 为字符串**的行（`redact_label`，含 URL/已知凭据），其余字段
    （file/step/caseId/ts/extra 等）原样保留。以下均按坏行跳过（不把可疑原文带进交付物）：
    JSON 语法坏行、空行、非对象行（字符串/数组/数字/null）、`label` 缺失/非字符串行。
    """
    lines = []
    for line in src_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue  # B2：语法坏行跳过
        if not isinstance(obj, dict) or not isinstance(obj.get("label"), str):
            continue  # B2：非对象行 / label 缺失或非字符串 → 坏行跳过
        obj["label"] = redact_label(obj["label"], secrets)
        lines.append(json.dumps(obj, ensure_ascii=False))
    dst_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def _archive_traces(root: Path, src: Path, ev_dst: Path, run_doc: dict) -> list[str]:
    """把 trace.zip 按 CASE 号归档到 evidence/traces/<CASE>/trace.zip。

    报告要能单独归档：链接必须指向报告目录内的副本，不能指回 .aat/runs 里的原文件。
    """
    by_case: dict[str, Path] = {}
    for case in run_doc.get("cases") or []:
        rel = (case.get("artifacts") or {}).get("trace")
        if not rel:
            continue
        path = Path(rel)
        path = path if path.is_absolute() else root / path
        if path.is_file():
            by_case[str(case.get("id"))] = path
    # 兜底：results 里没挂上的 trace 也按路径里的 CASE 号归档
    test_results = src / "test-results"
    if test_results.is_dir():
        for zip_path in sorted(test_results.rglob("trace.zip")):
            m = CASE_RE.search(str(zip_path))
            if m:
                by_case.setdefault(f"CASE-{m.group(1)}", zip_path)
    out = []
    for case_id, path in by_case.items():
        dst = ev_dst / "traces" / case_id / "trace.zip"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dst)
        out.append(case_id)
    return out


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    compare_flag = flags.get("compare")
    if compare_flag is not None:
        if isinstance(compare_flag, bool) or not isinstance(compare_flag, str) or not compare_flag.strip():
            raise usage("--compare 需要一个基准 run-id", code="usage.bad-value",
                        fix="aatpy report --compare 20261216-101010-abcd（基准 run-id 用 aatpy log list 查）")
        compare_flag = compare_flag.strip()
    run_id = flags.get("run") or _latest_run(root)
    if not run_id:
        raise content("没有可交付的运行结果", code="content.no-run", fix="先跑 aatpy run")

    results_path = root / ".aat" / "runs" / run_id / "results.json"
    if not results_path.is_file():
        raise content(f"没有这次运行的结果：{run_id}", code="content.run-not-found",
                      fix="去掉 --run 用最近一次；run-id 用 aatpy log list 查，或先跑 aatpy run")
    if compare_flag is not None:
        run_doc = _read_compare_run(results_path, "当前", run_id)
        base_doc = _read_compare_run(root / ".aat" / "runs" / compare_flag / "results.json", "基准", compare_flag)
    else:
        run_doc = json.loads(results_path.read_text(encoding="utf-8"))
        base_doc = None
    triage = None
    triage_file = root / ".aat" / "triage.json"
    notice = None
    if triage_file.exists():
        triage = json.loads(triage_file.read_text(encoding="utf-8"))
        if triage.get("runId") and triage["runId"] != run_doc.get("runId"):
            notice = f"归因来自另一次运行（{triage['runId']}），已忽略；先跑 aatpy triage --apply"
            triage = None
    try:
        plan = load_plan(root)
    except PlanError:
        plan = None
    config = load_config(root)

    out_dir = root / (config.get("report") or {}).get("outDir", "test-report")
    out_dir.mkdir(parents=True, exist_ok=True)

    # 证据跟着报告走：事件流复制前再脱敏一次（老 run 里可能已有脏数据，
    # 不能只指望采集端；截图属于页面内容，外发前仍需人工审查）
    base_secrets = url_secrets(config.get("baseUrl") or "")
    compare_data = None
    compare_path = None
    if compare_flag is not None:
        compare_data = _scrub_obj(build_compare(base_doc, run_doc, compare_flag, run_id), base_secrets)
        compare_path = _rel(root, out_dir / "compare.md")
    ev_dst = out_dir / "evidence"
    # 不批量删除：IDE/回收站的 safe-delete 会拦住整批删除，导致报告这一步直接失败。
    # 直接覆盖本轮文件即可；上一轮多出来的旧文件留在原地（不影响本轮链接）。
    ev_dst.mkdir(parents=True, exist_ok=True)
    src = root / ".aat" / "runs" / run_id
    for sub in ("shots", "events"):
        if not (src / sub).is_dir():
            continue
        if sub == "events":
            (ev_dst / sub).mkdir(parents=True, exist_ok=True)
            for f in sorted((src / sub).iterdir()):
                if not f.is_file():
                    continue
                # 归档名统一成 CASE-01.jsonl，summary.md 的链接才不会 404
                m = CASE_RE.search(f.stem)
                name = f"CASE-{m.group(1)}{f.suffix}" if m else f.name
                if f.suffix == ".jsonl":
                    redact_jsonl(f, ev_dst / sub / name, base_secrets)
                else:
                    shutil.copy2(f, ev_dst / sub / name)
        else:
            # N7-A：shots/ 里 PNG 原样 copy（字节不变），index.jsonl 归档副本逐行清洗 label；
            # 不删除上一轮残留文件（IDE safe-delete 限制），也不改源 `.aat/runs/<id>/shots/`。
            (ev_dst / sub).mkdir(parents=True, exist_ok=True)
            for f in sorted((src / sub).iterdir()):
                if f.is_dir():
                    shutil.copytree(f, ev_dst / sub / f.name, dirs_exist_ok=True)
                elif f.name == "index.jsonl":
                    _copy_shots_index(f, ev_dst / sub / f.name, base_secrets)
                else:
                    shutil.copy2(f, ev_dst / sub / f.name)

    traced = _archive_traces(root, src, ev_dst, run_doc)
    # R7 扫尾：报告文本/HTML 里若带 baseUrl 凭据片段或 URL 凭据，写盘前统一清洗
    report_secrets = base_secrets
    text = scrub_text(render_markdown(run_doc, triage, plan, trace_ids=traced), report_secrets)
    (out_dir / "summary.md").write_text(text, encoding="utf-8")

    problems = check(run_doc, triage, plan, text)

    html_path = None
    html_notice = None
    target = out_dir / "report.html"
    had_html = target.exists()
    # --standalone 也写 report.html（单文件版之外照常给一份普通 HTML）
    if flags.get("html") or flags.get("standalone"):
        html_text = scrub_text(render_html(run_doc, triage, plan, problems, bool(flags.get("check"))),
                               report_secrets)
        target.write_text(html_text, encoding="utf-8")
        html_path = _rel(root, target)
    elif had_html:
        html_notice = "上一轮的 HTML 报告已移除（本轮证据已重建）。要网页版请加 --html。"

    xlsx_path = None
    if flags.get("xlsx"):
        from aatpy.core.report_xlsx import build_xlsx
        xb = build_xlsx(run_doc, triage, plan, problems,
                        scrub=lambda t: scrub_text(t, report_secrets))
        xp = out_dir / "report.xlsx"
        xp.write_bytes(xb)
        xlsx_path = _rel(root, xp)

    standalone_path = None
    standalone_bytes = None
    if flags.get("standalone"):
        shot_urls = _shot_data_uris(out_dir, run_doc)
        st = scrub_text(render_html(run_doc, triage, plan, problems, bool(flags.get("check")),
                                    shot_urls=shot_urls, standalone=True), report_secrets)
        sp = out_dir / "report-share.html"
        sp.write_text(st, encoding="utf-8")
        standalone_path = _rel(root, sp)
        standalone_bytes = len(st.encode("utf-8"))

    if compare_data is not None:
        cm = scrub_text(render_compare_md(compare_data), base_secrets)
        (out_dir / "compare.md").write_text(cm, encoding="utf-8")

    data = {"runId": run_id, "path": _rel(root, out_dir / "summary.md"), "problems": problems, "ok": not problems}
    if html_path:
        data["htmlPath"] = html_path
    if xlsx_path:
        data["xlsxPath"] = xlsx_path
    if standalone_path:
        data["standalonePath"] = standalone_path
        data["standaloneBytes"] = standalone_bytes
    if notice:
        data["triageNotice"] = notice
    if html_notice:
        data["htmlNotice"] = html_notice
    if isinstance(run_doc.get("provenance"), dict):
        data["provenance"] = run_doc["provenance"]
    if compare_data is not None:
        data["comparePath"] = compare_path
        data["compare"] = compare_data
    return {"data": data, "exitCode": EXIT["CONTENT"] if (flags.get("check") and problems) else EXIT["OK"]}


def render(d):
    lines = [f"报告已生成：{d['path']}" + ("（交付闸门通过）" if d["ok"] else "")]
    if d.get("htmlPath"):
        lines.append(f"HTML：{d['htmlPath']}")
    if d.get("xlsxPath"):
        lines.append(f"Excel：{d['xlsxPath']}")
    if d.get("standalonePath"):
        mb = (d.get("standaloneBytes") or 0) / 1048576.0
        lines.append(f"单文件 HTML：{d['standalonePath']}（{mb:.1f} MB，截图已内嵌，可直接分享）")
    if d.get("comparePath"):
        lines.append(f"对比：{d['comparePath']}")
    if d.get("triageNotice"):
        lines.append(f"注意：{d['triageNotice']}")
    if d.get("htmlNotice"):
        lines.append(f"提示：{d['htmlNotice']}")
    if not d["ok"]:
        lines.append("")
        lines.append("交付闸门未通过，缺这些：")
        lines += [f"  {i + 1}. {p}" for i, p in enumerate(d["problems"])]
    return "\n".join(lines)
