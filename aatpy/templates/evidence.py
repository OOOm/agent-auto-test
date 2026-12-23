"""证据层（生成到项目里，Python / pytest-playwright 版）。

三条原则与 Node 版一致：
1. 证据是记录，不是断言：写证据失败绝不让用例失败
2. 有上限：事件最多 3000 条，文本截断
3. 只在真有事件时才落文件，不留空 JSONL
4. 凭据不过夜：写盘前去掉 URL userinfo、把 token/password 等参数值换成 `***`（含 fragment/hash 路由里的 query）
"""
import json
import os
import pathlib
import re
import time
from urllib.parse import unquote_plus, urlsplit, urlunsplit

EVIDENCE_VERSION = 2
MAX_EVENTS = 3000
API_RE = re.compile(r"/(?:api|graphql|rpc)/")
SENSITIVE_PARAMS = frozenset({
    "token", "access_token", "password", "pwd", "secret", "key",
    "sessionid", "cookie", "authorization",
})
URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.I)
# 与 aatpy/core/runner.py 的 CASE_RE 同语义（模板要能独立复制进项目，不能 import aatpy）：
# gen 生成的函数名是 test_case_01，node 名里必须能认出 CASE-01
CASE_RE = re.compile(r"CASE[-_]?(\d+)", re.IGNORECASE)


def _redact_query(query: str) -> str:
    out = []
    for seg in query.split("&"):
        if not seg:
            continue
        raw_key, eq, _ = seg.partition("=")
        key = unquote_plus(raw_key).strip().lower()
        out.append(f"{raw_key}=***" if (eq and key in SENSITIVE_PARAMS) else seg)
    return "&".join(out)


def _redact_fragment(fragment: str) -> str:
    """fragment / hash 路由里的 query 也按同一词表脱敏；路由段不动。"""
    if not fragment:
        return fragment
    if "?" in fragment:
        route, query = fragment.split("?", 1)
        return route + "?" + _redact_query(query)
    return _redact_query(fragment)


def redact_url(url: str) -> str:
    """去 userinfo + 参数名级脱敏（query 与 fragment/hash query）；path 不动（路径本身是定位信息）。"""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "***"
    netloc = parts.netloc.rpartition("@")[2]
    if parts.scheme and not netloc:
        return "***"  # 有 scheme 没 host，解析不了
    return urlunsplit((parts.scheme, netloc, parts.path, _redact_query(parts.query),
                       _redact_fragment(parts.fragment)))


def redact_text(text: str) -> str:
    """console/pageerror 文本里出现的 URL 也按同一套规则洗。"""
    if not isinstance(text, str) or "://" not in text:
        return text
    return URL_RE.sub(lambda m: redact_url(m.group(0)), text)


def _dirs():
    shots = pathlib.Path(os.environ.get("AAT_SHOTS_DIR", "test-results/evidence/shots"))
    events = pathlib.Path(os.environ.get("AAT_EVIDENCE_DIR", "test-results/evidence/events"))
    return shots, events


def case_id_of(node_name: str) -> str:
    """从 pytest 的 node 名里取 CASE-nn 并归一成 CASE-01；取不到就退化成测试名（稳定、不撞车）。"""
    m = CASE_RE.search(str(node_name or ""))
    if m:
        return f"CASE-{m.group(1)}"
    return re.sub(r"[^A-Za-z0-9_-]+", "-", str(node_name or "")).strip("-")[:40] or "case"


SHOT_WAIT_DEFAULT_MS = 3000

# 截图前用 evaluate 取页面元信息（v0.9.18 / #184 R2-2）：空白判定保守（严格 0/0）。
_SHOT_META_JS = """() => {
  const body = document.body;
  let visible = 0;
  if (body) {
    for (const el of body.querySelectorAll('*')) {
      if (visible >= 9999) break;
      const r = el.getBoundingClientRect();
      if (!(r.width > 0 && r.height > 0)) continue;
      const cs = window.getComputedStyle(el);
      if (cs.visibility === 'hidden' || cs.display === 'none' || cs.opacity === '0') continue;
      visible += 1;
    }
  }
  return { url: location.href, title: document.title || '',
           textLength: body ? (body.innerText || '').trim().length : 0,
           visibleElements: visible };
}"""


def _shot_wait_ms() -> int:
    """截图前等待预算（ms）：AAT_SHOT_WAIT_MS；缺省 3000，非法/<=0 → 0（跳过等待）。"""
    raw = os.environ.get("AAT_SHOT_WAIT_MS")
    if raw is None or str(raw).strip() == "":
        return SHOT_WAIT_DEFAULT_MS
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 0


