"""打一个 Windows 离线包：代码 + 13 包 Python 栈 wheels + Node 依赖 + 可选安装脚本。

用法（在有网的机器上跑）：
    python tools/build-offline-bundle.py --python 3.12 --platform win_amd64
    python tools/build-offline-bundle.py --python 3.12 --platform win_amd64 --no-node  # 不打包 Node（仍需联网下载 wheels）

产物：dist/agent-auto-test-v<version>-python-<py>-<platform>.zip
包根：install.cmd（默认 Node 栈）、install-python.cmd（可选离线 Python 栈）、wheels/（13 包 win_amd64）、
      requirements-pytest.txt、README-offline.md、IT-WHITELIST.md。
目标机：解压 → 双击 install.cmd（默认 Node）→ 需要 Python 执行器时再运行 install-python.cmd（全程不联网）。
真机安装/Chrome/greenlet/Device Guard/IT 白名单/包体积属 T14 手工项；本脚本不宣称已验证。
"""
import argparse
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 目标机 sys_platform == win32 时才需要、在宿主机求值会被跳过的依赖
WINDOWS_ONLY = ("colorama",)

# 随包的 Node 依赖：真离线时用它们，不依赖目标机的 npm
NODE_PACKAGES = (("@playwright/test", "1.66.0"), ("@playwright/cli", "0.1.26"))
DIST = ROOT / "dist"
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from check_dist import expected_commands, verify as verify_bundle  # noqa: E402

INSTALL_CMD = r"""@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY ( where py >nul 2>nul && set "PY=py -3" )
if not defined PY (
  echo [X] 找不到 Python。请把 python.exe 加进 PATH。
  pause & exit /b 1
)

echo == 创建虚拟环境 ==
set "RUNPY="
if not exist ".venv" %PY% -m venv .venv 2>nul
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "print(1)" >nul 2>nul && set "RUNPY=.venv\Scripts\python.exe" && set "VENV_ARG=--with-venv"
)
if not defined RUNPY (
  echo [!] 无法运行 .venv 里的 python.exe（杀软拦截时很常见）
  echo     改用「系统 Python + 本地依赖目录 .deps」，不新建任何 exe。
  mkdir ".deps" 2>nul
  %PY% -m pip install --no-index --find-links wheels --target .deps -r requirements.txt
  if errorlevel 1 ( echo [X] 安装失败，看上面的报错 & pause & exit /b 1 )
  echo set "AATPY_DEPS=%%~dp0.deps" > aatpy-mode.cmd
) else (
  echo == 离线安装依赖（不联网） ==
  "%RUNPY%" -m pip install --no-index --find-links wheels -r requirements.txt
  if errorlevel 1 ( echo [X] 安装失败，看上面的报错 & pause & exit /b 1 )
  echo set "AATPY_PY=%%~dp0.venv\Scripts\python.exe" > aatpy-mode.cmd
)

echo == Node 运行时（默认 Node 栈：browser.driver=cli + runner.kind=playwright-node） ==
echo 默认栈不需要 greenlet：浏览器用 @playwright/cli，用例用 @playwright/test，随包 node/ 离线可用。
echo Python 执行器（runner.kind=pytest）是可选路径：本包随带 13 个 win_amd64 wheels（requirements-pytest.txt），默认 Node 栈不需要。
echo 确需离线 Python 栈时运行包根 install-python.cmd（推荐先 install.cmd 再 install-python；也可先 install-python 再 install.cmd）。
echo 联网环境仍可 pip install -r requirements-pytest.txt；Windows 真机/Chrome/greenlet/IT 等按 T14 自检。
if exist "%~dp0node\node_modules\@playwright\test\cli.js" (
  echo 随包 Node 依赖：已就绪（node\node_modules）
  echo set "AATPY_NODE=%%~dp0node\node_modules" >> aatpy-mode.cmd
) else (
  echo [!] 包内没有 node\ 目录：跑用例前需要在项目里 npm i -D @playwright/test（或重打带 node 的包）
)

echo == 自检 ==
call aatpy.cmd doctor
if errorlevel 3 (
  echo.
  echo [X] 环境自检未通过：按上面的 fix 处理（缺什么补什么）。
  echo     如果上面提到 "Device Guard" / "应用控制" 拦了 greenlet：那是 Playwright Python 栈（runner.kind=pytest）
  echo     需要的原生扩展；新建工程默认走 Node 栈，不需要 greenlet，也无需 IT 放行。
  echo     本离线包已随包 node/（@playwright/test 与 @playwright/cli）：把 .aat/config.json 设成
  echo     browser.driver=cli + runner.kind=playwright-node 即可。
  echo     只有坚持 Python 栈时，才需要把包根 IT-WHITELIST.md 发给 IT 按哈希放行 greenlet（重装依赖没用）。
  echo.
  echo     技能仍会注册；Node 栈下 plan / ingest / gen / verify / run / report / recon / do / login 都可用。
)

echo == 注册为 AI 客户端技能 ==
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
if exist "%USERPROFILE%\.codebuddy" (
  call aatpy.cmd install --codebuddy --name agent-auto-test %VENV_ARG% --force
  if errorlevel 1 ( echo [!] 注册到 CodeBuddy 失败，可稍后手动跑 aatpy.cmd install --codebuddy )
)
if exist "%USERPROFILE%\.dsh" (
  call aatpy.cmd install --dsh --name agent-auto-test %VENV_ARG% --force
  if errorlevel 1 ( echo [!] 注册到 DSH 失败，可稍后手动跑 aatpy.cmd install --dsh )
)

echo.
echo 完成。技能目录已自包含（含 .venv 与 aatpy.cmd），重启客户端后可见。
echo.
echo 安装完成。用 aatpy.cmd 跑命令，例如：
echo     aatpy.cmd plan lint
pause
"""

