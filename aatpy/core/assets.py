"""用例资产目录（assets MVP）：白名单导出/导入/校验、凭据门禁、摘要/来源/provenance。

核心约束（DECISION-001 D2–D8）：
- 正向白名单：只导出 plan/config/lock/scope/sources/facts；登录态/运行产物只跳过；
- 允许内容/资产目录出现凭据 → 硬拒；`browser.authState` 导出时剔除 + warning；
- sha256-manifest-v1 摘要（README/_meta 不计入）、source sha256、anchor {id: locator} 摘要；
- lock 原样带入、保留 lockedAt，不重算/不自动 lock；
- 资产路径/README/meta/错误只用相对 POSIX 路径，绝不写绝对 home 或凭据值。
"""
import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

from aatpy.core.anchors import anchor_digest
from aatpy.core.config import DEFAULTS, load_config
from aatpy.core.errors import AatError, content
from aatpy.core.plan import (ENV_VAR_RE, STORAGE_KINDS, PlanBadJson, PlanMissing,
                             PlanSchemaTooNew, load_plan, normalize_origin, plan_hash)

README_NAME = "README.md"
META_NAME = "_meta.json"
DIGEST_ALGO = "sha256-manifest-v1"
META_SCHEMA = 1
ALLOWED_EXACT = ("plan.json", ".aat/config.json", ".aat/plan.lock.json")
ALLOWED_SOURCES = (".aat/sources/cases.json", ".aat/sources/manual.json", ".aat/sources/index.json")

# 导出 config 白名单（D3）
CFG_TOP = ("schemaVersion", "baseUrl")
CFG_BROWSER = ("driver", "channel", "cli", "cliSession", "timeout", "aria")
CFG_ARIA = ("enabled", "presets")
CFG_RUNNER = ("kind", "testDir")
CFG_RUNNER_OPTIONS = ("tracing", "workers", "trace", "headed",
                      "timeout", "actionTimeout", "navigationTimeout")
CFG_REPORT = ("kind", "outDir")
CFG_GUARDS = ("maxP0", "redactLogs", "forbidPatterns")
CFG_EVIDENCE = ("shotWaitMs", "shotStabilize", "shotFullPage", "shotReadyTimeoutMs")
CFG_SOURCES = ("columns",)

# 凭据键（规范化：小写去 _/-）后缀
CRED_KEY_SUFFIXES = (
    "token", "password", "passwd", "pwd", "secret", "authorization", "cookie", "cookies",
    "authstate", "storagestate", "sessionstorage", "localstorage", "credential",
    "credentials", "apikey", "accesskey", "privatekey",
)
CRED_FILE_MARKERS = ("auth-state", "authstate", "storage-state", "storagestate", "cookie",
                     "credential", "secret", "token", "password")
URL_SENSITIVE_PARAMS = frozenset({
    "token", "password", "passwd", "pwd", "secret", "authorization", "cookie",
    "access_token", "refresh_token", "id_token", "api_key", "apikey", "credential",
})
_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.I)
_FIX_CRED = "删除资产/白名单内容中的凭据、登录态或凭据文件；登录请用 aatpy login 重新获取（错误不回显值）"


# ---------------------------------------------------------------------------
# 基础 helpers
# ---------------------------------------------------------------------------

def _now_iso(now=None) -> str:
    if now is not None:
        return now.isoformat(timespec="seconds") if hasattr(now, "isoformat") else str(now)
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _sha_ref(raw: bytes) -> str:
    return "sha256:" + _sha256_bytes(raw)


def _plain_sha(value) -> str | None:
    """接受 `sha256:<hex>` 或裸 hex，返回规范展示的短前缀（不打印原文）。"""
    if not isinstance(value, str):
        return None
    return value[:16] + "…" if len(value) > 16 else value


def _norm_key(key) -> str:
    return re.sub(r"[_-]", "", str(key).lower())


def _is_cred_key(key) -> bool:
    k = _norm_key(key)
    return any(k.endswith(s) for s in CRED_KEY_SUFFIXES)


def _is_cred_filename(name: str) -> bool:
    low = str(name).lower()
    return any(m in low for m in CRED_FILE_MARKERS)


def _bad_cred(rel: str, where: str = "") -> Exception:
    detail = f"（{where}）" if where else ""
    return content(f"资产/白名单内容含凭据或登录态：{rel}{detail}", code="content.asset-credential",
                   fix=_FIX_CRED)


def _bad_invalid(rel: str, why: str, fix: str = "重新导出资产，或用 aatpy assets verify --from <dir> 定位") -> Exception:
    return content(f"资产无效：{rel}（{why}）", code="content.asset-invalid", fix=fix)


def _source_path_allowed(sp: str) -> bool:
    """来源路径只是元数据（绑定靠 sha256，不按路径读文件）：允许相对路径含 ..；
    仍拒绝绝对路径（POSIX /、Windows 盘符、UNC \\\\…）。"""
    s = sp.replace("\\", "/")
    return not (s.startswith("/") or re.match(r"^[A-Za-z]:", s))


def _bad_anchor(msg: str, page: str = "") -> Exception:
    return content(f"资产锚点摘要不一致：{msg}", code="content.asset-anchor-mismatch",
                   fix="重新导出资产；或重采页面后重新导出/导入（不自动重绑）")


def _bad_digest(msg: str) -> Exception:
    return content(f"资产摘要不一致：{msg}", code="content.asset-digest-mismatch",
                   fix="重新导出/导入资产；不要手改资产内容或 _meta.json")


def _bad_lock(msg: str) -> Exception:
    return content(f"资产 lock 校验失败：{msg}", code="content.asset-lock-mismatch",
                   fix="先 aatpy plan lock，再重新导出资产；资产不自动重算/不自动 lock")


# ---------------------------------------------------------------------------
# 凭据扫描（JSON 键 / auth-state 结构 / URL / 文件名）
# ---------------------------------------------------------------------------

def _scan_url_cred(text: str, rel: str) -> None:
    """扫描字符串内绝对 http(s) URL 的 userinfo 与敏感 query/fragment 参数（old-main 语义）。"""
    for m in _URL_RE.finditer(text or ""):
        url = m.group(0).rstrip(".,;:，。；）)]}")
        try:
            parts = urlsplit(url)
        except ValueError:
            continue
        netloc = parts.netloc
        if "@" in netloc:
            userinfo = netloc.rpartition("@")[0]
            bits = userinfo.split(":")
            if not all(b == "***" for b in bits) or not userinfo:
                raise _bad_cred(rel, "URL 含 userinfo")
        for chunk in (parts.query, parts.fragment):
            segs = [chunk] if chunk and "?" not in chunk and "=" in chunk else []
            q = chunk.split("?", 1)[1] if "?" in chunk else ("" if chunk else "")
            if q:
                segs.append(q)
            for seg in segs:
                for pair in seg.split("&"):
                    if not pair:
                        continue
                    raw_k, eq, raw_v = pair.partition("=")
                    key = unquote(raw_k).strip().lower()
                    if key in URL_SENSITIVE_PARAMS:
                        val = unquote(raw_v).strip()
                        if val not in ("", "***"):
                            raise _bad_cred(rel, f"URL 参数 {key} 含明文值")
        # 路径/片段里非 URL 参数（如 `token=***`）不做全文扫描；不把业务文本当凭据


def _is_case_path(path: str) -> bool:
    return path == "cases" or bool(re.fullmatch(r"cases\[\d+\]", path or ""))


def _scan_allowed_storage(storage, rel: str, path: str) -> None:
    """#191 / M1：仅 `cases[].storage` 子树按「只允许 origin + env 引用」结构放行。

    不是全局删 `localstorage`/`sessionstorage` 后缀：子树内任何字面值、多余字段、
    非法 origin 仍按 content.asset-credential 硬拒（不回显值）。
    """
    def deny() -> None:
        raise _bad_cred(rel, f"字段 {path}（storage 仅允许合法 origin 与 env 引用）")

    if not isinstance(storage, dict) or not storage:
        deny()
    if not any(kind in storage for kind in STORAGE_KINDS):
        deny()
    for k, v in storage.items():
        if k == "origin":
            if normalize_origin(v, allow_path=False) is None:
                deny()
            _scan_url_cred(v, rel)
        elif k in STORAGE_KINDS:
            if not isinstance(v, dict) or not v:
                deny()
            for name, ref in v.items():
                if not isinstance(name, str) or not name:
                    deny()
                _scan_url_cred(name, rel)
                if not (isinstance(ref, dict) and set(ref) == {"env"}
                        and isinstance(ref["env"], str) and ENV_VAR_RE.match(ref["env"])):
                    deny()
                _scan_url_cred(ref["env"], rel)
        else:
            deny()


