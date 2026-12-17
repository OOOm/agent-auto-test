"""assets —— 用例资产目录：export / import / verify（第 22 命令，MVP）。"""
from pathlib import Path

from aatpy.core.assets import export_asset, import_asset, verify_asset
from aatpy.core.errors import EXIT, usage

meta = {"name": "assets", "summary": "用例资产目录：导出/导入/校验（白名单；不含登录态/运行产物）",
        "usage": "aatpy assets (export --to <dir> | import --from <dir> [--into <dir>] | verify --from <dir>) [--json]"}

_SUBS = ("export", "import", "verify")
_SUB_FLAGS = {
    "export": frozenset({"to"}),
    "import": frozenset({"from", "into"}),
    "verify": frozenset({"from"}),
}


def _path_value(flags: dict, name: str, *, required: bool) -> str | None:
    if name not in flags:
        if required:
            raise usage(f"缺 --{name} <dir>", code="usage.missing-arg",
                        fix=_usage(sub=None, flag=name))
        return None
    value = flags.get(name)
    if isinstance(value, bool) or not isinstance(value, str) or not value.strip():
        raise usage(f"--{name} 需要一个目录路径", code="usage.bad-value",
                    fix=f"例：--{name} order.assets（空值/纯空白/bool 不接受）")
    return value


def _usage(sub=None, flag=None) -> str:
    if sub == "export":
        return "aatpy assets export --to <dir> [--json]"
    if sub == "import":
        return "aatpy assets import --from <dir> [--into <dir>] [--json]"
    if sub == "verify":
        return "aatpy assets verify --from <dir> [--json]"
    return "aatpy assets export --to <dir> | assets import --from <dir> [--into <dir>] | assets verify --from <dir>"


def _check_flags(flags: dict, sub: str) -> None:
    allowed = _SUB_FLAGS[sub]
    extra = sorted(k for k in flags if k in ("to", "from", "into") and k not in allowed)
    if extra:
        raise usage(f"assets {sub} 不接受参数：{'、'.join('--' + k for k in extra)}",
                    code="usage.bad-value", fix=_usage(sub=sub))


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    positional = ctx.get("positional") or []
    sub = ctx.get("sub")
    if not sub:
        raise usage("assets 缺子命令", code="usage.missing-arg",
                    fix="aatpy assets export --to <dir> / import --from <dir> / verify --from <dir>")
    if sub not in _SUBS:
        raise usage(f"未知 assets 子命令：{sub}", code="usage.unknown-subcommand",
                    fix="只有 export / import / verify（不做 plan export/import/verify 双入口）")
    if len(positional) > 2:
        raise usage(f"assets 不接受位置参数：{' '.join(str(x) for x in positional[2:])}",
                    code="usage.bad-value", fix=_usage(sub=sub))
    _check_flags(flags, sub)
    if sub == "export":
        to = _path_value(flags, "to", required=True)
        data = export_asset(root, to, now=ctx.get("now"))
        return {"data": data, "exitCode": EXIT["OK"]}
    if sub == "import":
        from_ = _path_value(flags, "from", required=True)
        into = _path_value(flags, "into", required=False)
        data = import_asset(root, from_, into, now=ctx.get("now"))
        return {"data": data, "exitCode": EXIT["OK"]}
    from_ = _path_value(flags, "from", required=True)
    data = verify_asset(root, from_)
    return {"data": data, "exitCode": EXIT["OK"]}


def render(d):
    if d.get("ok") is True:
        lines = [f"资产校验通过：{d['assetDir']}（digest {d['assetDigest']}；"
                 f"{len(d['files'])} 文件 / {len(d['pages'])} 页 / {len(d['sources'])} 来源）",
                 "说明：仅自洽校验——校验资产包内 digest / 锚点摘要 / lock / sources 记录彼此一致；"
                 "不对比线上页面、不读取源 Excel、不检测过期（freshness: not-checked）。"]
    elif "assetDir" in d and "into" not in d:
        lines = [f"资产已导出：{d['assetDir']}",
                 f"  digest：{d['assetDigest']}（{d['digestAlgorithm']}）",
                 f"  文件：{len(d['files'])} 个；页面：{len(d['pages'])}；来源：{len(d['sources'])}",
                 f"  锁：{d['lock']['hash']}（lockedAt {d['lock']['lockedAt']}，cases {d['lock']['cases']}）"]
    else:
        lines = [f"资产已导入：{d['into']}（digest {d['assetDigest']}；建议 aatpy gen / aatpy run）",
                 f"  文件：{len(d['files'])} 个；页面：{len(d['pages'])}；来源：{len(d['sources'])}；"
                 f"importedAt {d['importedAt']}"]
    if d.get("warnings"):
        lines.append("  警告：" + "、".join(d["warnings"]))
    return "\n".join(lines)
