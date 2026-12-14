"""install —— 把 Python 版装到某个 skills 目录（默认 ~/.dsh/skills/aatpy）。"""
import json
import shutil
from pathlib import Path

from aatpy.core.errors import EXIT, content, usage

meta = {"name": "install", "summary": "装到 skills 目录", "usage": "aatpy install (--dsh | --codebuddy | --to <目录>) [--name <目录名>] [--with-venv] [--force] [--json]"}

HOME = Path.home()
TARGETS = {"dsh": HOME / ".dsh" / "skills", "codebuddy": HOME / ".codebuddy" / "skills"}
SKILL_MD = """---
name: agent-auto-test
description: 给 Web 页面或业务流程写、跑、修端到端自动化测试时使用，也用于跑一轮回归/冒烟、把手工用例变成可跑脚本、定位"用例为什么红"、判断"是不是抖动"、生成测试报告。触发说法：给这个页面写自动化测试、把这批用例自动化、跑一轮回归、冒烟测一下、这个用例挂了帮我修、为什么这条测试时好时坏、生成测试脚本、补几条 E2E、做个自动化验收。
---

# AI 辅助 Web 端到端测试（Python 版）

## 硬规则（任何时候都不许违反）

0. **不许修改工具自身**（`aatpy/` 下的任何文件、`aatpy.cmd`、`aatpy-mode.cmd`）。
   遇到工具 bug：把命令、输出、报错原样告诉用户，不要自己打补丁——
   你改的是用户的安装，下次装回来还会冲突。
1. **每个任务从 `aatpy session new --name <任务>` 开始**，不要自己 `mkdir`
   （名字必须是 `<时间戳>-<任务名>`，放在 `sessions/` 下；已经建了用 `aatpy session adopt`）。
2. **不许写一次性脚本**（`*.js` / `*.py` / `*.mjs`）去替代命令。
   要探索用 `aatpy do ...`，要批量页面用 `aatpy smoke --pages`，要回归用 `plan → gen → run`。
3. `plan` 是唯一必须人确认的关；不许自己改 `plan.json` 里的期望值。
4. 失败必须给证据（截图 / 事件流 / trace），`report --check` 会拒没有证据的失败。
5. exit 3（环境）与 exit 4（需人工）**停下来问人**，不许自己想办法绕过。
6. 不许手改 `tests/` 下的生成物（`verify` 会抓到）。
7. 站点连不上（`env.site-unreachable`）先确认地址/VPN/服务，别改测试去"适配"打不开的页面。
8. 拿不准的锚点要**带截图问人**，不许自己猜。

> 想确认现在走到哪一步、下一条该跑什么：`aatpy status`。

## 职责边界

你**只做决策**，不做执行。执行全部由命令完成，因为命令幂等、有日志、可审计。

- 你决定：测什么、用哪个锚点、期望什么值、红了算谁的问题、这轮没测什么
- 命令决定：怎么点、怎么等、证据存哪、报告长什么样

## 数据契约（要自己拼 JSON 时先看这里）

本目录带了 `DATA-MODEL.md`（`plan.json` / `results.json` / `decision.json` / `facts` 结构）
与 `CLI-CONTRACT.md`（每个命令的参数、退出码、错误码）。
**不要靠读源码猜格式**——文档里都有。

## 命令

本技能目录自带运行环境时，用目录里的启动器（**不用记 python 路径**）：

```bat
:: Windows
<本目录>\aatpy.cmd <command>
```

```bash
# macOS / Linux
<本目录>/aatpy.sh <command>
```

没有启动器时退回手动方式：

```bash
PYTHONPATH=<本 skill 目录> <本 skill 目录>/.venv/bin/python -m aatpy <command>

# 没有 .venv 时，用你自己的 Python（先装本目录的 requirements.txt）
PYTHONPATH=<本 skill 目录> python3 -m aatpy <command>
```

`version` `doctor` `ingest` `plan`（lint/lock）`gen` `verify` `run` `triage` `decide`
`recon` `replay` `log` `init` `install` `report`（--html / --check）
`pipeline` `session`（new）

**并行任务先 `session new`**：两个任务同时开工时，先 `aatpy session new --name <任务>` 建独立会话目录，再 `cd` 进去干活——各自 `.aat/`、`tests/`、`test-report/` 互不覆盖。不在会话目录里也能跑（老工程兼容），`doctor` / `pipeline` 只会多一行提示。

## 第一次：装与自检（你可以自己做）

如果发现 `aatpy` 跑不起来（`No module named aatpy` / doctor 有阻塞项），按环境走：

**Windows 离线包**（`agent-auto-test-v<版本>-python-3.12-win_amd64.zip`）

1. 解压到任意目录，记住路径（记作 `<包>`）
2. 跑 `<包>\\install.cmd`（建 `.venv` + 离线装依赖 + 自检）
3. 之后用 `<包>\\aatpy.cmd <命令>`，它等价于 `python -m aatpy`

**有网环境**

```bash
pip install -r "<本 skill 目录>/requirements.txt"
PYTHONPATH=<本 skill 目录> python3 -m aatpy doctor
```

**自检通过的标准**：`doctor` 四项全绿（Python ≥3.10 / playwright / 系统 Chrome 或 Edge / pytest）。
没通过就把 `doctor` 的原文给用户看，**不要假装装好了，也不要自己编替代方案**。

## 开工前：先问这 6 个问题（不许跳）

每接一个测试任务，先问完再动手。答案是这次任务的边界，也是事后审计的依据。

| # | 问什么 | 为什么必须问 |
|---|---|---|
| 1 | **测哪个流程/页面？** 给一个能打开的 URL | 没有目标就没法 recon |
| 2 | **哪个环境？** 测试 / 预发 / 生产 | 决定能不能造数据、能不能跑全量 |
| 3 | **怎么登录？** 给账号，还是你自己在浏览器里登一次 | 登录态拿不到，后面全废 |
| 4 | **哪些必须测、哪些这轮不测？** | "不测"的会写进报告，这是交付闸门的一项 |
| 5 | **什么算通过？** 具体到"看到什么就算对" | 不写期望就是没想清楚，`plan lint` 会拒 |
| 6 | **能造数据吗？** 会不会产生脏数据 / 发通知 / 扣款 | 生产环境尤其要问，别测出事故 |
| 7 | **要不要看测试过程？** 浏览器窗口显示出来，还是后台跑 | 默认后台（更快）；要看就加 `--headed`，问一次记一整个任务 |

**规则**：

- 1 / 3 / 4 / 5 拿不到就先问，**不许自己猜**，猜出来的期望值会把测试变成摆设
- 2 / 6 拿不到按最保守处理：只读、只跑冒烟，并在报告里写明"因为没确认环境，本轮只做了只读验证"
- 第 7 问的答案直接决定 `run` 带不带 `--headed`；用户没说就默认后台（headless），别自己开窗口
- 问完用一条 scope 决策把它们记下来：`decide --kind scope`，payload 带 `url/env/account/scope/acceptance/canWriteData/headed`
- 中途换环境、换范围、换账号，**重新问一遍**并补一条 scope 决策

## 目录命名：一开始就用 session new，不要自己 mkdir

**每个任务一个会话目录**，名字必须是 `<YYYYMMDD-HHMMSS>-<任务名>`，放在 `sessions/` 下：

```bash
aatpy session new --name 查询冒烟     # → sessions/20261214-161530-查询冒烟
cd sessions/20261214-161530-查询冒烟
```

**不要**自己 `mkdir vclmop-smoke-20261214` 然后在里面 `init`——名字不符合约定、也不在
`sessions/` 下，之后分不清是哪次会话。

已经建好了（名字不规范）？一条命令规整：

```bash
aatpy session adopt --name 查询冒烟    # 把当前目录改名并挪进 sessions/
```

`init` 只在**已有工程**里用；新任务从 `session new` 开始。

## 标准流程

1. `doctor` —— 环境体检，exit 3 = 硬停
2. **拿到 Excel 就走这条**：`ingest --source <目录> --probe` → 确认列 → `ingest --source <目录>`
3. `plan draft` —— 把 `cases.json` 变成 `plan.draft.json`（只映射标题/优先级/分类，**不猜锚点与期望**）
4. 照 `.aat/sources/cases.json` 里同 `sourceKey` 的"步骤/预期"，逐条补 `steps` 与 `assert`，
   再 `recon --url <url>` 取锚点、删掉 `draft` 标记
   （草稿不补完 `plan lint` 会报 `case.draft`，冻结不了清单——故意的）
5. `plan lint` → `plan lock`（冻结前必须已记录开工 6 问的 scope 决策）
6. `pipeline` —— 一条命令跑完 `gen → verify → run → [triage] → report --html`（`--smoke` 只跑 P0）
   - 跑之前会探活 `baseUrl`：站点连不上直接 exit 3，**不会白跑一轮**
6. `run` —— 执行（pytest + 系统 Chrome）
7. 有失败：`triage` 给候选，你 `decide --kind triage` 定性
8. `report --html --check` —— 报告 + 交付闸门

## 公司机被应用控制拦 `greenlet` 时

`doctor` 里 `playwright` 报"原生扩展被应用控制策略拦截" → Playwright Python 这条路走不通。
让用户把 `.aat/config.json` 改成：

```json
{ "browser": { "driver": "cli", "cli": "npx -y @playwright/cli" } }
```

`driver=cli` 用 `@playwright/cli` 驱动浏览器（`recon` / `do` / `smoke` 用它）；
`run` 用的是另一个开关 `runner.kind=playwright-node`（Node 执行器）——两个都不需要 greenlet。
新建工程默认就是这两项，不用改；只有看老工程时才需要检查。

## 卡住时的替代路径（别自己写脚本）

工具的价值在于**证据与报告**，不是每一步都必须走完整流程。哪一步走不通，按下面换路，
**不要临时写 JS/Python 脚本绕过工具**——那样产出进不了报告，下次也没法复用。

| 卡在哪 | 换成 |
|---|---|
| 需要登录（验证码/扫码） | `aatpy login --url <登录页> --captcha-selector <css> --session login --save auth-state.json`：它会截验证码并以 exit 4 抛出 `human.captcha-required` + 图片路径。**你是多模态模型：直接读那张图**，读出验证码后重跑 `aatpy login ... --session login --captcha <答案> --save auth-state.json`（同一条 session，验证码不会变）。读不清再问用户 |
| 探不到页面（没登录/SPA） | 同上，先复用会话；或 `aatpy do snapshot --session smoke` 看当前页面有什么 |
| 只想点一下看看 | `aatpy do click "查询" --session smoke` / `do shot`，证据落 `.aat/explore/` |
| 就是要跑一批页面 | `aatpy smoke --pages pages.json`（`[{"title":"派工人员","url":"/#/personManage"}]`） |
| 没有 plan 但要结果 | 用 `smoke`；它自己生成清单、冻结、跑、出报告 |

`aatpy do` 是探索用的**原语**：不冻结清单、不出报告，只做动作 + 留证据。
探索清楚了再去写 plan——这才是两条腿。

## 拿不准的锚点：带截图问人，不许猜

`plan fill` 补不上的锚点会写进 `.aat/questions/questions.json`，并**画好标注图**
（`.aat/questions/<CASE>-NN.png`：候选元素红框编号）。

你要做的：

1. 打开问题清单，把有图的那几条**连同图片一起**发给用户
2. 问法示例：*"CASE-02 的「查询」页面上有两个同名按钮，截图里 1 和 2，点哪个？"*
3. 用户答编号后，按候选的 `anchorId` 把它填进 `plan.json`，再 `plan lint` → `plan lock`

**不许**在同名/近似的情况下自己挑一个——选错了测试照样绿，但测的是另一个按钮。
没有候选的（`anchor-missing`）就照原文问："页面上的「导出报表」在哪一层？"，
必要时让对方截图标位置。

详见本目录的 `USAGE.md`。
"""