def scan_credential_obj(obj, rel: str, path: str = "", *, plan_context: bool = False) -> None:
    """递归扫描 JSON 对象：凭据键 / auth-state 结构 / URL 凭据（硬拒，绝不回显值）。

    开启 plan_context 时只对 `cases[].storage` 子树做上下文白名单（#191 allowlist）。
    """
    if isinstance(obj, dict):
        norm_keys = {_norm_key(k) for k in obj}
        if "cookies" in norm_keys and "origins" in norm_keys:
            raise _bad_cred(rel, f"{path or '.'} 含 auth-state 结构（cookies/origins）")
        for k, v in obj.items():
            child = f"{path}.{k}" if path else str(k)
            if plan_context and _is_case_path(path) and k == "storage":
                _scan_allowed_storage(v, rel, child)
                continue
            if _is_cred_key(k):
                raise _bad_cred(rel, f"字段 {child}")
            scan_credential_obj(v, rel, child, plan_context=plan_context)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            scan_credential_obj(v, rel, f"{path}[{i}]", plan_context=plan_context)
    elif isinstance(obj, str):
        _scan_url_cred(obj, rel)


def scan_credential_text(text: str, rel: str) -> None:
    _scan_url_cred(text, rel)


# ---------------------------------------------------------------------------
# config 白名单 / 规范 JSON
# ---------------------------------------------------------------------------

def _raw_config(root: Path) -> dict:
    p = root / ".aat" / "config.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as err:
        raise content(f".aat/config.json 不是合法 JSON（第 {err.lineno} 行第 {err.colno} 列：{err.msg}）",
                      code="content.config-bad", fix="修好 .aat/config.json；或删掉它用默认配置")
    except OSError as err:
        raise content(f".aat/config.json 读不出来（{err}）", code="content.config-bad",
                      fix="检查文件权限；或删掉它用默认配置")
    if not isinstance(data, dict):
        raise content(".aat/config.json 顶层必须是 JSON 对象", code="content.config-bad",
                      fix="顶层写成 {...}，键见 docs/02-CLI-CONTRACT.md")
    return data


def _config_allowed_path(path: str) -> bool:
    """config 键路径是否在白名单内（仅键判断，值由调用方处理）。"""
    path = re.sub(r"\[\d+\]", "", path)
    if path in CFG_TOP or path in ("browser", "runner", "runner.options", "report",
                                   "guards", "evidence", "sources"):
        return True
    # sources.columns 是列名的不透明映射（expected/steps 等任意列名层都合法；值仍做凭据扫描）
    if path.startswith("sources.columns."):
        return True
    parts = path.split(".")
    if len(parts) == 2:
        return (parts[0] == "browser" and parts[1] in CFG_BROWSER) or \
               (parts[0] == "runner" and parts[1] in CFG_RUNNER) or \
               (parts[0] == "report" and parts[1] in CFG_REPORT) or \
               (parts[0] == "guards" and parts[1] in CFG_GUARDS) or \
               (parts[0] == "evidence" and parts[1] in CFG_EVIDENCE) or \
               (parts[0] == "sources" and parts[1] in CFG_SOURCES)
    if len(parts) == 3 and parts[0] == "runner" and parts[1] == "options":
        return parts[2] in CFG_RUNNER_OPTIONS
    if len(parts) == 3 and parts[0] == "browser" and parts[1] == "aria":
        return parts[2] in CFG_ARIA
    return False


def _walk_keys(obj, prefix="") -> list[str]:
    out: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}.{k}" if prefix else str(k)
            out.append(path)
            out.extend(_walk_keys(v, path))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(_walk_keys(v, f"{prefix}[{i}]"))
    return out


def _filter_config(effective: dict, raw: dict, warnings: set[str]) -> dict:
    """按白名单过滤有效配置（含默认值）；未知非凭据键剔除 + warning；authState 剔除 + warning。"""
    # raw 层：authState 特例；凭据键/URL 凭据硬拒；未知键 warning
    raw_copy = json.loads(json.dumps(raw, ensure_ascii=False)) if raw else {}
    browser = raw_copy.get("browser")
    had_auth = isinstance(browser, dict) and "authState" in browser
    if had_auth:
        browser.pop("authState", None)
        warnings.add("browser-authState-stripped")
    # 扫描剩余 raw（凭据键/URL）
    scan_credential_obj(raw_copy, ".aat/config.json")
    for path in _walk_keys(raw_copy):
        if not _config_allowed_path(path):
            warnings.add("config-unknown-key-stripped")
            break

    def pick(src: dict, keys: tuple[str, ...]) -> dict:
        return {k: src[k] for k in keys if k in src}

    out: dict = {}
    for k in CFG_TOP:
        if k in effective and k != "schemaVersion":
            out[k] = effective[k]
    out["schemaVersion"] = effective.get("schemaVersion", 1)
    # browser（不含 authState）
    b_eff = effective.get("browser") or {}
    b_out = {k: b_eff[k] for k in CFG_BROWSER if k in b_eff and k != "aria"}
    if "aria" in b_eff:
        aria_eff = b_eff.get("aria")
        if isinstance(aria_eff, dict):
            aria_out = {k: aria_eff[k] for k in CFG_ARIA if k in aria_eff}
            if aria_out:
                b_out["aria"] = aria_out
        elif aria_eff is None:
            b_out["aria"] = None
    if b_out:
        out["browser"] = b_out
    # runner
    r_eff = effective.get("runner") or {}
    r_out: dict = {k: r_eff[k] for k in CFG_RUNNER if k in r_eff}
    ro_eff = r_eff.get("options") or {}
    if isinstance(ro_eff, dict) and ro_eff:
        ro = {k: ro_eff[k] for k in CFG_RUNNER_OPTIONS if k in ro_eff}
        # 只输出 raw/effective 中真实出现的 options 白名单键
        if ro:
            r_out["options"] = ro
    if r_out:
        out["runner"] = r_out
    for section, keys in (("report", CFG_REPORT), ("guards", CFG_GUARDS),
                          ("evidence", CFG_EVIDENCE), ("sources", CFG_SOURCES)):
        sec = effective.get(section) or {}
        if isinstance(sec, dict):
            picked = {k: sec[k] for k in keys if k in sec}
            if picked:
                out[section] = picked
    return out


def _canonical_config(obj: dict) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _validate_asset_config(obj) -> None:
    """资产 config：对象；凭据键/authState → credential；白名单外键 → asset-invalid。"""
    if not isinstance(obj, dict):
        raise _bad_invalid(".aat/config.json", "顶层必须是对象")
    scan_credential_obj(obj, ".aat/config.json")
    for path in _walk_keys(obj):
        if not _config_allowed_path(path):
            raise _bad_invalid(".aat/config.json", f"未知/非白名单配置键 {path}")


# ---------------------------------------------------------------------------
# 路径 / 资产目标
# ---------------------------------------------------------------------------

def _resolve_input(root: Path, raw) -> Path:
    p = Path(str(raw)).expanduser()
    return p if p.is_absolute() else (root / p)


