"""离线包自检：zip 里的命令模块必须与当前 `aatpy version` 的命令一致。

用法：
    python3 tools/check_dist.py [dist/xxx.zip]

不传路径时找 dist/ 下最新的 zip；找不到就跳过（CI 不构建离线包，不当失败）。
构建脚本 tools/build-offline-bundle.py 打完包会调用同一个 verify()，
所以任何新打的包都先过这道检查，不会再出现"zip 是 8 命令旧版"。
"""
import argparse
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PREFIX = "aatpy/cli/commands/"
REQUIRED = ("SKILL.md", "USAGE.md", "DATA-MODEL.md", "CLI-CONTRACT.md",
            "requirements.txt", "requirements-pytest.txt", "install.cmd", "install-python.cmd",
            "aatpy.cmd", "IT-WHITELIST.md")

# 目标机（win32）离线安装必须能在 wheels/ 里找到的包（13 包闭包；与 requirements-pytest.txt 对齐）。
# colorama 是 pytest 的 win32 条件依赖——v0.3.2 就是漏了它，Windows 上装不上；build 显式下载。
REQUIRED_WHEELS: tuple[str, ...] = (
    "playwright", "greenlet", "pytest", "pytest-playwright",
    "python-slugify", "text-unidecode", "pytest-json-report",
    "pytest-metadata", "iniconfig", "packaging", "pluggy",
    "pygments", "colorama",
)


def expected_commands() -> list[str]:
    """当前实现里的命令（与 `aatpy version --json` 的 implemented 同源）。"""
    from aatpy.cli.registry import implemented
    return implemented()


def zip_commands(path: Path) -> list[str]:
    """zip 内 aatpy/cli/commands/*.py 的命令名（不含 __init__）。"""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
    found = set()
    for name in names:
        if not name.startswith(PREFIX) or not name.endswith(".py"):
            continue
        rel = name[len(PREFIX):]
        if "/" in rel or rel == "__init__.py":
            continue
        found.add(rel[:-3])
    return sorted(found)


def verify(path: Path) -> list[str]:
    """返回问题清单；空列表 = 通过。"""
    want = expected_commands()
    try:
        got = zip_commands(path)
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
    except FileNotFoundError:
        return [f"离线包不存在：{path}"]
    except zipfile.BadZipFile as e:
        return [f"离线包不是合法 zip：{path}（{e}）"]

    problems = []
    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    if missing:
        problems.append("zip 缺命令：" + "、".join(missing))
    if extra:
        problems.append("zip 多出命令：" + "、".join(extra))
    if len(got) != len(want):
        problems.append(f"命令数不一致：zip {len(got)} 个，当前 aatpy version {len(want)} 个")
    for required in REQUIRED:
        if required not in names:
            problems.append(f"zip 缺文件：{required}")
    wheel_names = [n.rsplit("/", 1)[-1].lower() for n in names if n.startswith("wheels/")]

    def has_wheel(pkg: str) -> bool:
        norm = pkg.lower().replace("_", "-")
        return any(w.replace("_", "-").startswith(norm + "-") for w in wheel_names)

    for pkg in REQUIRED_WHEELS:
        if not has_wheel(pkg):
            problems.append(f"wheels/ 缺依赖：{pkg}（目标机离线安装会失败）")
    for pkg in sorted(win32_deps_from_wheels(path)):
        if not has_wheel(pkg):
            problems.append(f"wheels/ 缺 win32 依赖：{pkg}（Windows 上会装不上，见 v0.3.2 的 colorama）")
    return problems


def win32_deps_from_wheels(path: Path) -> set[str]:
    """扫 zip 里所有 wheel 的 METADATA，找出 `sys_platform == "win32"` 的依赖包名。

    pip download 按**宿主机**求值 marker，所以这类依赖不会被自动拉；只能静态扫出来再补。
    """
    import re
    import zipfile as _zip
    need: set[str] = set()
    with _zip.ZipFile(path) as z:
        for name in z.namelist():
            if not (name.startswith("wheels/") and name.endswith(".whl")):
                continue
            try:
                with _zip.ZipFile(__import__("io").BytesIO(z.read(name))) as whl:
                    metas = [n for n in whl.namelist() if n.endswith(".dist-info/METADATA")]
                    if not metas:
                        continue
                    text = whl.read(metas[0]).decode("utf-8", "ignore")
            except Exception:
                continue
            for line in text.splitlines():
                if not line.startswith("Requires-Dist:"):
                    continue
                if "sys_platform == \"win32\"" not in line and "sys_platform=='win32'" not in line:
                    continue
                pkg = re.split(r"[<>=!~;\s\[]", line.split(":", 1)[1].strip(), maxsplit=1)[0]
                if pkg:
                    need.add(pkg.lower().replace("-", "_"))
    return need


def find_zip() -> Path | None:
    zips = sorted((ROOT / "dist").glob("*.zip"), key=lambda p: p.stat().st_mtime)
    return zips[-1] if zips else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("zip", nargs="?", help="离线包路径；默认 dist/ 下最新的 zip")
    args = ap.parse_args()

    path = Path(args.zip) if args.zip else find_zip()
    if path is None:
        print("跳过：dist/ 下没有离线包（CI 不构建；本机先跑 python3 tools/build-offline-bundle.py --python 3.12）")
        return 0

    want = expected_commands()
    problems = verify(path)
    if problems:
        print(f"✖ 离线包与当前代码不一致：{path}")
        for problem in problems:
            print(f"  - {problem}")
        print("修复：python3 tools/build-offline-bundle.py --python 3.12")
        return 1

    size = path.stat().st_size / 1024 / 1024
    print(f"OK：{path.name} · {len(want)} 个命令与 aatpy version 一致 · {size:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
