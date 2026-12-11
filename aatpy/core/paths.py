"""项目根与常用目录。"""
from pathlib import Path

def project_root(start: str | None = None) -> Path:
    p = Path(start or ".").resolve()
    for cand in [p, *p.parents]:
        if (cand / "plan.json").exists() or (cand / ".aat").exists() or (cand / "package.json").exists():
            return cand
    return p

def aat_dir(root: Path) -> Path:
    return root / ".aat"

def runs_dir(root: Path) -> Path:
    return aat_dir(root) / "runs"

def to_rel(root: Path, p: Path) -> str:
    return Path(p).resolve().relative_to(root).as_posix()