def _display_path(root: Path, path: Path) -> str:
    """相对 root 的 POSIX 路径；root 外 → 基名（绝不输出绝对 home）。

    两侧都 resolve：macOS `/tmp`→`/private/tmp`、`/var`→`/private/var` 等符号链接根下
    sessions_root 已 resolve，若直接用未 resolve 的 root 计算会退化/泄露绝对路径。
    """
    try:
        rr = Path(root).resolve()
        pr = Path(path).resolve()
        rel = os.path.relpath(str(pr), str(rr)).replace(os.sep, "/")
        if rel == "." or rel.startswith("../") or rel == "..":
            return pr.name or "."
        return rel
    except (ValueError, OSError):
        return Path(path).name or "."


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _validate_asset_dir_input(root: Path, raw, flag: str) -> Path:
    """--from/--from-assets 输入目录：缺失/非目录 → content.asset-missing。"""
    raw_path = _resolve_input(root, raw)
    if raw_path.is_symlink():
        raise content(f"{flag} 不能是符号链接", code="content.asset-invalid",
                      fix="用真实资产目录（不跟随符号链接）")
    if not raw_path.exists() or not raw_path.is_dir():
        raise content(f"资产目录不存在或不是目录：{_display_path(root, raw_path)}",
                      code="content.asset-missing",
                      fix="检查 --from 路径；相对路径按 --cwd/当前项目根解析")
    return raw_path


def _validate_export_target(root: Path, raw) -> Path:
    """导出目标：不存在或空目录；不得 symlink/root/源目录内/与源根重叠。"""
    path = _resolve_input(root, raw)
    if path.is_symlink():
        raise content(f"导出目标不能是符号链接：{_display_path(root, path)}", code="content.asset-target-invalid",
                      fix="换一个不存在或空的真实目录（不跟随符号链接）")
    resolved = path.resolve()
    root_r = root.resolve()
    if resolved == root_r:
        raise content("导出目标不能是项目根目录本身", code="content.asset-target-invalid", fix="换一个空目录，如 --to order.assets")
    for forbidden in (root_r / ".aat", root_r / "test-report"):
        if _is_within(resolved, forbidden):
            raise content(f"导出目标不能位于 {forbidden.name}/ 内", code="content.asset-target-invalid",
                          fix="换一个空目录，如 --to order.assets")
    if _is_within(root_r, resolved):
        raise content("导出目标不能包含项目根目录", code="content.asset-target-invalid", fix="换一个空目录")
    if path.exists():
        if not path.is_dir():
            raise content(f"导出目标不是目录：{_display_path(root, path)}", code="content.asset-target-invalid",
                          fix="换一个不存在或空的目录")
        try:
            if any(path.iterdir()):
                raise content(f"导出目标非空：{_display_path(root, path)}", code="content.asset-target-not-empty",
                              fix="换一个不存在或空的目标；本命令不覆盖/不删除既有内容，也 --force")
        except OSError as err:
            raise content(f"导出目标不可读：{_display_path(root, path)}（{err.strerror or err}）",
                          code="content.asset-target-invalid", fix="检查目录权限")
    elif path.exists() is False and path.parent.exists() and not path.parent.is_dir():
        raise content("导出目标的父路径不是目录", code="content.asset-target-invalid", fix="换一个目标路径")
    return path


def _validate_import_target(root: Path, raw_into, asset_dir: Path) -> tuple[Path, str]:
    """导入目标：root（仅允许已有 .aat/logs）或不存在/空目录；返回 (target, mode)。"""
    root_r = root.resolve()
    if raw_into is None:
        target = root
    else:
        target = _resolve_input(root, raw_into)
    if target.is_symlink():
        raise content(f"导入目标不能是符号链接：{_display_path(root, target)}", code="content.asset-target-invalid",
                      fix="换一个空目录或不存在的路径")
    resolved = target.resolve()
    mode = "root" if resolved == root_r else "dir"
    if mode == "dir" and (_is_within(resolved, asset_dir.resolve()) or _is_within(asset_dir.resolve(), resolved)):
        raise content("导入目标与资产目录重叠", code="content.asset-target-invalid", fix="换一个空目录")
    if mode == "root":
        allowed = {".aat"}
        try:
            entries = {p.name for p in root.iterdir()} if root.exists() else set()
        except OSError as err:
            raise content(f"导入目标不可读：{err.strerror or err}", code="content.asset-target-invalid", fix="检查项目目录权限")
        extra = entries - allowed
        if extra:
            raise content(f"导入目标（项目根）已有其他内容：{', '.join(sorted(extra)[:5])}",
                          code="content.asset-target-not-empty",
                          fix="assets import 只允许写入空项目根或仅含 .aat/logs 的根；换一个会话目录/空 --into")
        if ".aat" in entries:
            aat = root / ".aat"
            if not aat.is_dir() or aat.is_symlink():
                raise content("项目根的 .aat 不是普通目录", code="content.asset-target-invalid", fix="换一个目标")
            aat_entries = {p.name for p in aat.iterdir()}
            if aat_entries - {"logs"}:
                raise content(f"项目根 .aat/ 已有 .aat/logs 之外的内容：{', '.join(sorted(aat_entries - {'logs'})[:5])}",
                              code="content.asset-target-not-empty",
                              fix="换一个空项目根/会话目录；本命令不覆盖既有资产")
        return target, "root"
    if target.exists():
        if not target.is_dir():
            raise content(f"导入目标不是目录：{_display_path(root, target)}", code="content.asset-target-invalid",
                          fix="换一个不存在或空的目录")
        if any(target.iterdir()):
            raise content(f"导入目标非空：{_display_path(root, target)}", code="content.asset-target-not-empty",
                          fix="换一个不存在或空的目录；本命令不覆盖既有文件")
    return target, "dir"


# ---------------------------------------------------------------------------
# anchor digest / facts 校验
# ---------------------------------------------------------------------------

def validate_facts_doc(obj, page: str, rel: str) -> list[dict]:
    """校验 facts：schemaVersion=1 / page=stem / anchors 列表 / id+locator 非空且唯一。"""
    if not isinstance(obj, dict):
        raise _bad_invalid(rel, "facts 顶层必须是对象")
    if obj.get("schemaVersion") != 1:
        raise _bad_invalid(rel, "facts schemaVersion 必须为 1")
    if not isinstance(obj.get("page"), str) or not obj["page"].strip() or obj["page"] != page:
        raise _bad_invalid(rel, "facts.page 必须为非空且等于文件名 stem")
    anchors = obj.get("anchors")
    if not isinstance(anchors, list):
        raise _bad_invalid(rel, "facts.anchors 必须是列表")
    seen: set[str] = set()
    for i, a in enumerate(anchors):
        if not isinstance(a, dict):
            raise _bad_invalid(rel, f"anchors[{i}] 必须是对象")
        aid, loc = a.get("id"), a.get("locator")
        if not isinstance(aid, str) or not aid.strip() or not isinstance(loc, str) or not loc.strip():
            raise _bad_invalid(rel, f"anchors[{i}] 需要非空 id/locator")
        if aid in seen:
            raise _bad_invalid(rel, f"anchors id 重复：{aid}")
        seen.add(aid)
    return anchors


def _parse_json_bytes(raw: bytes, rel: str, code: str = "content.asset-invalid") -> object:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise content(f"资产文件不是合法 UTF-8：{rel}", code=code,
                      fix="重新导出资产；资产内容文件必须是 UTF-8 JSON")
    try:
        return json.loads(text)
    except json.JSONDecodeError as err:
        raise content(f"资产文件不是合法 JSON：{rel}（第 {err.lineno} 行第 {err.colno} 列：{err.msg}）",
                      code=code, fix="重新导出资产；不要手改资产内容")


# ---------------------------------------------------------------------------
# 资产目录结构扫描 / 元数据 / README
# ---------------------------------------------------------------------------

def _allowed_asset_file(rel: str) -> bool:
    if rel in (README_NAME, META_NAME):
        return True
    if rel in ALLOWED_EXACT or rel in ALLOWED_SOURCES:
        return True
    if re.fullmatch(r"\.aat/decisions/[^/]+\.json", rel):
        return True
    if re.fullmatch(r"\.aat/facts/[^/]+\.json", rel):
        return True
    return False


