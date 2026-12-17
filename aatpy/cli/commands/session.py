"""session —— 新建会话目录（多会话并行：一个会话一个目录）。

不做 clean：会话目录留在工作区，归档/删除由使用者自己决定。
"""
import json
import os
import re
from datetime import datetime
from pathlib import Path

from aatpy.cli.commands.init import _base_url_flag, _profile_flag, write_scaffold
from aatpy.core.errors import EXIT, content, usage

meta = {"name": "session", "summary": "新建会话目录（多会话并行；--from-assets 从资产包建会话）",
        "usage": "aatpy session new [--name <任务>] [--dir <sessions 根>] [--base-url <url>] "
                 "[--profile batch-smoke] [--json]\n"
                 "       aatpy session new --from-assets <dir> [--name <任务>] [--dir <sessions 根>] [--json]"}

# 非会话目录的唯一提示文案（doctor / pipeline 共用）
SESSION_HINT = "提示：当前目录不是会话目录；多会话并行时可能互相覆盖。aatpy session new --name <任务>"

INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
MAX_NAME = 40


def sanitize(name: str) -> str:
    """目录名合法化：Windows 非法字符/控制符 → _，合并重复 _，strip(" .")，截 40。"""
    s = INVALID_CHARS.sub("_", name or "")
    s = re.sub(r"_+", "_", s)
    s = s.strip(" .")[:MAX_NAME]
    return s.strip(" .")


def is_session_dir(root) -> bool:
    """只判 .aat/session.json 是不是文件；不解析内容（损坏也算会话目录）。"""
    return (Path(root) / ".aat" / "session.json").is_file()


def session_hint(root):
    """非会话目录 → 提示文案；是会话目录 → None。"""
    return None if is_session_dir(root) else SESSION_HINT


def _now(ctx) -> datetime:
    now = ctx.get("now")
    return now if now is not None else datetime.now().astimezone()


def _rel(root_path, target) -> str:
    """相对 root 的路径（正斜杠）。Windows 跨盘符时相对路径无解，回退绝对路径。

    与 `aatpy/ingest/index.py` 的 `_rel` 同一写法：`os.path.relpath` 在 `D:\\` 与
    `C:\\` 之间会抛 ValueError（path is on mount ...）。这行在会话目录**已经落盘之后**
    才执行，所以绝不能让它把一次成功的 `session new` 变成 internal 错误——否则用户
    重试还会撞上 content.session-exists（目录明明建好了）。
    """
    try:
        return os.path.relpath(str(target), str(root_path)).replace(os.sep, "/")
    except ValueError:
        return str(target).replace(os.sep, "/")


