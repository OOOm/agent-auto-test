"""recon —— 用系统浏览器打开页面，产出锚点事实卡（.aat/facts/<page>.json）。

只用 CLI 驱动（`browser.driver=cli`；pytest 驱动已移除）：会话已开 → `goto` 复用当前页
（保留 sessionStorage）；未开 → `open`；注入走 `apply_storage_state`（addCookies +
addInitScript + goto）；成功与失败都**不关闭**会话（收尾用 `aatpy do close`）；`--session` 生效。

`--auth-state` / `browser.authState`（显式 flag 优先；相对路径按项目根）：
缺失保持 `env.auth-state-missing`；存在但坏/不可读/非法 schema/无可注入 →
`env.auth-state-bad`（exit 3）；flag/config 语法错误在 browser.session 之前拦下。
"""
import json
import hashlib
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from aatpy.core.anchors import (COLLECT_JS, anchor_digest, dedupe, filter_anchors,
                                normalize_page_targets, page_name_from_url, page_slug,
                                parse_only_text, to_anchor)
from aatpy.core.aria import aria_init_script
from aatpy.core.audit import BrowserAudit
from aatpy.core.auth_expiry import expiry_from_file, warning_for
from aatpy.core.browser_session import SESSION_MAX_LEN, browser_session_id, resolve_session
from aatpy.core.config import ensure_node_only_stack, load_config
from aatpy.core.errors import EXIT, AatError, content, env, usage
from aatpy.core.pages_manifest import (build_last_recon, canonical_row, check_reusable,
                                       ensure_pages_key, is_project_pages, page_fingerprint,
                                       project_pages_lock, project_pages_path, read_project_pages,
                                       row_content, write_project_pages)
from aatpy.core.redact import (auth_state_secrets, redact_text, redact_url, scrub_exception,
                               scrub_text, url_secrets)

meta = {"name": "recon", "summary": "探查页面，产出锚点事实卡（支持单 URL 或 --from-pages 批量）",
        "usage": "aatpy recon (--url <url> [--name <page>] | --from-pages <file>) "
                 "[--only-text <文案,...>] [--session <名>] "
                 "[--auth-state <文件>] [--headed] [--workers <n>] [--json]"}

_AUTH_MISSING_FIX = ("先 aatpy login --save <文件>（或 login --save-only 从已开会话保存），"
                     "再用 --auth-state 指定路径")
_AUTH_BAD_FIX = ("重新执行 aatpy login --save <文件>（或 login --save-only）生成登录态；"
                 "或提供合法 Playwright storageState（cookies[] + origins[]，可带 "
                 "origins[].sessionStorage[]）后重试")
_AUTH_STORAGE_FAIL = "auth-state 注入失败（storage_state 步骤）：Playwright 无法加载登录态（原文已隐去）"
_AUTH_SESSION_FAIL = "auth-state 注入失败（sessionStorage 步骤）：初始化脚本执行失败（原文已隐去）"
_ARIA_INJECT_FAIL = "ARIA 语义适配层注入失败（初始化脚本注册失败；原文已隐去）"
_PAGES_FIX = ('页面清单示例：aatpy recon --from-pages pages.json；'
              '格式 [{"name":"order-list","url":"https://site/#/order/list"}] '
              '或 {"pages":[{"url":"/order/list","targets":["查询"]}]}（相对 URL 需 baseUrl）')
_ONLY_TEXT_FIX = "aatpy recon --url <url> --only-text \"查询, 新增\"（多个文案用逗号/中文逗号分隔）"


class _BadAuthState(Exception):
    """内部校验失败：只携带固定安全 reason，绝不携带字段值/文件片段/JSON 原文。"""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class _AuthInjectError(Exception):
    """pytest 注入步骤失败：只记录步骤名，异常原文由调用方隐藏。"""

    def __init__(self, step: str):
        super().__init__(step)
        self.step = step


