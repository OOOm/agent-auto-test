"""无依赖的凭据脱敏：证据层、报告复制、审计日志共用同一套规则。

只做两件事，业务数据不动：

1. URL 的 userinfo（`user:pass@`）一律去掉；path 原样保留（路径本身是定位信息）
2. query 参数名命中凭据词表时，值换成 `***`；其它参数（如 phone）原样保留。
   对 **fragment / hash 路由**（`#/home?token=...`、`#access_token=...`）同样生效。

`redact_record` / `redact_jsonl` 给证据与日志用：递归处理字符串里的 URL，
并对命中 `CREDENTIAL_KEYS` 的字段整体打码。
"""
import json
import re
from pathlib import Path
from string import ascii_letters, ascii_uppercase, digits
from urllib.parse import quote, quote_plus, unquote_plus, urlsplit, urlunsplit

SENSITIVE_PARAMS = frozenset({
    "token", "access_token", "password", "pwd", "secret", "key",
    "sessionid", "cookie", "authorization",
})
CREDENTIAL_KEYS = re.compile(
    r"^(?:password|passwd|pwd|secret|token|access_token|authorization|cookie|sessionid)$", re.I)
# 绝对 URL（保留旧名/兼容外部引用）；宽扫描见 _URL_SPAN_RE。
_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.I)
# N8 ③：顶层 URL depth 0 → 参数内层 URL depth 1 → 再内层 depth 2；更深不递归（residual）。
MAX_NESTED_URL_DEPTH = 2
# N8 ①：自由文本/输出里的 URL span：绝对 + 受限相对形态（不含纯 path / 纯 #section / 裸 token=ab）。
_URL_SPAN_RE = re.compile(
    r"https?://[^\s\"'<>]+"                                    # 绝对
    r"|(?<![A-Za-z0-9+.-]:)//[^\s\"'<>]*[?#@][^\s\"'<>]*"      # 协议相对（? / # / @；不接在 scheme: 后）
    r"|(?<![A-Za-z0-9+.-]:)(?<!/)/(?:[^\s\"'<>]*?)[?#][^\s\"'<>]*"  # /path?.. 或 /path#..（非 // 片段）
    r"|\?[^\s\"'<>]*=[^\s\"'<>]*"                            # ?key=value
    r"|#(?:/[^\s\"'<>]*\?[^\s\"'<>]*|[^\s\"'<>]*=[^\s\"'<>]*)"  # #/route?.. 或 #key=value
    r"|[A-Za-z0-9._~%/-]+[?#][^\s\"'<>]+",                      # 裸 path?.. / path#..
    re.I,
)
_SPAN_TRAIL = ".,;:!?)]}"


def _is_url_form(value) -> bool:
    """值是否 URL 形态（N8 ③ 嵌套识别；不含普通业务值，如 phone=138.../foo=bar）。"""
    if not isinstance(value, str) or not value:
        return False
    if "://" in value or value.startswith(("//", "/", "?", "#")):
        return True
    return bool(re.match(r"^[A-Za-z0-9._~%/-]+[?#]", value))


def _clean_url_span(span: str):
    """返回 (脱敏后的 span, 尾部标点)；绝对 URL 保持旧行为，相对 URL 去掉句末标点。"""
    if span.lower().startswith(("http://", "https://")):
        return redact_url(span), ""
    url = span.rstrip(_SPAN_TRAIL)
    return redact_url(url), span[len(url):]


def _redact_query(query: str, depth: int = 0) -> str:
    """替换凭据参数值；非敏感参数里的 URL 形态值递归脱敏（N8 ③，depth ≤ 2）。

    - 敏感参数：整值 `***`（不递归）；
    - 非敏感参数：保留 key；值若是 URL 形态（raw 或一次 percent-decode）→ 递归 redact_url；
      编码值用 quote(safe="") 回写（`***` → `%2A%2A%2A`）；非 URL 值原样；
    - 外层/内层非敏感参数、path、`phone=` 保留。
    """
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
    """fragment / hash 路由里的 query 也按同一词表脱敏；路由段（`/login`）不动。

    - `#/home?token=TOK&phone=1` → `#/home?token=***&phone=1`
    - `#access_token=TOK&token_type=bearer` → `#access_token=***&token_type=bearer`
    - `#/login` / `#section` → 原样
    """
    if not fragment:
        return fragment
    if "?" in fragment:
        route, query = fragment.split("?", 1)
        return route + "?" + _redact_query(query, depth)
    return _redact_query(fragment, depth)