INSTALL_PYTHON_CMD = r"""@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist "requirements-pytest.txt" (
  echo [X] 缺少 requirements-pytest.txt。请使用完整离线包（或重新构建）。
  pause & exit /b 1
)
if not exist "wheels\" (
  echo [X] 缺少 wheels\ 目录。请使用完整离线包（或重新构建）。
  pause & exit /b 1
)

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY ( where py >nul 2>nul && set "PY=py -3" )
if not defined PY (
  echo [X] 找不到 Python。需要 Python 3.10+（本离线包随带 Python 3.12 win_amd64 wheels）。
  pause & exit /b 1
)

echo == Python 栈：优先 .venv ==
set "RUNPY="
set "VENV_ARG="
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv 2>nul
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import sys" >nul 2>nul
  if not errorlevel 1 (
    set "RUNPY=%~dp0.venv\Scripts\python.exe"
    set "VENV_ARG=--with-venv"
  )
)
if defined RUNPY (
  echo 使用 .venv 离线安装 13 个 Python 栈 wheels（不联网）...
  "%RUNPY%" -m pip install --no-index --find-links wheels -r requirements-pytest.txt
  if errorlevel 1 (
    echo [X] 离线安装失败（不联网；检查 wheels\ 缺件或杀软拦截）。未修改 aatpy-mode.cmd / 注册。
    pause & exit /b 1
  )
) else (
  echo [!] .venv 不可用（杀软拦截时常见）；回退 系统 Python + .deps。
  mkdir ".deps" 2>nul
  %PY% -m pip install --no-index --find-links wheels --target .deps -r requirements-pytest.txt
  if errorlevel 1 (
    echo [X] 离线安装失败（不联网；检查 wheels\ 缺件或杀软拦截）。未修改 aatpy-mode.cmd / 注册。
    pause & exit /b 1
  )
)

echo == Python 栈自检（临时 pytest 项目；不改包根 .aat/config） ==
mkdir "%~dp0.python-doctor\.aat" 2>nul
> "%~dp0.python-doctor\.aat\config.json" echo {"schemaVersion":1,"browser":{"driver":"pytest"},"runner":{"kind":"pytest"}}
pushd "%~dp0.python-doctor"
if defined RUNPY goto :doctor_venv
set "PYTHONPATH=%~dp0;%~dp0.deps;%PYTHONPATH%"
%PY% -m aatpy doctor --json
goto :doctor_done
:doctor_venv
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
"%RUNPY%" -m aatpy doctor --json
:doctor_done
set "DOC_RC=%ERRORLEVEL%"
popd
rmdir /s /q "%~dp0.python-doctor" 2>nul
if not "%DOC_RC%"=="0" (
  echo [X] Python 栈自检未通过（doctor exit %DOC_RC%）。按上方 fix 处理（Chrome / greenlet / Device Guard 等）。
  echo     未修改 aatpy-mode.cmd，也未刷新 skill 注册；修复后重跑 install-python.cmd。
  pause & exit /b 3
)

echo == 重写 aatpy-mode.cmd（整文件；保留 AATPY_NODE） ==
> aatpy-mode.cmd echo @echo off
if defined RUNPY (
  >> aatpy-mode.cmd echo set "AATPY_PY=%%~dp0.venv\Scripts\python.exe"
) else (
  >> aatpy-mode.cmd echo set "AATPY_DEPS=%%~dp0.deps"
)
if exist "%~dp0node\node_modules\@playwright\test\cli.js" (
  >> aatpy-mode.cmd echo set "AATPY_NODE=%%~dp0node\node_modules"
)

echo == 刷新 AI 客户端技能注册（仅在客户端目录存在时；install-python.cmd / wheels 不进 skill） ==
if exist "%USERPROFILE%\.codebuddy" (
  call aatpy.cmd install --codebuddy --name agent-auto-test %VENV_ARG% --force
  if errorlevel 1 (
    echo [!] 注册到 CodeBuddy 刷新失败；请手动运行：
    echo     aatpy.cmd install --codebuddy --name agent-auto-test %VENV_ARG% --force
  )
)
if exist "%USERPROFILE%\.dsh" (
  call aatpy.cmd install --dsh --name agent-auto-test %VENV_ARG% --force
  if errorlevel 1 (
    echo [!] 注册到 DSH 刷新失败；请手动运行：
    echo     aatpy.cmd install --dsh --name agent-auto-test %VENV_ARG% --force
  )
)

echo.
echo 完成：Python 栈 13 个 wheels 已离线安装；默认 Node 栈未改变（仍可用 install.cmd / 默认 node/）。
echo 提示：Windows 真机两序、Chrome/greenlet/Device Guard/IT 白名单/包体积尚未在本机验证（T14 手工项）。
echo 可用 aatpy.cmd 运行命令，例如 aatpy.cmd doctor
pause
"""

