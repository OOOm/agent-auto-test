"""生成架构图（三张 SVG + 一页 HTML）：docs/assets/。

与旧 render-arch.mjs 同布局、同文案；图是生成物，改布局就改这里。
"""
import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "assets"
VERSION = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
FONT = '-apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif'

DEFS = """
  <defs>
    <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="#8b949e"/>
    </marker>
    <marker id="arrowRed" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="#cf222e"/>
    </marker>
  </defs>"""


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def box(x, y, w, h, title, sub=None, fill="#ffffff", stroke="#c9d1d9",
        title_size=15, sub_size=12.5, accent="#1f6feb") -> str:
    cx = x + w / 2
    ty = y + h / 2 - 4 if sub else y + h / 2 + 5
    sub_txt = (f'<text x="{cx}" y="{ty + 19}" text-anchor="middle" font-size="{sub_size}" '
               f'fill="#57606a">{esc(sub)}</text>') if sub else ""
    return f"""
  <g>
    <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>
    <text x="{cx}" y="{ty}" text-anchor="middle" font-size="{title_size}" font-weight="600" fill="{accent}">{esc(title)}</text>
    {sub_txt}
  </g>"""


def arrow(x1, y1, x2, y2, dashed=False, color="#8b949e") -> str:
    dash = 'stroke-dasharray="4 3"' if dashed else ""
    return (f'\n  <line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="1.4" '
            f'{dash} marker-end="url(#arrow)"/>')


def label(x, y, text, size=12.5, fill="#57606a", anchor="start", weight=400) -> str:
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
            f'font-weight="{weight}">{esc(text)}</text>')


def section_title(x, y, num, text) -> str:
    return label(x, y, num, size=13, fill="#8b949e", weight=700) + label(x + 26, y, text, size=16, fill="#1f2328", weight=600)


def wrap(w, h, parts) -> tuple[str, int, int]:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
           f"font-family='{FONT}'>\n{DEFS}\n<rect width=\"{w}\" height=\"{h}\" fill=\"#ffffff\"/>\n"
           + "\n".join(parts) + "\n</svg>")
    return svg, w, h


def layers_svg():
    w, parts = 1240, []
    parts.append(section_title(60, 44, "01", "分层：依赖只能向下"))
    parts.append(box(60, 62, 1120, 76,
                     "模型（CodeBuddy 里的 AI）—— 只做决策，不写 locator、不改生成物",
                     "SKILL.md · references/ · plan.json（人确认的清单）",
                     fill="#f6f8fa", accent="#1f2328"))
    parts.append(arrow(620, 138, 620, 168))
    layers = [
        ("aatpy/__main__.py", "入口 · 参数解析 · 渲染 · 收口退出码（全仓唯一 sys.exit 出口）", 64),
        ("aatpy/cli/", "命令注册表 · 参数解析 · 人读渲染", 64),
        ("aatpy/core/", "errors · paths · config · audit · facts · plan · gen · verify · triage · report（纯逻辑）", 84),
        ("aatpy/adapters/", "runner（pytest-playwright）· browser（playwright 同步 API）", 84),
        ("schemas/", "6 份 JSON Schema：facts / plan / run / triage / decision / log", 56),
    ]
    y = 168
    for title, sub, h in layers:
        parts.append(box(60, y, 1120, h, title, sub, fill="#ffffff"))
        y += h + 12

    out_y = y + 24
    parts.append(label(60, out_y - 8, "产物（谁写谁负责，.aat/ 不进版本库）", size=13, fill="#57606a", weight=600))
    outs = [(".aat/facts/*.json", "recon 写：带编号的锚点"),
            ("plan.json", "人确认：测什么（唯一真相）"),
            ("tests/ · support/", "gen 写：不许手改"),
            ("test-report/", "report 写：三段式报告")]
    bw = 268
    for i, (t, s) in enumerate(outs):
        parts.append(box(60 + i * (bw + 16), out_y, bw, 58, t, s, fill="#f6f8fa", accent="#0a3069",
                         title_size=13.5, sub_size=11.5))
    return wrap(w, out_y + 58 + 34, parts)


def flow_svg():
    w, parts = 1240, []
    parts.append(section_title(60, 44, "02", "一条命令的数据流"))
    steps = ["argv", "args\n解析", "config\n读取", "命令模块", "core / adapters", "schema\n校验", "audit.end\n+ 渲染", "退出码"]
    bw, gap, y = 128, 16, 80
    for i, s in enumerate(steps):
        x = 60 + i * (bw + gap)
        title, _, sub = s.partition("\n")
        parts.append(box(x, y, bw, 66, title, sub, fill="#eef4ff" if i == 3 else "#ffffff",
                         title_size=13.5, sub_size=11.5))
        if i < len(steps) - 1:
            parts.append(arrow(x + bw + 2, y + 33, x + bw + gap - 2, y + 33))
    parts.append(label(60, y + 104, "失败一律走 AatError：code 前缀决定退出码（usage 2 / content 1 / env 3 / human 4 / internal 1），诊断进 stderr。", size=13))
    parts.append(label(60, y + 126, "--json 时 stdout 只写一行 JSON（成功是 data，失败是 {error:{code,message,fix,detail}}），消费方永远能 JSON.parse。", size=13))
    return wrap(w, y + 160, parts)


