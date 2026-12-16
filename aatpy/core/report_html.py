"""HTML 报告：纯函数、零外部资源（照 Node 版 report-html 的骨架，精简版）。"""
from html import escape

from aatpy.core.redact import redact_label
from aatpy.core.report import env_summary, provenance_summary, python_version

CSS = """
:root{--fg:#1f2328;--muted:#57606a;--line:#d8dee4;--soft:#f6f8fa;--ok:#1a7f37;--bad:#cf222e}
*{box-sizing:border-box}
body{margin:0;background:#fff;color:var(--fg);font:15px/1.65 -apple-system,BlinkMacSystemFont,"Microsoft YaHei",sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:40px 28px 80px}
h1{font-size:26px;margin:0 0 10px}
h2{font-size:19px;margin:34px 0 12px;padding-bottom:6px;border-bottom:1px solid var(--line)}
h3{font-size:16px;margin:22px 0 8px}
.meta{display:flex;gap:10px;font-size:13px;color:var(--muted);margin:2px 0}
.meta span{min-width:84px}.meta b{color:var(--fg);font-weight:500}
.nums{display:flex;gap:28px;margin:20px 0}
.num b{display:block;font-size:26px}.num span{font-size:12px;color:var(--muted)}
.banner{margin:16px 0 8px;padding:10px 14px;border-radius:8px;font-weight:600}
.banner.ok{background:#eaffea;border:1px solid #b7e4b7;color:var(--ok)}
.banner.bad{background:#fff5f5;border:1px solid #ffc9c9;color:var(--bad)}
table{width:100%;border-collapse:collapse;font-size:13.5px;margin:10px 0}
th,td{border:1px solid var(--line);padding:7px 10px;text-align:left;vertical-align:top}
th{background:var(--soft);white-space:nowrap}
.pill{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;font-weight:600;border:1px solid}
.pill.ok{color:var(--ok);border-color:#b7e4b7;background:#eaffea}
.pill.bad{color:var(--bad);border-color:#ffc9c9;background:#fff5f5}
.shots{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px}
figure{margin:0}figure img{width:100%;border:1px solid var(--line);border-radius:8px}
figcaption{font-size:12px;color:var(--muted);margin-top:4px}
.hint{color:var(--muted);font-size:13px}
footer{margin-top:44px;padding-top:14px;border-top:1px solid var(--line);color:var(--muted);font-size:12px}
.shot-link{cursor:zoom-in;display:block}
/* 灯箱预览（v0.9.12 R1）：纯内联，无外部资源 */
.lb{position:fixed;inset:0;background:rgba(0,0,0,.86);display:none;align-items:center;justify-content:center;z-index:100}
.lb.open{display:flex}
.lb img{max-width:92vw;max-height:82vh;border-radius:6px;box-shadow:0 6px 30px rgba(0,0,0,.5);background:#fff}
.lb-cap{position:absolute;left:0;right:0;bottom:18px;text-align:center;color:#f0f0f0;font-size:13px;padding:0 64px}
.lb-count{position:absolute;top:20px;left:24px;color:#ddd;font-size:13px}
.lb-btn{position:absolute;border:0;background:rgba(255,255,255,.12);color:#fff;font-size:26px;line-height:1;width:44px;height:44px;border-radius:50%;cursor:pointer}
.lb-btn:hover{background:rgba(255,255,255,.3)}
.lb-close{top:16px;right:20px;font-size:22px}
.lb-prev{left:18px;top:50%;transform:translateY(-50%)}
.lb-next{right:18px;top:50%;transform:translateY(-50%)}
"""

# 灯箱浮层 + 脚本（R1）。注意：不能出现 http(s):// 字样（离线报告零外链的测试会拦）。
LIGHTBOX_HTML = """<div id="lb" class="lb" role="dialog" aria-modal="true" aria-label="截图预览">
<button type="button" class="lb-btn lb-close" id="lb-close" aria-label="关闭">×</button>
<button type="button" class="lb-btn lb-prev" id="lb-prev" aria-label="上一张">‹</button>
<img id="lb-img" alt="">
<button type="button" class="lb-btn lb-next" id="lb-next" aria-label="下一张">›</button>
<div class="lb-cap" id="lb-cap"></div>
<div class="lb-count" id="lb-count"></div>
</div>"""

