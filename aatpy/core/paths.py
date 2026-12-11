"""项目根与常用目录。"""
from pathlib import Path

def project_root(start: str | None = None) -> Path:
    """与 Node 版一致：就是当前目录（不向上搜索），避免在子目录里误操作父项目的清单。"""
    return Path(start or ".").resolve()

def aat_dir(root: Path) -> Path:
    return root / ".aat"

def runs_dir(root: Path) -> Path:
    return aat_dir(root) / "runs"

def logs_dir(root: Path) -> Path:
    return aat_dir(root) / "logs"

def to_rel(root: Path, p: Path) -> str:
    return Path(p).resolve().relative_to(root).as_posix()
