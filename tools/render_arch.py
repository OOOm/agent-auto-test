"""生成架构图（三张 SVG + 一页 HTML）：docs/assets/。

图源事实：docs/00（五层实际结构与当前真实边界）、docs/01（八阶段 / 4 类硬停）、
docs/02（命令 / 退出码）、docs/archive/08（目录树 / 命令数据流）、docs/archive/05（两条执行器 / 两种浏览器驱动）。
版本、命令数、测试数与测试文件数从仓库派生；只用标准库，不写时间戳/随机数，重复运行零 diff。
"""
import ast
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


def _command_count() -> int:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from aatpy.cli.registry import COMMANDS
    return len(COMMANDS)


def _test_file_count() -> int:
    return len(list((ROOT / "tests-py").glob("test_*.py")))


def _test_count() -> int:
    total = 0
    for path in sorted((ROOT / "tests-py").glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                total += 1
    return total


COMMANDS = _command_count()
TEST_FILES = _test_file_count()
TESTS = _test_count()
FOOTER = f"v{VERSION} · {COMMANDS} 命令 · {TESTS} 测试 · {TEST_FILES} 个测试文件"


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def box(x, y, w, h, title, sub=None, *, fill="#ffffff", stroke="#c9d1d9",
        title_size=15, sub_size=12.5, accent="#1f6feb", dash=False,
        stroke_width=1.3) -> str:
    cx = x + w / 2
    subs = [line for line in str(sub or "").split("\n") if line]
    line_h = sub_size + 4.5
    block_h = title_size + 16 + (line_h * len(subs) if subs else 0)
    top = y + (h - block_h) / 2
    title_y = top + title_size
    dash_attr = ' stroke-dasharray="5 4"' if dash else ""
    lines = [
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="{stroke_width}"{dash_attr}/>',
        f'<text x="{cx}" y="{title_y:.1f}" text-anchor="middle" font-size="{title_size}" '
        f'font-weight="600" fill="{accent}">{esc(title)}</text>',
    ]
    for i, line in enumerate(subs):
        ly = title_y + 18 + i * line_h
        lines.append(f'<text x="{cx}" y="{ly:.1f}" text-anchor="middle" font-size="{sub_size}" '
                     f'fill="#57606a">{esc(line)}</text>')
    return "\n  <g>\n    " + "\n    ".join(lines) + "\n  </g>"


def arrow(x1, y1, x2, y2, dashed=False, color="#8b949e", marker="arrow") -> str:
    dash = ' stroke-dasharray="4 3"' if dashed else ""
    return (f'\n  <line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="1.4" '
            f'{dash} marker-end="url(#{marker})"/>')


def path_arrow(points, *, dashed=True, color="#cf222e", marker="arrowRed") -> str:
    d = "M " + " L ".join(f"{x} {y}" for x, y in points)
    dash = ' stroke-dasharray="4 3"' if dashed else ""
    return (f'\n  <path d="{d}" fill="none" stroke="{color}" stroke-width="1.4"'
            f'{dash} marker-end="url(#{marker})"/>')


def label(x, y, text, size=12.5, fill="#57606a", anchor="start", weight=400) -> str:
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
            f'font-weight="{weight}">{esc(text)}</text>')


def note(x, y, text, size=12.5, fill="#57606a", weight=400, anchor="start") -> str:
    return label(x, y, text, size=size, fill=fill, weight=weight, anchor=anchor)


def section_title(x, y, num, text) -> str:
    return label(x, y, num, size=13, fill="#8b949e", weight=700) + label(
        x + 26, y, text, size=16, fill="#1f2328", weight=600)


def footer(y) -> str:
    return note(60, y, FOOTER + " · 图源 tools/render_arch.py", size=12, fill="#57606a")


def wrap(w, h, parts) -> tuple[str, int, int]:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
           f"font-family='{FONT}'>\n{DEFS}\n<rect width=\"{w}\" height=\"{h}\" fill=\"#ffffff\"/>\n"
           + "\n".join(parts) + "\n</svg>")
    return svg, w, h