def _walk_asset_tree(asset_dir: Path) -> tuple[dict[str, bytes], set[str]]:
    """扫描资产目录：任何未知/越界/符号链接文件/目录都拒绝（凭据名优先 → credential）。"""
    files: dict[str, bytes] = {}
    dirs: set[str] = set()
    for cur, dirnames, filenames in os.walk(asset_dir, followlinks=False):
        cur_p = Path(cur)
        for name in list(dirnames):
            p = cur_p / name
            rel = p.relative_to(asset_dir).as_posix()
            if p.is_symlink():
                raise content(f"资产目录不允许符号链接：{rel}", code="content.asset-invalid",
                              fix="重新导出资产；不要用符号链接/手改资产目录")
            dirs.add(rel)
            if rel not in (".aat", ".aat/decisions", ".aat/sources", ".aat/facts"):
                if _is_cred_filename(rel):
                    raise _bad_cred(rel, "目录名疑似凭据")
                raise _bad_invalid(rel, "资产目录出现未允许的目录")
        for name in filenames:
            p = cur_p / name
            rel = p.relative_to(asset_dir).as_posix()
            if p.is_symlink():
                raise _bad_cred(rel, "符号链接") if _is_cred_filename(name) else _bad_invalid(rel, "符号链接不允许")
            if _is_cred_filename(rel):
                raise _bad_cred(rel, "文件名疑似凭据")
            if not _allowed_asset_file(rel):
                raise _bad_invalid(rel, "资产目录出现未允许的文件")
            try:
                files[rel] = p.read_bytes()
            except OSError as err:
                raise _bad_invalid(rel, f"不可读（{err.strerror or err}）")
    return files, dirs