def _nonempty_str(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _bad_auth(target: str, reason: str) -> AatError:
    return env(f"auth-state 文件无效：{target}（{reason}）", code="env.auth-state-bad",
               fix=_AUTH_BAD_FIX)


def _resolve_auth_state(flags: dict, browser_cfg: dict) -> str | None:
    """解析 --auth-state / browser.authState：显式 flag 优先，失败不回退 config。"""
    if "auth-state" in flags:
        value = flags["auth-state"]
        if not isinstance(value, str) or not value.strip():
            raise usage("--auth-state 需要一个非空文件路径", code="usage.bad-value",
                        fix="aatpy recon --url <url> --auth-state auth-state.json")
        return value
    if "authState" not in browser_cfg:
        return None
    value = browser_cfg.get("authState")
    if value is None:
        return None
    if not isinstance(value, str):
        raise content("browser.authState 必须是字符串路径（.aat/config.json）",
                      code="content.config-bad",
                      fix="把 browser.authState 改成文件路径字符串，或删掉该键")
    if not value.strip():
        return None
    return value


def _warn_auth_expiry(root: Path, target: str | None) -> None:
    """v0.9.18 / #184（P0-4）：auth-state 文件里的 JWT exp 过期/临期 → stderr warning。"""
    if not isinstance(target, str) or not target.strip():
        return
    p = Path(target)
    if not p.is_absolute():
        p = root / p
    warn = warning_for(expiry_from_file(p))
    if warn:
        print(f"warning: {warn['message']}", file=sys.stderr)


def _normalize_auth_state(doc: dict) -> tuple[dict, list[dict]]:
    """校验 storageState（+ sessionStorage 扩展）；未知键忽略，归一化只保留已知字段。"""
    cookies_in = doc.get("cookies", [])
    if not isinstance(cookies_in, list):
        raise _BadAuthState("cookies 必须是数组")
    cookies: list[dict] = []
    for item in cookies_in:
        if not isinstance(item, dict):
            raise _BadAuthState("cookies 条目必须是对象")
        if not all(_nonempty_str(item.get(k)) for k in ("name", "domain", "path")) \
                or not isinstance(item.get("value"), str):
            raise _BadAuthState("cookies 条目缺少必填字段或类型错误")
        if "expires" in item:
            expires = item["expires"]
            if expires is not None and (isinstance(expires, bool)
                                        or not isinstance(expires, (int, float))):
                raise _BadAuthState("cookies 条目可选字段类型错误")
        for key in ("httpOnly", "secure"):
            if key in item and not isinstance(item[key], bool):
                raise _BadAuthState("cookies 条目可选字段类型错误")
        if "sameSite" in item and item["sameSite"] not in ("Strict", "Lax", "None"):
            raise _BadAuthState("cookies 条目可选字段类型错误")
        cookie = {k: item[k] for k in ("name", "value", "domain", "path")}
        # expires=null 按会话 cookie 处理（不把 None 传给 Playwright）；其余可选字段原样保留。
        for key in ("expires", "httpOnly", "secure", "sameSite"):
            if key in item and item[key] is not None:
                cookie[key] = item[key]
        cookies.append(cookie)

    origins_in = doc.get("origins", [])
    if not isinstance(origins_in, list):
        raise _BadAuthState("origins 必须是数组")
    native_origins: list[dict] = []
    session_stores: list[dict] = []
    for item in origins_in:
        if not isinstance(item, dict):
            raise _BadAuthState("origins 条目必须是对象")
        origin = item.get("origin")
        if not _nonempty_str(origin):
            raise _BadAuthState("origins 条目缺少 origin")
        stores: dict[str, list[dict]] = {}
        for key in ("localStorage", "sessionStorage"):
            entries_in = item.get(key, [])
            if not isinstance(entries_in, list):
                raise _BadAuthState("origins 条目的存储必须是数组")
            entries: list[dict] = []
            for entry in entries_in:
                if not isinstance(entry, dict):
                    raise _BadAuthState("origins 存储条目必须是对象")
                name, value = entry.get("name"), entry.get("value")
                if not isinstance(name, str) or not isinstance(value, str):
                    raise _BadAuthState("origins 存储条目缺少 name/value 或类型错误")
                entries.append({"name": name, "value": value})
            stores[key] = entries
        if stores["localStorage"]:
            native_origins.append({"origin": origin, "localStorage": stores["localStorage"]})
        if stores["sessionStorage"]:
            session_stores.append({"origin": origin, "sessionStorage": stores["sessionStorage"]})

    if not cookies and not native_origins and not session_stores:
        raise _BadAuthState("没有可注入的 cookies/origins 条目")
    return {"cookies": cookies, "origins": native_origins}, session_stores


def _load_auth_state(root: Path, target: str) -> dict:
    """共享校验（CLI / pytest）：返回归一化状态与已知敏感值；错误只含 target + 固定 reason。"""
    path = Path(target)
    if not path.is_absolute():
        path = root / path
    if not path.exists():
        raise env(f"找不到登录态文件：{target}", code="env.auth-state-missing",
                  fix=_AUTH_MISSING_FIX)
    if not path.is_file():
        raise _bad_auth(target, "不是普通文件")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise _bad_auth(target, "不是合法 JSON") from None
    except OSError:
        raise _bad_auth(target, "文件不可读") from None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        raise _bad_auth(target, "不是合法 JSON") from None
    if not isinstance(parsed, dict):
        raise _bad_auth(target, "顶层必须是 JSON 对象")
    try:
        native_state, session_stores = _normalize_auth_state(parsed)
    except _BadAuthState as e:
        raise _bad_auth(target, e.reason) from None
    return {"target": target, "path": path, "secrets": auth_state_secrets(parsed),
            "native_state": native_state, "session_stores": session_stores}


def _session_storage_script(session_stores: list[dict]) -> str:
    """生成按 origin 恢复 sessionStorage 的 init script（只含 origin 与 name/value）。"""
    stores = json.dumps(session_stores, ensure_ascii=False)
    return ("(() => {\n"
            f"  const stores = {stores};\n"
            "  const origin = location.origin;\n"
            "  if (!origin || origin === \"null\") return;\n"
            "  for (const s of stores) {\n"
            "    if (!origin.startsWith(s.origin)) continue;\n"
            "    for (const i of s.sessionStorage) {\n"
            "      try { sessionStorage.setItem(i.name, i.value); } catch (e) {}\n"
            "    }\n"
            "  }\n"
            "})();")


def _parse_only_text_flag(flags: dict) -> list[str] | None:
    """解析 --only-text；未给出 → None；给出但空/全分隔符/无值 → usage.bad-value。"""
    if "only-text" not in flags:
        return None
    raw = flags.get("only-text")
    if isinstance(raw, bool) or not isinstance(raw, str) or not raw.strip():
        raise usage("--only-text 需要一个非空文案列表", code="usage.bad-value", fix=_ONLY_TEXT_FIX)
    targets = parse_only_text(raw)
    if not targets:
        raise usage("--only-text 没有可用文案（不能全是分隔符/空白）", code="usage.bad-value", fix=_ONLY_TEXT_FIX)
    return targets


def _filter_warning_text(code: str) -> str:
    if code == "filter-no-match":
        return "warning: 过滤后没有匹配的锚点（filter-no-match）"
    if code == "filter-over-target":
        return "warning: 过滤后锚点超过 10 个（filter-over-target）"
    return f"warning: {code}"


# 疑似登录页判据（只在 auth-state 本该生效时用来拦截，保守优先）：
# - URL 的 path / hash 路由段就是 login/signin 等 → 直接判；
# - 否则：无业务表格/菜单/导航、节点很少（≤ 20），且有 password 输入框或登录文案。
#   「含 password 字段但多菜单/表格的业务页」不判登录页。
LOGIN_PAGE_MAX_NODES = 20
_LOGIN_URL_SEGMENTS = frozenset({"login", "signin", "sign-in", "sign_in", "logon", "log-in"})
_LOGIN_COPY_RE = re.compile(
    r"(请输入密码|密码登录|账号登录|用户登录|请登录|登录系统|手机号登录|验证码登录|扫码登录|"
    r"\b(?:log\s?in|sign\s?in)\b)", re.I)
_LOGIN_LABELS = frozenset({"登录", "登入", "立即登录", "重新登录", "登录系统",
                           "login", "signin", "sign in", "log in"})
_BUSINESS_ROLES = frozenset({"table", "grid", "treegrid", "menu", "menubar", "menuitem",
                             "tree", "navigation", "tablist"})
_LOGIN_PAGE_MSG = "疑似登录页（auth-state 未生效或已过期），未写入 facts：{url}"
_LOGIN_PAGE_FIX = ("重新执行 aatpy login --save <文件> 更新登录态；或带 --session <已登录会话> 重试；"
                   "确认 auth-state 与目标站点匹配")


def _login_url_hint(url) -> bool:
    """URL 的 path 或 hash 路由段是否就是登录路由（忽略 query 里的回跳地址）。"""
    if not isinstance(url, str) or not url:
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    fragment_route = (parts.fragment or "").split("?", 1)[0]
    for chunk in (parts.path or "", fragment_route):
        for segment in chunk.lower().split("/"):
            if segment.split(".", 1)[0] in _LOGIN_URL_SEGMENTS:
                return True
    return False


def _is_login_copy(value) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    text = re.sub(r"\s+", " ", value).strip()
    compact = text.replace(" ", "").lower()
    if compact in _LOGIN_LABELS:
        return True
    return bool(_LOGIN_COPY_RE.search(text))


def looks_like_login_page(nodes, url) -> bool:
    """采集到的页面是否疑似登录页（用于 auth-state 路径的 facts 防护与无 auth 的 warning）。"""
    if _login_url_hint(url):
        return True
    if not isinstance(nodes, list) or not nodes:
        return False
    usable = [n for n in nodes if isinstance(n, dict)]
    if not usable or len(usable) > LOGIN_PAGE_MAX_NODES:
        return False
    has_password = False
    has_copy = False
    for node in usable:
        tag = str(node.get("tag") or "").lower()
        role = str(node.get("role") or "").lower()
        if tag == "table" or role in _BUSINESS_ROLES:
            return False
        if tag == "input" and str(node.get("type") or "").lower() == "password":
            has_password = True
        for key in ("text", "label", "placeholder", "ariaLabel"):
            if _is_login_copy(node.get(key)):
                has_copy = True
    # password 单独出现时只在页面极简时判（避免把业务页的改密表单误判为登录页）。
    return has_copy or (has_password and len(usable) <= 8)


def _anchors_with_filter(nodes: list, page_name: str, only_targets: list[str] | None,
                         target_source: str | None, semantic_source: bool = False):
    """dedupe →（可选）按文案过滤；返回 (anchors, filter_meta, warnings)。

    0 节点重试在调用本函数之前完成；过滤后 0 锚点不触发重试。
    #194：给 dedupe 后保留的 anchor 写 additive matchCount = dedupe 前同 locator 的候选 anchor 数
    （例如 5 个「带入」被 dedupe 成 1 个 anchor → matchCount: 5，作者据此用 steps[].nth）。
    只影响 facts 字段；不改 anchor.id/locator/anchorDigest（摘要仍只取 {id, locator}）。
    """
    raw = [to_anchor(n, i + 1, page_name, semantic_source=semantic_source)
           for i, n in enumerate(nodes)]
    counts: dict[str, int] = {}
    for anchor in raw:
        counts[anchor["locator"]] = counts.get(anchor["locator"], 0) + 1
    anchors = dedupe(raw)
    for anchor in anchors:
        anchor["matchCount"] = counts[anchor["locator"]]
    if not only_targets:
        return anchors, None, []
    kept, meta, warnings = filter_anchors(anchors, only_targets, target_source or "cli", redact=redact_text)
    for code in warnings:
        print(_filter_warning_text(code), file=sys.stderr)
    return kept, meta, warnings


def _load_pages_file(root: Path, value: str) -> list:
    """读取 --from-pages 文件：根为 list 或 {"pages":[...]}；不打印原文/JSON 片段。"""
    path = Path(value)
    if not path.is_absolute():
        path = root / path
    if not path.is_file():
        raise content(f"找不到页面清单：{value}", code="content.pages-missing", fix=_PAGES_FIX)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        raise content(f"页面清单不可读或不是 UTF-8：{value}", code="content.pages-missing",
                      fix=_PAGES_FIX) from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise content(f"页面清单不是合法 JSON：{value}", code="content.pages-missing",
                      fix=_PAGES_FIX) from None
    if isinstance(data, dict):
        pages = data.get("pages")
        if not isinstance(pages, list):
            raise content("页面清单根必须是数组或 {\"pages\":[...]}", code="content.pages-missing",
                          fix=_PAGES_FIX)
    elif isinstance(data, list):
        pages = data
    else:
        raise content("页面清单根必须是数组或 {\"pages\":[...]}", code="content.pages-missing",
                      fix=_PAGES_FIX)
    if not pages:
        raise content("页面清单为空", code="content.no-pages", fix=_PAGES_FIX)
    return pages


def _resolve_batch_url(raw_url: str, base_url, index: int) -> str:
    """批量页 URL：绝对 http(s) 或 # / 开头的相对 URL（用 baseUrl 解析）；失败 usage.bad-value。"""
    u = raw_url.strip()
    if any(ord(ch) < 32 for ch in u):
        raise usage(f"第 {index} 页 URL 含控制字符或非法格式", code="usage.bad-value",
                    fix="页面写 http(s) 绝对 URL，或以 # / 开头的相对 URL 并配置 baseUrl")
    if u.lower().startswith(("http://", "https://")):
        try:
            parts = urlsplit(u)
        except ValueError:
            raise usage(f"第 {index} 页 URL 不是合法 URL", code="usage.bad-value",
                        fix="页面写 http(s) 绝对 URL，或以 # / 开头的相对 URL 并配置 baseUrl") from None
        if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
            raise usage(f"第 {index} 页 URL 必须是 http(s) 绝对 URL", code="usage.bad-value",
                        fix="页面写 http(s) 绝对 URL，或以 # / 开头的相对 URL 并配置 baseUrl")
        return u
    if u.startswith(("#", "/")):
        if not _nonempty_str(base_url) or not re.match(r"^https?://", base_url.strip(), re.I):
            raise usage("相对 URL 需要 .aat/config.json 配置有效 http(s) baseUrl",
                        code="usage.bad-value",
                        fix="在 .aat/config.json 写 baseUrl（如 http://127.0.0.1:4173），或把页面写成绝对 URL")
        try:
            resolved = urljoin(base_url.strip(), u)
            parts = urlsplit(resolved)
        except ValueError:
            raise usage(f"第 {index} 页相对 URL 无法解析", code="usage.bad-value",
                        fix="检查 baseUrl 与页面 URL") from None
        if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
            raise usage(f"第 {index} 页相对 URL 无法解析为 http(s) 地址", code="usage.bad-value",
                        fix="检查 baseUrl 与页面 URL")
        return resolved
    raise usage(f"第 {index} 页 URL 必须是 http(s) 绝对 URL 或以 # 或 / 开头的相对 URL",
                code="usage.bad-value",
                fix="页面写 http(s) 绝对 URL，或以 # / 开头的相对 URL 并配置 baseUrl")


def _batch_page_name(raw_name, resolved: str, index: int) -> str:
    """页名：显式 name > URL 末段 > page-NN；title 不参与。"""
    if _nonempty_str(raw_name):
        source = page_name_from_url(raw_name) if "://" in raw_name else raw_name
        return page_slug(source or raw_name)
    base = page_name_from_url(resolved)
    return page_slug(base) if base else f"page-{index:02d}"


def _prepare_batch_pages(rows: list, base_url) -> list[dict]:
    """校验页面条目、解析 URL/页名/targets/needsRecon；重名 fail-fast。"""
    pages: list[dict] = []
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise content(f"页面清单第 {index} 项必须是对象", code="content.no-pages", fix=_PAGES_FIX)
        raw_url = None
        for key in ("url", "href"):
            value = row.get(key)
            if _nonempty_str(value):
                raw_url = value
                break
        if raw_url is None:
            raise content(f"页面清单第 {index} 项缺少 url/href（必须是非空字符串）",
                          code="content.no-pages", fix=_PAGES_FIX)
        url = _resolve_batch_url(raw_url, base_url, index)
        raw_name = row.get("name")
        if raw_name is not None and not isinstance(raw_name, str):
            raise usage(f"页面清单第 {index} 项 name 必须是字符串", code="usage.bad-value",
                        fix="name 写字符串（或省略，按 URL 末段自动命名）")
        targets = None
        if "targets" in row:
            try:
                targets = normalize_page_targets(row.get("targets"))
            except ValueError as e:
                raise usage(f"页面清单第 {index} 项 targets 非法：{e}", code="usage.bad-value",
                            fix="targets 写字符串数组，如 [\"查询\", \"新增\"]") from None
            if not targets:
                targets = None
        skip = row.get("needsRecon") is False
        pages.append({"index": index, "url": url, "page": _batch_page_name(raw_name, url, index),
                      "targets": targets, "skip": skip, "raw": row, "raw_url": raw_url})
    seen: dict[str, int] = {}
    conflicts: list[tuple[str, int, int]] = []
    for page in pages:
        if page["page"] in seen:
            conflicts.append((page["page"], seen[page["page"]], page["index"]))
        else:
            seen[page["page"]] = page["index"]
    if conflicts:
        detail = "、".join(f"{name}（第 {first} 与第 {second} 项）" for name, first, second in conflicts)
        raise usage(f"页面名重复：{detail}", code="usage.bad-value",
                    fix="给冲突页写显式且互不相同的 name；不要依赖自动加后缀/覆盖")
    return pages


def _page_targets(page: dict, cli_targets: list[str] | None) -> tuple[list[str], str | None]:
    """该页本次的有效 targets 与来源：CLI 显式覆盖页面 targets，否则页面 targets，否则空。"""
    if cli_targets is not None:
        return list(cli_targets), "cli"
    if page["targets"]:
        return list(page["targets"]), "page"
    return [], None


def _auth_fingerprint_token(root: Path, auth_target: str | None) -> str:
    """auth-state 对增量复用的身份：内容 sha256 + 过期状态（none/unreadable/ok/expiring/expired）。"""
    if not auth_target:
        return "none"
    path = Path(auth_target)
    if not path.is_absolute():
        path = root / path
    try:
        raw = path.read_bytes()
    except OSError:
        return "unreadable"
    digest = hashlib.sha256(raw).hexdigest()
    warn = warning_for(expiry_from_file(path))
    state = {"auth-state-expired": "expired",
             "auth-state-expiring": "expiring"}.get((warn or {}).get("code"), "ok")
    return f"sha256:{digest}:{state}"


def _page_fingerprint(page: dict, cli_targets: list[str] | None, aria_script, *,
                      key: bytes, auth_token: str, session_name: str) -> str:
    targets, target_source = _page_targets(page, cli_targets)
    return page_fingerprint(page=page["page"], url=page["url"], targets=targets,
                            target_source=target_source, aria_script=aria_script,
                            key=key, auth=auth_token, session=session_name)


def _page_has_credentials(page: dict) -> bool:
    """URL 或页面原始 targets 经脱敏会被改写 → 视为含疑似凭据（不落项目清单）。"""
    if redact_url(page["url"]) != page["url"]:
        return True
    raw = page.get("raw") or {}
    targets = raw.get("targets")
    if isinstance(targets, list):
        for item in targets:
            if isinstance(item, str) and redact_text(item) != item:
                return True
    return False


def _warn_unsafe_pages(names: set[str]) -> None:
    for name in sorted(names):
        print(f"warning: 页面 {name} 的 URL/targets 含疑似凭据，不写入 .aat/pages.json"
              "（写回时移除同名旧行；普通 pages 输入文件原样保留；建议改用 auth-state 或脱敏）",
              file=sys.stderr)


def _write_project_rows(root: Path, merged_rows: list, unsafe_names: set[str], *,
                        key: bytes) -> None:
    """写回可持久化行（过滤疑似凭据行）；无安全行时不留下含凭据的清单。"""
    rows = [row for row in merged_rows
            if isinstance(row, dict) and row.get("name") not in unsafe_names]
    if rows:
        write_project_pages(root, rows, key=key)
        return
    path = project_pages_path(root)
    if path.exists():
        try:
            path.unlink()
        except OSError:
            pass


def _merge_project_rows(selected_pages: list[dict], base_rows: list, base_pages: list[dict],
                        *, is_project_input: bool,
                        cli_targets: list[str] | None = None,
                        aria_script=None, key: bytes, auth_token: str,
                        session_name: str) -> tuple[list, dict[str, int]]:
    """把本次选中的页面行 upsert 进项目级清单（#238 A）。

    - 项目清单作为输入（is_project_input）：输入行就是清单行，按输入顺序归一；
      行内容未变时保留旧 lastRecon（B 再按指纹/摘要校验）。
    - 普通/稀疏 pages 文件：以现有 `.aat/pages.json` 为底，已有 name 原位更新、新 name
      追加、未列出的行保留（只更新/只运行列出的行）；更新行内容不变时保留旧 lastRecon。
    """
    if is_project_input:
        merged = []
        for page in selected_pages:
            raw = page["raw"]
            old_meta = raw.get("lastRecon")
            fp = _page_fingerprint(page, cli_targets, aria_script, key=key,
                                   auth_token=auth_token, session_name=session_name)
            keep = (old_meta if isinstance(old_meta, dict)
                    and old_meta.get("fingerprint") == fp else None)
            merged.append(canonical_row(raw, page=page["page"], raw_url=page["raw_url"],
                                        keep_meta=keep))
        return merged, {p["page"]: i for i, p in enumerate(selected_pages)}

    index_by_name = {p["page"]: i for i, p in enumerate(base_pages)}
    merged = [dict(row) if isinstance(row, dict) else row for row in base_rows]
    for page in selected_pages:
        raw = page["raw"]
        new_row = canonical_row(raw, page=page["page"], raw_url=page["raw_url"], keep_meta=None)
        fp = _page_fingerprint(page, cli_targets, aria_script, key=key,
                               auth_token=auth_token, session_name=session_name)
        idx = index_by_name.get(page["page"])
        if idx is not None and 0 <= idx < len(merged):
            old_row = merged[idx]
            old_meta = (old_row.get("lastRecon")
                        if isinstance(old_row, dict) and isinstance(old_row.get("lastRecon"), dict)
                        else None)
            if (old_meta is not None and old_meta.get("fingerprint") == fp
                    and row_content(old_row) == row_content(new_row)):
                new_row = canonical_row(raw, page=page["page"], raw_url=page["raw_url"],
                                        keep_meta=old_meta)
            merged[idx] = new_row
        else:
            index_by_name[page["page"]] = len(merged)
            merged.append(new_row)
    return merged, index_by_name


def _record_page_success(merged_rows: list, row_index: dict[str, int], page_name: str,
                         facts: dict, fingerprint: str) -> None:
    """成功写 facts 后刷新项目清单行里的 lastRecon（B 复用元数据）。"""
    idx = row_index.get(page_name)
    if idx is None or not (0 <= idx < len(merged_rows)) or not isinstance(merged_rows[idx], dict):
        return
    row = dict(merged_rows[idx])
    row["lastRecon"] = build_last_recon(facts=facts, fingerprint=fingerprint)
    merged_rows[idx] = row


def _summarize_pages(out_pages: list[dict]) -> dict:
    """批量汇总；unchanged 复用页的 anchors 计入合计（needsRecon=false 跳过不计）。"""
    ok_n = sum(1 for p in out_pages if p["status"] == "ok")
    failed_n = sum(1 for p in out_pages if p["status"] == "failed")
    skipped_n = sum(1 for p in out_pages if p["status"] == "skipped")
    anchors_n = sum(p.get("anchors", 0) for p in out_pages
                    if p["status"] == "ok"
                    or (p["status"] == "skipped" and p.get("reason") == "unchanged"))
    warnings_n = sum(len(p.get("warnings") or []) for p in out_pages if p["status"] == "ok")
    return {"total": len(out_pages), "ok": ok_n, "failed": failed_n,
            "skipped": skipped_n, "anchors": anchors_n, "warnings": warnings_n}


def _parse_workers_flag(flags: dict) -> int:
    """`--workers <n>`：默认 1；无值/非十进制正整数/0 → usage.bad-value（浏览器动作前）。"""
    if "workers" not in flags:
        return 1
    raw = flags.get("workers")
    if isinstance(raw, bool) or not isinstance(raw, str) or not re.fullmatch(r"[0-9]+", raw.strip()):
        raise usage("--workers 需要一个正整数（如 --workers 2）", code="usage.bad-value",
                    fix="aatpy recon --from-pages pages.json --workers 2（默认 1 = 串行）")
    value = int(raw.strip())
    if value < 1:
        raise usage("--workers 必须 ≥ 1（默认 1 = 串行）", code="usage.bad-value",
                    fix="aatpy recon --from-pages pages.json --workers 2")
    return value


def _worker_session_names(base_name: str, count: int) -> list[str]:
    """并行 worker 的独立 CLI 会话名：worker 0 复用 base（保住已登录 session），
    其余派生 `-aat-wN`（命名空间降低与用户自建会话误撞；N 从 2 起）。"""
    names = [base_name]
    for index in range(1, count):
        names.append(f"{base_name}-aat-w{index + 1}")
    return names


def _run_batch_page(root: Path, page: dict, *, flags: dict, browser_cfg: dict, auth,
                    session_name: str, session_id: str, audit: BrowserAudit,
                    aria_script: str | None, targets: list[str] | None,
                    target_source: str | None) -> tuple[dict, dict | None]:
    """跑批量中的一页：成功返回 (ok entry, facts data)；AatError 返回 (failed entry, None)。

    意外 Exception 不在这里捕获（沿用 cli 层 internal.unexpected 收口）。
    """
    base = {"page": page["page"], "url": redact_url(page["url"])}
    try:
        result = _recon_cli(root, page["url"], page["page"], browser_cfg,
                            headed=bool(flags.get("headed")), auth=auth,
                            session_name=session_name, session_id=session_id, audit=audit,
                            only_targets=targets or None, target_source=target_source,
                            aria_script=aria_script)
        data = result["data"]
        entry = {**base, "status": "ok", "path": data["path"],
                 "anchors": len(data["anchors"]), "stats": data["stats"]}
        if data.get("filter") is not None:
            entry["filter"] = data["filter"]
        if data.get("warnings"):
            entry["warnings"] = list(data["warnings"])
        return entry, data
    except AatError as e:
        secrets = list(auth["secrets"]) if auth else []
        for item in url_secrets(page["url"]):
            if item not in secrets:
                secrets.append(item)
        error = {"code": e.code, "message": scrub_text(e.message, secrets),
                 "fix": scrub_text(e.fix or "", secrets)}
        return {**base, "status": "failed", "error": error}, None


def _run_batch_locked(*, root: Path, flags: dict, raw_from: str, cli_targets,
                      workers: int, config: dict, aria_script, browser_cfg: dict,
                      pages: list[dict], session_name: str, session_id: str,
                      source: str, auth_target, log) -> dict:
    """持有跨进程项目清单锁后执行：读取/合并/决策/写回/逐页（串行或 slot 并行）。"""
    pages_key = ensure_pages_key(root)
    auth_token = _auth_fingerprint_token(root, auth_target)
    # #238 A：项目级探索清单 `.aat/pages.json`；稀疏/普通 pages 文件按 name upsert 进去。
    input_path = Path(raw_from)
    if not input_path.is_absolute():
        input_path = root / input_path
    is_project_input = is_project_pages(root, input_path)
    if is_project_input and input_path.is_symlink():
        raise content("项目级页面清单不能是符号链接：.aat/pages.json",
                      code="content.pages-missing",
                      fix="把 .aat/pages.json 换成普通文件，或删除后重跑 recon 重建")
    base_rows: list = []
    base_pages: list[dict] = []
    if not is_project_input:
        base_rows = read_project_pages(root)
        if base_rows:
            base_pages = _prepare_batch_pages(base_rows, config.get("baseUrl"))
    merged_rows, row_index = _merge_project_rows(
        pages, base_rows, base_pages, is_project_input=is_project_input,
        cli_targets=cli_targets, aria_script=aria_script, key=pages_key,
        auth_token=auth_token, session_name=session_name)
    # R4：按「最终生效的行」判定——本次输入行覆盖同名 base 行时只看当前行；未被覆盖的
    # 旧 base 行才按旧内容判定（否则「旧凭据行 → 新干净同名行」会被误删/误警告一轮）。
    current_names = {p["page"] for p in pages}
    unsafe_names = {p["page"] for p in pages if _page_has_credentials(p)}
    unsafe_names |= {p["page"] for p in base_pages
                     if p["page"] not in current_names and _page_has_credentials(p)}
    _warn_unsafe_pages(unsafe_names)

    # #238 B：先决定每页是 run / needsRecon=false / unchanged，再决定是否短路/起浏览器。
    decisions: list[tuple[str, dict | None]] = []
    for page in pages:
        base = {"page": page["page"], "url": redact_url(page["url"])}
        # R4：项目清单里的凭据行强制重探（即使行内 needsRecon:false），写回时移除。
        if page["skip"] and not (is_project_input and page["page"] in unsafe_names):
            decisions.append(("skip", {**base, "status": "skipped",
                                       "reason": "needsRecon=false"}))
            continue
        if (is_project_input and page["page"] not in unsafe_names
                and page["raw"].get("needsRecon") is not True):
            row = merged_rows[row_index[page["page"]]]
            targets, target_source = _page_targets(page, cli_targets)
            trace = check_reusable(root, row=row, page=page["page"], url=page["url"],
                                   targets=targets, target_source=target_source,
                                   aria_script=aria_script, key=pages_key,
                                   auth=auth_token, session=session_name)
            if trace is not None:
                decisions.append(("unchanged", {**base, "status": "skipped",
                                                "reason": "unchanged", **trace}))
                continue
        decisions.append(("run", None))

    executable = [i for i, (kind, _entry) in enumerate(decisions) if kind == "run"]
    effective_workers = min(workers, len(executable))
    suffix = f"-aat-w{effective_workers}"
    if effective_workers > 1 and len(session_name) + len(suffix) > SESSION_MAX_LEN:
        where = "browser.cliSession" if source == "config" else "--session"
        raise usage(
            f"派生并行 worker 会话名过长：base 会话名最长 {SESSION_MAX_LEN} 字符（当前 {len(session_name)}，"
            f"需要追加 {suffix}）", code="usage.bad-value",
            fix=f"缩短 {where} 或减少 --workers（并行 worker 0 用 base，其余用 <base>-aat-wN）")
    if all(kind != "run" for kind, _entry in decisions):
        _write_project_rows(root, merged_rows, unsafe_names, key=pages_key)
        out_pages = [entry for _kind, entry in decisions]
        print("warning: 所有页面均被跳过（all-pages-skipped）；未启动浏览器/未加载登录态",
              file=sys.stderr)
        return {"data": {
            "pages": out_pages,
            "summary": _summarize_pages(out_pages),
            "errors": [],
            "warnings": ["all-pages-skipped"],
        }, "exitCode": EXIT["OK"]}

    if effective_workers > 1:
        worker_sessions = []
        for name in _worker_session_names(session_name, effective_workers):
            wsid = browser_session_id(name)
            waudit = BrowserAudit(log, browser_session=name,
                                  browser_session_id=wsid, driver="cli")
            waudit.session(source)
            worker_sessions.append((name, wsid, waudit))
        audit = worker_sessions[0][2]
    else:
        audit = BrowserAudit(log, browser_session=session_name,
                             browser_session_id=session_id, driver="cli")
        audit.session(source)
        worker_sessions = [(session_name, session_id, audit)]

    auth = None
    if auth_target is not None:
        try:
            auth = _load_auth_state(root, auth_target)
        except AatError as e:
            audit.action("state-apply", ok=False, target=auth_target, error=e.message)
            raise
    # 通过预检 + auth 文件加载后再落盘页面行；全跳过在上面已写回。
    _write_project_rows(root, merged_rows, unsafe_names, key=pages_key)

    out_pages: list[dict | None] = [None] * len(pages)
    errors_by_index: dict[int, dict] = {}
    for index, (kind, pre_entry) in enumerate(decisions):
        if kind != "run":
            out_pages[index] = pre_entry

    if effective_workers <= 1:
        # workers=1（或只有 1 个可执行页）：既有串行路径，输出/facts/审计顺序不变。
        for index in executable:
            page = pages[index]
            targets, target_source = _page_targets(page, cli_targets)
            entry, data = _run_batch_page(
                root, page, flags=flags, browser_cfg=browser_cfg, auth=auth,
                session_name=worker_sessions[0][0], session_id=worker_sessions[0][1],
                audit=worker_sessions[0][2], aria_script=aria_script,
                targets=targets, target_source=target_source)
            out_pages[index] = entry
            if data is not None:
                _record_page_success(merged_rows, row_index, page["page"], data,
                                     _page_fingerprint(page, cli_targets, aria_script,
                                                       key=pages_key, auth_token=auth_token,
                                                       session_name=session_name))
            else:
                errors_by_index[index] = {"page": entry["page"], "url": entry["url"],
                                          "error": entry["error"]}
    else:
        # 每个 worker slot 是一个顺序单元：同一 slot 的页面串行驱动同一个 CLI 会话，
        # 不同 slot 并行且各有独立会话。不能把页面任务丢进单一共享队列——先完成的
        # 线程可能领走同 slot 的下一页，导致同一 session 被并发使用（REV-28-B1）。
        slot_pages: list[list[int]] = [[] for _ in range(effective_workers)]
        for slot, page_index in enumerate(executable):
            slot_pages[slot % effective_workers].append(page_index)

        def run_slot(worker_slot: int, page_indices: list[int]):
            wname, wsid, waudit = worker_sessions[worker_slot]
            results = []
            for page_index in page_indices:
                page = pages[page_index]
                targets, target_source = _page_targets(page, cli_targets)
                entry, data = _run_batch_page(
                    root, page, flags=flags, browser_cfg=browser_cfg, auth=auth,
                    session_name=wname, session_id=wsid, audit=waudit,
                    aria_script=aria_script, targets=targets, target_source=target_source)
                results.append((page_index, entry, data))
            return results

        with ThreadPoolExecutor(max_workers=effective_workers,
                                thread_name_prefix="aatpy-recon") as pool:
            # 按输入顺序轮询分配槽位；结果回填原下标 → pages[]/errors[] 始终按输入顺序。
            futures = [pool.submit(run_slot, slot, indices)
                       for slot, indices in enumerate(slot_pages) if indices]
            for future in as_completed(futures):
                for page_index, entry, data in future.result():
                    page = pages[page_index]
                    out_pages[page_index] = entry
                    if data is not None:
                        _record_page_success(merged_rows, row_index, page["page"], data,
                                             _page_fingerprint(page, cli_targets, aria_script,
                                                               key=pages_key,
                                                               auth_token=auth_token,
                                                               session_name=session_name))
                    else:
                        errors_by_index[page_index] = {"page": entry["page"],
                                                       "url": entry["url"],
                                                       "error": entry["error"]}

    _write_project_rows(root, merged_rows, unsafe_names, key=pages_key)
    final_pages = [p for p in out_pages if p is not None]
    errors = [errors_by_index[i] for i in sorted(errors_by_index)]
    failed_n = sum(1 for p in final_pages if p["status"] == "failed")
    data = {
        "pages": final_pages,
        "summary": _summarize_pages(final_pages),
        "errors": errors,
    }
    return {"data": data, "exitCode": EXIT["ENV"] if failed_n else EXIT["OK"]}



def _run_from_pages(ctx) -> dict:
    """批量 recon：--from-pages（恒批量形状）；逐页串行、失败隔离、共享一次 session/auth 加载。

    #238 A：把页面行沉淀进 `.aat/pages.json`（稀疏文件按 name upsert，只运行列出行）。
    #238 B：仅当输入就是 `.aat/pages.json` 时默认增量：行指纹 + facts 摘要校验通过 → unchanged
    跳过（不启浏览器/不访问该页，带 reusedFrom/anchorDigest/collectedAt）；`needsRecon:true`
    强制重探；任何校验不符都重探。
    #238 C：`--workers n`（默认 1）；n>1 时有效 worker = min(n, 可执行页数)，按输入顺序轮询
    分页，每 worker 独立 CLI 会话/page 状态与独立 BrowserAudit session；pages/errors 仍按输入
    顺序汇总；n=1（或只有 1 个可执行页）走既有串行路径。
    """
    root = Path(ctx["root"])
    flags = ctx["flags"]
    raw_from = flags.get("from-pages")
    if isinstance(raw_from, bool) or not isinstance(raw_from, str) or not raw_from.strip():
        raise usage("--from-pages 需要一个页面清单文件路径", code="usage.bad-value", fix=_PAGES_FIX)
    if "name" in flags:
        raise usage("--name 仅用于单 URL 探查；批量页请用页面对象的 name 字段",
                    code="usage.bad-value", fix="去掉 --name，改页面清单里的 name")
    cli_targets = _parse_only_text_flag(flags)
    workers = _parse_workers_flag(flags)
    config = load_config(root)
    ensure_node_only_stack(config)
    aria_script = aria_init_script(config)
    browser_cfg = config.get("browser") or {}

    def _preflight_pages():
        rows = _load_pages_file(root, raw_from)
        return _prepare_batch_pages(rows, config.get("baseUrl"))

    def _preflight_session():
        session = resolve_session(flags, config)
        target = _resolve_auth_state(flags, browser_cfg)
        _warn_auth_expiry(root, target)
        return session, target

    def _run_locked(pages, session, auth_target):
        session_name, session_id, source = session
        return _run_batch_locked(
            root=root, flags=flags, raw_from=raw_from, cli_targets=cli_targets,
            workers=workers, config=config, aria_script=aria_script,
            browser_cfg=browser_cfg, pages=pages, session_name=session_name,
            session_id=session_id, source=source, auth_target=auth_target,
            log=ctx.get("log"))

    input_path = Path(raw_from)
    if not input_path.is_absolute():
        input_path = root / input_path
    # 预检顺序不变：页文件/URL/名/targets → session 解析 → auth 目标语法 → 全跳过短路。
    if is_project_pages(root, input_path):
        # 项目清单输入：**读取本身也必须在锁内**（REV-29 M1）——否则锁外读到的旧快照
        # 会在写回时覆盖并发进程在锁内追加的行。普通/稀疏 pages 文件的预检仍在取锁前，
        # 坏输入不产生 `.aat` 锁副作用。
        if input_path.is_symlink():
            raise content("项目级页面清单不能是符号链接：.aat/pages.json",
                          code="content.pages-missing",
                          fix="把 .aat/pages.json 换成普通文件，或删除后重跑 recon 重建")
        with project_pages_lock(root):
            pages = _preflight_pages()
            session, auth_target = _preflight_session()
            return _run_locked(pages, session, auth_target)
    pages = _preflight_pages()
    session, auth_target = _preflight_session()
    with project_pages_lock(root):
        return _run_locked(pages, session, auth_target)


def run(ctx):
    root = Path(ctx["root"])
    flags = ctx["flags"]
    url = flags.get("url")
    raw_from = flags.get("from-pages")
    if raw_from is not None:
        if url is not None:
            raise usage("--url 与 --from-pages 不能同时使用", code="usage.bad-value",
                        fix="单页用 --url；多页用 --from-pages <文件>")
        return _run_from_pages(ctx)
    if not url or url is True:
        raise usage("缺 --url（或用 --from-pages <文件>）", code="usage.missing-arg",
                    fix="aatpy recon --url http://your-site/page（批量：aatpy recon --from-pages pages.json）")
    if "workers" in flags:
        raise usage("--workers 仅用于 --from-pages 批量探查", code="usage.bad-value",
                    fix="单页探查不需要 --workers；批量：aatpy recon --from-pages pages.json --workers 2")
    only_targets = _parse_only_text_flag(flags)

    config = load_config(root)
    ensure_node_only_stack(config)
    aria_script = aria_init_script(config)
    browser_cfg = config.get("browser") or {}
    # R6：默认 page 名只从 URL 的 hash 路由 / path 末段取（userinfo/query/fragment query 不参与）；
    # 显式 --name 若本身是 URL，也按同一规则取路由名，避免凭据进文件名/audit。
    raw_name = flags.get("name")
    if isinstance(raw_name, str) and raw_name.strip():
        source = page_name_from_url(raw_name) if "://" in raw_name else raw_name
        page_name = page_slug(source or raw_name)
    else:
        page_name = page_slug(page_name_from_url(url) or "page")
    session_name, session_id, source = resolve_session(flags, config)
    # 语法/优先级（usage.bad-value / content.config-bad）在 browser.session 与任何浏览器动作之前；
    # 文件存在性/内容校验在 browser.session 之后，失败写 state-apply ok=false（见 _load_auth_state）。
    auth_target = _resolve_auth_state(flags, browser_cfg)
    _warn_auth_expiry(root, auth_target)
    log = ctx.get("log")

    audit = BrowserAudit(log, browser_session=session_name,
                         browser_session_id=session_id, driver="cli")
    audit.session(source)

    auth = None
    if auth_target is not None:
        try:
            auth = _load_auth_state(root, auth_target)
        except AatError as e:
            audit.action("state-apply", ok=False, target=auth_target, error=e.message)
            raise

    target_source = "cli" if only_targets else None
    return _recon_cli(root, url, page_name, browser_cfg, headed=bool(flags.get("headed")),
                      auth=auth, session_name=session_name, session_id=session_id, audit=audit,
                      only_targets=only_targets, target_source=target_source,
                      aria_script=aria_script)


def _write_facts(root: Path, facts: dict) -> dict:
    # #168 B：唯一写入口统一补 collectedAt（本地时区偏移、秒精度）+ anchorDigest（写入的 anchors 的摘要）
    facts = {**facts,
             "collectedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
             "anchorDigest": anchor_digest(facts.get("anchors") or [])}
    out = root / ".aat" / "facts" / f"{facts['page']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"data": {**facts, "path": out.relative_to(root).as_posix()}, "exitCode": EXIT["OK"]}


def _recon_cli(root: Path, url: str, page_name: str, browser_cfg: dict, *, headed: bool = False,
               auth: dict | None = None, session_name: str = "default",
               session_id: str | None = None, audit: BrowserAudit,
               only_targets: list[str] | None = None,
               target_source: str | None = None,
               aria_script: str | None = None) -> dict:
    """用 @playwright/cli 探页面：navigate 复用/打开 → run-code 跑 COLLECT_JS → 截图。

    成功与失败都不调用 `close()`：会话留给后续 `do` / `recon` / `run` 续用。
    """
    from aatpy.core.clidriver import CliDriver, CliError

    cli = CliDriver(browser_cfg.get("cli") or None, timeout=int(browser_cfg.get("timeout") or 120),
                    session=session_name, cwd=root)
    shot_rel = f".aat/facts/{page_name}.png"
    shot_abs = root / shot_rel
    shot_abs.parent.mkdir(parents=True, exist_ok=True)
    shown_url = redact_url(url)
    state_target = auth["target"] if auth else None
    state_file = auth["path"] if auth else None

    # R7：URL 的 userinfo / 凭据 query / fragment query 值（含无 scheme 的 `secret@host` 片段）
    # 也要并进清洗集合——外部 CLI 可能只回显这些片段。auth-state 值由共享校验提供（R4）。
    secret_values = list(auth["secrets"]) if auth else []
    for item in url_secrets(url):
        if item not in secret_values:
            secret_values.append(item)

    def cli_error(action_name: str, exc: Exception, **fields):
        """记 audit 并返回要抛出的异常：文本统一清洗（auth-state 值 + URL 凭据片段）。

        - CliError → 包成 env.cli-failed（保留原错误码语义）；
        - AatError（CLI 超时/缺失等）→ 清洗后的同类型异常原样上抛（保留 env.cli-timeout 等）。
        """
        safe = scrub_exception(exc, secret_values)
        text = scrub_text(str(safe), secret_values)
        audit.action(action_name, ok=False, error=text, **fields)
        if isinstance(safe, CliError):
            return env(f"playwright-cli 执行失败：{text}", code="env.cli-failed",
                       fix="先确认 browser.cli 配置可用（aatpy doctor）；若页面有弹窗先 "
                           f"aatpy do dialog dismiss --session {session_name}")
        return safe

    if auth:
        try:
            cli.apply_storage_state(state_file, url)
            if aria_script is not None:
                cli.add_init_script(aria_script)
                cli.goto(url)
        except (CliError, AatError) as e:
            raise cli_error("state-apply", e, target=state_target) from None
        audit.action("state-apply", target=state_target)
    else:
        try:
            opened = cli.navigate(url, headed=headed)
            if aria_script is not None:
                cli.add_init_script(aria_script)
                cli.goto(url)
        except (CliError, AatError) as e:
            raise cli_error("open", e, target=shown_url) from None
        audit.action("open" if opened else "goto", target=shown_url, opened=opened)

    try:
        collect_js = f"async page => {{ return JSON.stringify(await page.evaluate({COLLECT_JS})); }}"
        nodes = cli.run_code(collect_js, dialog_retry=True) or []
        # 慢首屏：SPA 路由刚跳转时 DOM 还没渲染完，立即 collect 会拿到 0 节点，静默写出
        # 一张 0 锚点的事实卡（案例：pendingCase 的截图已渲染、facts 却是 0 锚点）。
        # 短轮询重试几次再认账；真的要不到就是 0 锚点（不编锚点）。
        for _ in range(3):
            if nodes:
                break
            time.sleep(1.0)
            nodes = cli.run_code(collect_js, dialog_retry=True) or []
        title = cli.run_code("async page => await page.title()", dialog_retry=True) or ""
    except (CliError, AatError) as e:
        raise cli_error("collect", e, target=shown_url) from None
    login_like = looks_like_login_page(nodes, url)
    if login_like and auth is not None:
        message = _LOGIN_PAGE_MSG.format(url=shown_url)
        audit.action("collect", ok=False, target=shown_url, error=message)
        raise env(message, code="env.cli-failed", fix=_LOGIN_PAGE_FIX)
    audit.action("collect", target=shown_url, count=len(nodes))

    try:
        cli.screenshot(shot_abs)
    except (CliError, AatError) as e:
        raise cli_error("shot", e, target=shot_rel) from None
    audit.action("shot", target=shot_rel, evidence=shot_rel)

    anchors, filter_meta, warnings = _anchors_with_filter(nodes, page_name, only_targets,
                                                          target_source,
                                                          semantic_source=aria_script is not None)
    if login_like:
        warnings = list(warnings) + ["looks-like-login-page"]
        print(f"warning: 疑似登录页（looks-like-login-page）：{shown_url}"
              "（未使用 auth-state；如要采登录后页面请注入登录态）", file=sys.stderr)
    facts = {
        "schemaVersion": 1,
        "page": page_name,
        "url": shown_url,
        "title": title if isinstance(title, str) else "",
        "screenshot": shot_rel,
        "driver": "cli",
        "runId": audit.run_id,
        "browserSessionId": session_id,
        "browserSession": session_name,
        "anchors": anchors,
        "stats": {"nodes": len(nodes), "anchors": len(anchors)},
    }
    if filter_meta is not None:
        facts["filter"] = filter_meta
    if warnings:
        facts["warnings"] = warnings
    return _write_facts(root, facts)


def render(d):
    if "pages" in d:
        s = d.get("summary") or {}
        lines = [f"批量探查完成：{s.get('total', 0)} 页（成功 {s.get('ok', 0)} / "
                 f"失败 {s.get('failed', 0)} / 跳过 {s.get('skipped', 0)}；锚点合计 {s.get('anchors', 0)}）"]
        for p in d.get("pages") or []:
            status = p.get("status")
            if status == "ok":
                lines.append(f"  [OK  ] {p['page']}  {p['path']}（锚点 {p.get('anchors', 0)}）")
                for code in p.get("warnings") or []:
                    lines.append(f"    warning: {p['page']} {code}")
            elif status == "failed":
                err = p.get("error") or {}
                lines.append(f"  [FAIL] {p['page']}  {err.get('code', '')}: {err.get('message', '')}")
            else:
                if p.get("reason") == "unchanged":
                    lines.append(f"  [SKIP] {p['page']}  unchanged（复用 "
                                 f"{p.get('reusedFrom', '旧 facts')}，锚点 {p.get('anchors', 0)}）")
                else:
                    lines.append(f"  [SKIP] {p['page']}  {p.get('reason', '')}")
        for code in d.get("warnings") or []:
            lines.append(f"  警告：{code}")
        if s.get("warnings"):
            lines.append(f"  过滤警告：{s['warnings']} 条（见各页 warnings）")
        return "\n".join(lines)
    lines = [f"探查完成：{d['page']}（{d['title']}）",
             f"  锚点 {d['stats']['anchors']} 个（候选节点 {d['stats']['nodes']}）",
             f"  写入 {d['path']}", ""]
    for a in d["anchors"][:10]:
        lines.append(f"  {a['id']:<20} {a['stability']:<7} {a.get('role', '-')} / {a.get('name', '')}")
    if len(d["anchors"]) > 10:
        lines.append(f"  …… 还有 {len(d['anchors']) - 10} 个")
    f = d.get("filter")
    if f:
        lines.append(f"  过滤：保留 {f['kept']} / 过滤前 {f['before']} / 丢弃 {f['dropped']}（来源 {f['source']}）")
    for code in d.get("warnings") or []:
        lines.append(f"  警告：{code}")
    return "\n".join(lines)