AATPY_CMD = r"""@echo off
setlocal
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
rem aatpy-mode.cmd written by install picks interpreter (.deps when .venv is blocked)
if exist "%~dp0aatpy-mode.cmd" call "%~dp0aatpy-mode.cmd"
rem Order: mode-file interpreter first, .venv last (its exe can be blocked by app control)
rem Do NOT write `exit /b %errorlevel%` inside an if (...) block: %errorlevel% is expanded
rem at parse time (always 0) and swallows the exit code; use goto + top-level exit instead.
if defined AATPY_DEPS (
  set "PYTHONPATH=%~dp0;%AATPY_DEPS%;%PYTHONPATH%"
  python -c "import sys" >nul 2>nul
  if not errorlevel 1 goto aatpy_run_deps
)
if defined AATPY_PY (
  "%AATPY_PY%" -c "import sys" >nul 2>nul
  if not errorlevel 1 goto aatpy_run_py
)
if exist "%~dp0.venv\\Scripts\\python.exe" (
  "%~dp0.venv\\Scripts\\python.exe" -c "import sys" >nul 2>nul
  if not errorlevel 1 goto aatpy_run_venv
)
python -m aatpy %*
exit /b %errorlevel%

:aatpy_run_deps
python -m aatpy %*
exit /b %errorlevel%

:aatpy_run_py
"%AATPY_PY%" -m aatpy %*
exit /b %errorlevel%

:aatpy_run_venv
"%~dp0.venv\\Scripts\\python.exe" -m aatpy %*
exit /b %errorlevel%
"""

