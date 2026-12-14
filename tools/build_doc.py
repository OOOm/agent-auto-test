"""把 docs/*.md 合成一份单文件 HTML（替代旧的 build-doc.mjs）。

零依赖的 Markdown 子集渲染：标题、代码块、表格、列表、引用、行内代码/加粗/链接。
目的不是完美还原 Markdown，而是让设计文档能在一个页面里读。
"""
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
OUT = DOCS / "agent-auto-test-设计文档.html"
PROJECT = "agent-auto-test"

CSS = """
:root{--fg:#1f2328;--muted:#57606a;--line:#d8dee4;--soft:#f6f8fa;--blue:#0969da}
*{box-sizing:border-box}
body{margin:0;display:flex;font:15px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;color:var(--fg)}
nav{width:250px;flex:none;height:100vh;overflow:auto;padding:22px 16px;border-right:1px solid var(--line);background:var(--soft);position:sticky;top:0}
nav .title{font-weight:700;margin-bottom:12px}
nav a{display:block;padding:3px 6px;border-radius:6px;color:var(--fg);text-decoration:none;font-size:13.5px}
nav a:hover{background:#eaeef2}
nav a.h3{padding-left:18px;color:var(--muted);font-size:12.5px}
main{flex:1;min-width:0;padding:40px 48px 100px;max-width:900px}
h1{font-size:26px;margin:0 0 18px;padding-bottom:8px;border-bottom:2px solid var(--line)}
h2{font-size:20px;margin:36px 0 12px;padding-bottom:6px;border-bottom:1px solid var(--line)}
h3{font-size:16px;margin:26px 0 8px}
h4{font-size:14px;margin:20px 0 6px;color:var(--muted)}
p{margin:10px 0}
code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.9em;background:var(--soft);padding:1px 5px;border-radius:4px}
pre{background:var(--soft);border:1px solid var(--line);border-radius:8px;padding:12px 14px;overflow:auto}
pre code{background:none;padding:0;white-space:pre-wrap;overflow-wrap:anywhere}
table{width:100%;border-collapse:collapse;font-size:13.5px;margin:12px 0}
th,td{border:1px solid var(--line);padding:7px 10px;text-align:left;vertical-align:top}
th{background:var(--soft)}
blockquote{margin:12px 0;padding:8px 14px;border-left:3px solid var(--line);color:var(--muted);background:var(--soft)}
ul,ol{margin:8px 0 8px 22px}
a{color:var(--blue)}
hr{border:none;border-top:1px solid var(--line);margin:24px 0}
.section{scroll-margin-top:16px}
"""


def inline(text: str) -> str:
    """行内：先转义，再处理 code / 加粗 / 链接。"""
    parts = re.split(r"(`[^`]+`)", text)
    out = []
    for p in parts:
        if p.startswith("`") and p.endswith("`") and len(p) > 2:
            out.append(f"<code>{html.escape(p[1:-1])}</code>")
        else:
            t = html.escape(p)
            t = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r'<a href="\2">\1</a>', t)
            t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
            out.append(t)
    return "".join(out)


def split_row(line: str) -> list[str]:
    """按 | 切单元格，但 `code` 里的 | 不当分隔符。"""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    cells, buf, in_code = [], [], False
    for ch in s:
        if ch == "`":
            in_code = not in_code
            buf.append(ch)
        elif ch == "|" and not in_code:
            cells.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    cells.append("".join(buf).strip())
    return cells


def slug(text: str) -> str:
    s = re.sub(r"[^\w\u4e00-\u9fff]+", "-", text).strip("-").lower()
    return s or "s"


def render_md(text: str) -> tuple[str, list[tuple[int, str, str]]]:
    lines = text.split("\n")
    out, toc = [], []
    i = 0
    while i < len(lines):
        line = lines[i]

        if line.startswith("```"):
            lang = line[3:].strip()
            buf = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append(f'<pre><code data-lang="{html.escape(lang)}">{html.escape(chr(10).join(buf))}</code></pre>')
            continue

        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            level, title = len(m.group(1)), m.group(2).strip()
            anchor = slug(title)
            if level in (2, 3):
                toc.append((level, title, anchor))
            out.append(f'<h{level} id="{anchor}" class="section">{inline(title)}</h{level}>')
            i += 1
            continue

        if re.match(r"^\s*\|.*\|\s*$", line) and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            header = split_row(line)
            i += 2
            rows = []
            while i < len(lines) and re.match(r"^\s*\|.*\|\s*$", lines[i]):
                rows.append(split_row(lines[i]))
                i += 1
            out.append("<table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in header) + "</tr></thead><tbody>")
            for r in rows:
                out.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>")
            out.append("</tbody></table>")
            continue

        if re.match(r"^\s*[-*]\s+", line):
            items = []
            while i < len(lines) and re.match(r"^\s*[-*]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*]\s+", "", lines[i]))
                i += 1
            out.append("<ul>" + "".join(f"<li>{inline(x)}</li>" for x in items) + "</ul>")
            continue

        if re.match(r"^\s*\d+\.\s+", line):
            items = []
            while i < len(lines) and re.match(r"^\s*\d+\.\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+\.\s+", "", lines[i]))
                i += 1
            out.append("<ol>" + "".join(f"<li>{inline(x)}</li>" for x in items) + "</ol>")
            continue

        if line.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].startswith(">"):
                buf.append(lines[i].lstrip("> ").rstrip())
                i += 1
            out.append("<blockquote>" + inline(" ".join(buf)) + "</blockquote>")
            continue

        if line.strip() == "---":
            out.append("<hr>")
            i += 1
            continue

        if not line.strip():
            i += 1
            continue

        buf = []
        while i < len(lines) and lines[i].strip() and not re.match(r"^(#{1,4}\s|```|\s*[-*]\s|\s*\d+\.\s|>|\s*\|)", lines[i]):
            buf.append(lines[i].strip())
            i += 1
        out.append(f"<p>{inline(' '.join(buf))}</p>")
    return "\n".join(out), toc


def main() -> int:
    single = None
    if "--single" in sys.argv:
        i = sys.argv.index("--single")
        single = sys.argv[i + 1] if i + 1 < len(sys.argv) else None

    parts = sorted(DOCS.glob("*.md"))
    if single:
        parts = [p for p in parts if p.name.startswith(single)]
        if not parts:
            print(f"没有匹配 {single} 的文档", file=sys.stderr)
            return 1
    body, nav = [], []
    for p in parts:
        text = p.read_text(encoding="utf-8")
        rendered, toc = render_md(text)
        anchor = slug(p.stem)
        if not single:
            nav.append(f'<a href="#{anchor}">{html.escape(p.stem)}</a>')
        for level, title, a in toc:
            cls = "h3" if level == 3 else ""
            label = title.replace("`", "")
            nav.append(f'<a class="{cls}" href="#{a}">{html.escape(label)}</a>')
        body.append(f'<section id="{anchor}">{rendered}</section>')

    doc_title = PROJECT + " · 设计文档"
    if single:
        first = parts[0].read_text(encoding="utf-8").split("\n")[0].lstrip("# ").strip()
        doc_title = first or doc_title

    page = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(doc_title)}</title><style>{CSS}</style></head>
<body>
<nav><div class="title">{html.escape(doc_title)}</div>{''.join(nav)}</nav>
<main>{''.join(body)}</main>
</body></html>"""
    out_path = (DOCS / f"{parts[0].stem}.html") if single else OUT
    out_path.write_text(page, encoding="utf-8")
    print(f"已生成：{out_path.relative_to(ROOT)}（{len(parts)} 篇文档，{len(page)} 字节）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
