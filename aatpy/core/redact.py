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