def whitelist_text(stage: Path) -> str:
    """给公司 IT 的白名单申请单：动态列安装器/wheel/pyd 大小与 sha256（不硬编码版本）。"""
    import hashlib
    rows, lines = [], []
    for rel in ["install.cmd", "install-python.cmd", "aatpy.cmd", "aatpy/__init__.py"]:
        p = stage / rel
        if not p.is_file():
            continue
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        rows.append(f"| `{rel}` | {p.stat().st_size} | `{h}` |")
    # 动态列 colorama / greenlet wheel（不硬编码版本号）；缺失时安全跳过
    for pattern in ("colorama-*.whl", "greenlet-*.whl"):
        for whl in sorted((stage / "wheels").glob(pattern)):
            h = hashlib.sha256(whl.read_bytes()).hexdigest()
            rows.append(f"| `wheels/{whl.name}` | {whl.stat().st_size} | `{h}` |")
    # 真正会被 Device Guard 拦的是 wheel 里的原生扩展：把它的哈希也列出来
    pyd_rows = []
    for whl in sorted((stage / "wheels").glob("greenlet-*.whl")):
        import zipfile as _zip
        try:
            with _zip.ZipFile(whl) as z:
                for name in z.namelist():
                    if name.endswith(".pyd") and "_greenlet" in name:
                        data = z.read(name)
                        pyd_rows.append(f"| `{name}`（在 `{whl.name}` 内） | {len(data)} | "
                                        f"`{hashlib.sha256(data).hexdigest()}` |")
        except (_zip.BadZipFile, OSError):
            continue  # 非 zip 的测试桩/损坏 wheel：白名单动态跳过，不崩溃
    wheel_count = len(list((stage / "wheels").glob("*.whl")))
    lines.append("# 交给 IT：放行申请")
    lines.append("")
    lines.append(f"这个包是 Python 脚本 + 随包 Node 依赖（`node\\node_modules`）+ Python 栈 {wheel_count} 个 win_amd64 wheels（`wheels/`）+ 可选安装入口 `install-python.cmd`，**不含任何 .exe**。")
    lines.append("如果杀软拦截 `python.exe`，通常是「用户目录下运行解释器」的启发式规则，不是包本身有问题。")
    lines.append("")
    lines.append("> 默认 Node 栈（`browser.driver=cli` + `runner.kind=playwright-node`）**不需要** `greenlet`，")
    lines.append("> 也不需要 IT 放行任何原生扩展；只有坚持 Python 栈（`runner.kind=pytest`）时才需要处理下面的 greenlet 条目。")
    lines.append("> `install-python.cmd` / `wheels/` 只留在离线包根，不会进入 AI 客户端技能目录（skill 经 `install --force [--with-venv]` 仅复制运行环境）。")
    lines.append("")
    lines.append("## Python 栈（可选离线安装）")
    lines.append("")
    lines.append("- 包内含 13 个 win_amd64 wheels（`requirements-pytest.txt` 与 `wheels/`）与可选入口 `install-python.cmd`；`install.cmd` 默认只装 Node 栈。")
    lines.append("- 推荐顺序：先 `install.cmd`（Node 栈）再 `install-python.cmd`（离线装 Python 栈 + 重写模式 + 刷新注册）；反向 `install-python.cmd` → `install.cmd` 也支持。")
    lines.append("- 仅 Python 栈需要 `greenlet` 的 `.pyd`（按下方哈希放行）；Windows 真机安装/Chrome/greenlet/Device Guard/IT 白名单/包体积尚未在本机验证（T14 手工项）。")
    lines.append("")
    lines.append("## 需要放行的文件")
    lines.append("")
    lines.append("| 文件 | 字节 | sha256 |")
    lines.append("|---|---|---|")
    lines.extend(rows)
    lines.append("")
    if pyd_rows:
        lines.append("### 会被应用控制（Device Guard / WDAC）拦的原生扩展")
        lines.append("")
        lines.append("| 文件 | 字节 | sha256 |")
        lines.append("|---|---|---|")
        lines.extend(pyd_rows)
        lines.append("")
        lines.append("这是 `greenlet` 的 C 扩展——只有 Playwright Python 栈（`runner.kind=pytest` + `browser.driver=pytest`）需要它。")
        lines.append("**默认 Node 栈不需要 greenlet**：改 `.aat/config.json` 为 `browser.driver=cli` + `runner.kind=playwright-node` 即可（离线包随包 `node/`）。")
        lines.append("若坚持 Python 栈：把该文件按哈希放行（或信任整个 Python 目录）；单纯重装依赖没用。")
        lines.append("")
    lines.append("## 两种运行模式（安装器自动选）")
    lines.append("")
    lines.append("1. **venv 模式**：用包内 `.venv\\Scripts\\python.exe` 跑（多数机器可用）")
    lines.append("2. **系统 Python 模式**：venv 被拦时，安装器改用公司已装的 Python + 本地 `.deps` 目录，")
    lines.append("   **不新建任何 .exe**（推荐给限制严格的公司机）")
    lines.append("")
    lines.append("## 如果 .deps 模式也被拦")
    lines.append("")
    lines.append("需要 IT 对包目录（或 `%USERPROFILE%\\.codebuddy\\skills\\agent-auto-test`）加信任：")
    lines.append("只读放行 + 允许执行 python.exe。这是最少改动、最可控的做法。")
    return "\n".join(lines)


