"""入口：python -m aatpy <command>。契约与 Node 版一致（docs/02）。"""
import sys
from aatpy.cli.main import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
