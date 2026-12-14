"""动作与断言的**唯一词表**。

三个地方都从.它来：`plan lint` 的校验、`gen`（Python 渲染）、`gen_node`（TS 渲染）。
以前这三处各写一份，改一个类型要改三遍——这是技术债，不是设计。
加新类型只改这里，然后给两个渲染器补对应的代码生成分支（parity 测试会提醒你）。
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
}

# assert type: 是否需要锚点、是否需要 expected、是否需要 pattern
ASSERTS: dict[str, dict] = {
    "visible": {"anchor": True, "expected": False, "pattern": False},
    "hidden": {"anchor": True, "expected": False, "pattern": False},
    "text": {"anchor": True, "expected": True, "pattern": False},
    "count": {"anchor": True, "expected": True, "pattern": False},
    "rowCount": {"anchor": True, "expected": True, "pattern": False},
    "value": {"anchor": True, "expected": True, "pattern": False},
    "url": {"anchor": False, "expected": False, "pattern": True},
    # custom 的 snippet 是 Python 代码，Node 执行器不认——显式标记，别假装一致
    "custom": {"anchor": True, "expected": False, "pattern": False, "node": False},
}

ACTION_NAMES = list(ACTIONS)
ASSERT_NAMES = list(ASSERTS)


def action_needs(action: str) -> dict:
    return ACTIONS.get(action) or {}


def assert_needs(kind: str) -> dict:
    return ASSERTS.get(kind) or {}