def vendor_node_modules() -> Path | None:
    """准备随包的 node_modules（缓存到 .cache/node，构建机只需联网一次）。"""
    cache = ROOT / ".cache" / "node"
    marker = cache / "node_modules" / "@playwright" / "test"
    if marker.is_dir():
        return cache / "node_modules"
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="aat-node-"))
    try:
        run(["npm", "init", "-y"], cwd=tmp)
        pkgs = [f"{name}@{ver}" for name, ver in NODE_PACKAGES]
        run(["npm", "i", *pkgs, "--no-audit", "--no-fund"], cwd=tmp, timeout=600)
    except subprocess.CalledProcessError:
        print("警告：npm 装不上，离线包将不带 node/（目标机需要 npm）", file=sys.stderr)
        return None
    cache.mkdir(parents=True, exist_ok=True)
    dst = cache / "node_modules"
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(tmp / "node_modules", dst, symlinks=False)
    return dst


def readme_text() -> str:
    """离线包说明；命令清单从注册表动态读取，避免再次写死成旧版。"""
    commands = " ".join(f"`{name}`" for name in expected_commands())
    return f"""# agent-auto-test（Python 版 · 离线）

## 运行前提（默认 Node 栈）

- **Python ≥ 3.10**：核心零依赖，不需要 pip 装第三方包（`requirements.txt` 为空说明）
- **Node.js（≥ 18）**：默认栈需要 `@playwright/test`（跑用例）与 `@playwright/cli`（探查/登录/do）；
  本包已随包 `node\\node_modules`（离线可用）；若用 `--no-node` 构建或没有 `node/`，需在项目里 `npm i -D @playwright/test`
- **系统 Chrome**（或 Edge，把 `.aat/config.json` 的 `browser.channel` 改成 `msedge`）
- 新建工程默认就是 Node 栈（`browser.driver=cli` + `runner.kind=playwright-node`），不需要 `greenlet`。

## 可选：离线 Python 栈（13 个 wheels + install-python.cmd）

本包已随带 Python 栈 13 个 win_amd64 wheels（`wheels/`）与 `requirements-pytest.txt`；默认 Node 栈不需要它们。

- **推荐顺序**：先双击 `install.cmd`（建 `.venv`、装 Node 栈、自检、首次注册），再运行包根 `install-python.cmd`；
  `install-python.cmd` 会复用 `.venv`（不可用时回退系统 Python + `.deps`），离线执行
  `pip install --no-index --find-links wheels -r requirements-pytest.txt` → 临时 pytest 项目 `doctor --json` →
  整文件重写 `aatpy-mode.cmd`（`AATPY_PY`/`AATPY_DEPS`，有 `node/` 时保留 `AATPY_NODE`）→ 客户端目录存在时刷新 skill 注册。
- **反向顺序也支持**：先 `install-python.cmd` 再 `install.cmd`（后者最终写模式/注册，skill 仍含 Python 栈 + Node）。
- 只跑 `install-python.cmd` 不会安装/校验 Node 栈；只用 Node 栈时不要运行它。
- `install-python.cmd` 与 `wheels/` **永不进入 skill 目录**；skill 通过 `install --force [--with-venv]` 或自动复制 `.deps` 获得 Python 环境。
- 失败语义：前置/pip 失败 exit 1；Python doctor 失败 exit 3；两者都不改 `aatpy-mode.cmd`、不刷新注册。
- 联网环境仍可 `pip install -r requirements-pytest.txt`（离线包不是唯一方式）。
- 边界：greenlet 原生扩展可能被 Device Guard/应用控制拦截；IT 白名单见 `IT-WHITELIST.md`（仅 Python 栈需要，默认 Node 栈不需要）。
  **Windows 真机两序、Chrome/greenlet/Device Guard/IT 白名单/包体积尚未在本机验证（T14 手工项）**。

## 装（一次）

默认 Node 栈：解压后**双击 `install.cmd`**。它会建 `.venv` 并离线装 `requirements.txt`（核心零依赖，所以通常很快），最后跑一次自检。
需要 Python 执行器时：再运行包根 `install-python.cmd`（见上）。

## 给 AI 客户端用（CodeBuddy / DSH）

本目录带 `SKILL.md`（含 `name` / `description` frontmatter）。把**整个目录**作为技能加入客户端即可，
AI 会按 `SKILL.md` 的流程调 `aatpy.cmd`——不需要你记命令。

## 用

在**你的测试项目目录**里，用这个包的 `aatpy.cmd`：

```bat
<解压目录>\\aatpy.cmd doctor
<解压目录>\\aatpy.cmd plan lint
<解压目录>\\aatpy.cmd gen
<解压目录>\\aatpy.cmd run
<解压目录>\\aatpy.cmd report --html --check
```

浏览器用系统已装的 Chrome（`channel=chrome`），**不下载浏览器、不联网**。

## 已实现的命令

{commands}

这份清单在打包时从 `aatpy/cli/registry.py` 读取，不手写；`python3 tools/check_dist.py`
会比对 zip 里的命令模块与当前 `aatpy version` 是否一致。

详细用法见 `USAGE.md`。

## 出问题

- `找不到 Python` → 把 python.exe 加进 PATH
- `pip install` 报缺包 → 这个包和你的 Python 版本不匹配（需要 3.12）
- 默认 Node 栈报错 → 先按 `install.cmd` 的 `doctor` fix；Python 栈问题请运行 `install-python.cmd` 看临时 doctor 输出
"""


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd))
    subprocess.run(cmd, check=True, **kw)


