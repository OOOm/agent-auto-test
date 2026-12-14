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
from urllib.parse import quote, unquote_plus, urlsplit, urlunsplit

EVIDENCE_VERSION = 1
MAX_EVENTS = 3000
API_RE = re.compile(r"/(?:api|graphql|rpc)/")
SENSITIVE_PARAMS = frozenset({
    "token", "access_token", "password", "pwd", "secret", "key",
    "sessionid", "cookie", "authorization",
})
URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.I)
# N8 ③：嵌套 URL 深度（顶层 0 → depth 1 → depth 2；更深 residual）；N8 ①：相对 URL span。
MAX_NESTED_URL_DEPTH = 2
URL_SPAN_RE = re.compile(
    r"https?://[^\s\"'<>]+"
    r"|(?<![A-Za-z0-9+.-]:)//[^\s\"'<>]*[?#@][^\s\"'<>]*"
    r"|(?<![A-Za-z0-9+.-]:)(?<!/)/(?:[^\s\"'<>]*?)[?#][^\s\"'<>]*"
    r"|\?[^\s\"'<>]*=[^\s\"'<>]*"
    r"|#(?:/[^\s\"'<>]*\?[^\s\"'<>]*|[^\s\"'<>]*=[^\s\"'<>]*)"
    r"|[A-Za-z0-9._~%/-]+[?#][^\s\"'<>]+",
    re.I,
)
SPAN_TRAIL = ".,;:!?)]}"
# 与 aatpy/core/runner.py 的 CASE_RE 同语义（模板要能独立复制进项目，不能 import aatpy）：
# gen 生成的函数名是 test_case_01，node 名里必须能认出 CASE-01
CASE_RE = re.compile(r"CASE[-_]?(\d+)", re.IGNORECASE)


def _is_url_form(value) -> bool:
    if not isinstance(value, str) or not value:
        return False
    if "://" in value or value.startswith(("//", "/", "?", "#")):
        return True
    return bool(re.match(r"^[A-Za-z0-9._~%/-]+[?#]", value))


def _redact_query(query: str, depth: int = 0) -> str:
    """替换凭据参数；非敏感参数中的 URL 形态值递归脱敏（N8 ③ ≤ depth 2，一次 decode）。"""
    out = []
    for seg in query.split("&"):
        if not seg:
            continue
        raw_key, eq, raw_val = seg.partition("=")
        if not eq:
            out.append(seg)
            continue
        key = unquote_plus(raw_key).strip().lower()
        if key in SENSITIVE_PARAMS:
            out.append(f"{raw_key}=***")
            continue
        val = raw_val
        if depth < MAX_NESTED_URL_DEPTH and raw_val:
            decoded = unquote_plus(raw_val)
            if _is_url_form(raw_val):
                val = redact_url(raw_val, depth + 1)
            elif decoded != raw_val and _is_url_form(decoded):
                val = quote(redact_url(decoded, depth + 1), safe="")
        out.append(f"{raw_key}={val}")
    return "&".join(out)


def _redact_fragment(fragment: str, depth: int = 0) -> str:
    """fragment / hash 路由里的 query 也按同一词表脱敏；路由段不动。"""
    if not fragment:
        return fragment
    if "?" in fragment:
        route, query = fragment.split("?", 1)
        return route + "?" + _redact_query(query, depth)
    return _redact_query(fragment, depth)


def redact_url(url: str, depth: int = 0) -> str:
    """去 userinfo + 参数脱敏 + 非敏感参数内 URL 递归（N8 ③）；path 不动。"""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "***"
    netloc = parts.netloc.rpartition("@")[2]
    if parts.scheme and not netloc:
        return "***"  # 有 scheme 没 host，解析不了
    return urlunsplit((parts.scheme, netloc, parts.path, _redact_query(parts.query, depth),
                       _redact_fragment(parts.fragment, depth)))


def _clean_url_span(span: str):
    if span.lower().startswith(("http://", "https://")):
        return redact_url(span), ""
    url = span.rstrip(SPAN_TRAIL)
    return redact_url(url), span[len(url):]


def redact_text(text: str) -> str:
    """console/pageerror 文本里出现的绝对/受限相对 URL 按同一套规则洗（N8 ①/③）。"""
    if not isinstance(text, str) or not text:
        return text

    def repl(m):
        safe, tail = _clean_url_span(m.group(0))
        return safe + tail

    return URL_SPAN_RE.sub(repl, text)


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


def shot(page, case_id: str, step: int, label: str) -> None:
    """截一张图并记进索引；失败不影响用例。"""
    try:
        shots, _ = _dirs()
        shots.mkdir(parents=True, exist_ok=True)
        seq = len([p for p in shots.glob(f"{case_id}-*.png")]) + 1
        name = f"{case_id}-{int(step):02d}-{seq:03d}.png"
        page.screenshot(path=str(shots / name), full_page=True)
        with (shots / "index.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "schemaVersion": EVIDENCE_VERSION, "caseId": case_id,
                "step": int(step), "label": str(label)[:200], "file": name,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            }, ensure_ascii=False) + "\n")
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
