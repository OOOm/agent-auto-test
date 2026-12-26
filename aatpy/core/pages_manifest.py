"""项目级探索清单 `.aat/pages.json` 的读写与行归一（#238 A/B）。

项目清单复用 `--from-pages` 的 `{"pages":[...]}` 形状：行字段与普通 pages 文件一致
（`name` / `url` / `targets` / `needsRecon`），另由工具维护 additive `lastRecon`
（B 增量复用用）。本模块只做纯读写/归一辅助；错误沿用既有
`content.pages-missing` / `content.no-pages`。
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import time
from pathlib import Path

from aatpy.core.anchors import COLLECT_JS, anchor_digest
from aatpy.core.errors import content
from aatpy.core.redact import redact_url

PROJECT_PAGES_REL = ".aat/pages.json"
PROJECT_KEY_REL = ".aat/pages.key"
PROJECT_LOCK_REL = ".aat/pages.lock"
PROJECT_FILE_MODE = 0o600
PROJECT_PAGES_FIX = ('页面清单示例：aatpy recon --from-pages pages.json；'
                     '项目级清单固定在 .aat/pages.json（格式 [{"name":"order-list","url":"https://site/#/order/list"}] '
                     '或 {"pages":[{"url":"/order/list","targets":["查询"]}]}；相对 URL 需 baseUrl）')


def project_pages_path(root) -> Path:
    return Path(root) / ".aat" / "pages.json"


def project_key_path(root) -> Path:
    return Path(root) / ".aat" / "pages.key"


def project_lock_path(root) -> Path:
    return Path(root) / ".aat" / "pages.lock"


def _reject_aat_symlink(root) -> None:
    """项目状态目录 `.aat` 本身是符号链接时拒绝（防清单/密钥/锁被重定向到项目根外）。"""
    aat = Path(root) / ".aat"
    if aat.is_symlink():
        raise content("项目状态目录 .aat 不能是符号链接（拒绝跟随/写入）",
                      code="content.pages-missing",
                      fix="把 .aat 换成普通目录（或删除该符号链接后重跑 recon 重建）")


def _reject_symlink(path: Path, label: str) -> None:
    if path.is_symlink():
        raise content(f"{label} 不能是符号链接：{path.name}（拒绝跟随/覆盖）",
                      code="content.pages-missing",
                      fix="把该符号链接换成普通文件，或删除后重跑 recon 重建")


def _stricter_mode(path: Path, default: int = PROJECT_FILE_MODE) -> int:
    """既有普通文件的权限若比 `default` 更严（位是 default 的子集且 owner 可读）则保留，否则收紧到 default。

    owner 不可读的病理 mode（0000/0200/0100 等）不保留——否则密钥/清单会读不出来，导致每次重探。
    """
    try:
        if path.is_symlink() or not path.is_file():
            return default
        old = os.stat(path).st_mode & 0o777
    except OSError:
        return default
    return old if (old & ~default) == 0 and (old & 0o400) else default


@contextlib.contextmanager
def project_pages_lock(root):
    """跨进程项目清单锁（`.aat/pages.lock`，0600）：串行化清单读取→合并→写回。

    POSIX 用 `fcntl.flock`；Windows 用 `msvcrt.locking`（1 字节非阻塞轮询）。
    锁在命令结束时释放（OS 也会在进程退出时释放）；同进程内并行 worker 只共用一把锁。
    `.aat` 目录/锁文件为符号链接、锁文件不是普通文件 → `content.pages-missing`。
    既有更严权限保留（如 0400）；新文件 0600（Windows 的 0600 不映射 ACL，仅 POSIX 位）。
    """
    path = project_lock_path(root)
    _reject_aat_symlink(root)
    _reject_symlink(path, "项目级页面锁")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise content("无法创建项目状态目录 .aat（项目只读或无权限）",
                      code="content.pages-missing",
                      fix="确认项目目录可写；或把 .aat 建成可写普通目录") from None
    if path.exists() and not path.is_file():
        raise content("项目级页面锁不是普通文件：.aat/pages.lock",
                      code="content.pages-missing",
                      fix="删除 .aat/pages.lock 后重跑 recon（不要把它建成目录/设备）")
    existed = path.exists()
    mode = _stricter_mode(path) if existed else PROJECT_FILE_MODE
    try:
        fh = open(path, "a+b")
    except OSError:
        # 权限只读（EACCES）或只读挂载（EROFS）等：新锁/Windows 直接映射为 content.pages-missing。
        if os.name == "nt" or not existed:
            raise content("无法写入项目级页面锁 .aat/pages.lock（项目只读或无权限）",
                          code="content.pages-missing",
                          fix="确认项目目录/.aat 可写；或删除只读的 .aat/pages.lock 后重跑 recon") from None
        # 既有锁文件被收紧为只读（如 0400）：POSIX flock 在只读 fd 上也能加锁。
        try:
            fh = open(path, "rb")
        except OSError:
            raise content("项目级页面锁不可读：.aat/pages.lock",
                          code="content.pages-missing",
                          fix="把 .aat/pages.lock 换成可读普通文件（0600）后重跑 recon") from None
    try:
        if not existed or (os.stat(path).st_mode & 0o777) & ~mode:
            try:
                os.chmod(path, PROJECT_FILE_MODE if not existed else mode)
            except OSError:
                pass
        if os.name == "nt":
            import msvcrt
            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:
                fh.write(b"\0")
                fh.flush()
            fh.seek(0)
            while True:
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.05)
            try:
                yield
            finally:
                try:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
    finally:
        fh.close()


def _cleanup_temp_files(directory: Path) -> None:
    """清理上次异常退出可能残留的 `.pages-*.tmp`（调用方需持有项目清单锁）。"""
    try:
        for tmp in directory.glob(".pages-*.tmp"):
            try:
                tmp.unlink()
            except OSError:
                pass
    except OSError:
        pass


def _atomic_write_text(path: Path, payload: str, *, mode: int = PROJECT_FILE_MODE) -> None:
    """同目录临时文件 → fsync → chmod → os.replace；异常清理临时文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".pages-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        try:
            os.chmod(tmp_name, mode)
        except OSError:
            pass
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def read_pages_key(root) -> bytes | None:
    """读项目 HMAC 密钥（`.aat/pages.key`，64 hex）；不存在/无效 → None；符号链接/非普通文件拒绝。"""
    _reject_aat_symlink(root)
    path = project_key_path(root)
    if not path.exists() and not path.is_symlink():
        return None
    _reject_symlink(path, "项目级页面密钥")
    if not path.is_file():
        raise content("项目级页面密钥不是普通文件：.aat/pages.key",
                      code="content.pages-missing", fix=PROJECT_PAGES_FIX)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    text = text.strip()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", text):
        return None
    return bytes.fromhex(text)


