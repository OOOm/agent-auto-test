"""plan 的读取、校验与哈希。

lint 规则以本文件为准；`plan_hash` 必须与 Node 版
（agent-auto-test/src/core/plan.mjs）逐字一致，否则同一份清单在两个实现下
lock 互相不认。
"""
import json
import hashlib
import re
from pathlib import Path
from urllib.parse import urlsplit

SCHEMA_VERSION = 1
from aatpy.core.anchors import anchor_digest
from aatpy.core.plan_vars import variable_errors
from aatpy.core.vocab import ASSERT_NAMES as ASSERT_TYPES
# 这些断言必须落在具体元素上：没有 anchorId 时 gen 会渲染出 expect(None)
from aatpy.core.vocab import ASSERTS as _A
ANCHOR_REQUIRED = {k for k, v in _A.items() if v["anchor"]}
# 还没实现、但结构上被写进过 plan 的断言：lint 放行只会让 gen 必红，所以直接拒绝
UNSUPPORTED_TYPES = {"api": "api 断言", "poll": "poll 断言"}
CATEGORIES = ["render", "search", "paging", "boundary", "validation", "permission", "flow"]

# 中文写法也认：用户不会先去看英文词表
CATEGORY_ALIASES = {
    "render": ["渲染", "展示", "首屏", "列表展示"],
    "search": ["搜索", "查询", "筛选"],
    "paging": ["分页", "翻页"],
    "boundary": ["边界", "边界值"],
    "validation": ["校验", "必填", "格式校验"],
    "permission": ["权限", "越权", "角色"],
    "flow": ["流程", "主流程", "业务流"],
}
from aatpy.core.vocab import ACTION_NAMES as ACTIONS
from aatpy.core.vocab import ASSERTS as _ASSERTS
from aatpy.core.vocab import CUSTOM_LANGUAGES, DEFAULT_CUSTOM_LANGUAGE
NEEDS_EXPECTED = {k for k, v in _ASSERTS.items() if v["expected"]}
PRIORITIES = ["P0", "P1", "P2", "P3"]
CASE_ID = re.compile(r"^CASE-\d+$")
PLAN_REQUIRED = ["schemaVersion", "feature", "cases"]
CASE_REQUIRED = ["id", "title", "priority", "steps", "assert"]

# v0.9.18 / #184 与 v0.9.19 / #189 的超时常量与校验/解析同源（aatpy.core.wait）。
from aatpy.core.wait import (MAX_CASE_TIMEOUT_MS, MAX_STEP_TIMEOUT_MS,
                             STEP_TIMEOUT_ACTIONS, WAIT_UNTIL_VALUES)

# v0.9.19 / #189：steps[].nth / asserts[].nth（1-based）的契约
NTH_ACTIONS = frozenset({"fill", "click", "select", "check", "upload", "hover"})
NTH_ASSERTS = frozenset({"visible", "hidden", "text", "value"})

