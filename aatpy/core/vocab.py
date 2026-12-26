"""动作与断言的**唯一词表**。

三个地方都从它来：`plan lint` 的校验、`gen`（Python 渲染）、`gen_node`（TS 渲染）。
以前这三处各写一份，改一个类型要改三遍——这是技术债，不是设计。
加新类型只改这里，然后给两个渲染器补对应的代码生成分支（parity 测试会提醒你）。

断言列表（`case.assert`）可以是单个对象，也可以是非空对象数组（按顺序渲染）；
`custom` 通过 `language` 区分 Python / JS 片段，同一个 plan 内禁止混用。
另含生成物/报告共用的截图保留步号（`SHOT_STEP_*`，见文末）。
"""

# action: 是否需要锚点、是否需要 value
ACTIONS: dict[str, dict] = {
    "goto": {"anchor": False, "value": True},
    "fill": {"anchor": True, "value": True},
    "click": {"anchor": True, "value": False},
    "select": {"anchor": True, "value": True},
    "check": {"anchor": True, "value": False},
    "press": {"anchor": False, "value": True},
    "upload": {"anchor": True, "value": True},
    "waitForResponse": {"anchor": False, "value": True},
    "hover": {"anchor": True, "value": False},
    # #186：step 级 custom（Node-only；language=js + snippet + needsHumanReview:true）
    "custom": {"anchor": False, "value": False, "languages": ["js"]},
}

# assert type: 是否需要锚点、是否需要 expected、是否需要 pattern
ASSERTS: dict[str, dict] = {
    "visible": {"anchor": True, "expected": False, "pattern": False},
    "hidden": {"anchor": True, "expected": False, "pattern": False},
    "text": {"anchor": True, "expected": True, "pattern": False},
    "count": {"anchor": True, "expected": True, "pattern": False},
    "rowCount": {"anchor": True, "expected": True, "pattern": False},
    # 至少 N 行数据（过滤掉空态/占位行后的 `table tbody tr` 第 N 行可见 → 自动等待）；无锚点。
    "minRows": {"anchor": False, "expected": True, "pattern": False},
    "value": {"anchor": True, "expected": True, "pattern": False},
    "url": {"anchor": False, "expected": False, "pattern": True},
    # 无锚点正文断言：页面 body 包含 / 不包含某段文本（两渲染器都支持）
    "contains": {"anchor": False, "expected": True, "pattern": False},
    "notContains": {"anchor": False, "expected": True, "pattern": False},
    # custom：人工写好的断言片段；language 决定它是 Python 还是 JS（默认 python）
    "custom": {"anchor": False, "expected": False, "pattern": False, "node": True,
               "languages": ["python", "js"]},
    # 无锚点：整页 input/textarea/select 的 DOM .value 任一包含 expected（5s 自动等待）
    "inputValueContains": {"anchor": False, "expected": True, "pattern": False},
}
CUSTOM_LANGUAGES = ("python", "js")
DEFAULT_CUSTOM_LANGUAGE = "python"

ACTION_NAMES = list(ACTIONS)
ASSERT_NAMES = list(ASSERTS)


def action_needs(action: str) -> dict:
    return ACTIONS.get(action) or {}


def assert_needs(kind: str) -> dict:
    return ASSERTS.get(kind) or {}


# 证据截图的保留步号（生成物 → index.jsonl → 报告共用；docs/03「证据」）。普通步骤是 1..N。
SHOT_STEP_BEFORE = 99     # 断言前：全部断言之前，只发一次
SHOT_STEP_FAILURE = 100   # 失败：动作/断言抛错时在异常分支补拍
SHOT_STEP_AFTER = 101     # 断言后（v0.9.16）：全部断言通过之后（成功路径）