def ensure_pages_key(root) -> bytes:
    """读现有密钥；缺失/无效则生成新密钥（仅内存，写回时落盘；旧指纹会因此重探）。"""
    key = read_pages_key(root)
    return key if key is not None else secrets.token_bytes(32)


def write_pages_key(root, key: bytes) -> Path:
    """原子写入项目密钥（新文件 0600；已有相同内容不重写；符号链接拒绝；保留更严 mode）。"""
    _reject_aat_symlink(root)
    path = project_key_path(root)
    _reject_symlink(path, "项目级页面密钥")
    if path.exists() and read_pages_key(root) == key:
        mode = _stricter_mode(path)
        try:
            os.chmod(path, mode)
        except OSError:
            pass
        return path
    _atomic_write_text(path, key.hex() + "\n", mode=_stricter_mode(path))
    return path


def is_project_pages(root, path) -> bool:
    """输入路径解析后是否就是项目级清单 `.aat/pages.json`（增量模式的入口）。"""
    try:
        return Path(path).resolve() == project_pages_path(root).resolve()
    except OSError:
        return False


def read_project_pages(root) -> list:
    """读项目级清单；不存在 → []；坏文件/形状错 → content.pages-missing；空 → content.no-pages。"""
    _reject_aat_symlink(root)
    path = project_pages_path(root)
    if not path.exists() and not path.is_symlink():
        return []
    _reject_symlink(path, "项目级页面清单")
    if not path.is_file():
        raise content("项目级页面清单不是普通文件：.aat/pages.json",
                      code="content.pages-missing", fix=PROJECT_PAGES_FIX)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        raise content("项目级页面清单不可读或不是 UTF-8：.aat/pages.json",
                      code="content.pages-missing", fix=PROJECT_PAGES_FIX) from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise content("项目级页面清单不是合法 JSON：.aat/pages.json",
                      code="content.pages-missing", fix=PROJECT_PAGES_FIX) from None
    if isinstance(data, dict):
        pages = data.get("pages")
        if not isinstance(pages, list):
            raise content('项目级页面清单根必须是数组或 {"pages":[...]}',
                          code="content.pages-missing", fix=PROJECT_PAGES_FIX)
    elif isinstance(data, list):
        pages = data
    else:
        raise content('项目级页面清单根必须是数组或 {"pages":[...]}',
                      code="content.pages-missing", fix=PROJECT_PAGES_FIX)
    if not pages:
        raise content("项目级页面清单为空：.aat/pages.json", code="content.no-pages",
                      fix=PROJECT_PAGES_FIX)
    return pages


def write_project_pages(root, rows: list, *, key: bytes | None = None) -> Path:
    """规范写回项目清单（deterministic JSON；临时文件 + os.replace；0600/保留更严；清理残留 .pages-*.tmp）。"""
    _reject_aat_symlink(root)
    path = project_pages_path(root)
    _reject_symlink(path, "项目级页面清单")
    if key is not None:
        write_pages_key(root, key)
    doc = {"schemaVersion": 1, "pages": rows}
    payload = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    _atomic_write_text(path, payload, mode=_stricter_mode(path))
    _cleanup_temp_files(path.parent)
    return path