def _adopt(root: Path, flags: dict) -> dict:
    """把已经建好的工程目录改成规范名（<时间戳>-<任务名>）并写 session.json。

    为什么要它：AI 常常自己 mkdir 一个 `vclmop-smoke-20261214` 就开始干活，
    名字不符合约定、也不在 sessions/ 下。这个命令把已有的目录规整过来，
    而不是让人重新挪一遍。
    """
    import time

    if is_session_dir(root) and root.name.count("-") >= 1:
        return {"data": {"path": str(root), "sessionId": root.name, "adopted": False,
                         "note": "已经是会话目录"}, "exitCode": EXIT["OK"]}
    raw_name = flags.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise usage("缺 --name <任务>", code="usage.name-required",
                    fix="aatpy session adopt --name 查询冒烟")
    name = sanitize(raw_name)
    if not name:
        raise usage(f"任务名不能为空：{raw_name!r}", code="usage.name-invalid")
    parent = root.parent
    sessions_root = parent / "sessions"
    sessions_root.mkdir(parents=True, exist_ok=True)
    session_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{name}"
    target = sessions_root / session_id
    if target.exists():
        raise content(f"目标已存在：{target}", code="content.session-exists",
                      fix="换一个 --name，或先删掉目标目录")
    target.mkdir(parents=True)
    # 移动工程内容（跳过目标目录自身）
    import shutil
    for item in root.iterdir():
        if item.name == "sessions":
            continue
        dest = target / item.name
        shutil.move(str(item), str(dest))
    (target / ".aat").mkdir(exist_ok=True)
    (target / ".aat" / "session.json").write_text(json.dumps({
        "schemaVersion": 1, "sessionId": session_id,
        "createdAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # 审计日志在命令结束时还会写一次到旧 root——留个空目录，别让它崩
    (root / ".aat" / "logs").mkdir(parents=True, exist_ok=True)
    return {"data": {"path": str(target), "sessionId": session_id, "adopted": True,
                     "note": f"已规整到 {target}；请 cd 过去"}, "exitCode": EXIT["OK"]}


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]

    if ctx.get("sub") == "adopt":
        if flags.get("from-assets") is not None:
            raise usage("session adopt 不支持 --from-assets", code="usage.bad-value",
                        fix="用 session new --from-assets <dir> 从资产包新建会话；adopt 只规整已有目录")
        if flags.get("profile") is not None:
            raise usage("session adopt 不支持 --profile", code="usage.bad-value",
                        fix="adopt 只规整已有目录、不改配置；新任务用 aatpy session new --profile batch-smoke，"
                            "或导入后手改 .aat/config.json")
        return _adopt(root, flags)

    if ctx.get("sub") != "new":
        raise usage(f"未知 session 子命令：{ctx.get('sub') or '(缺)'}", code="usage.session-subcommand",
                    fix="只有 new / adopt：aatpy session new --name <任务>（或 session adopt 规整已有目录）")

    from_assets_flag = flags.get("from-assets")
    profile = _profile_flag(flags)   # 先校验（在 mkdir / 读资产之前）；非法值一律 usage.bad-value
    if from_assets_flag is not None:
        if profile is not None:
            raise usage("--profile 不能与 --from-assets 同时使用", code="usage.bad-value",
                        fix="资产自带 .aat/config.json（含 runner.options）；先导入再手改 config，"
                            "或在源会话用 --profile 建会话后重新导出资产")
        return _run_from_assets(ctx)
    raw_name = flags.get("name")
    if not isinstance(raw_name, str):
        raise usage("缺 --name <任务>", code="usage.name-required",
                    fix="aatpy session new --name 订单冒烟")
    name = sanitize(raw_name)
    if not name:
        raise usage(f"任务名不能为空：{raw_name!r}", code="usage.name-invalid",
                    fix="给一个人能看懂的任务名，比如：订单冒烟")

    raw_dir = flags.get("dir")
    if raw_dir is not None and not isinstance(raw_dir, str):
        raise usage("--dir 需要一个目录路径", code="usage.dir-not-directory",
                    fix="aatpy session new --name 订单冒烟 --dir ./sessions")
    base_url = _base_url_flag(flags)   # 先校验（在 mkdir 之前，失败不留空目录）
    if raw_dir:
        dir_path = Path(raw_dir).expanduser()
        # 相对 --dir 按 root（即 --cwd）解析，不按进程 cwd：--cwd 换了目录时语义才一致
        sessions_root = (root / dir_path if not dir_path.is_absolute() else dir_path).resolve()
    else:
        sessions_root = (root / "sessions").resolve()
    if sessions_root.exists() and not sessions_root.is_dir():
        raise usage(f"--dir 不是目录：{sessions_root}", code="usage.dir-not-directory",
                    fix="换一个目录，或先删掉同名的文件")
    sessions_root.mkdir(parents=True, exist_ok=True)

    now = _now(ctx)
    session_id = f"{now.strftime('%Y%m%d-%H%M%S')}-{name}"
    target = sessions_root / session_id
    try:
        target.mkdir(exist_ok=False)
    except FileExistsError:
        raise content(f"会话目录已存在：{target}", code="content.session-exists",
                      fix="同一秒同名会冲突：换一个任务名，或等一秒再试（现有会话不会被覆盖）")

    written = write_scaffold(target, with_example=False, base_url=base_url, profile=profile)
    # session.json 最后写：模板全齐才把目录标记成会话目录
    payload = {"schemaVersion": 1, "sessionId": session_id,
               "createdAt": now.isoformat(timespec="seconds")}
    marker = target / ".aat" / "session.json"
    tmp = marker.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, marker)
    written.append(".aat/session.json")

    relative = _rel(root, target)
    data = {"sessionId": session_id, "path": str(target), "relativePath": relative,
            "name": name, "renamedFrom": raw_name if raw_name != name else None,
            "sessionsRoot": str(sessions_root), "written": written}
    if profile is not None:
        data["profile"] = profile
    return {"data": data, "exitCode": EXIT["OK"]}


def _run_from_assets(ctx) -> dict:
    """session new --from-assets：先完整校验资产 → 名称/目录/目标 → scaffold+overlay → session.json 最后写。"""
    import shutil
    from aatpy.core.assets import asset_overlay, inspect_asset, _display_path, _validate_asset_dir_input
    root = Path(ctx["root"])
    flags = ctx["flags"]
    raw = flags.get("from-assets")
    if isinstance(raw, bool) or not isinstance(raw, str) or not raw.strip():
        raise usage("--from-assets 需要一个资产目录路径", code="usage.bad-value",
                    fix="aatpy session new --from-assets order.assets（省略 --name；不用 --base-url）")
    if "base-url" in flags:
        raise usage("--base-url 不能与 --from-assets 同时使用", code="usage.bad-value",
                    fix="baseUrl 从资产 .aat/config.json 来；要改请导入后改 .aat/config.json")
    # 1) 资产完整校验（含凭据/digest/anchor/lock/scope）；失败不建目录
    asset_dir = _validate_asset_dir_input(root, raw, "--from-assets")
    rec = inspect_asset(root, asset_dir)
    # 2) 名称：给则 sanitize；缺省从资产目录名去 .assets；空 → from-assets
    raw_name = flags.get("name")
    if raw_name is None:
        base = asset_dir.name
        if base.endswith(".assets"):
            base = base[:-len(".assets")]
        name = sanitize(base) or "from-assets"
    else:
        if isinstance(raw_name, bool) or not isinstance(raw_name, str):
            raise usage("--name 需要一个任务名", code="usage.name-required",
                        fix="省略 --name 从资产目录名派生；或写 --name 订单冒烟")
        name = sanitize(raw_name)
        if not name:
            raise usage(f"任务名不能为空：{raw_name!r}", code="usage.name-invalid",
                        fix="给一个人能看懂的任务名，比如：订单冒烟")
    # 3) --dir / 目标校验（既有规则）
    raw_dir = flags.get("dir")
    if raw_dir is not None and (isinstance(raw_dir, bool) or not isinstance(raw_dir, str) or not raw_dir.strip()):
        raise usage("--dir 需要一个目录路径", code="usage.dir-not-directory",
                    fix="aatpy session new --from-assets order.assets --dir ./sessions")
    if raw_dir:
        dir_path = Path(raw_dir).expanduser()
        sessions_root = (root / dir_path if not dir_path.is_absolute() else dir_path).resolve()
    else:
        sessions_root = (root / "sessions").resolve()
    if sessions_root.exists() and not sessions_root.is_dir():
        # B3：错误只用相对路径/基名（不打印绝对 home）
        raise usage(f"--dir 不是目录：{_display_path(root, sessions_root)}", code="usage.dir-not-directory",
                    fix="换一个目录，或先删掉同名的文件")
    now = _now(ctx)
    session_id = f"{now.strftime('%Y%m%d-%H%M%S')}-{name}"
    target = sessions_root / session_id
    imported_at = now.isoformat(timespec="seconds")
    # B2：目标/--dir 与资产目录重叠 → 在 mkdir 之前拒绝（不在资产目录内建会话/污染资产）
    asset_r, sess_r, target_r = asset_dir.resolve(), sessions_root.resolve(), target.resolve()
    if sess_r == asset_r or asset_r in sess_r.parents or target_r == asset_r or asset_r in target_r.parents:
        raise content(f"--dir/目标与资产目录重叠，不能在资产目录内创建会话：{_display_path(root, sessions_root)}",
                      code="content.asset-target-invalid",
                      fix="换一个资产目录之外的 --dir（如 ./sessions）；资产目录必须保持不变")
    sessions_root.mkdir(parents=True, exist_ok=True)
    try:
        target.mkdir(exist_ok=False)
    except FileExistsError:
        raise content(f"会话目录已存在：{_display_path(root, target)}", code="content.session-exists",
                      fix="同一秒同名会冲突：换一个任务名，或等一秒再试（现有会话不会被覆盖）")
    try:
        written = write_scaffold(target, with_example=False, base_url=None)
        overlay, assets_meta, rel_display = asset_overlay(rec, root, asset_dir, imported_at)
        for rel, data in sorted(overlay.items()):
            dest = target / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            if rel not in written:
                written.append(rel)
        payload = {"schemaVersion": 1, "sessionId": session_id,
                   "createdAt": now.isoformat(timespec="seconds"),
                   "assetSource": {"assetDir": rel_display, "assetDigest": rec["meta"]["assetDigest"],
                                   "importedAt": imported_at,
                                   "pages": [p["page"] for p in rec["pages"]]}}
        marker = target / ".aat" / "session.json"
        tmp = marker.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, marker)
        written.append(".aat/session.json")
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise
    relative = _rel(root, target)
    data = {"sessionId": session_id, "path": str(target), "relativePath": relative,
            "name": name, "renamedFrom": raw_name if (isinstance(raw_name, str) and raw_name != name) else None,
            "sessionsRoot": str(sessions_root), "written": written,
            "assetInfo": {"assetDigest": rec["meta"]["assetDigest"],
                          "pages": [p["page"] for p in rec["pages"]],
                          "files": sorted(overlay)}}
    return {"data": data, "exitCode": EXIT["OK"]}


def render(d):
    if d.get("adopted") is not None:
        if not d.get("adopted"):
            return f"已经是会话目录：{d['path']}"
        return (f"已规整为会话目录：{d['path']}\n"
                f"  会话标记：.aat/session.json（sessionId={d['sessionId']}）\n"
                f"接下来：cd \"{d['path']}\" && aatpy doctor")
    lines = []
    if d.get("renamedFrom"):
        lines.append(f"任务名已规范化：{d['renamedFrom']} → {d['name']}")
    lines += [f"已创建会话：{d['relativePath']}",
              f"  会话标记：.aat/session.json（sessionId={d['sessionId']}）"]
    if d.get("assetInfo"):
        ai = d["assetInfo"]
        lines.append(f"  资产：{ai['assetDigest']}（{len(ai['pages'])} 页 / {len(ai['files'])} 文件）")
    if d.get("profile"):
        lines.append(f"已套用 profile：{d['profile']}（runner.options.tracing=off、workers=1）")
    lines += ["", f"接下来：cd \"{d['relativePath']}\" && aatpy doctor"]
    if d.get("assetInfo"):
        lines.append("提示：资产不含登录态；如目标站点需要登录，先按既有流程 aatpy login（再 recon/gen/run）。")
    return "\n".join(lines)
