"""把页面元素归一成锚点（照抄 v0.2.0 的 COLLECT 与 stability 判定）。

锚点 id 规则：`anchor-<page>-<n>`；优先用 role+name 做 locator（最稳），
退回到 data-testid / label / css。
"""
import hashlib
import json
import re
from urllib.parse import urlsplit


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def anchor_digest(anchors: list[dict]) -> str:
    """每页锚点摘要：{id: locator} 的规范 JSON sha256（只取 id/locator，不含顺序/其它字段）。"""
    mapping = {a["id"]: a["locator"] for a in anchors}
    return "sha256:" + hashlib.sha256(_canon(mapping).encode("utf-8")).hexdigest()


COLLECT_JS = """
() => {
  const nodes = [...document.querySelectorAll(
    'a[href], button, input, select, textarea, [role], [data-testid], h1, h2, h3, table, img[alt]',
  )];
  return nodes.map((el) => {
    const label = el.labels?.[0]?.innerText ?? el.closest('label')?.innerText ?? '';
    return {
      tag: el.tagName.toLowerCase(),
      id: el.id || '',
      testid: el.getAttribute('data-testid') || '',
      role: el.getAttribute('role') || '',
      type: (el.getAttribute('type') || '').toLowerCase(),
      nameAttr: el.getAttribute('name') || '',
      ariaLabel: el.getAttribute('aria-label') || '',
      placeholder: el.getAttribute('placeholder') || '',
      label: label.trim(),
      text: (el.innerText || '').trim(),
      visible: !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length),
      ariaPatched: el.hasAttribute('data-aat-aria-patched'),
      rect: (() => { const r = el.getBoundingClientRect();
        return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) }; })(),
    };
  }).filter((e) => e.visible);
}
"""


def _display_name_raw(node: dict) -> str:
    """可见名（ariaLabel > label > placeholder > text > nameAttr > id > testid），空白归一成单空格。"""
    for key in ("ariaLabel", "label", "placeholder", "text", "nameAttr", "id", "testid"):
        if node.get(key):
            return re.sub(r"\s+", " ", str(node[key]).strip())
    return str(node.get("tag", "el"))


def _display_name(node: dict) -> str:
    return _display_name_raw(node)[:40]


def _role(node: dict) -> str:
    if node.get("role"):
        return node["role"]
    tag = node.get("tag")
    if tag == "button":
        return "button"
    if tag == "a":
        return "link"
    if tag == "select":
        return "combobox"
    if tag == "textarea":
        return "textbox"
    if tag == "input":
        t = node.get("type") or "text"
        return {"text": "textbox", "email": "textbox", "password": "textbox",
                "search": "searchbox", "checkbox": "checkbox", "radio": "radio"}.get(t, "textbox")
    if tag in ("h1", "h2", "h3"):
        return "heading"
    if tag == "table":
        return "table"
    if tag == "img":
        return "img"
    return ""


def _css_selector(node: dict) -> str:
    """给一个「建议的 CSS 选择器」（hint）：id → testid → name → placeholder → aria-label → tag。

    只给 `login --*-selector` / 手工排查参考；不保证唯一（同名元素要自己加限定）。
    """
    tag = str(node.get("tag") or "input")
    nid = str(node.get("id") or "").strip()
    if nid:
        return f"#{nid}" if re.match(r"^[A-Za-z_][A-Za-z0-9_-]*$", nid) else f'[id="{nid}"]'
    for key, attr in (("testid", "data-testid"), ("nameAttr", "name"),
                      ("placeholder", "placeholder"), ("ariaLabel", "aria-label")):
        value = str(node.get(key) or "").strip()
        if value:
            return f'{tag}[{attr}="{value.replace(chr(34), chr(92) + chr(34))}"]'
    return tag or ""


def to_anchor(node: dict, index: int, page: str, *, semantic_source: bool = False) -> dict:
    raw_name = _display_name_raw(node)
    name = raw_name[:40]
    role = _role(node)
    exact = False
    if role and name:
        # v0.9.10（0.9.6 反馈 2.1）：getByRole 的 name 默认是**子串**匹配 —— 「查询」会命中
        # 隐藏菜单项「诉讼查询」（它不在锚点里，0.9.8 的锚点间冲突检测看不到）→ 默认 exact: true。
        # 只在 name 被截断（>40 字）时不能 exact（对不上全文），退回子串匹配。
        exact = len(raw_name) <= 40
        locator = (f"getByRole('{role}', {{ name: '{name}', exact: true }})" if exact
                   else f"getByRole('{role}', {{ name: '{name}' }})")
        stability = "high"
    elif node.get("testid"):
        locator = f"getByTestId('{node['testid']}')"
        stability = "high"
    elif node.get("label"):
        locator = f"getByLabel('{node['label']}')"
        stability = "high"
    elif node.get("placeholder"):
        locator = f"getByPlaceholder('{node['placeholder']}')"
        stability = "medium"
    elif node.get("id"):
        locator = f"locator('#{node['id']}')"
        stability = "medium"
    else:
        locator = f"locator('{node.get('tag', '*')}')"
        stability = "low"

    anchor = {
        "id": f"anchor-{page}-{index}",
        "locator": locator,
        "source": "recon",
        "stability": stability,
    }
    if semantic_source:
        anchor["semanticSource"] = "patched" if node.get("ariaPatched") else "native"
    if role:
        anchor["role"] = role
    if name:
        anchor["name"] = name
    if exact:
        anchor["exact"] = True
    if node.get("tag"):
        anchor["tag"] = node["tag"]
    css = _css_selector(node)
    if css:
        anchor["css"] = css
    if node.get("rect"):
        anchor["rect"] = node["rect"]
    return anchor


