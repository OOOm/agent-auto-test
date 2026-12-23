"""极简参数解析：`aatpy <command> [sub] [--flag] [--key value]`。"""
BOOL = {"json", "check", "smoke", "apply", "force", "dry-run", "help", "html", "list", "print",
        "no-log", "probe", "follow", "resume", "with-venv", "headed", "no-ask",
        "password-stdin", "save-only", "all"}

# 全局参数：任何命令都接受
GLOBAL_FLAGS = frozenset({"json", "cwd", "no-log", "help"})

# 每个命令自己的参数白名单：不在表里的 `--x` 一律 usage.unknown-flag。
# 参数必须真的实现或明确移除；"声明了但静默忽略"比报错更伤人
# （`run --case CASE-02` 会让用户以为只跑了这一条）。
COMMAND_FLAGS = {
    "version": frozenset(),
    "doctor": frozenset(),
    "ingest": frozenset({"source", "out", "probe", "sheet"}),
    "plan": frozenset(),
    "gen": frozenset({"force", "dry-run"}),
    "verify": frozenset(),
    "run": frozenset({"smoke", "run", "driver", "headed", "no-ask", "workers", "trace", "timeout"}),
    "triage": frozenset({"run", "apply"}),
    "decide": frozenset({"kind", "file", "run"}),
    "report": frozenset({"run", "check", "html", "xlsx", "standalone", "compare"}),
    "pipeline": frozenset({"smoke", "check"}),
    "install": frozenset({"to", "name", "force", "dsh", "codebuddy", "with-venv"}),
    "init": frozenset({"dir", "force", "base-url", "profile"}),
    "session": frozenset({"name", "dir", "base-url", "from-assets", "profile"}),
    "replay": frozenset({"run", "case", "list", "print"}),
    "log": frozenset({"run", "kind", "session"}),
    "login": frozenset({"url", "save", "session", "timeout", "captcha-selector",
                        "captcha-input", "submit", "captcha", "user-selector",
                        "password-selector", "user", "password",
                        "password-env", "password-stdin", "save-only"}),
    "status": frozenset(),
    "do": frozenset({"session", "headed", "url", "timeout", "all", "selector", "nth"}),
    "smoke": frozenset({"pages", "from-facts", "name", "smoke", "headed"}),
    "recon": frozenset({"url", "name", "headed", "driver", "auth-state", "session",
                        "from-pages", "only-text"}),
    "assets": frozenset({"to", "from", "into"}),
}


def parse(argv):
    flags, positional = {}, []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "-V"):
            flags["help"] = True
        elif a.startswith("--"):
            name = a[2:]
            if "=" in name:
                name, val = name.split("=", 1)
                flags[name] = val
            elif name in BOOL:
                flags[name] = True
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                flags[name] = argv[i + 1]
                i += 1
            else:
                flags[name] = True
        elif a.startswith("-") and a != "-":
            # 未知短参数：也报 usage.unknown-flag，不当位置参数静默吞掉
            flags[a] = True
        else:
            positional.append(a)
        i += 1
    return {
        "command": positional[0] if positional else None,
        "sub": positional[1] if len(positional) > 1 else None,
        "positional": positional,
        "flags": flags,
    }


def unknown_flags(command: str, flags: dict) -> list[str]:
    """该命令不认识的参数名（保持原样，短参数带 `-`，长参数不带 `--`）。"""
    allowed = GLOBAL_FLAGS | COMMAND_FLAGS.get(command, frozenset())
    return sorted(k for k in flags if k not in allowed)


def allowed_flags(command: str) -> list[str]:
    """帮助/报错里展示的可用参数（去掉 help，--help 单独看）。"""
    return sorted((GLOBAL_FLAGS | COMMAND_FLAGS.get(command, frozenset())) - {"help"})
