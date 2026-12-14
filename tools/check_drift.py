"""漂移检查：代码是唯一事实源，契约文档 / README / 内嵌 SKILL 必须与代码一致。

由 `tools/check_docs.py` 调用（CI 既有 `offline checks` 步骤自动成为漂移门禁），也可单独运行：

    python3 tools/check_drift.py [--root <dir>] [--json]

`--root` 用来对文档副本做变异演示（SKILL 仍取代码里的 `SKILL_MD`，可用 `skill_md=` 覆盖）。

事实源：
- 命令集合：`aatpy.cli.registry.implemented()`
- 参数：`aatpy.cli.args.COMMAND_FLAGS` / `GLOBAL_FLAGS` / `BOOL`
- 断言/动作词表：`aatpy.core.vocab.ASSERTS` / `ACTIONS` / `CUSTOM_LANGUAGES`
- 审计事件：`aatpy.core.audit.EVENTS`
- 版本：`aatpy.__version__`
- 内嵌技能说明：`aatpy.cli.commands.install.SKILL_MD`
- 测试数 / 测试文件数：由 `tools/check_docs.py` 对账（本模块不重复跑测试）
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# docs/02 的 `## <命令>` 章节必须包含的关键 token（T2 变异会逐项删掉验证）
SECTION_TOKENS = {
    "do": ["attach", "close", "dialog", "dialog-dismiss", "dialog-accept", "browserSessionId"],
    "login": ["--password-env", "--password-stdin", "--save-only", "question.json"],
    "recon": ["--session", "browserSessionId"],
    "log": ["--session", "browserSessionId"],
    "doctor": ["runner.kind", "browser.driver", "playwright-node", "pytest"],
    "ingest": ["单个文件", "unmappedValues"],
    "smoke": ["--pages", "--from-facts"],
    "status": ["--json"],
}

# SKILL_MD 必须逐字包含的 token
SKILL_TOKENS = [
    "--password-env", "--password-stdin", "--save-only", "do attach", "do close", "do dialog",
    "dialog-dismiss", "dialog-accept", "browserSessionId", "browser.action", "browser.session",
    "human.intervention", "PYTHONUTF8", "GBK", "runner.kind", "browser.cliSession",
    "browser.driver", "language", "needsHumanReview", "unmappedValues", "question.json",
    "contains", "notContains",
]

# docs/03 与 SKILL 都要有的断言契约词
VOCAB_TOKENS = ("language", "js", "python", "contains", "notContains")
DOC03_EXTRA_TOKENS = ("unmappedValues", "setup", "browserSessionId")
DOC04_TOKENS = ("browserSessionId", "browserSession", "browser.session", "browser.action",
                "human.intervention")

_BACKTICK = re.compile(r"`([^`]+)`")
_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")
_FLAG = re.compile(r"--([a-z][a-z0-9-]*)")


def _facts(skill_md: str | None = None) -> dict:
    import aatpy
    from aatpy.cli.args import BOOL, COMMAND_FLAGS, GLOBAL_FLAGS, allowed_flags
    from aatpy.cli.commands.install import SKILL_MD
    from aatpy.cli.registry import implemented
    from aatpy.core.audit import EVENTS
    from aatpy.core.vocab import ACTIONS, ASSERTS
    commands = implemented()
    active_bool = set(BOOL) & (set().union(*COMMAND_FLAGS.values()) | set(GLOBAL_FLAGS))
    return {
        "version": aatpy.__version__,
        "commands": commands,
        "allowed_flags": allowed_flags,
        "global_flags": set(GLOBAL_FLAGS),
        "active_bool": active_bool,
        "asserts": list(ASSERTS),
        "actions": list(ACTIONS),
        "events": list(EVENTS),
        "skill_md": SKILL_MD if skill_md is None else skill_md,
    }


def _cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _tables(text: str) -> list[dict]:
    """解析 markdown 表格：返回 [{header, rows, start, end}]（start/end 是字符偏移）。"""
    lines = text.splitlines(keepends=True)
    offsets = []
    pos = 0
    for line in lines:
        offsets.append(pos)
        pos += len(line)
    out = []
    i = 0
    while i < len(lines) - 1:
        if "|" in lines[i] and _SEP.match(lines[i + 1]):
            header = _cells(lines[i])
            rows = []
            j = i + 2
            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                rows.append(_cells(lines[j]))
                j += 1
            start = offsets[i]
            end = offsets[j] if j < len(lines) else len(text)
            out.append({"header": header, "rows": rows, "start": start, "end": end})
            i = j
        else:
            i += 1
    return out


def _section_find(text: str, pattern: str):
    """按正则找标题行（`## ...`），返回 (match, 正文)；找不到 → (None, None)。"""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(pattern, line.strip())
        if m:
            body = []
            for nxt in lines[i + 1:]:
                if re.match(r"^#{1,2}\s", nxt):
                    break
                body.append(nxt)
            return m, "\n".join(body)
    return None, None


def _backticks(text: str) -> list[str]:
    return [t.strip() for t in _BACKTICK.findall(text or "") if t.strip()]


def _first_col_names(table: dict) -> list[str]:
    """表体第一列里的反引号 token（命令名/断言名/事件名）。"""
    out = []
    for row in table["rows"]:
        if not row:
            continue
        tokens = _backticks(row[0])
        if tokens:
            out += tokens
        else:
            cell = row[0].strip()
            if cell and cell not in ("（无）", "-", "—"):
                out += [t for t in re.split(r"[\s,，、/]+", cell) if t]
    return out


def _has_token(text: str, token: str) -> bool:
    """短字母 token（js/python）按词边界找，避免被 json 之类误命中。"""
    if re.fullmatch(r"[A-Za-z]{2,6}", token):
        return re.search(rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])", text) is not None
    return token in text


def _marker_block(text: str, name: str) -> str | None:
    start, end = f"<!-- AATPY:{name} -->", f"<!-- /AATPY:{name} -->"
    i, j = text.find(start), text.find(end)
    if i < 0 or j < 0 or j <= i:
        return None
    return text[i + len(start):j]


def _compare(label: str, got, want, what: str, add) -> None:
    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    if missing:
        add(label, f"{what}缺少：{'、'.join(missing)}")
    if extra:
        add(label, f"{what}多出（代码里没有）：{'、'.join(extra)}")


def check(root: Path = ROOT, skill_md: str | None = None) -> tuple[dict, list[dict]]:
    """返回 (counts, errors)；errors 形状与 check_docs 一致：{"file", "msg"}。"""
    root = Path(root)
    facts = _facts(skill_md)
    commands = facts["commands"]
    n_cmd = len(commands)
    errors: list[dict] = []
    counts = {
        "commands": n_cmd,
        "flags": sum(len(set(facts["allowed_flags"](c)) - facts["global_flags"]) for c in commands),
        "asserts": len(facts["asserts"]),
        "actions": len(facts["actions"]),
        "events": len(facts["events"]),
        "sections": n_cmd,
        "skill": 1,
    }

    def add(file: str, msg: str) -> None:
        errors.append({"file": file, "msg": msg})

    def read(rel: str) -> str | None:
        path = root / rel
        if not path.is_file():
            add(rel, "文件不存在（漂移检查需要它）")
            return None
        return path.read_text(encoding="utf-8")

    # ---------------- docs/02：命令清单、参数白名单、布尔集、命令章节
    d02 = read("docs/02-CLI-CONTRACT.md")
    if d02 is not None:
        label = "docs/02-CLI-CONTRACT.md"
        m, body = _section_find(d02, r"^##\s+命令清单（(\d+)\s*个）\s*$")
        if m is None:
            add(label, "缺少 `## 命令清单（N 个）` 标题")
        else:
            if int(m.group(1)) != n_cmd:
                add(label, f"命令清单标题写 {m.group(1)} 个，实现是 {n_cmd} 个")
            tables = _tables(body)
            if not tables:
                add(label, "命令清单章节没有表格")
            else:
                _compare(label, _first_col_names(tables[0]), commands, "命令清单表", add)

        marker = d02.find("**参数白名单**")
        if marker < 0:
            add(label, "缺少 `**参数白名单**` 说明")
        else:
            tail = d02[marker:]
            tables = _tables(tail)
            if not tables:
                add(label, "参数白名单表缺失")
            else:
                table = tables[0]
                intro = tail[:table["start"]]
                intro_flags = set(_FLAG.findall(intro))
                missing_global = sorted(facts["global_flags"] - intro_flags)
                if missing_global:
                    add(label, f"参数白名单说明必须列出全部全局参数，缺：{' '.join('--' + f for f in missing_global)}")
                covered: dict[str, set] = {}
                for row in table["rows"]:
                    if not row:
                        continue
                    cmds = _backticks(row[0]) or [t for t in re.split(r"[\s,，、/]+", row[0]) if t]
                    flags = set(_FLAG.findall(" ".join(row[1:])))
                    for cmd in cmds:
                        if cmd not in commands:
                            add(label, f"参数白名单表出现未知命令：{cmd}")
                            continue
                        if cmd in covered:
                            add(label, f"命令 {cmd} 在参数白名单表出现多次")
                            continue
                        covered[cmd] = flags
                for cmd in commands:
                    if cmd not in covered:
                        add(label, f"参数白名单表缺少命令：{cmd}")
                        continue
                    want = set(facts["allowed_flags"](cmd)) - facts["global_flags"]
                    got = covered[cmd]
                    missing = sorted(want - got)
                    extra = sorted(got - want)
                    if missing:
                        add(label, f"参数白名单 {cmd} 缺少：{' '.join('--' + f for f in missing)}")
                    if extra:
                        add(label, f"参数白名单 {cmd} 多出：{' '.join('--' + f for f in extra)}")

        bool_line = next((line for line in d02.splitlines() if "布尔 flag 集合" in line), None)
        if bool_line is None:
            add(label, "缺少「布尔 flag 集合」说明行")
        else:
            doc_bool = {t for t in _backticks(bool_line) if re.fullmatch(r"[a-z][a-z0-9-]*", t)}
            if doc_bool != facts["active_bool"]:
                add(label, "布尔 flag 集合与 args.BOOL 活跃集不一致："
                           f"文档 {sorted(doc_bool)}，代码 {sorted(facts['active_bool'])}")

        for cmd in commands:
            m, body = _section_find(d02, rf"^##\s+{re.escape(cmd)}\s*$")
            if m is None:
                add(label, f"缺少 `## {cmd}` 章节")
                continue
            for flag in sorted(set(facts["allowed_flags"](cmd)) - facts["global_flags"]):
                if f"--{flag}" not in body:
                    add(label, f"`## {cmd}` 章节没有说明参数 --{flag}")
        for cmd, tokens in SECTION_TOKENS.items():
            m, body = _section_find(d02, rf"^##\s+{re.escape(cmd)}\s*$")
            if m is None:
                continue        # 缺章节已报
            for tok in tokens:
                if tok not in body:
                    add(label, f"`## {cmd}` 章节缺少关键说明：{tok}")

    # ---------------- README：命令一览
    readme = read("README.md")
    if readme is not None:
        label = "README.md"
        m, body = _section_find(readme, r"^##\s+命令一览（(\d+)\s*个）\s*$")
        if m is None:
            add(label, "缺少 `## 命令一览（N 个）` 标题")
        else:
            if int(m.group(1)) != n_cmd:
                add(label, f"命令一览标题写 {m.group(1)} 个，实现是 {n_cmd} 个")
            tables = _tables(body)
            if not tables:
                add(label, "命令一览章节没有表格")
            else:
                _compare(label, _first_col_names(tables[0]), commands, "命令一览表", add)

    # ---------------- SKILL_MD：命令/断言/动作块 + 必需 token
    skill = facts["skill_md"]
    block = _marker_block(skill, "COMMANDS")
    if block is None:
        add("SKILL_MD", "缺少 `<!-- AATPY:COMMANDS -->` 标记块")
    else:
        _compare("SKILL_MD", _backticks(block), commands, "命令块", add)
    for marker, want, what in (("ASSERTS", facts["asserts"], "断言块"),
                               ("ACTIONS", facts["actions"], "动作块")):
        block = _marker_block(skill, marker)
        if block is None:
            add("SKILL_MD", f"缺少 `<!-- AATPY:{marker} -->` 标记块")
        else:
            _compare("SKILL_MD", _backticks(block), want, what, add)
    for tok in SKILL_TOKENS:
        if tok not in skill:
            add("SKILL_MD", f"缺少必需说明：{tok}")

    # ---------------- docs/03：断言表/动作表 + 断言契约词
    d03 = read("docs/03-DATA-MODEL.md")
    if d03 is not None:
        label = "docs/03-DATA-MODEL.md"
        tables = _tables(d03)
        assert_tbl = next((t for t in tables if t["header"] and t["header"][0].strip().lower() == "type"), None)
        if assert_tbl is None:
            add(label, "缺少断言表（表头首列必须是 type）")
        else:
            _compare(label, _first_col_names(assert_tbl), facts["asserts"], "断言表", add)
        action_tbl = next((t for t in tables if t["header"] and t["header"][0].strip().lower() == "action"), None)
        if action_tbl is None:
            add(label, "缺少动作表（表头首列必须是 action）")
        else:
            _compare(label, _first_col_names(action_tbl), facts["actions"], "动作表", add)
        for tok in (*VOCAB_TOKENS, *DOC03_EXTRA_TOKENS):
            if not _has_token(d03, tok):
                add(label, f"缺少契约说明：{tok}")
    for tok in VOCAB_TOKENS:
        if not _has_token(skill, tok):
            add("SKILL_MD", f"缺少断言契约说明：{tok}")

    # ---------------- docs/04：事件表 + 审计契约词
    d04 = read("docs/04-AUDIT-LOG.md")
    if d04 is not None:
        label = "docs/04-AUDIT-LOG.md"
        tables = _tables(d04)
        event_tbl = next((t for t in tables if t["header"] and t["header"][0].strip().lower() == "event"), None)
        if event_tbl is None:
            add(label, "缺少事件表（表头首列必须是 event）")
        else:
            _compare(label, _first_col_names(event_tbl), facts["events"], "事件表", add)
        for tok in DOC04_TOKENS:
            if tok not in d04:
                add(label, f"缺少审计契约说明：{tok}")

    # ---------------- 计数与版本（README + docs/*.md）
    targets: list[tuple[str, Path]] = []
    if (root / "README.md").is_file():
        targets.append(("README.md", root / "README.md"))
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        targets += [(f"docs/{p.name}", p) for p in sorted(docs_dir.glob("*.md"))]
    version = facts["version"]
    patterns = [
        (re.compile(r"(\d+)\s*个命令"), lambda m: int(m.group(1)) == n_cmd,
         f"命令数应为 {n_cmd}"),
        (re.compile(r"COMMANDS 表（(\d+)\s*项）"), lambda m: int(m.group(1)) == n_cmd,
         f"COMMANDS 表应为 {n_cmd} 项"),
        (re.compile(r"命令清单（(\d+)\s*个）"), lambda m: int(m.group(1)) == n_cmd,
         f"命令清单应为 {n_cmd} 个"),
        (re.compile(r"命令一览（(\d+)\s*个）"), lambda m: int(m.group(1)) == n_cmd,
         f"命令一览应为 {n_cmd} 个"),
    ]
    for label, path in targets:
        text = path.read_text(encoding="utf-8")
        for rx, ok, why in patterns:
            for m in rx.finditer(text):
                if not ok(m):
                    add(label, f"「{m.group(0)}」漂移：{why}")
        for m in re.finditer(r"最后核对：v(\d+\.\d+\.\d+)", text):
            if m.group(1) != version:
                add(label, f"页脚版本 v{m.group(1)} 与 aatpy.__version__ {version} 不一致")
        for m in re.finditer(r"当前版本 \*\*v(\d+\.\d+\.\d+)\*\*", text):
            if m.group(1) != version:
                add(label, f"当前版本 v{m.group(1)} 与 aatpy.__version__ {version} 不一致")

    return counts, errors


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="契约文档 / README / SKILL 与代码的漂移检查")
    ap.add_argument("--root", default=str(ROOT), help="文档所在根目录（变异演示用副本目录）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    counts, errors = check(Path(args.root))
    if args.json:
        print(json.dumps({"ok": not errors, "counts": counts, "errors": errors}, ensure_ascii=False, indent=2))
    elif not errors:
        print(f"OK：漂移检查通过（命令 {counts['commands']} · 参数 {counts['flags']} · "
              f"断言 {counts['asserts']} · 动作 {counts['actions']} · 事件 {counts['events']} · SKILL 同步）")
    else:
        print(f"发现 {len(errors)} 处漂移：")
        for e in errors:
            print(f"  - {e['file']}: {e['msg']}")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
