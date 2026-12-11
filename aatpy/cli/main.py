"""命令分发：只做解析、调用、退出码收口。"""
import json
import sys

from aatpy.cli.args import parse
from aatpy.cli.registry import COMMANDS, implemented, load
from aatpy.core.errors import AatError, EXIT
from aatpy.core.paths import project_root


SUMMARY = {
    "version": "打印版本与已实现命令",
    "doctor": "环境自检",
    "plan": "plan lint / plan lock",
    "gen": "由 plan + facts 生成 pytest 用例",
    "verify": "检查生成物与规范",
    "run": "执行用例并归一结果",
    "report": "渲染报告 + 交付闸门（--html / --check）",
}


def help_text() -> str:
    rows = [(n, SUMMARY.get(n, "")) for n in implemented()]
    width = max((len(n) for n, _ in rows), default=8)
    body = "\n".join(f"  {n.ljust(width)}  {d}" for n, d in rows)
    return f"""aatpy —— agent-auto-test 的 Python 版

用法：python -m aatpy <command> [options]

{body}

全局参数：--json  --cwd <dir>  --help
退出码：0 成功 / 1 内容不达标 / 2 用法错误 / 3 环境不满足 / 4 需人工介入"""


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    parsed = parse(argv)
    command, flags = parsed["command"], parsed["flags"]
    if not command:
        print(help_text())
        return EXIT["OK"] if flags.get("help") else EXIT["USAGE"]

    root = project_root(flags.get("cwd"))
    try:
        if command not in COMMANDS:
            raise AatError("usage.unknown-command", f"未知命令：{command}", fix=f"可用：{', '.join(implemented())}")
        mod = load(command)
        ctx = {"flags": flags, "sub": parsed["sub"], "root": root, "command": command}
        result = mod.run(ctx)
        data, code = result.get("data"), result.get("exitCode", EXIT["OK"])
        if flags.get("json"):
            print(json.dumps(data, ensure_ascii=False))
        elif data is not None:
            print(mod.render(data) if hasattr(mod, "render") else json.dumps(data, ensure_ascii=False, indent=2))
        return code
    except AatError as e:
        print(f"{e.code}: {e.message}", file=sys.stderr)
        if e.fix:
            print(f"修复：{e.fix}", file=sys.stderr)
        if flags.get("json"):
            print(json.dumps({"error": {"code": e.code, "message": e.message, "fix": e.fix}}, ensure_ascii=False))
        return e.exit_code
    except Exception as e:  # 意料外：按 internal.unexpected 收口，不让 traceback 裸奔
        code, msg = "internal.unexpected", f"{type(e).__name__}: {e}"
        print(f"{code}: {msg}", file=sys.stderr)
        print("修复：这是 bug，请附上 .aat/logs/ 下的日志提 issue", file=sys.stderr)
        if flags.get("json"):
            print(json.dumps({"error": {"code": code, "message": msg, "fix": ""}}, ensure_ascii=False))
        return EXIT["CONTENT"]