def redact_url(url: str, depth: int = 0) -> str:
    """去 userinfo + 参数名级脱敏（query 与 fragment/hash query），递归非敏感参数内 URL（N8 ③）。

    path 不动；解析失败整体记 `***`；depth 上限 MAX_NESTED_URL_DEPTH（更深层保留，residual）。
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return "***"
    netloc = parts.netloc.rpartition("@")[2]
    if parts.scheme and not netloc:
        return "***"  # 有 scheme 没 host，解析不了
    query = _redact_query(parts.query, depth)
    fragment = _redact_fragment(parts.fragment, depth)
    return urlunsplit((parts.scheme, netloc, parts.path, query, fragment))


def redact_text(text: str) -> str:
    """脱敏文本里的绝对/受限相对 URL 凭据（console/pageerror/explore/标签/报告等，N8 ①）。

    只对 URL span 的 userinfo/敏感 query/fragment 生效；纯 path、`#section`、裸 `token=ab`
    与 JS 关键字不当作 URL；非敏感 path/host/`phone=`/JS 保留。
    """
    if not isinstance(text, str) or not text:
        return text

    def repl(m):
        safe, tail = _clean_url_span(m.group(0))
        return safe + tail

    return _URL_SPAN_RE.sub(repl, text)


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


_LABEL_RE = re.compile(r"^完成：(?P<action>[A-Za-z][A-Za-z0-9]*)(?:\s+(?P<arg>.*))?$", re.S)
_ANCHOR_ID_RE = re.compile(r"^anchor-\S+$")
_LABEL_MODIFIERS = frozenset({"Shift", "Control", "Alt", "Meta"})
_STANDARD_KEYS = frozenset(
    {"Enter", "Tab", "Escape", "Backspace", "Delete", "Insert", "Home", "End",
     "PageUp", "PageDown", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
     "Space", "CapsLock", "ContextMenu", "PrintScreen", "ScrollLock", "Pause"}
    | {f"F{i}" for i in range(1, 13)}
    | {f"Digit{i}" for i in range(10)}
    | {f"Key{c}" for c in ascii_uppercase}
    | {f"Numpad{i}" for i in range(10)}
    | set(ascii_letters + digits)
)
_LABEL_VALUE_ACTIONS = frozenset({"fill", "upload", "select"})


def _is_standard_key(arg: str) -> bool:
    """press 标准键白名单：标准键/单字符；允许 Shift/Control/Alt/Meta 组合前缀。"""
    parts = arg.split("+")
    if not parts or any(not p for p in parts):
        return False
    return all(p in _LABEL_MODIFIERS for p in parts[:-1]) and parts[-1] in _STANDARD_KEYS


def redact_label(label, secrets=()) -> str:
    """N7-A：清洗 plan 派生 shot 标签（`完成：<action> <arg>` / `断言前：…` / 自由文本）。

    - `fill`/`upload`/`select`：锚点 ID 保留，其余 arg 整段 `***`（保留值/路径不泄漏）；
    - `press`：锚点 ID / 标准键（含修饰组合）/ 单字符保留，其余 `***`；
    - `goto`/`waitForResponse`/`click`/`check`/`hover`：保留诊断，仅走 URL（①/③）+已知凭据清洗；
    - `断言前：…` 与自由文本：仅 URL/已知凭据清洗，不结构遮罩业务文本；
    - 幂等、不剥 JS、不删除标签、不改其他字段语义。
    """
    if not isinstance(label, str):
        return label
    secret_list = list(secrets or ()) + url_secrets(label)
    m = _LABEL_RE.match(label)
    if not m:
        return scrub_text(label, secret_list)
    action = m.group("action")
    arg = m.group("arg")
    if not arg:
        return f"完成：{action}"
    if action in _LABEL_VALUE_ACTIONS:
        if not _ANCHOR_ID_RE.match(arg):
            arg = "***"
    elif action == "press":
        if not (_ANCHOR_ID_RE.match(arg) or _is_standard_key(arg)):
            arg = "***"
    if arg != "***":
        arg = scrub_text(arg, list(secrets or ()) + url_secrets(arg))
    return f"完成：{action} {arg}"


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
    """已知敏感值的原样、JSON/JS 转义与 URL-encode 形式（CLI 错误文本可能回显 JS 或编码值）。"""
    variants: set[str] = set()
    for value in values or ():
        if not isinstance(value, str) or value == "":
            continue
        variants.add(value)
        for ensure_ascii in (False, True):
            escaped = json.dumps(value, ensure_ascii=ensure_ascii)[1:-1]
            if escaped:
                variants.add(escaped)
        for encoded in (quote(value, safe=""), quote_plus(value)):
            if encoded and encoded != value:
                variants.add(encoded)
    return sorted(variants, key=len, reverse=True)


def _add_secret(found: set[str], value, min_len: int = 3) -> None:
    if not isinstance(value, str) or not value:
        return
    for variant in (value, unquote_plus(value)):
        if variant and len(variant) >= min_len:
            found.add(variant)


def url_secrets(url, _depth: int = 0) -> list[str]:
    """从 URL 里提取可能被错误文本回显的凭据片段（R7，含无 scheme 的片段与转义形式）。

    覆盖：
    - userinfo：username / password 及 percent-decode 形式；以及
      `user:pass@host`、`user@host`、`pass@host` 组合——urllib 的 InvalidURL 会把
      `pass@host` 当“port”片段回显（如 `nonnumeric port: 'secret@fake.example'`）；
    - query 与 fragment/hash 路由 query 中敏感参数的值（raw + decoded；非凭据如 phone 不收）；
    - N8 ③：非敏感参数里的 URL 形态值（raw / 一次 decode）递归收集内层 userinfo/敏感项
      （depth ≤ 2；`<3` 阈值保持）；
    - 返回按长度倒序去重；`<3` 的短值不单独收集（避免把错误文本里的常见字符全洗掉）。
    """
    if not isinstance(url, str) or not url:
        return []
    found: set[str] = set()
    try:
        parts = urlsplit(url)
    except ValueError:
        return []
    netloc = parts.netloc
    if not netloc:
        # 容忍无 scheme 的 `user:pass@host/path?token=...`：只看第一段
        head = parts.path.split("/", 1)[0]
        if "@" in head:
            netloc = head
    if "@" in netloc:
        userinfo, _, hostport = netloc.rpartition("@")
        host = hostport.rsplit(":", 1)[0] if hostport.count(":") == 1 else hostport
        host = host.split(":", 1)[0] if ":" in host and not host.startswith("[") else host
        raw_user, raw_pass = (userinfo.split(":", 1) + [""])[:2]
        users = {raw_user, unquote_plus(raw_user)}
        passes = {raw_pass, unquote_plus(raw_pass)}
        for value in list(users) + list(passes):
            _add_secret(found, value)
        hosts = {h for h in (host, hostport) if h}
        for user in users:
            for password in passes:
                for h in hosts:
                    combos = []
                    if user and password:
                        combos += [f"{user}:{password}@{h}", f"{password}@{h}", f"{user}@{h}"]
                    elif user:
                        combos += [f"{user}@{h}"]
                    for combo in combos:
                        _add_secret(found, combo, min_len=4)
    queries = [parts.query]
    frag = parts.fragment
    if "?" in frag:
        queries.append(frag.split("?", 1)[1])
    elif "=" in frag:
        queries.append(frag)
    for query in queries:
        for seg in (query or "").split("&"):
            raw_key, eq, raw_val = seg.partition("=")
            if not eq:
                continue
            key = unquote_plus(raw_key).strip().lower()
            if key in SENSITIVE_PARAMS:
                _add_secret(found, raw_val)
                continue
            if _depth < MAX_NESTED_URL_DEPTH and raw_val:
                candidates = [raw_val]
                decoded = unquote_plus(raw_val)
                if decoded != raw_val:
                    candidates.append(decoded)
                for candidate in candidates:
                    if _is_url_form(candidate):
                        found.update(url_secrets(candidate, _depth + 1))
    return sorted(found, key=len, reverse=True)


# B1-A/B1-B（CODE-REVIEW-001/002，R10 零回归）：
# - 完整/绝对 URL 已知值：按 old main R10 语义整段 `***`；只有“完整 URL 且末尾是敏感参数值”的
#   已知值在后接 token 续写字符（字母数字/`_`/`%`/`+`）时暂不整段（避免截断更长 token，交给 URL span）；
#   后接句末标点/中文标点/`:`/`/more`/`.&phone` 等仍整段 `***`（old main 行为）。
# - 结构/片段/前缀型相对 known 值（`/`、`?`、`#`、`//`、`://`、`https://`、`x?`、`?token=`、
#   `#token=`、`/p?token=S`、`?token=S`、`p?token=S`、`#token=S` 等）**不做整段替换**：交给
#   URL span 脱敏（含多参数/短 token/嵌套 next），避免删掉 `?`/`#`/`//` 让后续参数脱出解析。
_URL_TOKEN_EXTEND = frozenset(ascii_letters + digits + "_%+")


def _is_full_absolute_url(value) -> bool:
    """完整/绝对 URL（scheme://host...；`https://` 这类只有 scheme 的不算）。"""
    if not isinstance(value, str) or not value:
        return False
    return bool(re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://[^/\s?#]+(?:[/?#].*)?$", value, re.S))


def _url_has_sensitive_param(value: str) -> bool:
    """已知完整 URL 的 query/fragment 是否含敏感参数（用于 token 续写边界保护）。"""
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    queries = []
    if parts.query:
        queries.append(parts.query)
    frag = parts.fragment
    if "?" in frag:
        queries.append(frag.split("?", 1)[1])
    elif "=" in frag:
        queries.append(frag)
    for query in queries:
        for seg in query.split("&"):
            key = unquote_plus(seg.partition("=")[0]).strip().lower()
            if key in SENSITIVE_PARAMS:
                return True
    return False


def _is_structural_url_known(value: str) -> bool:
    """结构/片段/前缀型 URL-like known 值：不做整段替换，交给 URL span。"""
    if not _is_url_form(value):
        return False
    if _is_full_absolute_url(value):
        return False
    if value in ("/", "//") or "://" in value or value.startswith("//"):
        return True
    return "?" in value or "#" in value


def _replace_token_boundary(text: str, variant: str) -> str:
    """完整 URL + 敏感参数值：后接 token 续写字符时暂不整段替换（交给 URL span），否则整段 `***`。"""
    if not variant:
        return text
    out: list[str] = []
    i = 0
    while True:
        j = text.find(variant, i)
        if j < 0:
            out.append(text[i:])
            break
        end = j + len(variant)
        nxt = text[end:end + 1]
        if nxt == "" or nxt not in _URL_TOKEN_EXTEND:
            out.append(text[i:j])
            out.append("***")
            i = end
        else:
            out.append(text[i:end])
            i = end
    return "".join(out)


def scrub_text(text, values=()) -> str:
    """清洗错误文本：已知敏感值（含 URL 形态/URL 内/URL 片段）及其转义形式 → `***`，再脱敏 URL 凭据。

    用于外部 CLI 的错误文本（可能在 stderr 回显 `run-code` 的 JS 源码，里面带填充值，或只回显
    无 scheme 的 `secret@host` / `token=...` 片段）。

    顺序（R10 + R7 都要成立）：
    1. **先替换 URL 形态的已知敏感值**（variant 含 `://`）：URL 形态的密码/验证码/fill 值/
       auth-state 值/URL 形态 token 必须整段变 `***`；若先占位，它们会躲进占位符而漏洗；
    2. 再对剩余完整 URL 占位：先 `redact_url`，再对脱敏结果套用**非 URL 变体**（覆盖 URL
       path / 非敏感 query / host 里出现的已知值；URL 的 userinfo 已先去掉，所以 R7 的
       `user:pass@host` 组合不会把 host 一并吃掉，保留诊断意义）；
    3. 占位符之外的文本再做非 URL 变体替换；
    4. 还原占位符。

    另外：URL 形态的敏感值会通过 `url_secrets()` 展开出它的 userinfo/敏感 query 片段一并清洗。
    值按长度倒序替换，避免短值先把长值切碎；空值/非字符串忽略。
    """
    if not isinstance(text, str) or not text:
        return text
    # 已知值分类（B1-A/B1-B，R10 零回归 + ①/③ 结构值安全）：
    # - 完整/绝对 URL known 值：old main R10 整段 `***`；若其 query/fragment 含敏感参数，后接 token
    #   续写字符时暂缓（由 URL span 遮罩），避免截断更长 token；标点/中文/`:`/`/more`/`.&phone` 仍整段；
    # - 结构/片段/前缀型相对 URL known 值：不整段替换（避免删 `?`/`#`/`//`）；交给 URL span + 组件变体；
    # - 非 URL 值（含 url_secrets 展开的 userinfo/token 片段）与纯相对路径 known 值：保持原全局变体替换。
    expanded: list[str] = list(values or ())
    for value in values or ():
        if _is_url_form(value):
            expanded.extend(url_secrets(value))
    url_variant_modes: dict[str, str] = {}
    rest_variants_set: set[str] = set()
    for value in expanded:
        if not isinstance(value, str) or not value:
            continue
        if _is_full_absolute_url(value):
            mode = "token_boundary" if _url_has_sensitive_param(value) else "whole"
            for variant in _secret_variants([value]):
                prev = url_variant_modes.get(variant)
                url_variant_modes[variant] = "token_boundary" if "token_boundary" in (prev, mode) else "whole"
        elif _is_structural_url_known(value):
            continue  # 结构/片段/前缀：交给 URL span（含多参数/短 token/嵌套），不整段替换
        elif _is_url_form(value):
            rest_variants_set.update(_secret_variants([value]))  # 纯相对路径 known（无 ?/#）：保持旧行为
        else:
            rest_variants_set.update(_secret_variants([value]))
    url_variants_list = sorted(url_variant_modes.items(), key=lambda kv: len(kv[0]), reverse=True)
    rest_variants = sorted(rest_variants_set, key=len, reverse=True)

    out = text
    # 1) 完整/绝对 URL known 值：整段 `***`（敏感参数值后接 token 续写字符时由 URL span 兜底）
    for variant, mode in url_variants_list:
        if mode == "whole":
            out = out.replace(variant, "***")
        else:
            out = _replace_token_boundary(out, variant)

    # 2) 剩余 URL（绝对 + 受限相对，N8 ①）：按 URL 规则脱敏后，再套用非 URL 变体
    #    （path / 非敏感 query / host）；③ 嵌套内层 URL 已在 redact_url 内递归处理
    urls: list[str] = []

    def _stash(match):
        safe, tail = _clean_url_span(match.group(0))
        safe = safe + tail
        for variant in rest_variants:
            safe = safe.replace(variant, "***")
        urls.append(safe)
        return f"\x00AATURL{len(urls) - 1}\x00"

    out = _URL_SPAN_RE.sub(_stash, out)

    # 3) 占位符之外的非 URL 片段/已知值
    for variant in rest_variants:
        out = out.replace(variant, "***")

    # 4) 还原占位符
    for index, url in enumerate(urls):
        out = out.replace(f"\x00AATURL{index}\x00", url)
    return out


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


def redact_jsonl(src, dst, secrets=()) -> None:
    """把 events JSONL 脱敏后写到 dst：老 run 里的脏数据也在这里洗一遍。

    `secrets`：调用方已知的敏感值（如 baseUrl 的 userinfo/query/fragment 片段），
    连无 scheme 的 `secret@host` / `token=...` 回显也一并清洗（R7）。
    """
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for line in src.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            out = json.dumps(redact_record(json.loads(line)), ensure_ascii=False)
            lines.append(scrub_text(out, secrets) if secrets else out)
        except (json.JSONDecodeError, TypeError):
            # 坏行：保留原文供排查，但至少把文本里的 URL / 已知凭据片段洗掉
            lines.append(scrub_text(line, secrets) if secrets else redact_text(line))
    dst.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