def _asset_sources(root: Path) -> list[tuple[Path, str]]:
    """要随包复制的清单/文档：源路径 → 目标文件名。"""
    requirements = root / "requirements.txt"
    if not requirements.is_file():
        raise content("找不到依赖清单 requirements.txt", code="content.source-missing",
                      fix="在仓库根目录跑 install；或确认 skill 目录里有 requirements.txt")
    usage = next((p for p in (root / "docs" / "09-USAGE.md", root / "USAGE.md") if p.is_file()), None)
    if usage is None:
        raise content("找不到使用说明（docs/09-USAGE.md 或 USAGE.md）", code="content.source-missing",
                      fix="在仓库根目录跑 install；或确认 skill 目录里有 USAGE.md")
    out = [(requirements, "requirements.txt"), (usage, "USAGE.md")]
    # 数据契约：AI 要自己拼 results.json / plan.json 时得看得到结构，否则只能翻源码
    for src_name, dst_name in (("03-DATA-MODEL.md", "DATA-MODEL.md"),
                               ("02-CLI-CONTRACT.md", "CLI-CONTRACT.md")):
        # 两种来源：仓库里在 docs/ 下；解压后的离线包里就在根目录
        doc = next((p for p in (root / "docs" / src_name, root / dst_name) if p.is_file()), None)
        if doc is not None:
            out.append((doc, dst_name))
    return out