def stages_svg():
    w, parts = 1240, []
    parts.append(section_title(60, 44, "03", "八个阶段：plan 是唯一必须人确认的关，四处硬停"))
    stages = [("ingest", "可选：导入 Excel/Word", False), ("doctor", "环境体检", True),
              ("recon", "看清页面 → 事实卡", True), ("plan", "清单 + 人确认", False),
              ("gen", "按清单渲染", False), ("run", "执行", True),
              ("triage", "失败归因", True), ("report", "交付闸门", False)]
    bw, gap = 128, 12
    for i, (name, sub, stop) in enumerate(stages):
        x = 60 + i * (bw + gap)
        parts.append(box(x, 78, bw, 74, name, sub,
                         fill="#fff5f5" if stop else "#ffffff",
                         stroke="#cf222e" if stop else "#c9d1d9",
                         accent="#a40e26" if stop else "#1f6feb", title_size=14, sub_size=11))
        if i < len(stages) - 1:
            parts.append(arrow(x + bw + 1, 115, x + bw + gap - 1, 115))
    parts.append(label(60, 180, "硬停（红框）：doctor 缺件 exit 3 · recon 需登录 exit 4 · run 需人工 exit 4 · triage 仍有未定性 exit 1。停下转述给人，不许自己想办法。", size=13, fill="#a40e26"))
    parts.append(label(60, 204, "人确认：plan 是唯一必须人过的关；report 强制写「这一轮没测什么」，不写不出报告。", size=13))
    parts.append(label(60, 228, "闭环反馈：triage 的结论回写 plan（用例错 → 改用例；产品坏 → 保留红），下一轮才不重复踩。", size=13))
    return wrap(w, 262, parts)


PAGE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>agent-auto-test · 架构图</title>
<style>
  body{{margin:0;background:#fff;color:#1f2328;
       font:15px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}}
  .wrap{{max-width:1320px;margin:0 auto;padding:40px 32px 80px}}
  h1{{font-size:26px;margin:0 0 6px}}
  .sub{{color:#57606a;font-size:13px;margin-bottom:28px}}
  figure{{margin:0 0 12px;padding:20px 16px;border:1px solid #e3e6ea;border-radius:12px}}
  img{{display:block;width:100%;height:auto}}
  figcaption{{margin-top:12px;color:#57606a;font-size:13px}}
  @media print{{body{{padding:0}}.wrap{{padding:12px}}figure{{break-inside:avoid;border:0;padding:0 0 8px}}}}
</style></head>
<body><div class="wrap">
  <h1>agent-auto-test · 架构图</h1>
  <div class="sub">v{version} · 生成于 tools/render_arch.py · 与 docs/08-IMPLEMENTATION.md 同源</div>
  <figure><img src="arch-layers.svg" alt="分层架构">
    <figcaption><b>分层</b>：模型只做决策；入口只做参数与收口；<code>core</code> 不碰子进程；<code>adapters</code> 是唯一接触外部技术栈的地方。</figcaption></figure>
  <figure><img src="arch-flow.svg" alt="一条命令的数据流">
    <figcaption><b>数据流</b>：退出码由 <code>code</code> 前缀推导，命令不自己退出；<code>--json</code> 与失败路径都保证 stdout 可解析。</figcaption></figure>
  <figure><img src="arch-stages.svg" alt="阶段链路">
    <figcaption><b>阶段</b>：红框是硬停；<code>plan</code> 是唯一必须人过的关；<code>report</code> 不写"没测什么"就不出报告。</figcaption></figure>
</div></body></html>"""


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    a, b, c = layers_svg(), flow_svg(), stages_svg()
    for name, (svg, _, _) in (("arch-layers.svg", a), ("arch-flow.svg", b), ("arch-stages.svg", c)):
        (OUT / name).write_text(svg, encoding="utf-8")
    (OUT / "architecture.html").write_text(PAGE.format(version=VERSION), encoding="utf-8")
    print("已生成：docs/assets/{arch-layers,arch-flow,arch-stages}.svg + architecture.html")
    print(f"  尺寸：{a[1]}×{a[2]} / {b[1]}×{b[2]} / {c[1]}×{c[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
