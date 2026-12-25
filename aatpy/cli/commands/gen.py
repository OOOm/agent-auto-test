"""gen —— 由已冻结的 plan + facts 生成 pytest 用例。"""
import json
import sys
from pathlib import Path

from aatpy.core.errors import EXIT, content, env
from aatpy.core.facts import load_facts
from aatpy.core.gen import (UnsupportedAssert, assert_lock_matches, cleanup_old_outputs, plan_files,
                            preview_files, read_manifest, sha256, write_files)
from aatpy.core.plan import (PlanBadJson, PlanMissing, PlanSchemaTooNew, _short_digest,
                             anchor_stale, load_plan, plan_hash, plan_has_storage,
                             referenced_anchor_ids)

meta = {"name": "gen", "summary": "由 plan + facts 生成 pytest 用例", "usage": "aatpy gen [--force] [--json]"}


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    try:
        plan = load_plan(root)
    except PlanSchemaTooNew as e:
        raise env(str(e), code="env.schema-too-new", fix="升级工具，或把 schemaVersion 降回 1")
    except PlanMissing as e:
        raise env(str(e), code="content.plan-missing", fix="先写 plan.json")
    except PlanBadJson as e:
        raise env(str(e), code="content.plan-bad-json", fix="plan.json 不是合法 JSON")

    facts = load_facts(root)
    # 资产绑定：有 .aat/assets-meta.json 时已有页必须与导出时一致（新页 fresh 允许）；旧会话无 meta 不变
    from aatpy.core.assets import check_gen_asset_meta
    check_gen_asset_meta(root, facts)

    # 唯一锚点引用收集：steps + preSteps + asserts（与 lint / setup_refs 同源）
    if not facts and referenced_anchor_ids(plan):
        raise env("没有事实卡，无法渲染 locator", code="content.facts-missing", fix="先跑 aat recon --url <url>")

    try:
        lock_doc = assert_lock_matches(root, plan)
    except ValueError as e:
        raise env(str(e), code="content.plan-changed", fix="重新 aat plan lock，或在 plan 里改回去")

    # A：lock 之后被引用锚点的 {id: locator} 摘要变了 → 写生成物前拦（--dry-run 同样）
    stale = anchor_stale(plan, facts, lock_doc)
    if stale:
        raise content(
            f"facts 的锚点与 plan.lock 记录不一致：lock 之后 facts 被重采或页面可能已变"
            f"（锁定 {_short_digest(stale['lockedDigest'])} / 当前 {_short_digest(stale['anchorDigest'])}；"
            f"{stale['anchorCount']} 个被引用锚点）",
            code="content.anchor-stale",
            fix="先 aatpy plan lint 看失配：按新 facts 更新 plan 的锚点/断言，再 aatpy plan lock 刷新摘要；"
                "gen 不写生成物（不会自动重绑/自动重 lock）")

    from aatpy.core.config import load_config, runner_timeout_ms
    config = load_config(root)
    timeouts = runner_timeout_ms(config)
    from aatpy.core.aria import aria_init_script
    aria_script = aria_init_script(config)
    runner_kind = (config.get("runner") or {}).get("kind", "playwright-node")
    try:
        if runner_kind == "playwright-node":
            from aatpy.core.gen_node import config_ts, evidence_ts, plan_files as plan_files_node
            files = plan_files_node(plan, facts, evidence_ts(),
                                    auth_state=bool((config.get("browser") or {}).get("authState")),
                                    aria_script=aria_script, base_url=config.get("baseUrl"))
            node_opts = (config.get("runner") or {}).get("options") or {}
            tracing = node_opts.get("tracing") or node_opts.get("trace")
            # M4：storage 的 env 值会经 addInitScript 参数进入 Playwright trace → 强制 trace off
            if plan_has_storage(plan) and tracing != "off":
                print("warning: plan 含 cases[].storage，playwright.config.ts 的 trace 已强制设为 off"
                      "（避免环境变量值写入 trace.zip）", file=sys.stderr)
                tracing = "off"
            files.append({"path": "playwright.config.ts",
                          "content": config_ts(config.get("baseUrl") or "http://127.0.0.1:4173",
                                               auth_state=(config.get("browser") or {}).get("authState"),
                                               tracing=tracing,
                                               workers=node_opts.get("workers"),
                                               timeout=timeouts.get("timeout"),
                                               action_timeout=timeouts.get("actionTimeout"),
                                               navigation_timeout=timeouts.get("navigationTimeout")),
                          "generated": True})
        else:
            from aatpy.core.gen import validate_pytest_deep_link_fields
            from aatpy.core.wait import validate_pytest_case_timeouts
            validate_pytest_case_timeouts(plan)   # pytest 不支持 cases[].timeoutMs → 直接报错
            validate_pytest_deep_link_fields(plan)  # pytest 不支持 preSteps/storage → 直接报错
            files = plan_files(plan, facts, aria_script=aria_script)
    except UnsupportedAssert as e:
        raise content(str(e), code="content.assert-unsupported",
                      fix=e.fix or "改 plan 里的断言类型，或先跑 aatpy recon 补锚点")

    manifest_path = root / ".aat" / "gen.json"
    previous_state = read_manifest(root)
    # 上版清单里的旧生成物（含上次保留下来的 stale）也算「我们写的」：同一路径回到新清单时可直接刷新。
    previous = {**previous_state["stale"], **previous_state["files"]}

    force = bool(flags.get("force"))
    dry_run = bool(flags.get("dry-run"))
    if dry_run:
        # docs/02 的契约：dry-run 只算清单与 hash，不写生成物、也不写 manifest
        result = preview_files(root, files, previous=previous, force=force)
        cleanup = cleanup_old_outputs(root, files, previous_state, dry_run=True)
    else:
        result = write_files(root, files, previous=previous, force=force)
        cleanup = cleanup_old_outputs(root, files, previous_state)
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest = {
            "schemaVersion": 1,
            "planHash": plan_hash(plan),
            "files": [{"path": f["path"], "sha256": sha256(f["content"])} for f in files],
        }
        if cleanup["stale"]:
            manifest["stale"] = cleanup["stale"]
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    from aatpy.core.assets import stale_source_paths
    stale_sources = stale_source_paths(root)
    warnings = []
    if stale_sources:
        paths = "、".join(stale_sources)
        print(f"warning: 资产/plan 可能过期：源 Excel 已变更（.aat/sources/index.json 与 "
              f".aat/assets-meta.json 的 sources 不一致）：{paths}；"
              f"请重新导出资产 aatpy assets export --to <新目录>.assets", file=sys.stderr)
        warnings.append({
            "code": "sources-stale",
            "paths": stale_sources,
            "message": "资产/plan 可能过期：源 Excel 已变更（.aat/sources/index.json 与 "
                       ".aat/assets-meta.json 的 sources 不一致），请重新导出资产",
        })
    stale_paths = [s["path"] for s in cleanup["stale"]]
    if stale_paths:
        paths = "、".join(stale_paths)
        message = "旧生成物已不在本次清单里，但被手改过，未删除"
        print(f"warning: {message}：{paths}（aatpy verify 会报 gen.hand-edited；"
              "确认无用后手动删除，或把它改回旧生成内容再 aatpy gen）", file=sys.stderr)
        warnings.append({"code": "stale-hand-edited", "paths": stale_paths, "message": message})
    data = {**result, "files": [f["path"] for f in files], "dryRun": dry_run,
            "removed": cleanup["removed"]}
    if dry_run:
        data["wouldRemove"] = cleanup["wouldRemove"]
    if cleanup["stale"]:
        data["stale"] = cleanup["stale"]
    if warnings:
        data["warnings"] = warnings
    return {"data": data, "exitCode": EXIT["OK"]}


def render(d):
    dry = bool(d.get("dryRun"))
    lines = []
    if dry:
        lines.append("dry-run：只算清单与 hash，不写盘")
    written = d["written"]
    lines.append(f"{'将生成' if dry else '生成'} {len(written)} 个文件" if written else "没有文件需要写入")
    for w in d["written"]:
        lines.append(f"  + {w['path']}  ({w['bytes']} B)")
    for s in d["skipped"]:
        lines.append(f"  = {s['path']}  跳过：{s['reason']}")
    if dry and d.get("wouldRemove"):
        lines.append(f"将清理 {len(d['wouldRemove'])} 个旧生成物：" + "、".join(d["wouldRemove"]))
    if not dry and d.get("removed"):
        lines.append(f"清理 {len(d['removed'])} 个旧生成物：" + "、".join(d["removed"]))
    for w in d.get("warnings") or []:
        paths = "、".join(w.get("paths") or [])
        lines.append(f"警告：{w.get('message', '')}（{paths}）")
    return "\n".join(lines)
