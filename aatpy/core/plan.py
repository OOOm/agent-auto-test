"""plan 的读取、校验与哈希。

lint 规则以本文件为准；`plan_hash` 必须与 Node 版
（agent-auto-test/src/core/plan.mjs）逐字一致，否则同一份清单在两个实现下
lock 互相不认。
"""
import json
import hashlib
import re
from pathlib import Path

SCHEMA_VERSION = 1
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
NEEDS_EXPECTED = {k for k, v in _ASSERTS.items() if v["expected"]}
PRIORITIES = ["P0", "P1", "P2", "P3"]
CASE_ID = re.compile(r"^CASE-\d+$")
PLAN_REQUIRED = ["schemaVersion", "feature", "cases"]
CASE_REQUIRED = ["id", "title", "priority", "steps", "assert"]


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
        data = json.loads(p.read_text(encoding="utf-8"))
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


DEFAULT_LANGUAGE = "python"


def custom_language(assertion: dict) -> str:
    """custom 断言的 language：省略/空 → 'python'；否则原样返回（合法性由 lint 负责）。"""
    lang = (assertion or {}).get("language")
    if lang in (None, ""):
        return DEFAULT_LANGUAGE
    return str(lang)


def _anchor_ids(case: dict) -> list[str]:
    ids = [s.get("anchorId") for s in (case.get("steps") or [])
           if isinstance(s, dict) and s.get("anchorId")]
    for a in case_asserts(case):
        if a.get("anchorId"):
            ids.append(a["anchorId"])
    return ids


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
        if "assert" in c and not isinstance(c["assert"], dict):
            add(f"用例 {cid} 的 assert 必须是对象", '如 {"type":"visible","anchorId":"x"}')
        elif isinstance(c.get("assert"), dict) and "type" not in c["assert"]:
            add(f"用例 {cid} 的 assert 缺少 type", "写断言类型")
    return out


def lint(plan, facts=None, config=None) -> list[dict]:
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
        cid = c.get("id") or "(无 id)"
        if not c.get("id") or not CASE_ID.match(str(c["id"])):
            push("case.id", cid, "用例 id 必须形如 CASE-01", "改成 CASE-01、CASE-02…")

        if c.get("draft"):
            push("case.draft", cid,
                 "这是从 Excel 导入的草稿：还要补步骤锚点与断言期望，并删掉 draft 标记",
                 '按 .aat/sources/cases.json 里同 sourceKey 的步骤/预期补 steps 与 assert，'
                 '锚点先 recon 再引用')

        a = c.get("assert")
        kind = a.get("type") if isinstance(a, dict) else None
        if not a or not kind:
            push("assert.missing", cid, "没有断言（没有断言的用例不算用例）",
                 '加 assert: { type: "text", anchorId: "anchor-3", expected: "…" }')
        elif kind in UNSUPPORTED_TYPES:
            push("assert.unsupported", cid,
                 f"断言类型 {kind} 还没实现：lint 放行的话 gen 只会生成必红的占位代码",
                 "改用 text/count/url 断言，或等 Python 版实现 api/poll（见 docs/03）")
        elif kind not in ASSERT_TYPES:
            push("assert.type", cid, f"断言类型 {kind} 不在词表：{'|'.join(ASSERT_TYPES)}",
                 "换一个词表内的类型，或走 custom + needsHumanReview")
        else:
            if kind in ANCHOR_REQUIRED and not a.get("anchorId"):
                push("assert.anchor", cid,
                     f"{kind} 断言必须有 anchorId（没有锚点时 gen 会生成 expect(None)）",
                     "先跑 aatpy recon 拿到锚点 id，再在 assert.anchorId 里引用它")
            if kind in NEEDS_EXPECTED and a.get("expected") in (None, ""):
                push("assert.expected", cid, f"{kind} 断言必须有 expected", "写预期值；不确定就说明还没想清楚")
            if kind == "url" and not (a.get("pattern") or a.get("expected")):
                push("assert.expected", cid, "url 断言必须有 pattern", '写 pattern，如 "**/list.html" 或 "re:^/order/.*$"')
            if kind == "custom" and not (isinstance(a.get("snippet"), str) and a["snippet"].strip()):
                push("assert.snippet", cid, "custom 断言必须有非空 snippet（人工写好的断言代码）",
                     "把人工写好的断言代码放进 assert.snippet，gen 会原样插进 tests/；评审时由人确认")

        for anchor_id in _anchor_ids(c):
            if known and anchor_id not in known:
                push("anchor.unknown", cid, f"引用了不存在的锚点 {anchor_id}",
                     "只引用 .aat/facts/*.json 里的 anchor.id，先跑 aat recon")

        if c.get("priority") not in PRIORITIES:
            push("case.priority", cid, f"优先级 {c.get('priority') or '(空)'} 不在 P0–P3", "补 priority，冒烟集只放 P0")

        if (a or {}).get("type") == "custom" and c.get("needsHumanReview") is not True:
            push("assert.custom", cid, "custom 断言必须标 needsHumanReview: true", "标上，并在评审时由人看代码片段")

        for i, s in enumerate(c.get("steps") or []):
            if s.get("action") not in ACTIONS:
                push("step.action", cid, f"第 {i + 1} 步的 action={s.get('action')} 不在词表", f"用 {'|'.join(ACTIONS)}")

    covered = {c.get("category") for c in cases if c.get("category")}
    declared = [(n.get("what") or "").strip() for n in (plan.get("notCovered") or [])]
    tokens = "、".join(CATEGORIES)
    for cat in CATEGORIES:
        names = [cat, *CATEGORY_ALIASES.get(cat, [])]
        if cat in covered or any(name in d for d in declared for name in names):
            continue
        push("coverage.category", None,
             f"覆盖类别 {cat} 既没有用例也没写进 notCovered",
             f"补一条 category={cat} 的用例，或在 notCovered 里写「{names[1]}」这类说明；可选类别：{tokens}")

    p0 = sum(1 for c in cases if c.get("priority") == "P0")
    if p0 > max_p0:
        push("smoke.too-many", None, f"P0 用例 {p0} 条，超过冒烟上限 {max_p0}",
             "把次要的降成 P1；冒烟集要能 5 分钟内跑完")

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