def _wait_page_ready(page, budget_ms: int) -> None:
    """截图前给页面一点时间：等 load → iframe load → DOM 稳定（总预算 budget_ms）。

    `AAT_SHOT_STABILIZE`：`off` 不等待 / `load` 只等 load / `load+frames`（默认）再等 iframe 与 DOM 稳定。
    超时/异常一律吞掉（证据是记录不是断言）。SPA 首屏常常在 load 之后才渲染完，
    立刻截图会得到白屏（v0.9.3 实测 CASE-01「断言前」截图）；iframe 页面同理。
    """
    stabilize = os.environ.get("AAT_SHOT_STABILIZE", "load+frames")
    if budget_ms <= 0 or stabilize == "off":
        return
    deadline = time.monotonic() + budget_ms / 1000.0

    def left() -> int:
        return max(0, int((deadline - time.monotonic()) * 1000))

    try:
        page.wait_for_load_state("load", timeout=max(1, left()))
    except Exception:
        pass
    if stabilize == "load":
        return
    try:
        for frame in page.frames:
            if frame == page.main_frame:
                continue
            ms = min(500, left())
            if ms <= 0:
                break
            try:
                frame.wait_for_load_state("load", timeout=ms)
            except Exception:
                pass
    except Exception:
        pass
    # DOM 稳定：等 body 有文本、且「文本长度 + 节点数」连续几次不变（SPA 首屏异步渲染）。
    # 不用网络空闲等待（verify 有禁用写法）；这里只是证据截图前的就绪等待。
    last = None
    same = 0
    while left() > 0:
        try:
            sig = page.evaluate(
                "() => [document.body ? document.body.innerText.trim().length : 0,"
                " document.querySelectorAll('*').length]")
        except Exception:
            break
        text_len = sig[0] if isinstance(sig, (list, tuple)) and sig else 0
        if sig == last and text_len > 0:
            same += 1
        else:
            same = 0
            last = sig
        if same >= 3:
            break
        time.sleep(0.1)


def shot(page, case_id: str, step: int, label: str) -> None:
    """截一张图并记进索引；失败不影响用例。"""
    try:
        shots, _ = _dirs()
        shots.mkdir(parents=True, exist_ok=True)
        seq = len([p for p in shots.glob(f"{case_id}-*.png")]) + 1
        name = f"{case_id}-{int(step):02d}-{seq:03d}.png"
        _wait_page_ready(page, _shot_wait_ms())
        url, title, text_length, visible_elements = "", "", None, None
        try:
            meta = page.evaluate(_SHOT_META_JS)
            if not isinstance(meta, dict):
                raise ValueError("shot meta is not a dict")
            url = redact_url(str(meta.get("url") or ""))[:500]
            title = str(meta.get("title") or "")[:200]
            tl, ve = meta.get("textLength"), meta.get("visibleElements")
            text_length = tl if isinstance(tl, int) and not isinstance(tl, bool) else None
            visible_elements = ve if isinstance(ve, int) and not isinstance(ve, bool) else None
        except Exception:
            url, title, text_length, visible_elements = "", "", None, None
        blank = text_length == 0 and visible_elements == 0
        page.screenshot(path=str(shots / name),
                        full_page=os.environ.get("AAT_SHOT_FULL_PAGE", "true") != "false")
        row = {
            "schemaVersion": EVIDENCE_VERSION, "caseId": case_id,
            "step": int(step), "label": str(label)[:200], "file": name,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "url": url, "title": title, "textLength": text_length,
            "visibleElements": visible_elements, "blank": blank,
        }
        if blank:
            row["warnings"] = ["shot-blank"]
        with (shots / "index.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass


class _Collector:
    """挂 console / pageerror / 请求 监听，结束时写 JSONL。"""

    def __init__(self, page):
        self.events = []
        self.page = page
        page.on("console", self._on_console)
        page.on("pageerror", self._on_pageerror)
        page.on("request", self._on_request)

    def _push(self, **ev):
        if len(self.events) < MAX_EVENTS:
            self.events.append({"schemaVersion": EVIDENCE_VERSION, "t": int(time.time() * 1000), **ev})

    def _on_console(self, msg):
        self._push(kind="console", type=msg.type, text=redact_text(str(msg.text))[:500])

    def _on_pageerror(self, err):
        self._push(kind="pageerror", text=redact_text(str(err))[:1000])

    def _on_request(self, req):
        if req.resource_type in ("xhr", "fetch"):
            # 落盘前脱敏：token/password 等参数值换 ***，userinfo 去掉
            self._push(kind="request", method=req.method, url=redact_url(str(req.url))[:500])

    def write(self, case_id: str) -> None:
        if not self.events:
            return
        try:
            _, events = _dirs()
            events.mkdir(parents=True, exist_ok=True)
            with (events / f"{case_id}.jsonl").open("a", encoding="utf-8") as fh:
                for ev in self.events:
                    fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
        except Exception:
            pass


def install(pytest_module):
    """注册自动 fixture：每个用例自动挂监听、结束时写事件。"""
    pytest = pytest_module

    @pytest.fixture(autouse=True)
    def _aat_evidence(request, page):
        collector = _Collector(page)
        yield
        collector.write(case_id_of(request.node.name))
