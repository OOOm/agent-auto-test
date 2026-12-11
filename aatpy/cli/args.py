"""极简参数解析：`aatpy <command> [sub] [--flag] [--key value]`。"""
BOOL = {"json", "check", "smoke", "apply", "force", "dry-run", "help", "html", "list", "print",
        "no-log", "probe", "follow", "resume"}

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
        else:
            positional.append(a)
        i += 1
    return {
        "command": positional[0] if positional else None,
        "sub": positional[1] if len(positional) > 1 else None,
        "positional": positional,
        "flags": flags,
    }