LIGHTBOX_JS = """
(function(){
  var links = Array.prototype.slice.call(document.querySelectorAll('a.shot-link'));
  if (!links.length) { return; }
  var lb = document.getElementById('lb');
  var img = document.getElementById('lb-img');
  var cap = document.getElementById('lb-cap');
  var cnt = document.getElementById('lb-count');
  var i = -1, lastFocus = null;
  function captionOf(a) {
    var fig = a.closest ? a.closest('figure') : null;
    var c = fig ? fig.querySelector('figcaption') : null;
    return c ? c.textContent.trim() : '';
  }
  function show(n) {
    if (!links.length) { return; }
    i = ((n % links.length) + links.length) % links.length;
    var a = links[i];
    var url = a.getAttribute('href') || '';
    img.src = url;
    var inner = a.querySelector('img');
    img.alt = inner ? (inner.getAttribute('alt') || '') : '';
    cap.textContent = captionOf(a);
    cnt.textContent = (i + 1) + ' / ' + links.length;
    lb.classList.add('open');
    document.body.style.overflow = 'hidden';
  }
  function close() {
    lb.classList.remove('open');
    document.body.style.overflow = '';
    img.src = '';
    i = -1;
    if (lastFocus && lastFocus.focus) { lastFocus.focus(); }
  }
  links.forEach(function(a) {
    a.addEventListener('click', function(e) {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button === 1) { return; }
      e.preventDefault();
      lastFocus = document.activeElement;
      show(links.indexOf(a));
    });
  });
  document.getElementById('lb-close').addEventListener('click', close);
  document.getElementById('lb-prev').addEventListener('click', function(e) { e.stopPropagation(); show(i - 1); });
  document.getElementById('lb-next').addEventListener('click', function(e) { e.stopPropagation(); show(i + 1); });
  lb.addEventListener('click', function(e) { if (e.target === lb) { close(); } });
  document.addEventListener('keydown', function(e) {
    if (!lb.classList.contains('open')) { return; }
    if (e.key === 'Escape') { close(); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); show(i - 1); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); show(i + 1); }
  });
})();"""


def _e(value) -> str:
    return escape(str(value if value is not None else ""))


def _pill(status: str) -> str:
    cls = "ok" if status == "passed" else "bad"
    text = {"passed": "通过", "failed": "失败", "skipped": "跳过"}.get(status, "未知")
    return f'<span class="pill {cls}">{_e(text)}</span>'


def _setup_html(run: dict) -> str:
    """准备步骤（`results.json.setup`）+“最近准备步骤引用”说明；无 setup 返回空串，输出旧版一致。"""
    setup = run.get("setup")
    if not isinstance(setup, dict) or not setup:
        return ""
    items = []
    login = setup.get("login")
    if isinstance(login, dict) and login.get("runId"):
        extra = []
        if login.get("browserSessionId"):
            extra.append(f"browserSessionId {login['browserSessionId']}")
        if login.get("save"):
            extra.append(f"保存到 {login['save']}")
        tail = f"（{'，'.join(extra)}）" if extra else ""
        items.append(f"<li>登录：run-id <code>{_e(login['runId'])}</code>{_e(tail)}</li>")
    for item in setup.get("recon") or []:
        if not isinstance(item, dict) or not item.get("runId"):
            continue
        tail = f"（browserSessionId {item['browserSessionId']}）" if item.get("browserSessionId") else ""
        items.append(f"<li>页面事实卡 <code>{_e(item.get('page', '-'))}</code>："
                     f"run-id <code>{_e(item['runId'])}</code>{_e(tail)}</li>")
    if not items:
        return ""
    hint = ('准备步骤是<strong>最近准备步骤引用</strong>；登录取项目最近一次成功 <code>login</code>'
            '（含 <code>login --save-only</code>）的 <code>.aat/login/state.json</code>，不校验本轮 '
            '<code>browser.authState</code> 或登录态是否仍有效；页面事实卡只列被 plan 引用到锚点且有 '
            '<code>runId</code> 的项；不代表本轮实际使用了它们。')
    return "<h2>准备步骤</h2>\n<ul>" + "".join(items) + "</ul>\n" + f'<p class="hint">{hint}</p>'


def _shot_url(shot: dict, shot_urls: dict[str, str] | None = None) -> str:
    """截图 URL：单文件版用 data: URI（shot_urls 里给）；默认相对 evidence/shots/。"""
    file = shot.get("file")
    if shot_urls and file in shot_urls:
        return shot_urls[file]
    return f"evidence/shots/{file}"


