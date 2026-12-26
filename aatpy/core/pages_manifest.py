"""项目级探索清单 `.aat/pages.json` 的读写与行归一（#238 A/B）。

项目清单复用 `--from-pages` 的 `{"pages":[...]}` 形状：行字段与普通 pages 文件一致
（`name` / `url` / `targets` / `needsRecon`），另由工具维护 additive `lastRecon`
（B 增量复用用）。本模块只做纯读写/归一辅助；错误沿用既有
`content.pages-missing` / `content.no-pages`。
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from aatpy.core.anchors import COLLECT_JS, anchor_digest
from aatpy.core.errors import content
from aatpy.core.redact import redact_url

PROJECT_PAGES_REL = ".aat/pages.json"
PROJECT_PAGES_FIX = ('页面清单示例：aatpy recon --from-pages pages.json；'
                     '项目级清单固定在 .aat/pages.json（格式 [{"name":"order-list","url":"https://site/#/order/list"}] '
                     '或 {"pages":[{"url":"/order/list","targets":["查询"]}]}；相对 URL 需 baseUrl）')


def project_pages_path(root) -> Path:
    return Path(root) / ".aat" / "pages.json"


def is_project_pages(root, path) -> bool:
    """输入路径解析后是否就是项目级清单 `.aat/pages.json`（增量模式的入口）。"""
    try:
        return Path(path).resolve() == project_pages_path(root).resolve()
    except OSError:
        return False


def read_project_pages(root) -> list:
    """读项目级清单；不存在 → []；坏文件/形状错 → content.pages-missing；空 → content.no-pages。"""
    path = project_pages_path(root)
    if not path.exists():
        return []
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


def write_project_pages(root, rows: list) -> Path:
    """规范写回项目清单（deterministic JSON；同目录临时文件 + os.replace，避免半写）。"""
    path = project_pages_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {"schemaVersion": 1, "pages": rows}
    payload = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".pages-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path


def row_content(row: dict) -> dict:
    """行的用户内容（不含工具维护的 `lastRecon`），用于判断行是否变化。"""
    return {k: v for k, v in row.items() if k != "lastRecon"}


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def page_fingerprint(*, page: str, url: str, targets: list[str], target_source: str | None,
                     aria_script: str | None) -> str:
    """增量复用的行指纹：解析后 URL、有效 targets/source、ARIA 脚本、采集器摘要。

    只用于判断“上次写 facts 时的配置是否仍一致”；不进 plan_hash/lock/anchorDigest。
    """
    doc = {
        "page": page,
        "url": url,
        "targets": list(targets or []),
        "targetSource": target_source or "",
        "aria": hashlib.sha256((aria_script or "").encode("utf-8")).hexdigest() if aria_script else "",
        "collector": hashlib.sha256(COLLECT_JS.encode("utf-8")).hexdigest(),
    }
    return "sha256:" + hashlib.sha256(_canon(doc).encode("utf-8")).hexdigest()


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
                   target_source: str | None, aria_script: str | None) -> dict | None:
    """校验旧 facts 是否可原样复用（#238 B）；通过返回可追溯字段，否则 None（必须重探）。

    复用条件（全部满足）：
    - 行有 `lastRecon` 且行指纹与当前一致（解析后 URL、有效 targets/source、aria/采集器）；
    - `.aat/facts/<page>.json` 存在、合法、schemaVersion=1、page/URL 匹配；
    - facts 有 `collectedAt`，`anchorDigest` 与现算 `anchor_digest(anchors)` 及行元数据都一致。

    这是本地清单 + facts 摘要自洽校验，不是在线 DOM 改版检测；要强制重探用 `needsRecon:true`。
    """
    meta = row.get("lastRecon") if isinstance(row, dict) else None
    if not isinstance(meta, dict):
        return None
    fingerprint = page_fingerprint(page=page, url=url, targets=targets,
                                   target_source=target_source, aria_script=aria_script)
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