# #191：深链上下文（Node-only，additive plan 字段）
STORAGE_KINDS = ("localStorage", "sessionStorage")
ENV_VAR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def normalize_origin(value, *, allow_path: bool = False, strip_userinfo: bool = False) -> str | None:
    """校验并归一 origin：校验端口、去默认端口、保 IPv6 方括号；userinfo 默认硬拒。

    `storage.origin` 用 `allow_path=False`（纯 origin，拒 userinfo）；
    `_origin_from_base_url` 用 `allow_path=True, strip_userinfo=True`（去 baseUrl 凭据）。
    与浏览器 `location.origin` 的规范化一致，避免 `addInitScript` 静默跳过。
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if any(ch.isspace() for ch in text):
        return None
    try:
        u = urlsplit(text)
        if u.scheme not in ("http", "https") or not u.hostname:
            return None
        if "@" in u.netloc or u.username is not None or u.password is not None:
            if not strip_userinfo:
                return None
            hostport = u.netloc.rsplit("@", 1)[1]
            tail = u.path + (f"?{u.query}" if u.query else "") + (f"#{u.fragment}" if u.fragment else "")
            u = urlsplit(f"{u.scheme}://{hostport}{tail}")
        port = u.port                       # 非法/越界端口抛 ValueError
        if not allow_path and (u.path not in ("", "/") or u.query or u.fragment):
            return None
        host = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
        default = 443 if u.scheme == "https" else 80
        port_part = f":{port}" if port is not None and port != default else ""
        return f"{u.scheme}://{host}{port_part}"
    except ValueError:
        return None


class PlanError(Exception):
    """plan.json 读不出来。"""


class PlanMissing(PlanError):
    """文件不存在。"""


class PlanBadJson(PlanError):
    """不是合法 JSON。"""


SCHEMA_TOO_NEW = 1


def load_plan(root: Path) -> dict:
    p = Path(root) / "plan.json"
    if not p.exists():
        raise PlanMissing(f"没有 plan.json：{p}")
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise PlanBadJson(f"plan.json 不是合法 JSON：{e.msg}（第 {e.lineno} 行）")
    version = data.get("schemaVersion") if isinstance(data, dict) else None
    if isinstance(version, int) and version > SCHEMA_TOO_NEW:
        raise PlanSchemaTooNew(f"plan 的 schemaVersion={version} 比本工具支持的 {SCHEMA_TOO_NEW} 新")
    return data


class PlanSchemaTooNew(PlanError):
    """schemaVersion 比工具新：属于环境问题（exit 3），不是内容问题。"""


def case_asserts(case: dict) -> list[dict]:
    """把 case.assert 归一成断言列表：单对象 → [obj]；数组 → 其中的 dict 元素；缺失/非法 → []。

    单源 helper：lint / gen / gen_node / verify / report / setup_refs 都用它，
    避免每处各写一份「对象还是数组」的判断。
    """
    a = (case or {}).get("assert")
    if isinstance(a, dict):
        return [a]
    if isinstance(a, list):
        return [x for x in a if isinstance(x, dict)]
    return []


def custom_language(assertion: dict) -> str:
    """custom 断言的 language：省略/空 → 'python'；否则原样返回（合法性由 lint 负责）。"""
    lang = (assertion or {}).get("language")
    if lang in (None, ""):
        return DEFAULT_CUSTOM_LANGUAGE
    return str(lang)


def _step_anchor_ids(steps) -> list:
    return [s.get("anchorId") for s in (steps or [])
            if isinstance(s, dict) and s.get("anchorId")]


def _anchor_ids(case: dict) -> list[str]:
    ids = _step_anchor_ids(case.get("steps") or []) + _step_anchor_ids(case.get("preSteps") or [])
    for a in case_asserts(case):
        if a.get("anchorId"):
            ids.append(a["anchorId"])
    return ids


# ---------------- #168 A：plan.lock 绑 facts 锚点快照 ----------------------
_ANCHOR_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


def _short_digest(digest) -> str:
    """摘要素短前缀：前 19 字符 + …（与 assets._short 观感一致；不回显 locator）。"""
    s = str(digest)
    return s[:19] + "…" if len(s) > 19 else s


def _referenced_ids_raw(plan) -> list:
    """plan 里所有被引用的 anchorId（steps + assert(s)，未去重、保持出现顺序）。"""
    if not isinstance(plan, dict):
        return []
    ids: list = []
    cases = plan.get("cases")
    if not isinstance(cases, list):
        return []
    for c in cases:
        if not isinstance(c, dict):
            continue
        for key in ("steps", "preSteps"):
            steps = c.get(key)
            if isinstance(steps, list):
                for s in steps:
                    if isinstance(s, dict) and s.get("anchorId"):
                        ids.append(s["anchorId"])
        for a in case_asserts(c):
            if a.get("anchorId"):
                ids.append(a["anchorId"])
    return ids


def referenced_anchor_ids(plan) -> list[str]:
    """plan 引用的锚点 id：steps[].anchorId + assert(s).anchorId；去重 + 排序稳定。"""
    out: list[str] = []
    seen: set[str] = set()
    for value in _referenced_ids_raw(plan):
        if isinstance(value, str) and value and value not in seen:
            seen.add(value)
            out.append(value)
    return sorted(out)


def anchor_snapshot(plan, facts) -> dict | None:
    """当前 facts 对「plan 被引用锚点」的快照：{"anchorDigest", "anchorCount"}。

    无引用 / 任一被引用锚点缺 id、或 locator 不是非空字符串 / facts 不是 list（容错）→ None（不绑定/不比对）。
    """
    raw = _referenced_ids_raw(plan)
    if not raw:
        return None
    if any(not isinstance(v, str) or not v for v in raw):
        return None
    ids = sorted(set(raw))
    if not isinstance(facts, list):
        return None
    index: dict[str, dict] = {}
    for f in facts:
        if not isinstance(f, dict):
            continue
        anchors = f.get("anchors")
        if not isinstance(anchors, list):
            continue
        for a in anchors:
            if isinstance(a, dict) and isinstance(a.get("id"), str) and a["id"]:
                index[a["id"]] = a          # 多页同 id → 后出现者（同 lint known 集合口径）
    snapshot: list[dict] = []
    for anchor_id in ids:
        a = index.get(anchor_id)
        if a is None:
            return None
        locator = a.get("locator")
        if not isinstance(locator, str) or not locator:
            return None
        snapshot.append({"id": anchor_id, "locator": locator})
    return {"anchorDigest": anchor_digest(snapshot), "anchorCount": len(snapshot)}


def lock_anchor_binding(lock) -> tuple[str, int] | None:
    """从 lock 取 (anchorDigest, anchorCount)；缺失/形状不对（含旧 lock 无字段）→ None（跳过，不崩）。"""
    if not isinstance(lock, dict):
        return None
    digest = lock.get("anchorDigest")
    count = lock.get("anchorCount")
    if not isinstance(digest, str) or not _ANCHOR_DIGEST_RE.match(digest):
        return None
    if isinstance(count, bool) or not isinstance(count, int):
        return None
    return digest, count


def anchor_stale(plan, facts, lock) -> dict | None:
    """可判定且不一致 → {"lockedDigest","lockedCount","anchorDigest","anchorCount"}；否则 None。"""
    binding = lock_anchor_binding(lock)
    if binding is None:
        return None
    if not isinstance(lock, dict):
        return None
    try:
        if lock.get("hash") != plan_hash(plan):
            return None                      # plan 改过 → 由 gen 的 content.plan-changed 负责
    except Exception:
        return None
    snap = anchor_snapshot(plan, facts)
    if snap is None:
        return None                          # 无引用 / 有未解析锚点 → 由既有 anchor.unknown 负责
    if (snap["anchorDigest"], snap["anchorCount"]) == binding:
        return None
    return {"lockedDigest": binding[0], "lockedCount": binding[1],
            "anchorDigest": snap["anchorDigest"], "anchorCount": snap["anchorCount"]}


def load_plan_lock(root: Path) -> dict | None:
    """宽容读 .aat/plan.lock.json（lint 用）：缺/不可读/坏 JSON/非对象 → None。"""
    p = Path(root) / ".aat" / "plan.lock.json"
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def schema_violations(plan) -> list[dict]:
    """对齐 Node 的 validate(plan, plan.schema.json)：只查必填，够用且可解释。"""
    out = []

    def add(msg, fix):
        out.append({"rule": "schema", "caseId": None, "message": msg, "fixHint": fix})

    if not isinstance(plan, dict):
        return [{"rule": "plan.shape", "caseId": None, "message": "plan 不是对象", "fixHint": "检查 plan.json 的 JSON 结构"}]
    for k in PLAN_REQUIRED:
        if k not in plan:
            add(f"缺少必填字段 {k}", "按 docs/03 的 plan 结构补上")
    if plan.get("schemaVersion") not in (None, SCHEMA_VERSION):
        add(f"schemaVersion 必须是 {SCHEMA_VERSION}，实际 {plan.get('schemaVersion')!r}", f"改成 {SCHEMA_VERSION}")
    cases = plan.get("cases")
    if not isinstance(cases, list):
        add("cases 必须是数组", "按 docs/03 的 plan 结构改")
        return out
    for c in cases:
        if not isinstance(c, dict):
            add("cases 里有非对象元素", "每个用例必须是对象")
            continue
        cid = c.get("id", "(无 id)")
        for k in CASE_REQUIRED:
            if k not in c:
                add(f"用例 {cid} 缺少必填字段 {k}", "按 docs/03 的 case 结构补上")
        if "id" in c and not (isinstance(c["id"], str) and CASE_ID.match(c["id"])):
            add(f"用例 id 不匹配 ^CASE-[0-9]+$：{c['id']!r}", "改成 CASE-01、CASE-02…")
        if "priority" in c and c["priority"] not in PRIORITIES:
            add(f"优先级必须是 {'/'.join(PRIORITIES)} 之一：{c['priority']!r}", "补 priority")
        if "steps" in c and not isinstance(c["steps"], list):
            add(f"用例 {cid} 的 steps 必须是数组", "step 是 [{action, ...}]")
        if "assert" in c:
            a = c["assert"]
            if isinstance(a, dict):
                if "type" not in a:
                    add(f"用例 {cid} 的 assert 缺少 type", "写断言类型")
            elif isinstance(a, list):
                if not a:
                    add(f"用例 {cid} 的 assert 数组不能为空", "至少写一条断言，或改回单对象")
                for i, item in enumerate(a, start=1):
                    if not isinstance(item, dict):
                        add(f"用例 {cid} 的 assert 数组第 {i} 项必须是对象",
                            '如 [{"type":"visible","anchorId":"x"},{"type":"url","pattern":"/list"}]')
                    elif "type" not in item:
                        add(f"用例 {cid} 的 assert 数组第 {i} 项缺少 type", "写断言类型")
            else:
                add(f"用例 {cid} 的 assert 必须是对象或断言数组",
                    '如 {"type":"visible","anchorId":"x"} 或 [{...},{...}]')
    return out


def storage_violations(case: dict) -> list[str]:
    """cases[].storage 的纯校验（lint 与 gen_node 共用，避免两处漂移）。

    值只用 {"env": "VAR"} 引用环境变量：字面值（尤其 secret/token）不得进入 plan、
    生成物、audit 或日志。
    """
    st = (case or {}).get("storage")
    if not isinstance(st, dict) or not st:
        return ['storage 必须是非空对象，含 localStorage 和/或 sessionStorage']
    out: list[str] = []
    for key in st:
        if key not in (*STORAGE_KINDS, "origin"):
            out.append(f"storage 不支持 {key!r}（只支持 {'/'.join(STORAGE_KINDS)} 与 origin）")
    if "origin" in st and normalize_origin(st["origin"], allow_path=False) is None:
        out.append("storage.origin 必须是不含凭据/路径/查询、端口合法的 http(s)://host[:port] origin")
    if not any(kind in st for kind in STORAGE_KINDS):
        out.append("storage 至少要有 localStorage 或 sessionStorage 之一（不能只有 origin）")
    for kind in STORAGE_KINDS:
        if kind not in st:
            continue
        entries = st[kind]
        if not isinstance(entries, dict) or not entries:
            out.append(f"storage.{kind} 必须是非空对象（键 → {{\"env\":\"VAR\"}}）")
            continue
        for name, ref in entries.items():
            if not isinstance(name, str) or not name:
                out.append(f"storage.{kind} 的键必须是非空字符串：{name!r}")
            env_name = ref.get("env") if isinstance(ref, dict) and set(ref) == {"env"} else None
            if not isinstance(env_name, str) or not ENV_VAR_RE.match(env_name):
                out.append(f"storage.{kind}[{name!r}] 必须是 {{\"env\":\"VAR\"}}"
                           "（环境变量名，禁止字面值以免 secret 写入 plan/生成物/日志）")
    return out


def plan_has_storage(plan) -> bool:
    """plan 是否声明了 cases[].storage（M4：此类计划强制关闭 trace，防止 env 值落 trace.zip）。"""
    if not isinstance(plan, dict):
        return False
    for case in plan.get("cases") or []:
        if isinstance(case, dict) and isinstance(case.get("storage"), dict) and case["storage"]:
            return True
    return False


# #186：明文凭据 lint warning（绝不回显值；仅提示，不阻断、不改 plan_hash/lock）
_CREDENTIAL_VALUE_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])(token|password|passwd|pwd|authorization)[\"']?\s*[=:]\s*[\"']?([^\s&;,\"')]+)")


def _credential_keys(text: str) -> list[str]:
    """返回文本里疑似明文凭据的键名（不回传值）。${env:NAME} 占位符不算明文。"""
    out = []
    if not isinstance(text, str):
        return out
    for m in _CREDENTIAL_VALUE_RE.finditer(text):
        value = m.group(2)
        if value.startswith("${"):
            continue
        out.append(m.group(1).lower())
    return out


def credential_warnings(plan) -> list[dict]:
    """#186：plan lint 的凭据 warning（不阻断、不改 plan_hash/lock，旧无问题 plan 不新增字段）。

    扫描 steps[].value（goto / upload 等）与 custom 的 snippet；负例 tokenCount /
    passwordPolicy / account 不匹配（必须键后跟 = 或 :）。
    """
    if not isinstance(plan, dict):
        return []
    out: list[dict] = []
    for case in plan.get("cases") or []:
        if not isinstance(case, dict):
            continue
        cid = case.get("id")
        for where, s in _step_items(case):
            if not isinstance(s, dict):
                continue
            for field in ("value", "snippet"):
                for key in _credential_keys(s.get(field)):
                    out.append({"rule": "plan.credential", "caseId": cid,
                                "message": f"{where}的 {field} 含疑似明文凭据（{key}）；"
                                           "不要把真实密钥写进 plan",
                                "fixHint": "改用 ${env:NAME} plan 变量，或把凭据放进凭据文件/auth-state"})
        for idx, one in enumerate(case_asserts(case), start=1):
            for key in _credential_keys(one.get("snippet")):
                label = f"第 {idx} 条断言" if isinstance(case.get("assert"), list) else "断言"
                out.append({"rule": "plan.credential", "caseId": cid,
                            "message": f"{label}的 snippet 含疑似明文凭据（{key}）；"
                                       "不要把真实密钥写进 plan",
                            "fixHint": "改用 ${env:NAME} plan 变量，或把凭据放进凭据文件/auth-state"})
    return out


def _step_items(case: dict):
    """迭代 steps 与可选的 preSteps，返回 (文案前缀, step)；旧 plan 的文案逐字不变。"""
    for key, prefix in (("steps", ""), ("preSteps", "preSteps ")):
        raw = case.get(key)
        if isinstance(raw, list):
            for i, s in enumerate(raw):
                yield f"{prefix}第 {i + 1} 步", s


def lint(plan, facts=None, config=None, lock=None) -> list[dict]:
    """与 Node 的 lint() 同规则、同顺序、同 rule 名。"""
    facts = facts or []
    violations: list[dict] = []

    def push(rule, case_id, message, fix):
        violations.append({"rule": rule, "caseId": case_id, "message": message, "fixHint": fix})

    known = {a.get("id") for f in facts for a in (f.get("anchors") or [])}
    max_p0 = ((config or {}).get("guards") or {}).get("maxP0", 8)

    if not isinstance(plan, dict):
        return [{"rule": "plan.shape", "caseId": None, "message": "plan 不是对象", "fixHint": "检查 plan.json 的 JSON 结构"}]

    cases = plan.get("cases")
    if not isinstance(cases, list) or not cases:
        push("plan.empty", None, "清单里没有用例", "至少写一条：case 要有步骤与期望")
        return violations

    for c in cases:
        if not isinstance(c, dict):
            continue
        cid = c.get("id") or "(无 id)"
        if not c.get("id") or not CASE_ID.match(str(c["id"])):
            push("case.id", cid, "用例 id 必须形如 CASE-01", "改成 CASE-01、CASE-02…")

        if c.get("draft"):
            push("case.draft", cid,
                 "这是从 Excel 导入的草稿：还要补步骤锚点与断言期望，并删掉 draft 标记",
                 '按 .aat/sources/cases.json 里同 sourceKey 的步骤/预期补 steps 与 assert，'
                 '锚点先 recon 再引用')

        a = c.get("assert")
        assertions = case_asserts(c)
        if not a or not isinstance(a, (dict, list)) or (isinstance(a, list) and not a):
            push("assert.missing", cid, "没有断言（没有断言的用例不算用例）",
                 '加 assert: { type: "text", anchorId: "anchor-3", expected: "…" }')
        elif isinstance(a, dict) and not a.get("type"):
            push("assert.missing", cid, "没有断言（没有断言的用例不算用例）",
                 '加 assert: { type: "text", anchorId: "anchor-3", expected: "…" }')
        elif isinstance(a, list):
            if not assertions:
                push("assert.missing", cid, "没有断言（没有断言的用例不算用例）",
                     '加 assert: { type: "text", anchorId: "anchor-3", expected: "…" }')
            for idx, item in enumerate(a, start=1):
                if isinstance(item, dict) and not item.get("type"):
                    push("assert.missing", cid, f"assert 数组第 {idx} 条缺少 type",
                         '给每条断言写 type，如 {"type":"visible","anchorId":"x"}')

        for pos, one in enumerate(assertions, start=1):
            kind = one.get("type")
            if not kind:
                continue                       # 缺 type 已在上面报 assert.missing
            label = f"第 {pos} 条断言：" if isinstance(a, list) else ""
            for vfield in ("expected", "pattern"):
                vval = one.get(vfield)
                if isinstance(vval, str) and "${" in vval:
                    verrs = variable_errors(vval)
                    for msg in verrs:
                        push("plan.variable", cid, f"{label}{kind} 断言的 {vfield}：{msg}",
                             "只支持 ${env:NAME}（NAME 符合 ^[A-Z_][A-Z0-9_]*$）与 ${workspace}")
                    if not verrs and not (vfield == "expected" and kind in
                                          ("text", "value", "contains", "notContains")):
                        push("plan.variable", cid,
                             f"{label}{kind} 断言的 {vfield} 不支持 plan 变量",
                             "目前只支持 steps[].value 与 text/value/contains/notContains 的 expected")
            if kind in UNSUPPORTED_TYPES:
                push("assert.unsupported", cid,
                     f"{label}断言类型 {kind} 还没实现：lint 放行的话 gen 只会生成必红的占位代码",
                     "改用 text/count/url 断言，或等 Python 版实现 api/poll（见 docs/03）")
                continue
            if kind not in ASSERT_TYPES:
                push("assert.type", cid, f"{label}断言类型 {kind} 不在词表：{'|'.join(ASSERT_TYPES)}",
                     "换一个词表内的类型，或走 custom + needsHumanReview")
                continue
            if kind in ANCHOR_REQUIRED and not one.get("anchorId"):
                push("assert.anchor", cid,
                     f"{label}{kind} 断言必须有 anchorId（没有锚点时 gen 会生成 expect(None)）",
                     "先跑 aatpy recon 拿到锚点 id，再在 assert.anchorId 里引用它")
            if kind in ("contains", "notContains"):
                exp = one.get("expected")
                if exp is None or exp == "":
                    push("assert.expected", cid, f"{label}{kind} 断言必须有 expected",
                         "写页面正文里要包含 / 不包含的那段文本")
                elif not isinstance(exp, str):
                    push("assert.expected", cid,
                         f"{label}{kind} 断言的 expected 必须是字符串（页面正文文本）",
                         '写一个非空字符串，如 "订单列表"')
            elif kind in NEEDS_EXPECTED and one.get("expected") in (None, ""):
                push("assert.expected", cid, f"{label}{kind} 断言必须有 expected",
                     "写预期值；不确定就说明还没想清楚")
            if kind == "url" and not (one.get("pattern") or one.get("expected")):
                push("assert.expected", cid, f"{label}url 断言必须有 pattern",
                     '写 pattern，如 "**/list.html" 或 "re:^/order/.*$"')
            if kind == "minRows":
                exp = one.get("expected")
                if isinstance(exp, bool) or not isinstance(exp, int) or exp < 1:
                    push("assert.expected", cid,
                         f"{label}minRows 的 expected 必须是 ≥1 的整数（至少几行数据）",
                         '写数字，如 "expected": 1（至少 1 条数据行）')
            if kind == "custom":
                if not (isinstance(one.get("snippet"), str) and one["snippet"].strip()):
                    push("assert.snippet", cid, f"{label}custom 断言必须有非空 snippet（人工写好的断言代码）",
                         '把人工写好的断言代码放进 assert.snippet，gen 会原样插进 tests/；'
                         'language: "js" 时才渲染为 JS，评审时由人确认')
                lang = one.get("language")
                if lang not in (None, "") and lang not in CUSTOM_LANGUAGES:
                    push("assert.language", cid, f"{label}custom 断言的 language 不认识：{lang!r}",
                         "language 只能是 python 或 js；省略=python")
            if kind == "inputValueContains":
                if one.get("anchorId"):
                    push("assert.inputValueContains", cid,
                         f"{label}inputValueContains 只支持整页，不接受 anchorId",
                         "删掉 anchorId；要限定范围请拆页面或用 custom")
                exp = one.get("expected")
                if exp is None or exp == "":
                    push("assert.expected", cid,
                         f"{label}inputValueContains 断言必须有 expected",
                         "写页面某个输入框里应该包含的文本（非空字符串）")
                elif not isinstance(exp, str):
                    push("assert.expected", cid,
                         f"{label}inputValueContains 断言的 expected 必须是字符串（页面输入框的 value 文本）",
                         '写一个非空字符串，如 "京AA5599"')
            if "nth" in one:
                nth = one.get("nth")
                if isinstance(nth, bool) or not isinstance(nth, int) or nth < 1:
                    push("assert.nth", cid,
                         f"{label}{kind} 的 nth 必须是 ≥1 的整数（1-based）：{nth!r}",
                         '写整数，如 "nth": 2；1 表示第一个匹配')
                elif kind not in NTH_ASSERTS:
                    push("assert.nth", cid,
                         f"{label}{kind} 不支持 nth（只有 visible/hidden/text/value 支持）",
                         "count/rowCount 是整组计数，不接受 nth；删掉 nth，或用 text/value 断言第 N 个")

        for anchor_id in _anchor_ids(c):
            if known and anchor_id not in known:
                push("anchor.unknown", cid, f"引用了不存在的锚点 {anchor_id}",
                     "只引用 .aat/facts/*.json 里的 anchor.id，先跑 aat recon")

        if c.get("priority") not in PRIORITIES:
            push("case.priority", cid, f"优先级 {c.get('priority') or '(空)'} 不在 P0–P3", "补 priority，冒烟集只放 P0")

        if any(one.get("type") == "custom" for one in assertions) and c.get("needsHumanReview") is not True:
            push("assert.custom", cid, "custom 断言必须标 needsHumanReview: true", "标上，并在评审时由人看代码片段")

        if "timeoutMs" in c:
            t = c.get("timeoutMs")
            if isinstance(t, bool) or not isinstance(t, int) or t < 1 or t > MAX_CASE_TIMEOUT_MS:
                push("case.timeoutMs", cid,
                     f"用例 {cid} 的 timeoutMs 必须是 1–{MAX_CASE_TIMEOUT_MS} 的整数毫秒：{t!r}",
                     f'写整数毫秒，如 "timeoutMs": 240000（1–{MAX_CASE_TIMEOUT_MS}）')

        if "preSteps" in c and not isinstance(c.get("preSteps"), list):
            push("case.preSteps", cid, "preSteps 必须是数组（复用 steps 的 step 形状，无新动作）",
                 '如 "preSteps": [{"action":"goto","value":"/boot"}]')
        if "storage" in c:
            for msg in storage_violations(c):
                push("case.storage", cid, f"用例 {cid} 的 {msg}",
                     '用 {"localStorage":{"key":{"env":"AAT_KEY"}}}，'
                     "值只从环境变量读，不把 secret 写进 plan")

        for where, s in _step_items(c):
            if where.startswith("preSteps") and not isinstance(s, dict):
                push("case.preSteps", cid, f"{where}必须是对象（复用 steps 的 step 形状）",
                     '如 {"action":"goto","value":"/boot"}')
            elif isinstance(s, dict) and s.get("action") not in ACTIONS:
                push("step.action", cid, f"{where}的 action={s.get('action')} 不在词表", f"用 {'|'.join(ACTIONS)}")
        for where, s in _step_items(c):
            if not isinstance(s, dict):
                continue
            action = s.get("action")
            if action == "custom":
                if s.get("language") != "js":
                    push("step.custom.language", cid,
                         f"{where}的 custom 步骤 language 必须是 js（pytest 栈已移除）",
                         '写 "language": "js"，snippet 为 JS 片段')
                snippet = s.get("snippet")
                if not isinstance(snippet, str) or not snippet.strip():
                    push("step.custom.snippet", cid,
                         f"{where}的 custom 步骤必须有非空 snippet（人工写好的 JS 片段）",
                         '把人工写好的步骤代码放进这一步的 snippet')
                if s.get("needsHumanReview") is not True:
                    push("step.custom.needsHumanReview", cid,
                         f"{where}的 custom 步骤必须标 needsHumanReview: true",
                         "标上，并在评审时由人看 snippet")
            if isinstance(s.get("value"), str) and "${" in s["value"]:
                for msg in variable_errors(s["value"]):
                    push("plan.variable", cid, f"{where}的 value：{msg}",
                         "只支持 ${env:NAME}（NAME 符合 ^[A-Z_][A-Z0-9_]*$）与 ${workspace}")
            if "waitUntil" in s:
                wu = s.get("waitUntil")
                if action != "goto":
                    push("step.waitUntil", cid,
                         f"{where}的 waitUntil 只有 goto 支持（当前 action={action!r}）",
                         'waitUntil 只用于 goto：{"action":"goto","value":"/x","waitUntil":"domcontentloaded"}')
                elif not isinstance(wu, str) or wu not in WAIT_UNTIL_VALUES:
                    push("step.waitUntil", cid,
                         f"{where}的 waitUntil 必须是 {'|'.join(WAIT_UNTIL_VALUES)} 之一：{wu!r}",
                         f'waitUntil 只能是 {"|".join(WAIT_UNTIL_VALUES)}（字符串）')
            if "timeout" in s:
                t = s.get("timeout")
                if isinstance(t, bool) or not isinstance(t, int) or t < 1 or t > MAX_STEP_TIMEOUT_MS:
                    push("step.timeout", cid,
                         f"{where}的 timeout 必须是 1–{MAX_STEP_TIMEOUT_MS} 的整数毫秒：{t!r}",
                         f'写整数毫秒，如 "timeout": 15000（1–{MAX_STEP_TIMEOUT_MS}）')
                elif action not in STEP_TIMEOUT_ACTIONS:
                    push("step.timeout", cid,
                         f"{where}的 action={action!r} 不支持 timeout（只有 "
                         f"{'/'.join(sorted(STEP_TIMEOUT_ACTIONS))} 支持）",
                         "去掉这一步的 timeout；press 等动作没有 Playwright timeout 语义")
            if "nth" in s:
                nth = s.get("nth")
                if isinstance(nth, bool) or not isinstance(nth, int) or nth < 1:
                    push("step.nth", cid,
                         f"{where}的 nth 必须是 ≥1 的整数（1-based）：{nth!r}",
                         '写整数，如 "nth": 2；1 表示第一个匹配')
                elif action not in NTH_ACTIONS or not s.get("anchorId"):
                    push("step.nth", cid,
                         f"{where}的 action={action} 不支持 nth"
                         f"（只有 fill/click/select/check/upload/hover 且带 anchorId 的步骤可用）",
                         "给这一步加 anchorId，或删掉 nth")
            if "force" in s:
                force = s.get("force")
                if not isinstance(force, bool):
                    push("step.force", cid,
                         f"{where}的 force 必须是布尔值：{force!r}",
                         '写 true/false，如 "force": true（仅 click；跳过 actionability，可能误点）')
                elif action != "click":
                    push("step.force", cid,
                         f"{where}的 action={action} 不支持 force（只有 click 支持）",
                         '只有 click 步骤可带 force 字段（true/false）；其它动作去掉 force')
            if "waitStable" in s:
                push("step.waitStable", cid,
                     f"{where}的 waitStable 不受支持：Playwright 没有只跳过 stable 的 API",
                     '改用 "force": true（会跳过全部 actionability，慎用），或先看 #187 的遮挡诊断')

    custom_langs = set()
    for c in cases:
        if not isinstance(c, dict):
            continue
        for one in case_asserts(c):
            if one.get("type") != "custom":
                continue
            lang = custom_language(one)
            if lang in CUSTOM_LANGUAGES:
                custom_langs.add(lang)
    if len(custom_langs) > 1:
        push("assert.custom-language", None,
             f"同一个 plan 的 custom 断言混用了多种语言：{'、'.join(sorted(custom_langs))}",
             "同一个 plan 的 custom 断言只能用一种语言（python 或 js，与 runner.kind 对应）；"
             "拆成两个 plan 或统一 language")

    covered = {c.get("category") for c in cases if isinstance(c, dict) and c.get("category")}
    declared = [(n.get("what") or "").strip() for n in (plan.get("notCovered") or [])]
    tokens = "、".join(CATEGORIES)
    for cat in CATEGORIES:
        names = [cat, *CATEGORY_ALIASES.get(cat, [])]
        if cat in covered or any(name in d for d in declared for name in names):
            continue
        push("coverage.category", None,
             f"覆盖类别 {cat} 既没有用例也没写进 notCovered",
             f"补一条 category={cat} 的用例，或在 notCovered 里写「{names[1]}」这类说明"
             f"（探查型/单条 plan 也要把没测的类别写齐）；可选类别：{tokens}")

    p0 = sum(1 for c in cases if isinstance(c, dict) and c.get("priority") == "P0")
    if p0 > max_p0:
        push("smoke.too-many", None, f"P0 用例 {p0} 条，超过冒烟上限 {max_p0}",
             f"把次要的降成 P1；批量冒烟（Excel 整表全 P0）可在 .aat/config.json 把 guards.maxP0 调到 ≥{p0}；"
             "冒烟集要能 5 分钟内跑完")

    if lock is not None:
        st = anchor_stale(plan, facts, lock)
        if st:
            push("anchor.stale", None,
                 f"facts 的锚点与 plan.lock 记录不一致：lock 之后 facts 被重采或页面可能已变"
                 f"（锁定 {_short_digest(st['lockedDigest'])}，{st['lockedCount']} 个被引用锚点 / "
                 f"当前 {_short_digest(st['anchorDigest'])}，{st['anchorCount']} 个）",
                 "确认新 facts 是否还对得上 plan（必要时改 plan 的锚点/断言）；确认无误后 "
                 "aatpy plan lock 重新冻结（刷新锚点摘要；plan lock 不会被这条卡死）")

    return violations


def js_number(x: float) -> str:
    """按 JS 的 Number.toString 规则格式化：决定用不用指数、指数怎么写。"""
    if x != x or x in (float("inf"), float("-inf")):
        return "null"                      # JSON.stringify(NaN|Infinity) === "null"
    if x == 0:
        return "0"                         # 含 -0
    if x == int(x) and abs(x) < 1e21:
        return str(int(x))                 # 1.0 → "1"
    s = repr(x)
    if "e" in s or "E" in s:
        mant, exp = s.lower().split("e")
        e = int(exp)
        if -7 < e < 21:                    # JS 在 |x|∈[1e-6, 1e21) 用十进制
            return format(x, "f").rstrip("0").rstrip(".")
        return f"{mant}e{'+' if e >= 0 else '-'}{abs(e)}"   # JS: 1e+21 / 1e-7
    return s


def js_json(obj) -> str:
    """等价于 JS 的 JSON.stringify：保持键序、无空格、数字按 JS 规则。"""
    def enc(v):
        if v is None:
            return "null"
        if v is True:
            return "true"
        if v is False:
            return "false"
        if isinstance(v, str):
            return json.dumps(v, ensure_ascii=False)
        if isinstance(v, int):
            return str(v)
        if isinstance(v, float):
            return js_number(v)
        if isinstance(v, list):
            return "[" + ",".join(enc(x) for x in v) + "]"
        if isinstance(v, dict):
            return "{" + ",".join(
                json.dumps(str(k), ensure_ascii=False) + ":" + enc(x) for k, x in v.items()
            ) + "}"
        return json.dumps(str(v), ensure_ascii=False)

    return enc(obj)


def plan_hash(plan) -> str:
    """与 Node 的 planHash 完全一致：sha256(JSON.stringify(plan))。"""
    return "sha256:" + hashlib.sha256(js_json(plan).encode("utf-8")).hexdigest()