LAUNCHER_SH = """#!/bin/sh
# 由 aatpy install 生成：优先用技能目录自带的 .venv
DIR=$(cd "$(dirname "$0")" && pwd)
if [ -x "$DIR/.venv/bin/python" ]; then
  PYTHONPATH="$DIR" exec "$DIR/.venv/bin/python" -m aatpy "$@"
fi
PYTHONPATH="$DIR" exec python3 -m aatpy "$@"
"""

LAUNCHER_CMD = """@echo off
setlocal
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
rem 安装时写入的模式文件：决定解释器与随包 Node 依赖
if exist "%~dp0aatpy-mode.cmd" call "%~dp0aatpy-mode.cmd"

rem 每个候选解释器都先"试跑"一次：被应用控制拦的 exe 会直接失败（4551），跳过它
if defined AATPY_DEPS (
  set "PYTHONPATH=%~dp0;%AATPY_DEPS%;%PYTHONPATH%"
  python -c "import sys" >nul 2>nul
  if not errorlevel 1 (
    python -m aatpy %*
    exit /b %errorlevel%
  )
)
if defined AATPY_PY (
  "%AATPY_PY%" -c "import sys" >nul 2>nul
  if not errorlevel 1 (
    "%AATPY_PY%" -m aatpy %*
    exit /b %errorlevel%
  )
)
if exist "%~dp0.venv\\Scripts\\python.exe" (
  "%~dp0.venv\\Scripts\\python.exe" -c "import sys" >nul 2>nul
  if not errorlevel 1 (
    "%~dp0.venv\\Scripts\\python.exe" -m aatpy %*
    exit /b %errorlevel%
  )
)
python -m aatpy %*
"""