def render(run: dict, triage: dict | None, plan: dict | None, problems: list[str], check_requested: bool,
           shot_urls: dict[str, str] | None = None, standalone: bool = False) -> str:
    """渲染 HTML 报告。

    shot_urls：文件名 → 图片 URL（默认 `evidence/shots/<file>`；单文件版传 data: URI）。
    standalone：单文件分享版（页脚/徽标文案不同；截图已内嵌的说明）。
    """
    s = run.get("summary") or {}
    f = run.get("fingerprint") or {}
    feature = (plan or {}).get("feature", "")

    meta_rows = [
        ("run-id", run.get("runId")),
        ("功能", feature),
        ("环境", env_summary(run)),
        ("开始时间", run.get("startedAt")),
    ]
    if isinstance(run.get("provenance"), dict):
        meta_rows.append(("来源", provenance_summary(run["provenance"])))
    meta = "".join(
        f'<div class="meta"><span>{_e(k)}</span><b>{_e(v)}</b></div>'
        for k, v in meta_rows
    )
    nums = "".join(
        f'<div class="num"><b>{_e(v)}</b><span>{_e(k)}</span></div>'
        for k, v in [("总数", s.get("total", 0)), ("通过", s.get("passed", 0)),
                     ("失败", s.get("failed", 0)), ("跳过", s.get("skipped", 0))]
    )

    ok = not problems
    banner = f'<div class="banner {"ok" if ok else "bad"}">交付闸门：{"通过" if ok else f"未通过（{len(problems)} 项）"}</div>'
    note = "" if check_requested else '<p class="hint">未传 --check：退出码不反映闸门状态。</p>'
    plist = "" if ok else "<ol>" + "".join(f"<li>{_e(p)}</li>" for p in problems) + "</ol>"

    rows = "".join(
        f"<tr><td><code>{_e(c.get('id'))}</code></td><td>{_e(c.get('title'))}</td>"
        f"<td>{_pill(c.get('status'))}</td><td>{_e(c.get('durationMs', 0))} ms</td>"
        f"<td>{_e(len((c.get('artifacts') or {}).get('shots') or []))} 张</td></tr>"
        for c in run.get("cases") or []
    )

    failed = [c for c in run.get("cases") or [] if c.get("status") == "failed"]
    if not failed:
        triage_html = "<p class='hint'>无失败用例。</p>"
    elif not triage:
        triage_html = "<p class='hint'>有失败用例但没有归因（闸门会拒绝）。</p>"
    else:
        triage_html = "<table><thead><tr><th>用例</th><th>定性</th><th>依据</th><th>建议动作</th></tr></thead><tbody>" + "".join(
            f"<tr><td><code>{_e(i.get('caseId'))}</code></td><td>{_e(i.get('class', '未定性'))}</td>"
            f"<td>{_e(i.get('rationale', '-'))}</td><td>{_e(i.get('action', '-'))}</td></tr>"
            for i in (triage or {}).get("items") or []
        ) + "</tbody></table>"

    nc = (plan or {}).get("notCovered") or []
    nc_html = "<ul>" + "".join(f"<li><b>{_e(n.get('what'))}</b>：{_e(n.get('reason'))}</li>" for n in nc) + "</ul>" if nc \
        else "<p class='hint'>（空 —— 闸门会拒绝）</p>"

    sections = []
    for c in run.get("cases") or []:
        shots = (c.get("artifacts") or {}).get("shots") or []
        if not shots:
            continue
        figs = "".join(
            f'<figure><a class="shot-link" href="{_e(_shot_url(sh, shot_urls))}">'
            f'<img src="{_e(_shot_url(sh, shot_urls))}" loading="lazy" alt="{_e(redact_label(sh.get("label") or ""))}"></a>'
            f'<figcaption>{"断言前" if sh.get("step") == 99 else f"第 {sh.get(chr(115)+chr(116)+chr(101)+chr(112))} 步"} · {_e(redact_label(sh.get("label") or ""))}</figcaption></figure>'
            for sh in c.get("shotIndex") or []
        )
        sections.append(f'<section><h3>{_e(c.get("id"))} · {_e(c.get("title"))}</h3><div class="shots">{figs}</div></section>')

    evidence_html = "".join(sections) if sections else (
        "<p class='hint'>本轮没有证据：runner 未声明证据能力，或生成物里没有 shot()。</p>"
    )
    setup = _setup_html(run)
    setup_block = f"\n{setup}" if setup else ""
    if standalone:
        footer = ('<footer>run-id <code>' + _e(run.get('runId')) + '</code> · 由 '
                  '<code>aatpy report --html --standalone</code> 生成 · <strong>单文件分享版</strong>：'
                  '截图已内嵌（base64）；trace / 事件流 / 原始 results 不在本文件，见原 test-report/ 目录。'
                  '外发前请人工审阅截图内容。</footer>')
    else:
        footer = ('<footer>run-id <code>' + _e(run.get('runId')) + '</code> · 由 '
                  '<code>aatpy report --html</code> 生成 · '
                  '归档请整体打包 test-report/ 目录（HTML + evidence/）</footer>')

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>测试报告 · {_e(feature)} {_e(run.get('runId'))}</title>
<style>{CSS}</style></head>
<body><div class="wrap">
<h1>测试报告 · {_e(feature or run.get('runId'))}</h1>
{meta}
<div class="nums">{nums}</div>

<h2>交付闸门</h2>
{banner}{note}{plist}

<h2>结果</h2>
<table><thead><tr><th>用例</th><th>标题</th><th>状态</th><th>耗时</th><th>证据</th></tr></thead>
<tbody>{rows}</tbody></table>
{setup_block}

<h2>失败归因</h2>
{triage_html}

<h2>这一轮没测什么</h2>
{nc_html}

<h2>证据</h2>
{evidence_html}

{footer}
</div>{LIGHTBOX_HTML}
<script>{LIGHTBOX_JS}</script>
</body></html>"""
