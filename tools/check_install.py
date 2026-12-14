"""离线包安装自检：解包后能不能真的用。

为什么要有它：v0.3.2–v0.3.5 的四个补丁版全是"装机时才暴露"的问题，
每次都是用户先踩到。这里把能自动化的部分固化下来：

1. 包内必备文件（SKILL.md / USAGE.md / requirements.txt / requirements-pytest.txt / 启动器 / wheels / IT 申请单）
2. SKILL.md 的 frontmatter 能被客户端识别
3. 解包后 `python -m aatpy version` 真能跑（包布局与 import 路径）
4. 启动器逻辑：venv 模式、.deps 模式、都缺时的兜底
5. install.cmd 里该有的关键步骤（.deps 回退、自动注册）
6. zip 内版本 == 当前版本

跑不了的部分（Windows 上真实执行 .cmd、Device Guard 放行）会在输出里写明"未覆盖"。
"""
import argparse
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TOOLS))

# 复用 check_dist 的单一事实源（不复制 13 包清单 / 资产清单）
from check_dist import REQUIRED, REQUIRED_WHEELS, win32_deps_from_wheels  # noqa: E402

INSTALL_CMD_MUST = ("AATPY_DEPS", "AATPY_NODE", "--codebuddy", "--with-venv")
INSTALL_PYTHON_CMD_MUST = ("--no-index", "--find-links wheels", "requirements-pytest.txt",
                           "--target .deps", "AATPY_DEPS", "AATPY_PY", "aatpy-mode.cmd",
                           "AATPY_NODE", "doctor", "--with-venv", "aatpy.cmd install",
                           "--codebuddy", "--dsh", "--force")
NODE_REQUIRED = ("node/node_modules/@playwright/test/cli.js",
                 "node/node_modules/@playwright/cli/playwright-cli.js")


def find_zip() -> Path | None:
    zips = sorted((ROOT / "dist").glob("*.zip"), key=lambda p: p.stat().st_mtime)
    return zips[-1] if zips else None


def check_zip(zip_path: Path, workdir: Path) -> list[str]:
    problems: list[str] = []
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        z.extractall(workdir)

    for rel in REQUIRED:
        if rel not in names:
            problems.append(f"缺文件：{rel}")
    for rel in NODE_REQUIRED:
        if rel not in names:
            problems.append(f"缺 Node 依赖：{rel}（离线跑不了用例）")
    # Python 栈 13 包闭包（复用 check_dist.REQUIRED_WHEELS；离线安装不需要联网）
    wheel_names = [n.rsplit("/", 1)[-1].lower() for n in names if n.startswith("wheels/")]

    def has_wheel(pkg: str) -> bool:
        norm = pkg.lower().replace("_", "-")
        return any(w.replace("_", "-").startswith(norm + "-") for w in wheel_names)

    for pkg in REQUIRED_WHEELS:
        if not has_wheel(pkg):
            problems.append(f"wheels/ 缺依赖：{pkg}")
    for pkg in sorted(win32_deps_from_wheels(zip_path)):
        if not has_wheel(pkg):
            problems.append(f"wheels/ 缺 win32 依赖：{pkg}")

    skill = workdir / "SKILL.md"
    if skill.is_file():
        head = skill.read_text(encoding="utf-8")[:600]
        if not head.startswith("---"):
            problems.append("SKILL.md 没有 frontmatter")
        for key in ("name:", "description:"):
            if key not in head:
                problems.append(f"SKILL.md frontmatter 缺 {key}")

    install = workdir / "install.cmd"
    if install.is_file():
        body = install.read_text(encoding="utf-8", errors="ignore")
        for token in INSTALL_CMD_MUST:
            if token not in body:
                problems.append(f"install.cmd 缺关键步骤：{token}")
    install_python = workdir / "install-python.cmd"
    if install_python.is_file():
        body = install_python.read_text(encoding="utf-8", errors="ignore")
        for token in INSTALL_PYTHON_CMD_MUST:
            if token not in body:
                problems.append(f"install-python.cmd 缺关键步骤：{token}")

    # 包内版本必须与当前实现一致
    init_py = workdir / "aatpy" / "__init__.py"
    if init_py.is_file():
        from aatpy import __version__
        got = re.search(r'__version__\s*=\s*"([^"]+)"', init_py.read_text(encoding="utf-8"))
        if not got or got.group(1) != __version__:
            problems.append(f"zip 内版本 {got.group(1) if got else '?'} != 当前 {__version__}")
    return problems


