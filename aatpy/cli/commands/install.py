"""install —— 把 Python 版装到某个 skills 目录（默认 ~/.dsh/skills/aatpy）。"""
import shutil
from pathlib import Path

from aatpy.core.errors import EXIT, content, usage

meta = {"name": "install", "summary": "装到 skills 目录", "usage": "aatpy install (--dsh | --codebuddy | --to <目录>) [--name <目录名>] [--force] [--json]"}

HOME = Path.home()
TARGETS = {"dsh": HOME / ".dsh" / "skills", "codebuddy": HOME / ".codebuddy" / "skills"}
SKILL_MD = """---
name: agent-auto-test
description: 给 Web 页面或业务流程写、跑、修端到端自动化测试时使用，也用于跑一轮回归/冒烟、把手工用例变成可跑脚本、定位"用例为什么红"、判断"是不是抖动"、生成测试报告。触发说法：给这个页面写自动化测试、把这批用例自动化、跑一轮回归、冒烟测一下、这个用例挂了帮我修、为什么这条测试时好时坏、生成测试脚本、补几条 E2E、做个自动化验收。
---

# AI 辅助 Web 端到端测试（Python 版）

## 职责边界

你**只做决策**，不做执行。执行全部由命令完成，因为命令幂等、有日志、可审计。

- 你决定：测什么、用哪个锚点、期望什么值、红了算谁的问题、这轮没测什么
- 命令决定：怎么点、怎么等、证据存哪、报告长什么样

## 命令

```bash
# 本目录下有 .venv（推荐）
PYTHONPATH=<本 skill 目录> <本 skill 目录>/.venv/bin/python -m aatpy <command>

# 没有 .venv 时，用你自己的 Python（需已装 requirements.txt）
PYTHONPATH=<本 skill 目录> python3 -m aatpy <command>
```

`version` `doctor` `ingest` `plan`（lint/lock）`gen` `verify` `run` `triage` `decide`
`recon` `replay` `log` `init` `install` `report`（--html / --check）

## 第一次：装与自检（你可以自己做）

如果发现 `aatpy` 跑不起来（`No module named aatpy` / doctor 有阻塞项），按环境走：

**Windows 离线包**（`agent-auto-test-python-3.12-win_amd64.zip`）

1. 解压到任意目录，记住路径（记作 `<包>`）
2. 跑 `<包>\install.cmd`（建 `.venv` + 离线装依赖 + 自检）
3. 之后用 `<包>\\aatpy.cmd <命令>`，它等价于 `python -m aatpy`

**有网环境**

```bash
pip install -r requirements.txt
python -m aatpy doctor
```

**自检通过的标准**：`doctor` 四项全绿（Python ≥3.10 / playwright / 系统 Chrome 或 Edge / pytest）。
没通过就把 `doctor` 的原文给用户看，**不要假装装好了，也不要自己编替代方案**。

## 标准流程

1. `doctor` —— 环境体检，exit 3 = 硬停
2. `ingest --source <目录> --probe` —— 导入 Excel/Word 用例与手册（先探测）
3. `recon --url <url>` —— 取锚点，产出 `.aat/facts/<page>.json`
4. 写 `plan.json`（测什么，人确认），`plan lint` → `plan lock`
5. `gen` → `verify` —— 生成 pytest 用例并自查
6. `run` —— 执行（pytest + 系统 Chrome）
7. 有失败：`triage` 给候选，你 `decide --kind triage` 定性
8. `report --html --check` —— 报告 + 交付闸门

## 硬规则

- `plan` 是唯一必须人确认的关；不许自己改 `plan.json` 里的期望值
- 失败必须给证据（截图 / 事件流 / trace），`report --check` 会拒没有证据的失败
- exit 3（环境）与 exit 4（需人工）**停下来问人**，不许自己想办法绕过
- 不许手改 `tests/` 下的生成物（`verify` 会抓到）

详见 `docs/09-USAGE.md` 与 `docs/02-CLI-CONTRACT.md`。
"""


def run(ctx):
    flags = ctx["flags"]
    pick = "dsh" if flags.get("dsh") else "codebuddy" if flags.get("codebuddy") else None
    root = TARGETS[pick] if pick else (Path(flags["to"]).resolve() if flags.get("to") else None)
    if not root:
        raise usage("要装到哪里？", code="usage.target-required",
                    fix="aatpy install --dsh 或 --codebuddy，或 --to <skills 目录>")

    dest = root / (flags.get("name") or "aatpy")
    if dest.exists() and not flags.get("force"):
        raise content(f"已存在：{dest}", code="content.already-installed",
                      fix="要覆盖加 --force；保留旧版就直接用")

    src = Path(__file__).resolve().parents[3] / "aatpy"   # aatpy/cli/commands/install.py → aatpy/
    if not src.is_dir():
        raise content("找不到 aatpy 源码目录", code="content.source-missing", fix="在仓库里跑这条命令")

    dest.mkdir(parents=True, exist_ok=True)
    # 只替换我们自己写的内容：保留 .venv 这类环境产物（重建它要联网装依赖）
    if (dest / "aatpy").exists():
        shutil.rmtree(dest / "aatpy")
    # 包必须放在 dest/aatpy 下，`python -m aatpy` 才 import 得到
    shutil.copytree(src, dest / "aatpy", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (dest / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
    return {"data": {"dest": str(dest), "files": len(list((dest / "aatpy").rglob("*.py")))}, "exitCode": EXIT["OK"]}


def render(d):
    return (f"已安装：{d['dest']}\n  aatpy/*.py：{d['files']}\n"
            f"用法：PYTHONPATH=<这个目录> <这个目录>/.venv/bin/python -m aatpy <command>\n"
            f"（没有 .venv 就用你自己的 python3，需先装 requirements.txt）")