def layers_svg():
    w, parts = 1240, []
    parts.append(section_title(60, 44, "01", "五层实际结构：依赖只能向下，模型只做决策"))
    parts.append(box(60, 62, 1120, 70,
                     "模型（CodeBuddy 里的 AI）—— 只做决策，不写 locator、不改生成物",
                     "内嵌 SKILL_MD · plan.json（人确认的清单）· .aat/decisions/（决策记录）",
                     fill="#f6f8fa", accent="#1f2328", title_size=15))

    cli_y, cli_h = 150, 76
    core_y, core_h = 240, 122
    tpl_y, tpl_h = 376, 62
    sca_y, sca_h = 452, 62
    tst_y, tst_h = 528, 62
    parts.append(arrow(620, 134, 620, 148))
    parts.append(box(60, cli_y, 1120, cli_h,
                     "① cli · aatpy/__main__.py · aatpy/cli/",
                     "main.py：解析 → 建 logger → 调命令 → 渲染 → 收口退出码（全仓唯一出口）；args.py：argv / 白名单\n"
                     f"registry.py：{COMMANDS} 命令表 + load() / implemented()；commands/：一命令一文件（{COMMANDS} 个命令）"))
    parts.append(arrow(620, cli_y + cli_h + 2, 620, core_y - 2))
    parts.append(box(60, core_y, 1120, core_h,
                     "② core · aatpy/core/ + aatpy/ingest/ 输入解析",
                     "plan · gen · gen_node · runner · node_runner · triage · report · audit · anchors · clidriver · browser_session · setup_refs · redact · net · annotate …\n"
                     "ingest/：xlsx · docx · columns · index（零依赖 zip/XML 输入解析）；templates/ 证据层在下一层\n"
                     "当前真实边界：core/cli 仍直接使用 playwright / net / subprocess（core：annotate · clidriver · net · node_runner；cli：recon · run · doctor）；\n"
                     "无独立适配器层；两条执行器 pytest / Node 与两种浏览器驱动 CLI / pytest 按配置分支；verify 是 cli 命令、不在 core",
                     sub_size=12))
    parts.append(arrow(620, core_y + core_h + 2, 620, tpl_y - 2))
    parts.append(box(60, tpl_y, 1120, tpl_h,
                     "③ templates · aatpy/templates/",
                     "evidence.py · evidence.ts：gen 原样拷进项目的证据层（写盘前脱敏；Node 原始事件边界见 N7）"))
    parts.append(arrow(620, tpl_y + tpl_h + 2, 620, sca_y - 2))
    parts.append(box(60, sca_y, 1120, sca_h,
                     "④ scaffold · init.py 内联模板 + 仓库根 scaffold/",
                     "可跑 demo 工程，验收用；不随安装产物分发"))
    parts.append(arrow(620, sca_y + sca_h + 2, 620, tst_y - 2))
    parts.append(box(60, tst_y, 1120, tst_h,
                     "⑤ tests-py · 离线测试",
                     f"{TEST_FILES} 个测试文件 / {TESTS} 项 unittest（从仓库派生）；不碰网络与浏览器"))

    parts.append(note(60, 622, "产物（谁写谁负责；.aat/ 与 test-report/ 不进版本库）", size=13, fill="#57606a", weight=600))
    prod_y, prod_h, prod_w, gap = 636, 64, 271, 12
    products = [
        (".aat/facts/*.json", "recon：带编号的锚点（facts）"),
        ("plan.json", "人确认：测什么（唯一真相）"),
        ("tests/ · support/", "gen：生成物，不许手改"),
        ("test-report/", "report：三段式报告 + 证据"),
    ]
    for idx, (title, sub) in enumerate(products):
        x = 60 + idx * (prod_w + gap)
        parts.append(box(x, prod_y, prod_w, prod_h, title, sub, title_size=14, sub_size=12,
                         fill="#f6f8fa", accent="#1f2328"))

    parts.append(note(60, 730, "两条执行路径：runner.kind=playwright-node（默认）/ pytest；两种浏览器驱动：browser.driver=cli（默认）/ pytest。", size=12.5))
    parts.append(note(60, 754, "当前实现：单栈按配置分支；core/cli 仍直接使用 playwright / net / subprocess（core：annotate · clidriver · net · node_runner；cli：recon · run · doctor）；无独立适配器层；无外部结构文件。", size=12.5))
    parts.append(note(60, 778, "事实源：docs/00-ARCHITECTURE.md（五层 / 真实边界）· docs/archive/08-IMPLEMENTATION.md（目录 / 模块 / 数据流）· docs/archive/05-ADAPTERS.md（换栈清单）", size=12))
    parts.append(footer(806))
    return wrap(w, 826, parts)


