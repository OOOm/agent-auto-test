"""命令分发：只做解析、调用、审计收口、退出码收口。"""
import json
import sys
import time

from aatpy.cli.args import allowed_flags, parse, unknown_flags
from aatpy.cli.registry import COMMANDS, implemented, load
from aatpy.core.audit import create_logger
from aatpy.core.config import load_config
from aatpy.core.errors import AatError, EXIT
from aatpy.core.paths import project_root
from aatpy.core.redact import redact_text


SUMMARY = {
    "version": "打印版本与已实现命令",
    "doctor": "环境自检",
    "ingest": "解析 Excel/Word 用例与手册",
    "plan": "plan lint / plan lock",
    "gen": "由 plan + facts 生成 pytest 用例",
    "verify": "检查生成物与规范",
    "run": "执行用例并归一结果",
    "do": "探索动作：不写 plan，直接操作并留证据",
    "login": "人工登录一次，保存登录态（之后无头自动跑）",
    "smoke": "页面清单冒烟（清单 → 生成 → 跑 → 报告）",
    "report": "渲染报告 + 交付闸门（--html / --check）",
    "status": "当前进度 + 下一步 + 跑偏警告",
    "pipeline": "一条命令跑完 gen → verify → run → report",
    "triage": "失败归因：规则初判 + apply",
    "decide": "落一条决策（唯一写入口）",
    "recon": "探查页面，产出锚点事实卡",
    "assets": "用例资产目录：导出/导入/校验（不含登录态/运行产物）",
    "log": "查审计日志（list / show / decisions）",
    "replay": "回放某次运行的 trace",
    "init": "初始化测试工程",
    "session": "新建会话目录（多会话并行）",
    "install": "装到 skills 目录",
}


def help_text() -> str:
    rows = [(n, SUMMARY.get(n, "")) for n in implemented()]
    width = max((len(n) for n, _ in rows), default=8)
    body = "\n".join(f"  {n.ljust(width)}  {d}" for n, d in rows)
    return f"""aatpy —— agent-auto-test 的 Python 版

用法：python -m aatpy <command> [options]

{body}

全局参数：--json  --cwd <dir>  --no-log  --help
退出码：0 成功 / 1 内容不达标 / 2 用法错误 / 3 环境不满足 / 4 需人工介入"""


def _elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def _safe_output(text: str) -> str:
    """所有 CLI 输出（成功/失败、text/--json、stdout/stderr）的统一兜底脱敏。

    只脱 URL 里的 userinfo 与凭据 query 参数（业务字段/非凭据参数不动）；已知凭据值
    （密码/验证码/账号/auth-state 值）由各命令在写 audit/构造错误时清洗。
    """
    return redact_text(text)


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    parsed = parse(argv)
    command, flags = parsed["command"], parsed["flags"]
    if not command:
        print(help_text())
        return EXIT["OK"] if flags.get("help") else EXIT["USAGE"]

    root = project_root(flags.get("cwd"))
    logger = None
    started = time.perf_counter()
    try:
        if command not in COMMANDS:
            raise AatError("usage.unknown-command", f"未知命令：{command}", fix=f"可用：{', '.join(implemented())}")
        mod = load(command)
        if flags.get("help"):
            meta = getattr(mod, "meta", {}) or {}
            print(f"{meta.get('name', command)} —— {meta.get('summary', '')}")
            print(f"用法：{meta.get('usage', command)}")
            print("参数：" + " ".join(f"--{k}" for k in allowed_flags(command)))
            return EXIT["OK"]
        # 未知参数一律拦下：静默忽略等于骗用户（`run --case CASE-02` 会跑全量）
        unknown = unknown_flags(command, flags)
        if unknown:
            names = "、".join(k if k.startswith("-") else f"--{k}" for k in unknown)
            raise AatError("usage.unknown-flag", f"未知参数：{names}",
                           fix=f"aatpy {command} 只接受："
                               + " ".join(f"--{k}" for k in allowed_flags(command))
                               + "（不认识的参数不再静默忽略）")
        ctx = {"flags": flags, "sub": parsed["sub"], "positional": parsed["positional"],
               "root": root, "command": command}

        # 与 Node 版一致：命令成功解析后才建日志；--no-log 时完全不碰 .aat/logs/
        if not flags.get("no-log"):
            config = load_config(root)
            redact = bool((config.get("guards") or {}).get("redactLogs"))
            # v0.9.11 R8：fingerprint.runner 写真实执行器（以前写死 "pytest"）
            runner_kind = str((config.get("runner") or {}).get("kind") or "playwright-node")
            logger = create_logger(root, command, argv, redact=redact, runner=runner_kind)
            ctx["log"] = logger

        result = mod.run(ctx)
        data, code = result.get("data"), result.get("exitCode", EXIT["OK"])
        # 先输出再收口：render/print 抛异常会走下面 except，那个分支才写 command.end。
        # 反过来的话一个 run 会落两条 command.end（seq 不连续，日志规则要求一条）。
        if flags.get("json"):
            print(_safe_output(json.dumps(data, ensure_ascii=False)))
        elif data is not None:
            rendered = mod.render(data) if hasattr(mod, "render") else json.dumps(data, ensure_ascii=False, indent=2)
            print(_safe_output(rendered))
        if logger:
            logger.end(code, {"durationMs": _elapsed_ms(started)})
        return code
    except AatError as e:
        if logger:
            logger.end(e.exit_code, {"durationMs": _elapsed_ms(started), "error": e.code})
        message, fix = _safe_output(e.message), _safe_output(e.fix)
        print(f"{e.code}: {message}", file=sys.stderr)
        if fix:
            print(f"修复：{fix}", file=sys.stderr)
        if flags.get("json"):
            # exitCode 也写进 stdout：PowerShell 等外壳可能把进程退出码吞成 0（0.9.6 实测），
            # 调用方可以从 JSON 里拿到真实退出码，不必只靠解析 code。
            print(json.dumps({"error": {"code": e.code, "message": message, "fix": fix},
                              "exitCode": e.exit_code}, ensure_ascii=False))
        return e.exit_code
    except Exception as e:  # 意料外：按 internal.unexpected 收口，不让 traceback 裸奔
        import os
        import traceback
        if os.environ.get("AATPY_TRACEBACK"):
            traceback.print_exc()
        code, msg = "internal.unexpected", _safe_output(f"{type(e).__name__}: {e}")
        if logger:
            logger.end(EXIT["CONTENT"], {"durationMs": _elapsed_ms(started), "error": code})
        print(f"{code}: {msg}", file=sys.stderr)
        print("修复：这是 bug，请附上 .aat/logs/ 下的日志提 issue", file=sys.stderr)
        if flags.get("json"):
            print(json.dumps({"error": {"code": code, "message": msg, "fix": ""},
                              "exitCode": EXIT["CONTENT"]}, ensure_ascii=False))
        return EXIT["CONTENT"]