def build(py_version: str, platform_tag: str, out: Path, skip_node: bool = False) -> Path:
    version = json.loads((ROOT / "aatpy" / "version.json").read_text(encoding="utf-8"))["version"] \
        if (ROOT / "aatpy" / "version.json").exists() else "0.1.0"
    stage = DIST / f"stage-{platform_tag}"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    wheels = stage / "wheels"
    wheels.mkdir()
    # requirements.txt 为空/纯注释时跳过 pip（核心零依赖，不把空 -r 传给 pip）；有依赖才下载
    req_text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    has_deps = any(line.strip() and not line.strip().startswith("#") for line in req_text.splitlines())
    if has_deps:
        run([sys.executable, "-m", "pip", "download", "-r", str(ROOT / "requirements.txt"),
             "--platform", platform_tag, "--python-version", py_version,
             "--only-binary=:all:", "-d", str(wheels)])
    else:
        print("· requirements.txt 无非注释依赖，跳过 pip download -r requirements.txt")
    # Python 执行器栈（requirements-pytest.txt）必须存在且下载（13 包闭包；目标机离线安装依赖它）
    req_pytest = ROOT / "requirements-pytest.txt"
    if not req_pytest.is_file():
        raise SystemExit("找不到 requirements-pytest.txt：离线包必须携带并下载 Python 栈 wheels")
    pytest_deps = any(line.strip() and not line.strip().startswith("#")
                      for line in req_pytest.read_text(encoding="utf-8").splitlines())
    if not pytest_deps:
        raise SystemExit("requirements-pytest.txt 没有非注释依赖：无法下载 Python 栈 wheels")
    run([sys.executable, "-m", "pip", "download", "-r", str(req_pytest),
         "--platform", platform_tag, "--python-version", py_version,
         "--only-binary=:all:", "-d", str(wheels)])
    # pip 按**宿主机**求值 environment marker（`sys_platform == "win32"` 在 mac 上被跳过），
    # 所以 Windows 专属依赖（colorama 等）必须显式无条件下载，不依赖 requirements.txt 是否有依赖；
    # 对所有 platform 下载以保持 13 包闭包与 --platform 通用。
    for extra in WINDOWS_ONLY:
        run([sys.executable, "-m", "pip", "download", extra, "--no-deps",
             "--platform", platform_tag, "--python-version", py_version,
             "--only-binary=:all:", "-d", str(wheels)])

    shutil.copytree(ROOT / "aatpy", stage / "aatpy",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy(ROOT / "requirements.txt", stage / "requirements.txt")
    shutil.copy(req_pytest, stage / "requirements-pytest.txt")
    usage = ROOT / "docs" / "09-USAGE.md"
    if not usage.is_file():
        raise SystemExit("找不到 docs/09-USAGE.md：离线包里要带 USAGE.md")
    shutil.copy(usage, stage / "USAGE.md")
    # 数据契约：SKILL.md 里直接引用，包里必须真有（否则 AI 按指引找不到）
    for src_name, dst_name in (("03-DATA-MODEL.md", "DATA-MODEL.md"),
                               ("02-CLI-CONTRACT.md", "CLI-CONTRACT.md")):
        doc = ROOT / "docs" / src_name
        if not doc.is_file():
            raise SystemExit(f"找不到 docs/{src_name}：离线包里要带 {dst_name}")
        shutil.copy(doc, stage / dst_name)
    (stage / "install.cmd").write_text(INSTALL_CMD, encoding="utf-8", newline="\r\n")
    # 可选 Python 栈安装器：只进离线包根（zip/dist/bundle）；不进 install/skill、不入库
    (stage / "install-python.cmd").write_text(INSTALL_PYTHON_CMD, encoding="utf-8", newline="\r\n")
    (stage / "aatpy.cmd").write_text(AATPY_CMD, encoding="utf-8", newline="\r\n")
    node_modules = stage / "node" / "node_modules"
    if not skip_node:
        src_node = vendor_node_modules()
        if src_node and src_node.is_dir():
            # 别按名字排除 test/tests——`@playwright/test` 这个包就叫 test
            shutil.copytree(src_node, node_modules, symlinks=False,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.map", "*.md"))
    (stage / "README-offline.md").write_text(readme_text(), encoding="utf-8", newline="\r\n")
    (stage / "IT-WHITELIST.md").write_text(whitelist_text(stage), encoding="utf-8", newline="\r\n")
    # SKILL.md：客户端（CodeBuddy / DSH）靠 frontmatter 识别技能，包里必须有
    from aatpy.cli.commands.install import SKILL_MD
    (stage / "SKILL.md").write_text(SKILL_MD, encoding="utf-8", newline="\r\n")

    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(stage.rglob("*")):
            if p.is_dir() or "__pycache__" in p.parts:
                continue
            z.write(p, p.relative_to(stage).as_posix())
    shutil.rmtree(stage)
    problems = verify_bundle(out)
    if problems:
        raise SystemExit("✖ 离线包自检失败：\n  - " + "\n  - ".join(problems))
    print(f"✔ 离线包自检：{len(expected_commands())} 个命令与 aatpy version 一致")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", default="3.12", help="目标 Python 版本，如 3.12")
    ap.add_argument("--platform", default="win_amd64", help="pip 平台标签，如 win_amd64")
    ap.add_argument("--no-node", action="store_true", help="不把 Node 依赖打进包（目标机需自备 npm）")
    args = ap.parse_args()

    from aatpy import __version__
    out = DIST / f"agent-auto-test-v{__version__}-python-{args.python}-{args.platform}.zip"
    path = build(args.python, args.platform, out, skip_node=args.no_node)
    size = path.stat().st_size / 1024 / 1024
    print(f"\n完成：{path}  ({size:.1f} MB)")
    print("包根：install.cmd（默认 Node）、install-python.cmd（可选离线 Python 栈 13 wheels）、wheels/")
    print("目标机：解压 → 双击 install.cmd → 需要 Python 栈再运行 install-python.cmd")
    return 0


if __name__ == "__main__":
    sys.exit(main())