def row_content(row: dict) -> dict:
    """行的用户内容（不含工具维护的 `lastRecon`），用于判断行是否变化。"""
    return {k: v for k, v in row.items() if k != "lastRecon"}


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def page_fingerprint(*, page: str, url: str, targets: list[str], target_source: str | None,
                     aria_script: str | None, key: bytes,
                     auth: str = "none", session: str = "") -> str:
    """增量复用的行指纹（项目密钥 HMAC-SHA256）：解析后 URL、有效 targets/source、ARIA、
    采集器摘要、auth-state 内容/过期状态、session 名。

    只用于判断“上次写 facts 时的配置是否仍一致”；不进 plan_hash/lock/anchorDigest。
    密钥在 `.aat/pages.key`（不写进清单）；旧 `sha256:` 指纹不再匹配 → 一次重探后刷新。
    """
    doc = {
        "page": page,
        "url": url,
        "targets": list(targets or []),
        "targetSource": target_source or "",
        "aria": hashlib.sha256((aria_script or "").encode("utf-8")).hexdigest() if aria_script else "",
        "collector": hashlib.sha256(COLLECT_JS.encode("utf-8")).hexdigest(),
        "auth": auth or "none",
        "session": session or "",
    }
    mac = hmac.new(key, _canon(doc).encode("utf-8"), hashlib.sha256).hexdigest()
    return "hmac-sha256:" + mac


def build_last_recon(*, facts: dict, fingerprint: str) -> dict:
    """成功写 facts 后记录到项目清单行的复用元数据（additive）。"""
    return {
        "at": facts.get("collectedAt"),
        "facts": f".aat/facts/{facts.get('page')}.json",
        "anchors": len(facts.get("anchors") or []),
        "anchorDigest": facts.get("anchorDigest"),
        "fingerprint": fingerprint,
        "runId": facts.get("runId"),
    }


def check_reusable(root, *, row: dict, page: str, url: str, targets: list[str],
                   target_source: str | None, aria_script: str | None, key: bytes,
                   auth: str = "none", session: str = "") -> dict | None:
    """校验旧 facts 是否可原样复用（#238 B）；通过返回可追溯字段，否则 None（必须重探）。

    复用条件（全部满足）：
    - 行有 `lastRecon` 且行指纹与当前一致（解析后 URL、有效 targets/source、aria/采集器、
      auth-state 内容/过期状态、session 名）；
    - `.aat/facts/<page>.json` 存在、合法、schemaVersion=1、page/URL 匹配；
    - facts 有 `collectedAt`，`anchorDigest` 与现算 `anchor_digest(anchors)` 及行元数据都一致。

    这是本地清单 + facts 摘要自洽校验，不是在线 DOM 改版检测；要强制重探用 `needsRecon:true`。
    auth 文件不可读或 JWT 已过期（auth token `unreadable` / `*:expired`）永不复用。
    """
    meta = row.get("lastRecon") if isinstance(row, dict) else None
    if not isinstance(meta, dict):
        return None
    if auth == "unreadable" or str(auth).endswith(":expired"):
        return None
    fingerprint = page_fingerprint(page=page, url=url, targets=targets,
                                   target_source=target_source, aria_script=aria_script,
                                   key=key, auth=auth, session=session)
    if meta.get("fingerprint") != fingerprint:
        return None
    meta_digest = meta.get("anchorDigest")
    if not isinstance(meta_digest, str) or not meta_digest:
        return None
    facts_path = Path(root) / ".aat" / "facts" / f"{page}.json"
    if not facts_path.is_file():
        return None
    try:
        facts = json.loads(facts_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(facts, dict):
        return None
    if facts.get("schemaVersion") != 1:
        return None
    if facts.get("page") != page:
        return None
    if facts.get("url") != redact_url(url):
        return None
    anchors = facts.get("anchors")
    if not isinstance(anchors, list) or any(not isinstance(a, dict) for a in anchors):
        return None
    collected = facts.get("collectedAt")
    if not isinstance(collected, str) or not collected:
        return None
    digest = facts.get("anchorDigest")
    if not isinstance(digest, str) or digest != meta_digest:
        return None
    try:
        actual = anchor_digest(anchors)
    except (KeyError, TypeError):
        return None
    if actual != digest:
        return None
    return {
        "reusedFrom": f".aat/facts/{page}.json",
        "anchors": len(anchors),
        "anchorDigest": digest,
        "collectedAt": collected,
    }


def canonical_row(raw: dict, *, page: str, raw_url: str, keep_meta=None) -> dict:
    """把输入行归一成项目清单行：`name`/`url`/`targets`/`needsRecon` + 用户额外字段。

    - `url` 统一成输入里真正生效的 `url`/`href` 原文（相对 URL 保持相对，复用按当前 baseUrl 解析）；
    - `targets` / `needsRecon` 保留用户写法（加载时仍走既有校验/归一）；
    - `lastRecon` 只在 `keep_meta` 给出时写入（B 的复用元数据由调用方判定是否仍有效）。
    """
    row = {k: v for k, v in raw.items()
           if k not in ("name", "url", "href", "targets", "needsRecon", "lastRecon")}
    row["name"] = page
    row["url"] = raw_url
    if "targets" in raw:
        row["targets"] = raw["targets"]
    if "needsRecon" in raw:
        row["needsRecon"] = raw["needsRecon"]
    if keep_meta is not None:
        row["lastRecon"] = keep_meta
    return row