def flow_svg():
    w, parts = 1240, []
    parts.append(section_title(60, 44, "02", "一条命令的数据流：先解析，再执行，最后统一收口退出码"))
    steps = [
        ("argv", "命令行参数\nlist[str]", 128),
        ("args 解析", "白名单 / BOOL\nCOMMAND_FLAGS", 128),
        ("config 读取", "registry.load\n→ load_config", 128),
        ("commands/<cmd>", "command.start\n（建 logger 后）", 128),
        ("core/ingest", "纯逻辑 / 输入解析\n单栈按配置分支", 128),
        ("产物落盘", "facts · plan · tests\n· runs · report", 128),
        ("command.end+渲染", "--json 一行\n成功/失败都收口", 128),
        ("退出码", "usage 2 · content 1\nenv 3 · human 4\ninternal 1", 128),
    ]
    y, h = 78, 90
    x = 60
    for idx, (title, sub, bw) in enumerate(steps):
        red = idx == 7
        parts.append(box(x, y, bw, h, title, sub, title_size=13, sub_size=11.2,
                         stroke="#cf222e" if red else "#c9d1d9",
                         accent="#cf222e" if red else "#1f6feb"))
        if idx < len(steps) - 1:
            parts.append(arrow(x + bw + 1, y + h / 2, x + bw + 11, y + h / 2))
        x += bw + 12

    parts.append(note(60, 216, "失败统一走 AatError（未预期 → internal.unexpected）：usage 2 / content 1 / env 3 / human 4（login）/ internal 1；command.end 总会收口；诊断进 stderr。", size=12.5))
    parts.append(note(60, 240, "--json 时 stdout 只写一行 JSON（成功 data；失败 {error:{code,message,fix}}）；--no-log 不建 .aat/logs/。", size=12.5))
    parts.append(note(60, 264, "成功路径先输出 data / 渲染文本，再写 command.end；失败路径先写 browser.action / command.end，再输出错误并返回退出码。", size=12.5))
    parts.append(note(60, 288, "当前实现单栈按配置分支：执行器 pytest / Node × 浏览器驱动 CLI / pytest；无独立适配器层；结构校验在 lint / verify 代码内完成；换栈清单见 docs/archive/05-ADAPTERS.md。", size=12.5))
    parts.append(footer(322))
    return wrap(w, 342, parts)


def stages_svg():
    w, parts = 1240, []
    parts.append(section_title(60, 44, "03", "八个阶段（外加阶段 0 建目录）：plan 是唯一必须人确认的关，4 类硬停"))
    stages = [
        ("1 doctor", "环境体检\nexit 3", True),
        ("2 ingest", "可选：导入\nExcel / Word", False),
        ("3 recon", "看清页面\n→ 事实卡", True),
        ("4 plan", "清单 + 人确认\n（待问转人工）", True),
        ("5 gen", "按清单渲染\n+ verify", False),
        ("6 run", "执行\nexit 3", True),
        ("7 triage", "失败归因\n（未定性停问）", True),
        ("8 report", "交付闸门\n--check / 兜底", True),
    ]
    y, h, bw, gap = 78, 88, 128, 12
    for idx, (title, sub, red) in enumerate(stages):
        x = 60 + idx * (bw + gap)
        parts.append(box(x, y, bw, h, title, sub, title_size=14.5, sub_size=11.2,
                         stroke="#cf222e" if red else "#c9d1d9",
                         accent="#cf222e" if red else "#1f6feb",
                         stroke_width=1.6 if red else 1.3))
        if idx < len(stages) - 1:
            parts.append(arrow(x + bw + 1, y + h / 2, x + bw + gap - 1, y + h / 2))

    # 阶段 2.5：可选 login，位于 ingest（x=200..328）与 recon（x=340..468）之间。
    login_x, login_y, login_w, login_h = 232, 188, 204, 58
    parts.append(box(login_x, login_y, login_w, login_h,
                     "login 2.5（可选）", "验证码 / 登录超时 exit 4",
                     title_size=13.5, sub_size=11.2, fill="#fff8f0",
                     stroke="#cf222e", accent="#cf222e", dash=True, stroke_width=1.5))
    # ingest 底 → login 顶；login 顶 → recon 底：ingest → login 2.5 → recon。
    parts.append(path_arrow([(264, y + h + 2), (264, login_y - 2)]))
    parts.append(path_arrow([(404, login_y - 2), (404, y + h + 2)]))
    parts.append(note(334, 268, "（可选分支：ingest → login 2.5 → recon；不是第 9 个主阶段）",
                      size=11.5, anchor="middle"))

    parts.append(note(60, 296, "硬停（4 类；红框 / 红虚线标出可能触发的阶段）：", size=13, fill="#cf222e", weight=600))
    parts.append(note(60, 322, "① 环境缺件 exit 3（doctor / run / recon / do / login）· ② 需人工登录 exit 4（login 验证码 / 超时）", size=12.5))
    parts.append(note(60, 346, "③ plan fill 待问锚点（.aat/questions/questions.json）· ④ report --check 不过，或 plan lint 同类违规两次", size=12.5))
    parts.append(note(60, 370, "停止并把原文转述给人，不许自己想办法。", size=12.5))
    parts.append(note(60, 400, "补充：plan 是唯一必须人确认的关（另算，不属 4 类硬停）；triage 未定性 → 停下问人，最终由 report --check 兜底拦截。", size=12.5))
    parts.append(note(60, 424, "report 不写「这一轮没测什么」不出报告；闭环反馈：triage 结论回写 plan（用例错 → 改用例；产品坏 → 保留红），下一轮不重复踩。", size=12.5))
    parts.append(note(60, 448, "阶段 0（建目录）：session new --name <任务> / init --dir <目录>，在阶段 1 doctor 之前；本图主链画阶段 1–8 + 可选 login 2.5。", size=12))
    parts.append(footer(474))
    return wrap(w, 494, parts)

PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>agent-auto-test 架构图 · v__VERSION__</title>
<style>
  :root { color-scheme: light; }
  body { margin: 0; padding: 32px 20px 48px; background: #ffffff; color: #1f2328;
         font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif; }
  header, main, footer { max-width: 1280px; margin: 0 auto; }
  h1 { font-size: 26px; margin: 0 0 8px; }
  .meta { color: #57606a; font-size: 13.5px; line-height: 1.7; margin: 0 0 24px; }
  code { background: #f6f8fa; border: 1px solid #d0d7de; border-radius: 4px; padding: 1px 5px; font-size: 0.92em; }
  figure { margin: 0 0 28px; padding: 14px; border: 1px solid #d0d7de; border-radius: 10px; background: #ffffff; }
  figure img { display: block; width: 100%; height: auto; }
  figcaption { color: #57606a; font-size: 13px; line-height: 1.65; margin-top: 10px; }
  footer { color: #57606a; font-size: 12.5px; border-top: 1px solid #d0d7de; padding-top: 12px; }
</style>
</head>
<body>
<header>
  <h1>agent-auto-test 架构图</h1>
  <p class="meta">v__VERSION__ · __COMMANDS__ 命令 / __TESTS__ 测试 / __TEST_FILES__ 个测试文件 · 由 <code>tools/render_arch.py</code> 生成，与 <code>docs/00-ARCHITECTURE.md</code>、<code>docs/archive/08-IMPLEMENTATION.md</code> 同源</p>
</header>
<main>
  <figure>
    <img src="arch-layers.svg" alt="五层实际结构与当前真实边界">
    <figcaption><b>五层</b>：cli → core → templates → scaffold → tests-py；模型只做决策、不写 locator、不改生成物；core/cli 仍直接使用 playwright / net / subprocess（core：annotate · clidriver · net · node_runner；cli：recon · run · doctor），无独立适配器层，两条执行器与两种浏览器驱动按配置分支。</figcaption>
  </figure>
  <figure>
    <img src="arch-flow.svg" alt="一条命令的数据流">
    <figcaption><b>数据流</b>：退出码由 <code>code</code> 前缀推导，命令不自己退出；<code>command.end</code> 总会收口；<code>--json</code> 与失败路径都保证 stdout 可解析；单栈按配置分支、无独立适配器层。</figcaption>
  </figure>
  <figure>
    <img src="arch-stages.svg" alt="阶段 0 + 八个阶段、可选 login 2.5 与 4 类硬停">
    <figcaption><b>阶段</b>：阶段 0（建目录，<code>session new</code> / <code>init</code>）之后为八个阶段 <code>doctor → ingest → recon → plan → gen → run → triage → report</code> + 可选 <code>login 2.5</code>（位于 <code>ingest</code> 与 <code>recon</code> 之间，非第 9 主阶段）；红框 / 红虚线是 4 类硬停的可能触发阶段；<code>plan</code> 是唯一必须人确认的关；<code>triage</code> 未定性停下问人，<code>report --check</code> 兜底。</figcaption>
  </figure>
</main>
<footer>v__VERSION__ · __COMMANDS__ 命令 · __TESTS__ 测试 · __TEST_FILES__ 个测试文件 · 图源 <code>tools/render_arch.py</code></footer>
</body>
</html>
"""


def render_page() -> str:
    return (PAGE.replace("__VERSION__", esc(VERSION))
                .replace("__COMMANDS__", str(COMMANDS))
                .replace("__TESTS__", str(TESTS))
                .replace("__TEST_FILES__", str(TEST_FILES)))


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    a, b, c = layers_svg(), flow_svg(), stages_svg()
    for name, (svg, _, _) in (("arch-layers.svg", a), ("arch-flow.svg", b), ("arch-stages.svg", c)):
        (OUT / name).write_text(svg, encoding="utf-8")
    (OUT / "architecture.html").write_text(render_page(), encoding="utf-8")
    print("已生成：docs/assets/{arch-layers,arch-flow,arch-stages}.svg + architecture.html")
    print(f"  尺寸：{a[1]}×{a[2]} / {b[1]}×{b[2]} / {c[1]}×{c[2]}")
    print(f"  派生：{FOOTER}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
