"""把候选锚点画到截图上去，供"拿不准时问人"。

不引图像库：生成一个 HTML（截图当背景 + 绝对定位的编号红框），
用系统浏览器截一张图就完事。
"""
import html
from pathlib import Path

PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
  body{{margin:0;background:#fff}}
  .wrap{{position:relative;display:inline-block}}
  .shot{{display:block;max-width:1180px}}
  .box{{position:absolute;border:2.5px solid #d1242f;border-radius:6px;background:rgba(209,36,47,.10)}}
  .tag{{position:absolute;background:#d1242f;color:#fff;font:700 13px/1.5 -apple-system,"PingFang SC",sans-serif;
        padding:1px 7px;border-radius:5px;box-shadow:0 1px 4px rgba(0,0,0,.3)}}
  .cap{{font:13px/1.6 -apple-system,"PingFang SC",sans-serif;color:#57606a;padding:8px 2px}}
</style></head><body>
<div class="wrap">
  <img class="shot" src="{img}">
  {boxes}
</div>
<div class="cap">{caption}</div>
</body></html>"""


def build_html(image_path: Path, candidates: list[dict], question: str, scale: float = 1.0) -> str:
    boxes = []
    for i, c in enumerate(candidates, start=1):
        r = c.get("rect") or {}
        x, y = r.get("x", 0) * scale, r.get("y", 0) * scale
        w, h = max(r.get("w", 0) * scale, 8), max(r.get("h", 0) * scale, 8)
        label = f"{i}. {c.get('role') or 'el'} · {c.get('name') or ''}"
        boxes.append(
            f'<div class="box" style="left:{x:.0f}px;top:{y:.0f}px;width:{w:.0f}px;height:{h:.0f}px"></div>'
            f'<div class="tag" style="left:{x:.0f}px;top:{max(y - 22, 0):.0f}px">{html.escape(label)}</div>'
        )
    return PAGE.format(img=Path(image_path).resolve().as_uri(), boxes="\n  ".join(boxes),
                       caption=html.escape(question))


def render(image_path: Path, candidates: list[dict], question: str, out_png: Path,
           channel: str = "chrome") -> bool:
    """生成标注图；失败返回 False（问人这件事不能因为画图失败而中断）。"""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return False
    html_path = Path(out_png).resolve().with_suffix(".html")
    html_path.write_text(build_html(image_path, candidates, question), encoding="utf-8")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=channel, headless=True)
            page = browser.new_page(viewport={"width": 1200, "height": 800})
            page.goto(html_path.as_uri())
            page.wait_for_timeout(150)
            page.locator(".wrap").screenshot(path=str(out_png))
            browser.close()
        return True
    except Exception:
        return False
