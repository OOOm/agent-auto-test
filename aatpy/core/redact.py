"""无依赖的凭据脱敏：证据层、报告复制、审计日志共用同一套规则。

只做两件事，业务数据不动：

1. URL 的 userinfo（`user:pass@`）一律去掉；path 原样保留（路径本身是定位信息）
2. query 参数名命中凭据词表时，值换成 `***`；其它参数（如 phone）原样保留

`redact_record` / `redact_jsonl` 给证据与日志用：递归处理字符串里的 URL，
并对命中 `CREDENTIAL_KEYS` 的字段整体打码。
"""
import json
import re
from pathlib import Path
from urllib.parse import unquote_plus, urlsplit, urlunsplit

SENSITIVE_PARAMS = frozenset({
    "token", "access_token", "password", "pwd", "secret", "key",
    "sessionid", "cookie", "authorization",
})
CREDENTIAL_KEYS = re.compile(
    r"^(?:password|passwd|pwd|secret|token|access_token|authorization|cookie|sessionid)$", re.I)
_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.I)


def _redact_query(query: str) -> str:
    """只替换凭据参数的值，其余 query 段原样保留。"""
    out = []
    for seg in query.split("&"):
        if not seg:
            continue
        raw_key, eq, _ = seg.partition("=")
        key = unquote_plus(raw_key).strip().lower()
        out.append(f"{raw_key}=***" if (eq and key in SENSITIVE_PARAMS) else seg)
    return "&".join(out)


def redact_url(url: str) -> str:
    """去 userinfo + 参数名级脱敏；path 不动。解析失败整体记 `***`。"""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "***"
    netloc = parts.netloc.rpartition("@")[2]
    if parts.scheme and not netloc:
        return "***"  # 有 scheme 没 host，解析不了
    query = _redact_query(parts.query)
    return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))


def redact_text(text: str) -> str:
    """把一段文本里出现的绝对 URL 逐个脱敏（console/pageerror 文本用）。"""
    if not isinstance(text, str) or "://" not in text:
        return text
    return _URL_RE.sub(lambda m: redact_url(m.group(0)), text)


def redact_record(value, key: str = ""):
    """递归脱敏一条记录：凭据字段整体打码，字符串里的 URL 参数级脱敏。"""
    if value is None:
        return value
    if key and CREDENTIAL_KEYS.match(str(key)):
        return "***"
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, (list, tuple)):
        return [redact_record(v) for v in value]
    if isinstance(value, dict):
        return {k: redact_record(v, k) for k, v in value.items()}
    return value


_AUTH_KEY_HINTS = ("token", "secret", "password", "passwd", "cookie", "session", "auth", "key")


def auth_state_secrets(state) -> list[str]:
    """从 auth-state（Playwright storageState + sessionStorage 扩展）里收集敏感值。

    覆盖 cookies[].value、origins[].localStorage/sessionStorage[].value，并兜底收集
    键名像凭据的字符串值；返回按长度倒序去重。过短值（<3）无法安全全局替换
    （会把错误文本里常见字符一起洗掉），auth-state 的 state-apply 失败路径另有
    「不回显 CLI 原文、只给安全摘要」保护（见 clidriver.apply_storage_state）。
    """
    found: set[str] = set()

    def add(value):
        if isinstance(value, str) and len(value) >= 3:
            found.add(value)

    if not isinstance(state, dict):
        return []
    for cookie in state.get("cookies") or []:
        if isinstance(cookie, dict):
            add(cookie.get("value"))
    for origin in state.get("origins") or []:
        if not isinstance(origin, dict):
            continue
        for store in ("localStorage", "sessionStorage"):
            for item in origin.get(store) or []:
                if isinstance(item, dict):
                    add(item.get("value"))

    def walk(node, depth=0):
        if depth > 6:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(value, str) and any(h in str(key).lower() for h in _AUTH_KEY_HINTS):
                    add(value)
                else:
                    walk(value, depth + 1)
        elif isinstance(node, (list, tuple)):
            for value in node:
                walk(value, depth + 1)

    walk(state)
    return sorted(found, key=len, reverse=True)


def _secret_variants(values) -> list[str]:
    """已知敏感值的原样与 JSON/JS 转义形式（CLI 错误文本可能回显 run-code 的 JS）。"""
    variants: set[str] = set()
    for value in values or ():
        if not isinstance(value, str) or value == "":
            continue
        variants.add(value)
        for ensure_ascii in (False, True):
            escaped = json.dumps(value, ensure_ascii=ensure_ascii)[1:-1]
            if escaped:
                variants.add(escaped)
    return sorted(variants, key=len, reverse=True)


def scrub_text(text, values=()) -> str:
    """清洗错误文本：已知敏感值（密码/验证码答案/账号等）及其转义形式 → `***`，再洗 URL 凭据。

    用于外部 CLI 的错误文本（CLI 可能在 stderr 里回显 `run-code` 的 JS 源码，里面带填充值）。
    值按长度倒序替换，避免短值先把长值切碎；空值/非字符串忽略。
    """
    if not isinstance(text, str) or not text:
        return text
    out = text
    for variant in _secret_variants(values):
        out = out.replace(variant, "***")
    return redact_text(out)


def scrub_exception(exc, values=()):
    """返回 message/detail 已清洗的同类异常（保留 code / fix / exit_code）。

    - `AatError`：保留 code、fix，清洗 message 与字符串/字典 detail；
    - `CliError`（cli 驱动）：重建一个 message 已清洗的 CliError；
    - 其它异常：原样返回（调用方负责在输出前清洗）。
    """
    from aatpy.core.clidriver import CliError
    from aatpy.core.errors import AatError

    if isinstance(exc, AatError):
        detail = exc.detail
        if isinstance(detail, str):
            detail = scrub_text(detail, values)
        elif isinstance(detail, dict):
            detail = {k: (scrub_text(v, values) if isinstance(v, str) else v) for k, v in detail.items()}
        return AatError(exc.code, scrub_text(exc.message, values), exc.fix, detail)
    if isinstance(exc, CliError):
        return CliError(scrub_text(str(exc), values))
    return exc


def redact_jsonl(src, dst) -> None:
    """把 events JSONL 脱敏后写到 dst：老 run 里的脏数据也在这里洗一遍。"""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for line in src.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            lines.append(json.dumps(redact_record(json.loads(line)), ensure_ascii=False))
        except (json.JSONDecodeError, TypeError):
            # 坏行：保留原文供排查，但至少把文本里的 URL 洗掉
            lines.append(redact_text(line))
    dst.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