def write_launchers(dest: Path) -> list[str]:
    (dest / "aatpy.sh").write_text(LAUNCHER_SH, encoding="utf-8")
    (dest / "aatpy.sh").chmod(0o755)
    (dest / "aatpy.cmd").write_text(LAUNCHER_CMD, encoding="utf-8", newline="\r\n")
    return ["aatpy.sh", "aatpy.cmd"]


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

    source_root = Path(__file__).resolve().parents[3]
    src = source_root / "aatpy"   # aatpy/cli/commands/install.py → aatpy/
    if not src.is_dir():
        raise content("找不到 aatpy 源码目录", code="content.source-missing", fix="在仓库里跑这条命令")
    assets_to_copy = _asset_sources(source_root)   # 先校验，别装了一半才发现缺文件

    dest.mkdir(parents=True, exist_ok=True)
    # 只替换我们自己写的内容：保留 .venv 这类环境产物（重建它要联网装依赖）
    if (dest / "aatpy").exists():
        shutil.rmtree(dest / "aatpy")
    # 包必须放在 dest/aatpy 下，`python -m aatpy` 才 import 得到
    shutil.copytree(src, dest / "aatpy", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    # SKILL.md 会让人 `pip install -r requirements.txt`、看 USAGE.md：这两个必须真在目标目录里
    assets = []
    for asset_src, asset_name in assets_to_copy:
        shutil.copy2(asset_src, dest / asset_name)
        assets.append(asset_name)
    # 工具自身文件的哈希清单：如果目标机上被 AI 手工改过，status 能报出来
    import hashlib as _hashlib
    manifest = {}
    for f in (dest / "aatpy").rglob("*.py"):
        manifest[str(f.relative_to(dest))] = _hashlib.sha256(f.read_bytes()).hexdigest()
    (dest / "aatpy" / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (dest / "SKILL.md").write_text(SKILL_MD, encoding="utf-8")
    assets += write_launchers(dest)

    # 随包 Node 依赖：有就整目录带过去，技能目录才真自包含（run 需要 @playwright/test）
    node_src = source_root / "node" / "node_modules"
    copied_node = False
    if node_src.is_dir():
        node_dst = dest / "node" / "node_modules"
        if node_dst.exists():
            shutil.rmtree(node_dst)
        node_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(node_src, node_dst, symlinks=False,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.map", "*.md"))
        copied_node = True
    # .deps（系统 Python 模式装的依赖）：有就一起带，技能目录才算自包含
    deps_src = source_root / ".deps"
    copied_deps = False
    if deps_src.is_dir() and any(deps_src.iterdir()):
        deps_dst = dest / ".deps"
        if deps_dst.exists():
            shutil.rmtree(deps_dst)
        shutil.copytree(deps_src, deps_dst, symlinks=False,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        copied_deps = True



    copied_venv = False
    if flags.get("with-venv"):
        src_venv = source_root / ".venv"
        if not src_venv.is_dir():
            raise content("找不到 .venv，无法随包复制", code="content.venv-missing",
                          fix="先跑 install.cmd（或 python -m venv .venv && pip install -r requirements.txt）")
        dst_venv = dest / ".venv"
        if dst_venv.exists():
            shutil.rmtree(dst_venv)
        # 复制运行环境：目标机装不了依赖时，这一步让技能目录真正开箱可用
        shutil.copytree(src_venv, dst_venv, symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        copied_venv = True

    # 模式文件用 %~dp0 字面量：拷走后仍相对技能目录，不会指向临时解压目录
    mode = ["@echo off"]
    if copied_deps:
        mode.append('set "AATPY_DEPS=%~dp0.deps"')
    if copied_venv:
        mode.append('set "AATPY_PY=%~dp0.venv\\Scripts\\python.exe"')
    if copied_node:
        mode.append('set "AATPY_NODE=%~dp0node\\node_modules"')
    (dest / "aatpy-mode.cmd").write_text("\r\n".join(mode) + "\r\n", encoding="utf-8", newline="")
    assets.append("aatpy-mode.cmd")

    return {"data": {"dest": str(dest), "files": len(list((dest / "aatpy").rglob("*.py"))),
                     "assets": assets, "venv": copied_venv, "node": copied_node,
                     "deps": copied_deps},
            "exitCode": EXIT["OK"]}


def render(d):
    lines = [f"已安装：{d['dest']}", f"  aatpy/*.py：{d['files']}",
             f"  资源：{', '.join(d.get('assets') or [])}"]
    if d.get("venv"):
        lines.append("  运行环境：已随包复制 .venv（技能目录自包含）")
    if d.get("node"):
        lines.append("  Node 依赖：已随包复制 node/node_modules（离线跑用例够用）")
    if d.get("deps"):
        lines.append("  Python 依赖：已随包复制 .deps（系统 Python 模式）")
    lines += ["", "用法（技能目录自带启动器，不用记 python 路径）：",
              f"  Windows      {d['dest']}\\aatpy.cmd <command>",
              f"  macOS/Linux  {d['dest']}/aatpy.sh <command>"]
    if not d.get("venv"):
        lines.append("  （没有 .venv 时会退回系统 python3，需先 pip install -r requirements.txt；"
                     "加 --with-venv 可把当前 .venv 一起复制）")
    return "\n".join(lines)
