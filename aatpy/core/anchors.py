"""把页面元素归一成锚点（照抄 v0.2.0 的 COLLECT 与 stability 判定）。

锚点 id 规则：`anchor-<page>-<n>`；优先用 role+name 做 locator（最稳），
退回到 data-testid / label / css。
"""
import re
from urllib.parse import urlsplit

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
      rect: (() => { const r = el.getBoundingClientRect();
        return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) }; })(),
    };
  }).filter((e) => e.visible);
}
"""


def _display_name(node: dict) -> str:
    for key in ("ariaLabel", "label", "placeholder", "text", "nameAttr", "id", "testid"):
        if node.get(key):
            return str(node[key]).strip()[:40]
    return node.get("tag", "el")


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


def to_anchor(node: dict, index: int, page: str) -> dict:
    name = _display_name(node)
    role = _role(node)
    if role and name:
        locator = f"getByRole('{role}', {{ name: '{name}' }})"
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
    if role:
        anchor["role"] = role
    if name:
        anchor["name"] = name
    if node.get("tag"):
        anchor["tag"] = node["tag"]
    css = _css_selector(node)
    if css:
        anchor["css"] = css
    if node.get("rect"):
        anchor["rect"] = node["rect"]
    return anchor


def disambiguate_exact(anchors: list[dict]) -> list[dict]:
    """getByRole 的 name 默认是**子串**匹配：若某个锚点的 name 是另一个锚点 name 的子串
    （如「查询」⊂「查询派工人员信息」），`getByRole('button', { name: '查询' })` 会命中 2 个
    元素 → strict mode violation（0.9.6 实测）。

    只在真有子串冲突时给短的那个加 `exact: true`（并写 `exact: True` 供 Python gen 用），
    无冲突的锚点保持原来的宽松匹配，避免改变既有行为。
    """
    names = {a.get("name") for a in anchors if a.get("role") and a.get("name")}
    for a in anchors:
        name = a.get("name")
        if not a.get("role") or not isinstance(name, str) or not name or a.get("exact"):
            continue
        if any(other != name and name in other for other in names):
            loc = a.get("locator") or ""
            suffix = " })"
            if loc.startswith("getByRole(") and loc.endswith(suffix):
                a["locator"] = loc[: -len(suffix)] + ", exact: true })"
                a["exact"] = True
    return anchors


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
