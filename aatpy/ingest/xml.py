"""OOXML 的极简 XML 读法：只按 localName 取元素与属性。

与 Node 版 `src/ingest/xml.mjs` 的约定一致：不解析命名空间前缀，
一律按 localName 匹配（`{uri}tag` / `prefix:tag` 都能认）。
"""
import xml.etree.ElementTree as ET


def parse_xml(text):
    """解析 XML 文本/字节。坏 XML 统一抛 ValueError，由上层按 parse.failed 记。"""
    try:
        return ET.fromstring(text)
    except ET.ParseError as err:
        raise ValueError(f"XML 解析失败：{err}") from err


def local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    if ":" in tag:
        return tag.rsplit(":", 1)[-1]
    return tag


def children(node, name: str):
    if node is None:
        return []
    return [c for c in node if local_name(c.tag) == name]


def child(node, name: str):
    if node is None:
        return None
    for c in node:
        if local_name(c.tag) == name:
            return c
    return None


def find_all(node, name: str, out=None):
    """深度优先找所有同名后代（不含 node 自己）。"""
    out = [] if out is None else out
    if node is None:
        return out
    for c in node:
        if local_name(c.tag) == name:
            out.append(c)
        find_all(c, name, out)
    return out


def first(node, name: str):
    hits = find_all(node, name)
    return hits[0] if hits else None


def leaf_text(node) -> str:
    """只取当前层叶子文本，用于 <w:p> 这类"段落 > 多个 run"的结构。"""
    if node is None:
        return ""
    if not len(node):
        return node.text or ""
    return "".join(leaf_text(c) for c in node)


def attr(node, name: str):
    """忽略命名空间前缀读属性：`val` 与 `w:val` / `{uri}val` 都能取到。"""
    if node is None:
        return None
    if name in node.attrib:
        return node.attrib[name]
    for key, value in node.attrib.items():
        if key.endswith(f"}}{name}") or key.endswith(f":{name}"):
            return value
    return None
