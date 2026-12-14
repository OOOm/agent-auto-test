"""打一个 Windows 离线包：代码 + 全部 wheel + 一键安装脚本。

用法（在有网的机器上跑）：
    python tools/build-offline-bundle.py --python 3.12 --platform win_amd64

产物：dist/agent-auto-test-python-<version>-win_amd64.zip
目标机：解压 → 双击 install.cmd → 用 aatpy.cmd 跑命令（全程不联网）。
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
if not exist ".venv" %PY% -m venv .venv
if errorlevel 1 ( echo [X] 建虚拟环境失败 & pause & exit /b 1 )

echo == 离线安装依赖（不联网） ==
".venv\Scripts\python.exe" -m pip install --no-index --find-links wheels -r requirements.txt
if errorlevel 1 ( echo [X] 安装失败，看上面的报错 & pause & exit /b 1 )

echo == 自检 ==
".venv\Scripts\python.exe" -m aatpy doctor
if errorlevel 3 ( echo [X] 环境自检未通过，见上面缺项 & pause & exit /b 1 )

echo == 注册为 AI 客户端技能 ==
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
if exist "%USERPROFILE%\.codebuddy" (
  ".venv\Scripts\python.exe" -m aatpy install --codebuddy --name agent-auto-test --with-venv --force
  if errorlevel 1 ( echo [!] 注册到 CodeBuddy 失败，可稍后手动跑 aatpy.cmd install --codebuddy )
)
if exist "%USERPROFILE%\.dsh" (
  ".venv\Scripts\python.exe" -m aatpy install --dsh --name agent-auto-test --with-venv --force
  if errorlevel 1 ( echo [!] 注册到 DSH 失败，可稍后手动跑 aatpy.cmd install --dsh )
)

echo.
echo 完成。技能目录已自包含（含 .venv 与 aatpy.cmd），重启客户端后可见。
echo.
echo 安装完成。用 aatpy.cmd 跑命令，例如：
echo     aatpy.cmd plan lint
pause
"""

AATPY_CMD = r"""@echo off
setlocal
set "PYTHONPATH=%~dp0;%PYTHONPATH%"
"%~dp0.venv\Scripts\python.exe" -m aatpy %*
"""

def readme_text() -> str:
    """离线包说明；命令清单从注册表动态读取，避免再次写死成旧版。"""
    commands = " ".join(f"`{name}`" for name in expected_commands())
    return f"""# agent-auto-test（Python 版 · 离线）

## 装（一次）

解压后**双击 `install.cmd`**。它会建 `.venv` 并用本目录的 `wheels\\` 离线装依赖，最后跑一次自检。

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
"""


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd))
    subprocess.run(cmd, check=True, **kw)


def build(py_version: str, platform_tag: str, out: Path) -> Path:
    version = json.loads((ROOT / "aatpy" / "version.json").read_text(encoding="utf-8"))["version"] \
        if (ROOT / "aatpy" / "version.json").exists() else "0.1.0"
    stage = DIST / f"stage-{platform_tag}"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    wheels = stage / "wheels"
    wheels.mkdir()
    run([sys.executable, "-m", "pip", "download", "-r", str(ROOT / "requirements.txt"),
         "--platform", platform_tag, "--python-version", py_version,
         "--only-binary=:all:", "-d", str(wheels)])
    # pip 按**宿主机**求值 environment marker（`sys_platform == "win32"` 在 mac 上被跳过），
    # 所以 Windows 专属依赖要单独拉，否则目标机离线装 pytest 会缺包。
    for extra in WINDOWS_ONLY:
        run([sys.executable, "-m", "pip", "download", extra, "--no-deps",
             "--platform", platform_tag, "--python-version", py_version,
             "--only-binary=:all:", "-d", str(wheels)])

    shutil.copytree(ROOT / "aatpy", stage / "aatpy",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy(ROOT / "requirements.txt", stage / "requirements.txt")
    usage = ROOT / "docs" / "09-USAGE.md"
    if not usage.is_file():
        raise SystemExit("找不到 docs/09-USAGE.md：离线包里要带 USAGE.md")
    shutil.copy(usage, stage / "USAGE.md")
    (stage / "install.cmd").write_text(INSTALL_CMD, encoding="utf-8", newline="\r\n")
    (stage / "aatpy.cmd").write_text(AATPY_CMD, encoding="utf-8", newline="\r\n")
    (stage / "README-offline.md").write_text(readme_text(), encoding="utf-8", newline="\r\n")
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
    args = ap.parse_args()

    from aatpy import __version__
    out = DIST / f"agent-auto-test-v{__version__}-python-{args.python}-{args.platform}.zip"
    path = build(args.python, args.platform, out)
    size = path.stat().st_size / 1024 / 1024
    print(f"\n完成：{path}  ({size:.1f} MB)")
    print("目标机：解压 → 双击 install.cmd → 用 aatpy.cmd 跑命令")
    return 0


if __name__ == "__main__":
    sys.exit(main())
