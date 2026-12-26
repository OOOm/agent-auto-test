"""项目级探索清单 `.aat/pages.json` 的读写与行归一（#238 A/B）。

项目清单复用 `--from-pages` 的 `{"pages":[...]}` 形状：行字段与普通 pages 文件一致
（`name` / `url` / `targets` / `needsRecon`），另由工具维护 additive `lastRecon`
（B 增量复用用）。本模块只做纯读写/归一辅助；错误沿用既有
`content.pages-missing` / `content.no-pages`。
"""
from __future__ import annotations

import json
from pathlib import Path

from aatpy.core.errors import content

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
    if not path.is_file():
        return []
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
    """规范写回项目清单（deterministic JSON；不写时间戳/非确定字段）。"""
    path = project_pages_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {"schemaVersion": 1, "pages": rows}
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def row_content(row: dict) -> dict:
    """行的用户内容（不含工具维护的 `lastRecon`），用于判断行是否变化。"""
    return {k: v for k, v in row.items() if k != "lastRecon"}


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
