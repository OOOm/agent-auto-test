"""入口：python -m aatpy <command>。契约与 Node 版一致（docs/02）。"""
import sys

MIN = (3, 10)
if sys.version_info < MIN:
    sys.stderr.write(
        f"env.python-too-old: 需要 Python {MIN[0]}.{MIN[1]}+，当前 {sys.version.split()[0]}\n"
        f"修复：换一个 Python 3.10+ 的解释器（python3.12 之类）再跑\n"
    )
    sys.exit(3)

from aatpy.cli.main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