def dedupe(anchors: list[dict]) -> list[dict]:
    """同一个 locator 只留第一个（避免同一按钮多个锚点）。"""
    seen, out = set(), []
    for a in anchors:
        key = a["locator"]
        if key in seen:
            continue
        seen.add(key)
        out.append(a)
    return out


def page_slug(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", str(name or "page")).strip("-").lower()
    return s or "page"


def page_name_from_url(url: str) -> str:
    """默认 page 名：只从 URL 的 hash 路由 / path 末段取，userinfo 与 query 不参与。

    顺序（R6）：
    1. fragment 里像路由的部分（`#/order/list?token=...` → `list`；`#/login` → `login`）；
       `#access_token=...` 这类纯 query fragment 不算路由；
    2. path 末段（`/order/list?token=...` → `list`）；
    3. host[:port]（去掉 userinfo，如 `https://u:p@site.example/` → `site.example`）。
    返回原始片段（可能含 `.`/`:`），调用方仍需 `page_slug` 归一；解析失败返回 ""。
    """
    try:
        parts = urlsplit(str(url or ""))
    except ValueError:
        return ""
    frag = parts.fragment or ""
    route_part = frag.split("?", 1)[0].strip()
    route = route_part.strip("/")
    route_ok = bool(route) and "=" not in route and "&" not in route
    path = (parts.path or "").rstrip("/")
    path_seg = path.rsplit("/", 1)[-1].strip()
    # hash 路由优先于 path：path 为空（hash 路由站点常见）或 fragment 本身以 `/`/含多段表示路由；
    # 普通锚点（`/order/list#section`）仍用 path。
    if route_ok and (not path_seg or route_part.startswith("/") or "/" in route_part):
        return route.rsplit("/", 1)[-1].strip()
    if path_seg:
        return path_seg
    if route_ok:
        return route.rsplit("/", 1)[-1].strip()
    return parts.netloc.rpartition("@")[2]


# ---------------- O2（#140）：锚点按文案过滤 --------------------------------
# 只在 dedupe 之后对 anchors 做保序子集过滤；不改 ID/顺序/locator/exact。
# 归一化：trim + 内部空白归一 + 拉丁 casefold（CJK 原样）；匹配为「显示 name 包含 target」子串 OR。


def normalize_filter_text(value: str) -> str:
    """O2 归一化：trim、内部空白压成单空格、拉丁 casefold（中文原样）。"""
    return re.sub(r"\s+", " ", str(value or "").strip()).casefold()


def parse_only_text(raw) -> list[str]:
    """解析 `--only-text`：按 ASCII/全角逗号分割；归一化、去空；保持输入顺序（保留重复项）。"""
    text = str(raw or "")
    out: list[str] = []
    for part in re.split(r"[,，]", text):
        norm = normalize_filter_text(part)
        if norm:
            out.append(norm)
    return out


def normalize_page_targets(raw) -> list[str]:
    """解析 `--from-pages` 页面的 targets 列表：逐项字符串归一化、去空；不按逗号再拆。"""
    if not isinstance(raw, list):
        raise ValueError("targets 必须是字符串数组")
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise ValueError("targets 条目必须是字符串")
        norm = normalize_filter_text(item)
        if norm:
            out.append(norm)
    return out


def filter_anchors(anchors: list[dict], targets: list[str], source: str,
                   redact=lambda text: text) -> tuple[list[dict], dict, list[str]]:
    """按文案保留锚点：dedupe 后的顺序/ID 不变；targets 非空才调用。

    返回 (kept_anchors, filter_meta, warnings)。
    - matching 用归一化原始 targets；存储的 filter.targets 用 redact 后的文本（脱敏）；
    - kept==0 → warnings=["filter-no-match"]；kept>10 → ["filter-over-target"]；不硬截断。
    """
    before = len(anchors)
    kept: list[dict] = []
    for anchor in anchors:
        name = normalize_filter_text(anchor.get("name") or "")
        if any(target in name for target in targets):
            kept.append(anchor)
    dropped = before - len(kept)
    warnings: list[str] = []
    if not kept:
        warnings.append("filter-no-match")
    elif len(kept) > 10:
        warnings.append("filter-over-target")
    meta = {
        "targets": [redact(t) for t in targets],
        "before": before,
        "kept": len(kept),
        "dropped": dropped,
        "source": source,
    }
    return kept, meta, warnings