def check_skill_install(workdir: Path) -> list[str]:
    """在解包目录里跑一次 install --to，确认技能目录自带 node/ 与 mode 文件。"""
    problems: list[str] = []
    skills = workdir / "selfcheck-skills"
    proc = subprocess.run([sys.executable, "-m", "aatpy", "install", "--to", str(skills), "--name", "aat"],
                          cwd=workdir, capture_output=True, text=True,
                          env={"PYTHONPATH": str(workdir), "PATH": "/usr/bin:/bin:/usr/local/bin"})
    if proc.returncode != 0:
        return [f"install 自检失败：{(proc.stderr or proc.stdout).strip()[:150]}"]
    dest = skills / "aat"
    for rel in ("SKILL.md", "aatpy.cmd", "aatpy.sh", "aatpy-mode.cmd",
                "requirements.txt", "requirements-pytest.txt", "USAGE.md"):
        if not (dest / rel).exists():
            problems.append(f"技能目录缺 {rel}")
    mode = dest / "aatpy-mode.cmd"
    if mode.is_file() and "%~dp0" not in mode.read_text(encoding="utf-8", errors="ignore"):
        problems.append("aatpy-mode.cmd 没有用 %~dp0 相对路径（拷走后会失效）")
    if (workdir / "node" / "node_modules" / "@playwright" / "test").is_dir():
        if not (dest / "node" / "node_modules" / "@playwright" / "test").is_dir():
            problems.append("install 没把 node/ 复制进技能目录（run 会找不到 @playwright/test）")
    problems.extend(skill_boundary_problems(dest, workdir))
    return problems


def skill_boundary_problems(dest: Path, workdir: Path | None = None) -> list[str]:
    """skill 目录边界：install-python.cmd / wheels 不复制；源有 .deps 时应被复制。"""
    problems: list[str] = []
    for forbidden in ("install-python.cmd", "wheels"):
        if (dest / forbidden).exists():
            problems.append(f"技能目录不应包含 {forbidden}（install-python.cmd/wheels 只留在离线包根）")
    if workdir is not None:
        deps_src = workdir / ".deps"
        if deps_src.is_dir() and any(deps_src.iterdir()) and not (dest / ".deps").is_dir():
            problems.append("install 没把 .deps 复制进技能目录（系统 Python 模式会缺依赖）")
    return problems


def check_runs(workdir: Path) -> list[str]:
    """解包目录里真跑一次：venv 缺、.deps 缺时也应该能出 version。"""
    problems: list[str] = []
    proc = subprocess.run([sys.executable, "-m", "aatpy", "version"],
                          cwd=workdir, capture_output=True, text=True,
                          env={"PYTHONPATH": str(workdir), "PATH": "/usr/bin:/bin"})
    if proc.returncode != 0:
        problems.append(f"解包后 version 跑不起来：{(proc.stderr or proc.stdout).strip()[:120]}")
    elif "已实现" not in proc.stdout:
        problems.append("version 输出里没有命令清单")

    launcher = workdir / "aatpy.cmd"
    if launcher.is_file():
        body = launcher.read_text(encoding="utf-8", errors="ignore")
        if "aatpy-mode.cmd" not in body:
            problems.append("aatpy.cmd 没有读 aatpy-mode.cmd（venv 被拦时切不了 .deps）")
        elif ' -c "import sys"' not in body:
            problems.append("aatpy.cmd 没有先试跑解释器：被应用控制拦的 exe（4551）会被直接选中")
        elif ("if defined AATPY_DEPS" in body and 'if exist "%~dp0.venv' in body
              and body.index("if defined AATPY_DEPS") > body.index('if exist "%~dp0.venv')):
            problems.append("aatpy.cmd 先试 .venv 再试 AATPY_DEPS："
                            "用户目录下的 .venv 被应用控制拦（4551）时会直接失败")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("zip", nargs="?")
    args = ap.parse_args()
    path = Path(args.zip) if args.zip else find_zip()
    if path is None:
        print("跳过：dist/ 下没有离线包（先跑 tools/build-offline-bundle.py）")
        return 0
    if not path.is_file():
        print(f"包不存在：{path}", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory() as d:
        work = Path(d)
        problems = check_zip(path, work) + check_runs(work) + check_skill_install(work)

    if problems:
        print(f"✘ 安装自检失败（{path.name}）：")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"✔ 安装自检通过：{path.name}（文件齐、SKILL.md 可识别、解包即用、启动器与 installer 步骤到位）")
    print("  未覆盖：Windows 上真实执行 install.cmd、Device Guard 放行策略（需目标机）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