def _validate_meta(meta, rel: str = META_NAME) -> dict:
    if not isinstance(meta, dict):
        raise _bad_invalid(rel, "顶层必须是对象")
    if meta.get("schemaVersion") != 1:
        raise _bad_invalid(rel, "schemaVersion 必须为 1")
    if meta.get("digestAlgorithm") != DIGEST_ALGO:
        raise _bad_invalid(rel, f"digestAlgorithm 必须是 {DIGEST_ALGO}")
    if not isinstance(meta.get("assetDigest"), str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", meta["assetDigest"]):
        raise _bad_invalid(rel, "assetDigest 必须为 sha256:<64 hex>")
    files = meta.get("files")
    if not isinstance(files, list):
        raise _bad_invalid(rel, "files 必须是列表")
    seen = set()
    for i, f in enumerate(files):
        if not isinstance(f, dict) or not isinstance(f.get("path"), str) or not isinstance(f.get("bytes"), int) \
                or isinstance(f.get("bytes"), bool) or not isinstance(f.get("sha256"), str):
            raise _bad_invalid(rel, f"files[{i}] 形状错误")
        if f["path"] in seen:
            raise _bad_invalid(rel, f"files 路径重复：{f['path']}")
        if not _allowed_content_path(f["path"]):
            raise _bad_invalid(rel, f"files 含未允许路径：{f['path']}")
        seen.add(f["path"])
    pages = meta.get("pages")
    if not isinstance(pages, list):
        raise _bad_invalid(rel, "pages 必须是列表")
    pseen = set()
    for i, p in enumerate(pages):
        if not isinstance(p, dict) or not isinstance(p.get("page"), str) or not p["page"].strip():
            raise _bad_invalid(rel, f"pages[{i}] 形状错误")
        if not isinstance(p.get("file"), str) or p["file"] != f".aat/facts/{p['page']}.json":
            raise _bad_invalid(rel, f"pages[{i}].file 必须为 .aat/facts/<page>.json")
        if not isinstance(p.get("anchors"), int) or isinstance(p.get("anchors"), bool):
            raise _bad_invalid(rel, f"pages[{i}].anchors 必须是整数")
        if not isinstance(p.get("anchorDigest"), str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", p["anchorDigest"]):
            raise _bad_invalid(rel, f"pages[{i}].anchorDigest 形状错误")
        if p["page"] in pseen:
            raise _bad_invalid(rel, f"pages 重复：{p['page']}")
        pseen.add(p["page"])
    sources = meta.get("sources")
    if not isinstance(sources, list):
        raise _bad_invalid(rel, "sources 必须是列表")
    for i, s in enumerate(sources):
        if not isinstance(s, dict) or not isinstance(s.get("path"), str) or not isinstance(s.get("sha256"), str) \
                or not isinstance(s.get("bytes"), int) or isinstance(s.get("bytes"), bool) \
                or not isinstance(s.get("kind"), str):
            raise _bad_invalid(rel, f"sources[{i}] 形状错误")
        sp = s["path"]
        if not _source_path_allowed(sp):
            raise _bad_invalid(rel, f"sources[{i}].path 必须是相对路径（允许 ..，不能是绝对路径）")
    lock = meta.get("lock")
    if not isinstance(lock, dict) or not isinstance(lock.get("hash"), str) or not isinstance(lock.get("lockedAt"), str) \
            or not isinstance(lock.get("cases"), int) or isinstance(lock.get("cases"), bool):
        raise _bad_invalid(rel, "lock 形状错误")
    if not isinstance(meta.get("scopeDecision"), str) or not re.fullmatch(r"\.aat/decisions/[^/]+\.json", meta["scopeDecision"]):
        raise _bad_invalid(rel, "scopeDecision 形状错误")
    if not isinstance(meta.get("planHash"), str):
        raise _bad_invalid(rel, "planHash 形状错误")
    if not isinstance(meta.get("createdAt"), str):
        raise _bad_invalid(rel, "createdAt 形状错误")
    if not isinstance(meta.get("warnings", []), list):
        raise _bad_invalid(rel, "warnings 必须是列表")
    return meta


def _allowed_content_path(rel: str) -> bool:
    if rel in ALLOWED_EXACT or rel in ALLOWED_SOURCES:
        return True
    if re.fullmatch(r"\.aat/decisions/[^/]+\.json", rel) or re.fullmatch(r"\.aat/facts/[^/]+\.json", rel):
        return True
    return False


def _compute_manifest(files: dict[str, bytes]) -> tuple[list[dict], str]:
    entries = [{"path": rel, "bytes": len(raw), "sha256": "sha256:" + _sha256_bytes(raw)}
               for rel, raw in sorted(files.items())]
    manifest = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = "sha256:" + _sha256_bytes(manifest.encode("utf-8"))
    return entries, digest


def _lock_from_plan(root: Path) -> dict:
    """读取并校验项目 lock（导出使用）：必须先 plan lock 且与 plan 一致。"""
    try:
        plan = load_plan(root)
    except PlanMissing:
        raise content("没有 plan.json", code="content.plan-missing", fix="先写 plan.json 并 aatpy plan lock")
    except PlanBadJson as e:
        raise content(str(e), code="content.plan-bad-json", fix="plan.json 不是合法 JSON")
    except PlanSchemaTooNew as e:
        raise content(str(e), code="content.plan-bad-json", fix="升级工具，或把 schemaVersion 降回 1")
    if not isinstance(plan, dict):
        raise content("plan.json 顶层必须是对象", code="content.plan-bad-json", fix="修好 plan.json")
    lp = root / ".aat" / "plan.lock.json"
    if not lp.is_file():
        raise _bad_lock("缺少 .aat/plan.lock.json")
    try:
        lock = json.loads(lp.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        raise _bad_lock("plan.lock.json 不是合法 JSON")
    if not isinstance(lock, dict) or lock.get("schemaVersion") != 1:
        raise _bad_lock("plan.lock.json schemaVersion 必须为 1")
    if not isinstance(lock.get("hash"), str) or not lock["hash"].startswith("sha256:") or \
            not isinstance(lock.get("cases"), int) or isinstance(lock.get("cases"), bool) or \
            not isinstance(lock.get("lockedAt"), str) or not lock["lockedAt"].strip():
        raise _bad_lock("plan.lock.json 字段不完整（hash/cases/lockedAt）")
    cases = plan.get("cases") or []
    if not isinstance(cases, list):
        cases = []
    try:
        ph = plan_hash(plan)
    except Exception:
        raise _bad_lock("plan 无法计算 plan_hash")
    if lock["hash"] != ph:
        raise _bad_lock("plan 在 lock 之后被改过（lock.hash 与 plan_hash 不一致）")
    if lock["cases"] != len(cases):
        raise _bad_lock("lock.cases 与 plan cases 数量不一致")
    return {"plan": plan, "planBytes": (root / "plan.json").read_bytes(), "lock": lock,
            "lockBytes": lp.read_bytes(), "planHash": ph}


def _collect_scope(root: Path, warnings: set[str]) -> tuple[str, bytes]:
    """取 .aat/decisions/*.json 中 kind=scope 且文件名排序最后者；其它跳过；白名单目录凭据硬拒。"""
    d = root / ".aat" / "decisions"
    if not d.is_dir():
        raise content("资产缺少 scope 决策（.aat/decisions/）", code="content.scope-missing",
                      fix="先 aatpy decide --kind scope 记录范围决策，再重新导出")
    if d.is_symlink():
        raise _bad_invalid(".aat/decisions", "符号链接目录不允许")
    candidates: list[tuple[str, bytes]] = []
    for p in sorted(d.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_symlink():
            raise _bad_cred(rel, "符号链接") if _is_cred_filename(p.name) else _bad_invalid(rel, "符号链接不允许")
        if p.is_dir():
            raise _bad_invalid(rel, "decisions 下出现未允许的目录")
        if _is_cred_filename(p.name):
            raise _bad_cred(rel, "文件名疑似凭据")
        raw = p.read_bytes()
        try:
            obj = _parse_json_bytes(raw, rel)
        except Exception:
            if p.parent != d or p.suffix != ".json":
                warnings.add("unknown-source-entry-skipped")
                continue
            raise
        scan_credential_obj(obj, rel)
        if isinstance(obj, dict) and obj.get("kind") == "scope" and p.parent == d and p.suffix == ".json":
            candidates.append((rel, raw))
        else:
            warnings.add("unknown-source-entry-skipped")
    if not candidates:
        raise content("资产缺少 scope 决策（kind=scope）", code="content.scope-missing",
                      fix="先 aatpy decide --kind scope 记录范围决策，再重新导出")
    return candidates[-1]


def _collect_sources(root: Path, warnings: set[str]) -> tuple[dict[str, bytes], list[dict]]:
    """只带 .aat/sources/{cases,manual,index}.json；index.inputs 绑定到 _meta.sources。"""
    d = root / ".aat" / "sources"
    files: dict[str, bytes] = {}
    if not d.exists():
        warnings.add("no-sources")
        return files, []
    if d.is_symlink() or not d.is_dir():
        raise _bad_invalid(".aat/sources", "不是普通目录")
    for p in sorted(d.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_symlink():
            raise _bad_cred(rel, "符号链接") if _is_cred_filename(p.name) else _bad_invalid(rel, "符号链接不允许")
        if p.is_dir():
            raise _bad_invalid(rel, "sources 下出现未允许的目录")
        if _is_cred_filename(p.name):
            raise _bad_cred(rel, "文件名疑似凭据")
        if rel not in ALLOWED_SOURCES:
            # 非白名单普通文件：先凭据扫描，再跳过 + warning
            try:
                raw = p.read_bytes()
                scan_credential_text(raw.decode("utf-8", "ignore"), rel)
                obj = json.loads(raw.decode("utf-8"))
                scan_credential_obj(obj, rel)
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass
            warnings.add("unknown-source-entry-skipped")
            continue
        raw = p.read_bytes()
        obj = _parse_json_bytes(raw, rel)
        scan_credential_obj(obj, rel)
        if rel == ".aat/sources/index.json":
            if not isinstance(obj, dict) or not isinstance(obj.get("inputs"), list):
                raise _bad_invalid(rel, "index.json 需要 inputs 列表")
            for i, item in enumerate(obj["inputs"]):
                if not isinstance(item, dict) or not isinstance(item.get("path"), str) or \
                        not isinstance(item.get("sha256"), str) or not isinstance(item.get("bytes"), int) or \
                        isinstance(item.get("bytes"), bool) or not isinstance(item.get("kind"), str):
                    raise _bad_invalid(rel, f"inputs[{i}] 形状错误")
                sp = item["path"]
                if not _source_path_allowed(sp):
                    raise _bad_invalid(rel, f"inputs[{i}].path 必须是相对路径（允许 ..，不能是绝对路径）")
        files[rel] = raw
    if not files:
        warnings.add("no-sources")
    sources: list[dict] = []
    idx = files.get(".aat/sources/index.json")
    if idx is not None:
        obj = json.loads(idx.decode("utf-8"))
        for item in obj["inputs"]:
            sources.append({"path": item["path"], "sha256": item["sha256"],
                            "bytes": item["bytes"], "kind": item["kind"]})
    return files, sources


def _collect_facts(root: Path, warnings: set[str]) -> tuple[dict[str, bytes], list[dict]]:
    """只带 .aat/facts/*.json；PNG/非 JSON 跳过 + warning；事实卡校验 + 导出时 anchor digest。"""
    d = root / ".aat" / "facts"
    files: dict[str, bytes] = {}
    pages: list[dict] = []
    if not d.exists():
        warnings.add("no-facts")
        return files, pages
    if d.is_symlink() or not d.is_dir():
        raise _bad_invalid(".aat/facts", "不是普通目录")
    for p in sorted(d.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_symlink():
            raise _bad_cred(rel, "符号链接") if _is_cred_filename(p.name) else _bad_invalid(rel, "符号链接不允许")
        if p.is_dir():
            raise _bad_invalid(rel, "facts 下出现未允许的目录")
        if _is_cred_filename(p.name):
            raise _bad_cred(rel, "文件名疑似凭据")
        if p.parent != d or p.suffix != ".json":
            # 截图/旧文件等：凭据扫描后跳过（截图不入资产）
            try:
                raw = p.read_bytes()
                scan_credential_text(raw.decode("utf-8", "ignore"), rel)
            except OSError:
                pass
            warnings.add("facts-non-json-skipped")
            continue
        raw = p.read_bytes()
        obj = _parse_json_bytes(raw, rel)
        scan_credential_obj(obj, rel)
        page = p.stem
        anchors = validate_facts_doc(obj, page, rel)
        files[rel] = raw
        pages.append({"page": page, "file": f".aat/facts/{page}.json",
                      "anchors": len(anchors), "anchorDigest": anchor_digest(anchors)})
    pages.sort(key=lambda x: x["page"])
    if not pages:
        warnings.add("no-facts")
    return files, pages


def _detect_normal_artifacts(root: Path, warnings: set[str]) -> None:
    if any((root / p).exists() for p in (
            "auth-state.json", ".aat/login", ".aat/runs", ".aat/explore",
            ".aat/questions", ".aat/evidence", "test-report", "evidence", "node_modules",
            "tests", "support", "conftest.py", "pytest.ini", ".aat/gen.json",
            ".aat/triage.json", "plan.draft.json")):
        warnings.add("login-or-run-artifacts-skipped")


def _readme_text(meta: dict) -> str:
    lines = [
        "# 用例资产包（agent-auto-test assets）",
        "",
        "本目录由 `aatpy assets export` 生成，可由 `aatpy assets verify` / `assets import` / `session new --from-assets` 使用。",
        "",
        f"- digest 算法：`{meta['digestAlgorithm']}`",
        f"- asset digest：`{meta['assetDigest']}`",
        f"- 采集时间：`{meta['createdAt']}`",
        f"- lock：`{meta['lock']['hash']}`（lockedAt `{meta['lock']['lockedAt']}`，cases {meta['lock']['cases']}）",
        f"- scope 决策：`{meta['scopeDecision']}`",
        "",
        "## 内容文件（digest 范围，不含 README/_meta）",
        "",
    ]
    for f in meta["files"]:
        lines.append(f"- `{f['path']}`（{f['bytes']} B，`{f['sha256']}`）")
    lines += ["", "## 页面锚点摘要（`{id: locator}` 规范 JSON sha256）", ""]
    if meta["pages"]:
        for p in meta["pages"]:
            lines.append(f"- `{p['page']}`：{p['anchors']} 锚点 · `{p['anchorDigest']}`（`{p['file']}`）")
    else:
        lines.append("- （无 facts 页面）")
    lines += ["", "## 来源文件（sha256 绑定；源 Excel/Word 二进制不入包）", ""]
    if meta["sources"]:
        for s in meta["sources"]:
            lines.append(f"- `{s['path']}`（{s['bytes']} B，`{s['sha256']}`，{s['kind']}）")
    else:
        lines.append("- （无 sources/index.json 绑定）")
    if meta.get("warnings"):
        lines += ["", "## 导出警告", ""]
        for w in meta["warnings"]:
            lines.append(f"- `{w}`")
    lines += [
        "",
        "## 边界与安全",
        "",
        "- 本资产包**不含**登录态（auth-state/login）、运行产物（runs/logs/explore/evidence/test-report）、截图 PNG、tests/support 或 node_modules。",
        "- 资产含内部信息（plan、scope 的 account/url/acceptance、sources 路径与锚点摘要等）；外发前请自行评估。",
        "- 使用 `session new --from-assets <dir>` 后仍需按既有流程 `aatpy login` 获取登录态（资产不携带凭据）；登录态与运行产物不会被导出。",
        "- 锚点摘要只在导出/校验/生成时校验，失配要重新导出或重采后重新导出；工具不自动重绑、不自动重新 lock。"
        "verify 只校验快照自洽，不代表锚点现在还对得上线上页面。",
        "- 本工具只做**自洽校验**：`assets verify` 校验本包内容 / digest / 锚点摘要 / lock / sources 记录互相一致；"
        "不访问线上页面、不读取源 Excel、不检测系统是否更新或资源是否过期（freshness: not-checked）。",
        "- 源 Excel/Word 不入包；如 `sources/index.json` 存在，仅绑定其 `inputs[].sha256`（快照）。"
        "源文件后来是否变更由 `aatpy ingest` / `aatpy gen` 的新鲜度提示发现（非阻断）；"
        "`assets verify` 不读源文件、不判过期。",
        "- 截图引用（facts 的 `screenshot` 字段）保留，但 PNG 不在资产内。",
        "",
    ]
    return "\n".join(lines)


def _build_meta(files: dict[str, bytes], pages: list[dict], sources: list[dict], lock: dict,
                scope_rel: str, plan_hash_value: str, warnings: list[str], now=None) -> tuple[bytes, bytes, dict]:
    entries, digest = _compute_manifest(files)
    meta = {
        "schemaVersion": META_SCHEMA,
        "digestAlgorithm": DIGEST_ALGO,
        "assetDigest": digest,
        "files": entries,
        "createdAt": _now_iso(now),
        "scopeDecision": scope_rel,
        "planHash": plan_hash_value,
        "lock": {"hash": lock["hash"], "lockedAt": lock["lockedAt"], "cases": lock["cases"]},
        "sources": sources,
        "pages": pages,
        "warnings": warnings,
    }
    meta_bytes = (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    readme_bytes = _readme_text(meta).encode("utf-8")
    return meta_bytes, readme_bytes, meta


# ---------------------------------------------------------------------------
# verify（只读）
# ---------------------------------------------------------------------------

def inspect_asset(root: Path, asset_dir: Path) -> dict:
    """完整校验资产目录；返回校验后的内容（只读，不写项目/资产）。"""
    files, dirs = _walk_asset_tree(asset_dir)
    display = _display_path(root, asset_dir)
    if README_NAME not in files:
        raise _bad_invalid(README_NAME, "资产缺少 README.md")
    if META_NAME not in files:
        raise content(f"资产缺少 {META_NAME}", code="content.asset-missing",
                      fix="资产目录不完整；重新导出资产")
    try:
        readme = files[README_NAME].decode("utf-8")
    except UnicodeDecodeError:
        raise _bad_invalid(README_NAME, "不是合法 UTF-8")
    try:
        meta_obj = json.loads(files[META_NAME].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise _bad_invalid(META_NAME, "不是合法 JSON")
    meta = _validate_meta(meta_obj)

    content_files = {rel: raw for rel, raw in files.items() if rel not in (README_NAME, META_NAME)}
    # 完整内容文件集合必须与允许集合一致：plan/config/lock/scope 必需；facts 由 meta 校验
    for req in ("plan.json", ".aat/config.json", ".aat/plan.lock.json"):
        if req not in content_files:
            if req == ".aat/plan.lock.json":
                raise _bad_lock("资产缺少 .aat/plan.lock.json")
            # 缺内容文件属于摘要不符（T5）；lock/scope/facts 分别走 lock-mismatch/anchor-mismatch
            raise _bad_digest(f"缺少内容文件：{req}")
    # 凭据/结构扫描（先于 digest/anchor/lock，canary 必拒；不回显值）
    scan_credential_text(readme, README_NAME)
    scan_credential_obj(meta, META_NAME)
    parsed: dict[str, object] = {}
    for rel, raw in sorted(content_files.items()):
        obj = _parse_json_bytes(raw, rel)
        scan_credential_obj(obj, rel, plan_context=(rel == "plan.json"))
        parsed[rel] = obj
    if not isinstance(parsed.get("plan.json"), dict):
        raise _bad_invalid("plan.json", "顶层必须是对象")
    _validate_asset_config(parsed.get(".aat/config.json"))

    # lock / plan / scope 校验（不重算、不改 lockedAt）
    plan = parsed["plan.json"]
    lock = parsed[".aat/plan.lock.json"]
    if not isinstance(lock, dict) or lock.get("schemaVersion") != 1 or \
            not isinstance(lock.get("hash"), str) or not lock["hash"].startswith("sha256:") or \
            not isinstance(lock.get("cases"), int) or isinstance(lock.get("cases"), bool) or \
            not isinstance(lock.get("lockedAt"), str) or not lock["lockedAt"].strip():
        raise _bad_lock("资产内 plan.lock.json 字段不完整")
    cases = plan.get("cases") or []
    if not isinstance(cases, list):
        cases = []
    try:
        ph = plan_hash(plan)
    except Exception:
        raise _bad_lock("资产内 plan 无法计算 plan_hash")
    if lock["hash"] != ph:
        raise _bad_lock("资产内 plan 与 lock.hash 不一致")
    if lock["cases"] != len(cases):
        raise _bad_lock("资产内 lock.cases 与 plan cases 数量不一致")
    if meta["lock"]["hash"] != lock["hash"] or meta["lock"]["lockedAt"] != lock["lockedAt"] \
            or meta["lock"]["cases"] != lock["cases"] or meta.get("planHash") != lock["hash"]:
        raise _bad_lock("_meta.lock/planHash 与资产内 plan.lock.json 不一致")
    scope_rel = meta["scopeDecision"]
    if scope_rel not in content_files:
        raise _bad_lock("资产缺少 scope 决策文件")
    scope_obj = parsed.get(scope_rel)
    if not isinstance(scope_obj, dict) or scope_obj.get("kind") != "scope":
        raise _bad_lock("资产 scope 决策无效（kind 必须为 scope）")
    extra_scope = sorted(rel for rel in content_files
                         if rel.startswith(".aat/decisions/") and rel != scope_rel)
    if extra_scope:
        raise _bad_invalid(extra_scope[0], "资产 .aat/decisions/ 只允许 _meta.scopeDecision 指定一个文件")

    # facts → 当前页集合与 anchor digest；与 _meta.pages 逐页比对
    facts: dict[str, dict] = {}
    for rel, obj in parsed.items():
        if rel.startswith(".aat/facts/"):
            page = Path(rel).stem
            anchors = validate_facts_doc(obj, page, rel)
            facts[page] = {"file": rel, "anchors": len(anchors), "anchorDigest": anchor_digest(anchors),
                           "bytes": content_files[rel]}
    meta_pages = {p["page"]: p for p in meta["pages"]}
    for page in sorted(set(meta_pages) | set(facts)):
        mp, fp = meta_pages.get(page), facts.get(page)
        if mp is None:
            raise _bad_anchor(f"facts 存在未在 _meta.pages 中的页面 page={page}（{fp['file']}）", page)
        if fp is None:
            raise _bad_anchor(f"_meta.pages 中的页面缺少 facts：page={page}（{mp['file']}）", page)
        if mp["file"] != fp["file"] or mp["anchors"] != fp["anchors"] or mp["anchorDigest"] != fp["anchorDigest"]:
            raise _bad_anchor(f"page={page}（_meta {_short(mp['anchorDigest'])} / facts {_short(fp['anchorDigest'])}）", page)
    pages = [{"page": p["page"], "file": p["file"], "anchors": p["anchors"],
              "anchorDigest": p["anchorDigest"]} for p in meta["pages"]]

    # digest：内容文件集合/字节/sha 与 _meta.files、assetDigest 必须一致
    actual_entries, actual_digest = _compute_manifest(content_files)
    meta_entries = meta["files"]
    if meta_entries != actual_entries:
        m_by = {e["path"]: e for e in meta_entries}
        a_by = {e["path"]: e for e in actual_entries}
        missing = sorted(set(m_by) - set(a_by))
        extra = sorted(set(a_by) - set(m_by))
        if missing:
            raise _bad_digest(f"缺少内容文件：{', '.join(missing)}")
        if extra:
            raise _bad_digest(f"多出未记录内容文件：{', '.join(extra)}")
        diff = sorted(k for k in m_by if k in a_by and m_by[k] != a_by[k])
        raise _bad_digest(f"文件大小/sha256 与 _meta.files 不符：{', '.join(diff)}")
    if meta["assetDigest"] != actual_digest:
        raise _bad_digest(f"_meta.assetDigest {_short(meta['assetDigest'])} 与重算 {_short(actual_digest)} 不符")

    # sources：_meta.sources 必须与 index.inputs 绑定一致
    src_files = {rel: parsed[rel] for rel in content_files if rel.startswith(".aat/sources/")}
    if not all(isinstance(v, dict) for v in src_files.values()):
        raise _bad_invalid(".aat/sources", "sources 文件顶层必须是对象")
    derived_sources: list[dict] = []
    idx = src_files.get(".aat/sources/index.json")
    if idx is not None:
        inputs = idx.get("inputs")
        if not isinstance(inputs, list):
            raise _bad_invalid(".aat/sources/index.json", "需要 inputs 列表")
        for i, item in enumerate(inputs):
            if not isinstance(item, dict) or not isinstance(item.get("path"), str) or \
                    not isinstance(item.get("sha256"), str) or not isinstance(item.get("bytes"), int) or \
                    isinstance(item.get("bytes"), bool) or not isinstance(item.get("kind"), str):
                raise _bad_invalid(".aat/sources/index.json", f"inputs[{i}] 形状错误")
            sp = item["path"]
            if not _source_path_allowed(sp):
                raise _bad_invalid(".aat/sources/index.json", f"inputs[{i}].path 必须是相对路径（允许 ..，不能是绝对路径）")
            derived_sources.append({"path": sp, "sha256": item["sha256"],
                                    "bytes": item["bytes"], "kind": item["kind"]})
    if meta["sources"] != derived_sources:
        raise _bad_invalid(META_NAME, "sources 与 .aat/sources/index.json 不一致")

    # README 与 meta 一致（README 不入 digest，但必须反映 meta 摘要/来源）
    checks = [meta["assetDigest"], lock["hash"], scope_rel]
    checks += [p["anchorDigest"] for p in pages]
    for s in meta["sources"]:
        checks += [s["path"], s["sha256"]]
    if any(c and c not in readme for c in checks):
        raise _bad_invalid(README_NAME, "README 与 _meta.json 不一致（缺少摘要/来源信息）")
    warnings = [str(w) for w in meta.get("warnings", [])]
    return {"assetDir": display, "meta": meta, "readme": readme, "content": content_files,
            "files": sorted(content_files), "plan": plan, "lock": lock, "scopeRel": scope_rel,
            "pages": pages, "sources": meta["sources"], "warnings": warnings}


def _short(digest) -> str:
    return (str(digest)[:19] + "…") if isinstance(digest, str) and len(str(digest)) > 19 else str(digest)


# ---------------------------------------------------------------------------
# export / import
# ---------------------------------------------------------------------------

def _atomic_write_dir(target: Path, file_map: dict[str, bytes]) -> None:
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".aat-assets-", dir=str(parent)))
    try:
        for rel, raw in sorted(file_map.items()):
            dest = tmp / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
        if target.exists():
            target.rmdir()  # 预检已保证是空目录
        os.rename(tmp, target)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def export_asset(root: Path, to_raw, now=None) -> dict:
    target = _validate_export_target(root, to_raw)
    root = Path(root)
    # O1：源项目 plan/config/lock（以及 .aat 根）符号链接一律拒绝，不跟随
    for rel in (".aat", "plan.json", ".aat/config.json", ".aat/plan.lock.json"):
        p = root / rel
        if p.is_symlink():
            raise _bad_invalid(rel, "符号链接不允许（源项目白名单文件也不跟随）")
    warnings: set[str] = set()
    raw_cfg = _raw_config(root)
    effective = load_config(root)
    cfg_bytes = _canonical_config(_filter_config(effective, raw_cfg, warnings))
    lockinfo = _lock_from_plan(root)
    scope_rel, scope_bytes = _collect_scope(root, warnings)
    src_files, sources = _collect_sources(root, warnings)
    fact_files, pages = _collect_facts(root, warnings)
    _detect_normal_artifacts(root, warnings)
    if not (lockinfo["plan"].get("cases") or []):
        warnings.add("empty-plan")
    content: dict[str, bytes] = {
        "plan.json": lockinfo["planBytes"],
        ".aat/config.json": cfg_bytes,
        ".aat/plan.lock.json": lockinfo["lockBytes"],
        scope_rel: scope_bytes,
    }
    content.update(src_files)
    content.update(fact_files)
    wlist = sorted(warnings)
    meta_bytes, readme_bytes, meta = _build_meta(
        content, pages, sources, lockinfo["lock"], scope_rel, lockinfo["planHash"], wlist, now)
    # 生成物反向复扫（防止 README/meta 意外带凭据）
    scan_credential_text(readme_bytes.decode("utf-8"), README_NAME)
    scan_credential_obj(meta, META_NAME)
    write_map = dict(content)
    write_map[README_NAME] = readme_bytes
    write_map[META_NAME] = meta_bytes
    _atomic_write_dir(target, write_map)
    return {"assetDir": _display_path(root, target), "assetDigest": meta["assetDigest"],
            "digestAlgorithm": DIGEST_ALGO, "files": sorted(content), "pages": pages,
            "sources": sources, "lock": meta["lock"], "warnings": wlist}


def import_asset(root: Path, from_raw, into_raw=None, now=None) -> dict:
    root = Path(root)
    asset_dir = _validate_asset_dir_input(root, from_raw, "--from")
    rec = inspect_asset(root, asset_dir)
    target, mode = _validate_import_target(root, into_raw, asset_dir)
    imported_at = _now_iso(now)
    meta = rec["meta"]
    assets_meta = dict(meta)
    assets_meta["importedAt"] = imported_at
    assets_meta["assetDir"] = rec["assetDir"]
    write_map = dict(rec["content"])
    write_map[README_NAME] = rec["readme"].encode("utf-8")
    write_map[".aat/assets-meta.json"] = (json.dumps(assets_meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if mode == "dir":
        _atomic_write_dir(target, write_map)
    else:
        created_files: list[Path] = []
        created_dirs: list[Path] = []
        try:
            for rel, raw in sorted(write_map.items()):
                dest = root / rel
                for parent in list(dest.parents)[::-1]:
                    if parent == root or parent == root.parent:
                        continue
                    if not parent.exists():
                        parent.mkdir()
                        created_dirs.append(parent)
                if dest.exists():
                    raise content(f"导入目标已存在文件：{rel}", code="content.asset-target-not-empty",
                                  fix="换一个空项目根/会话目录；本命令不覆盖既有文件")
                dest.write_bytes(raw)
                created_files.append(dest)
        except BaseException:
            for f in reversed(created_files):
                try:
                    f.unlink()
                except OSError:
                    pass
            for d in reversed(created_dirs):
                try:
                    d.rmdir()
                except OSError:
                    pass
            raise
    return {"into": _display_path(root, target) if mode == "dir" else ".", "assetDigest": meta["assetDigest"],
            "files": sorted(rec["content"]), "pages": rec["pages"], "sources": rec["sources"],
            "importedAt": imported_at, "lock": meta["lock"], "warnings": rec["warnings"]}


def verify_asset(root: Path, from_raw) -> dict:
    root = Path(root)
    asset_dir = _validate_asset_dir_input(root, from_raw, "--from")
    rec = inspect_asset(root, asset_dir)
    return {"ok": True, "assetDir": rec["assetDir"], "assetDigest": rec["meta"]["assetDigest"],
            "digestAlgorithm": rec["meta"]["digestAlgorithm"], "files": rec["files"],
            "pages": rec["pages"], "sources": rec["sources"], "lock": rec["meta"]["lock"],
            "warnings": rec["warnings"], "freshness": "not-checked"}


# ---------------------------------------------------------------------------
# provenance（run/results）
# ---------------------------------------------------------------------------

def _valid_sha(value) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"sha256:[0-9a-f]{64}", value))


def _normalize_asset_meta(meta, rel: str) -> dict:
    if not isinstance(meta, dict):
        raise _bad_invalid(rel, "顶层必须是对象")
    if meta.get("schemaVersion") != 1:
        raise _bad_invalid(rel, "schemaVersion 必须为 1")
    if not _valid_sha(meta.get("assetDigest")):
        raise _bad_invalid(rel, "assetDigest 必须为 sha256:<64 hex>")
    pages = meta.get("pages")
    if not isinstance(pages, list):
        raise _bad_invalid(rel, "pages 必须是列表")
    norm_pages = []
    for i, p in enumerate(pages):
        if not isinstance(p, dict) or not isinstance(p.get("page"), str) or not p["page"].strip() \
                or not _valid_sha(p.get("anchorDigest")):
            raise _bad_invalid(rel, f"pages[{i}] 形状错误")
        norm_pages.append({"page": p["page"], "anchorDigest": p["anchorDigest"]})
    if meta.get("digestAlgorithm") not in (None, DIGEST_ALGO):
        raise _bad_invalid(rel, f"digestAlgorithm 必须是 {DIGEST_ALGO}")
    return {"assetDigest": meta["assetDigest"], "pages": norm_pages, "importedAt": meta.get("importedAt")}


def _current_facts_digests(root: Path) -> dict[str, str]:
    d = root / ".aat" / "facts"
    out: dict[str, str] = {}
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        rel = p.relative_to(root).as_posix()
        try:
            raw = p.read_bytes()
            obj = _parse_json_bytes(raw, rel)
            anchors = validate_facts_doc(obj, p.stem, rel)
        except AatError:
            raise
        out[p.stem] = anchor_digest(anchors)
    return out


def compute_provenance(root: Path) -> dict:
    """按资产信息 + 当前 facts 计算 results.provenance；不写任何文件。"""
    root = Path(root)
    asset_info = None
    session_path = root / ".aat" / "session.json"
    session_asset = None
    if session_path.exists():
        try:
            sdoc = json.loads(session_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            sdoc = None
        if isinstance(sdoc, dict) and "assetSource" in sdoc:
            src = sdoc.get("assetSource")
            if not isinstance(src, dict) or not _valid_sha(src.get("assetDigest")) \
                    or not isinstance(src.get("importedAt"), str) \
                    or not isinstance(src.get("pages"), list):
                raise _bad_invalid(".aat/session.json", "assetSource 形状错误")
            session_asset = src
    meta_path = root / ".aat" / "assets-meta.json"
    meta = None
    if meta_path.exists():
        try:
            raw = meta_path.read_bytes()
        except OSError:
            raise _bad_invalid(".aat/assets-meta.json", "不可读")
        meta = _normalize_asset_meta(_parse_json_bytes(raw, ".aat/assets-meta.json"), ".aat/assets-meta.json")
    if session_asset is not None and meta is None:
        raise _bad_invalid(".aat/assets-meta.json", "session.json 有 assetSource 但缺少 .aat/assets-meta.json")
    if session_asset is not None and meta is not None:
        if session_asset["assetDigest"] != meta["assetDigest"]:
            raise _bad_digest("session.json.assetSource.assetDigest 与 .aat/assets-meta.json 不一致")
    info = meta if meta is not None else session_asset
    if info is None:
        return {"mode": "fresh", "assetDigest": None, "importedAt": None, "freshReconPages": []}
    pages = {p["page"]: p["anchorDigest"] for p in info["pages"]}
    current = _current_facts_digests(root)
    fresh = sorted(page for page, digest in current.items()
                   if page not in pages or pages[page] != digest)
    imported = info.get("importedAt")
    if not isinstance(imported, str):
        imported = None
    mode = "from-assets" if not fresh else "mixed"
    return {"mode": mode, "assetDigest": info["assetDigest"], "importedAt": imported,
            "freshReconPages": fresh}


def asset_overlay(rec: dict, root: Path, asset_dir: Path, imported_at: str) -> tuple[dict[str, bytes], dict, str]:
    """导入/session overlay 用：资产内容 + README + .aat/assets-meta.json（不写 session.json/scaffold）。"""
    rel_display = _display_path(root, asset_dir)
    assets_meta = dict(rec["meta"])
    assets_meta["importedAt"] = imported_at
    assets_meta["assetDir"] = rel_display
    out = dict(rec["content"])
    out[README_NAME] = rec["readme"].encode("utf-8")
    out[".aat/assets-meta.json"] = (json.dumps(assets_meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    return out, assets_meta, rel_display


def check_gen_asset_meta(root: Path, facts: list[dict]) -> None:
    """gen 前校验 .aat/assets-meta.json：已有页必须存在且 anchorDigest 相等；新页 fresh 允许。

    旧会话无 meta → 什么都不做（完全旧行为）；meta 坏 → content.asset-invalid；
    已有页缺失/摘要不符 → content.asset-anchor-mismatch（写生成物前阻断）。
    """
    meta_path = Path(root) / ".aat" / "assets-meta.json"
    if not meta_path.is_file():
        return
    rel = ".aat/assets-meta.json"
    try:
        raw = meta_path.read_bytes()
    except OSError:
        raise _bad_invalid(rel, "不可读")
    meta = _normalize_asset_meta(_parse_json_bytes(raw, rel), rel)
    by_page = {f.get("page"): f for f in (facts or []) if isinstance(f, dict) and isinstance(f.get("page"), str)}
    for p in meta["pages"]:
        page = p["page"]
        f = by_page.get(page)
        if f is None:
            raise _bad_anchor(f"已绑定资产的页面缺少当前 facts：page={page}（_meta {_short(p['anchorDigest'])}）", page)
        # 已有页严格校验 facts 结构；不在 meta 的新页允许 fresh（不在此校验）
        anchors = validate_facts_doc(f, page, f".aat/facts/{page}.json")
        cur = anchor_digest(anchors)
        if cur != p["anchorDigest"]:
            raise _bad_anchor(f"page={page}（_meta {_short(p['anchorDigest'])} / 当前 facts {_short(cur)}）", page)


def stale_source_paths(root: Path) -> list[str]:
    """gen 用：当前 .aat/sources/index.json inputs[] 与 .aat/assets-meta.json sources 的 {path: sha256} 比较；
    不一致的 path 升序。无 assets-meta / 无 sources 列表 / index 缺或坏 → []（软检查，不阻断 gen，不读 Excel）。"""
    root = Path(root)
    meta_path = root / ".aat" / "assets-meta.json"
    if not meta_path.is_file():
        return []
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return []
    if not isinstance(meta, dict) or not isinstance(meta.get("sources"), list):
        return []
    old: dict[str, str] = {}
    for s in meta["sources"]:
        if isinstance(s, dict) and isinstance(s.get("path"), str) and isinstance(s.get("sha256"), str):
            old[s["path"]] = s["sha256"]
    index_path = root / ".aat" / "sources" / "index.json"
    try:
        idx = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return []
    if not isinstance(idx, dict) or not isinstance(idx.get("inputs"), list):
        return []
    cur: dict[str, str] = {}
    for item in idx["inputs"]:
        if isinstance(item, dict) and isinstance(item.get("path"), str) and isinstance(item.get("sha256"), str):
            cur[item["path"]] = item["sha256"]
    return sorted(k for k in set(old) | set(cur) if old.get(k) != cur.get(k))
