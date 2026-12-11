"""install —— 把 Python 版装到某个 skills 目录（默认 ~/.dsh/skills/aatpy）。"""
import shutil
from pathlib import Path

from aatpy.core.errors import EXIT, content, usage

meta = {"name": "install", "summary": "装到 skills 目录", "usage": "aatpy install (--dsh | --codebuddy | --to <目录>) [--force] [--json]"}

HOME = Path.home()
TARGETS = {"dsh": HOME / ".dsh" / "skills", "codebuddy": HOME / ".codebuddy" / "skills"}
SKILL_MD = """# aatpy · agent-auto-test（Python 版）

用 `python -m aatpy <command>` 或包内 `aatpy.cmd`。

已实现：version doctor ingest plan gen verify run report triage decide recon log replay init install

先看 `docs/09-USAGE.md`，再看 `docs/02-CLI-CONTRACT.md`。
"""


def run(ctx):
    flags = ctx["flags"]
    pick = "dsh" if flags.get("dsh") else "codebuddy" if flags.get("codebuddy") else None
    root = TARGETS[pick] if pick else (Path(flags["to"]).resolve() if flags.get("to") else None)
    if not root:
        raise usage("要装到哪里？", code="usage.target-required",
                    fix="aatpy install --dsh 或 --codebuddy，或 --to <skills 目录>")

    dest = root / "aatpy"
    if dest.exists() and not flags.get("force"):
        raise content(f"已存在：{dest}", code="content.already-installed",
                      fix="要覆盖加 --force；保留旧版就直接用")

    src = Path(__file__).resolve().parents[3] / "aatpy"   # aatpy/cli/commands/install.py → aatpy/
    if not src.is_dir():
        raise content("找不到 aatpy 源码目录", code="content.source-missing", fix="在仓库里跑这条命令")

    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (dest / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
    return {"data": {"dest": str(dest), "files": len(list(dest.rglob("*.py")))}, "exitCode": EXIT["OK"]}


def render(d):
    return f"已安装：{d['dest']}\n  .py 文件：{d['files']}\n用法：python -m aatpy <command>（或包内 aatpy.cmd）"
