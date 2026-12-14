"""把页面元素归一成锚点（照抄 v0.2.0 的 COLLECT 与 stability 判定）。

锚点 id 规则：`anchor-<page>-<n>`；优先用 role+name 做 locator（最稳），
退回到 data-testid / label / css。
"""
import re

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
