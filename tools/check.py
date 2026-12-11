"""一条命令跑完 Python 侧的离线检查：语法编译 + unittest。"""
import compileall
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    print(f"python {sys.version.split()[0]}")
    if sys.version_info < (3, 10):
        print(f"跳过：需要 Python 3.10+，本机是 {sys.version.split()[0]}")
        return 0

    if not compileall.compile_dir(ROOT / "aatpy", quiet=1):
        print("✖ 语法编译失败")
        return 1
    print("✔ 语法编译")

    loader = unittest.TestLoader()
    suite = loader.discover(str(ROOT / "tests-py"))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful():
        return 1
    print("✔ unittest")
    return 0


if __name__ == "__main__":
    sys.exit(main())
