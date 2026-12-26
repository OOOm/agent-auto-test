"""#186：plan 字符串变量 ``${env:NAME}`` / ``${workspace}``（Node-only）。

- 合法：``${env:NAME}``（NAME = ``^[A-Z_][A-Z0-9_]*$``）与 ``${workspace}``
  （项目根；运行期取 ``AAT_WORKSPACE``，缺省回退 ``process.cwd()``）。
- 其他 ``${...}`` / 未闭合的 ``${`` / 非法 env 名 → 报错（不静默当普通文本）。
- 生成物里只出现取值表达式，绝不把 env 值写进 spec；未定义 env 在运行期显式 throw。
- 旧 plan 无变量时渲染与原来 ``json.dumps`` 逐字节一致（调用方据此保留旧输出）。
"""
import json
import re

ENV_NAME_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
_PLACEHOLDER_RE = re.compile(r"\$\{([^{}]*)\}")


class JsExpr(str):
    """已经渲染成 JS 表达式的“字符串”（queries._js_str 遇到它原样输出）。"""


def _parts(value: str):
    """产出 (kind, payload)：kind ∈ literal / env / workspace / error。"""
    pos = 0
    for m in _PLACEHOLDER_RE.finditer(value):
        if m.start() > pos:
            yield "literal", value[pos:m.start()]
        spec = m.group(1)
        if spec == "workspace":
            yield "workspace", None
        elif spec.startswith("env:"):
            name = spec[4:]
            if ENV_NAME_RE.match(name):
                yield "env", name
            else:
                yield "error", f"环境变量名不合规：${{{spec}}}（要求 ^[A-Z_][A-Z0-9_]*$）"
        else:
            yield "error", f"未知占位符：${{{spec}}}（只允许 ${{env:NAME}} 或 ${{workspace}}）"
        pos = m.end()
    # 未闭合 / 嵌套的 ${：_PLACEHOLDER_RE 找不到，单独报
    rest = value[pos:]
    if "${" in rest:
        yield "error", "占位符未闭合：${ 后缺少 }"
    elif rest:
        yield "literal", rest


def variable_errors(value) -> list:
    """返回该字符串里的变量错误；非字符串 / 无变量 → []。"""
    if not isinstance(value, str) or "${" not in value:
        return []
    return [msg for kind, msg in _parts(value) if kind == "error"]


def has_variables(value) -> bool:
    return isinstance(value, str) and "${" in value


def node_expr(value: str) -> str:
    """把一个可能含变量的字符串渲染为 Node/JS 表达式源码。"""
    if not isinstance(value, str):
        raise TypeError("plan variable value must be a string")
    errors = variable_errors(value)
    if errors:
        raise ValueError("；".join(errors))
    if not has_variables(value):
        return json.dumps(value, ensure_ascii=False)
    chunks = []
    for kind, payload in _parts(value):
        if kind == "literal":
            chunks.append(json.dumps(payload, ensure_ascii=False))
        elif kind == "workspace":
            chunks.append("(process.env.AAT_WORKSPACE || process.cwd())")
        elif kind == "env":
            name = json.dumps(payload, ensure_ascii=False)
            msg = json.dumps(f"缺少 plan 变量环境变量：{payload}", ensure_ascii=False)
            chunks.append(f"(() => {{ const v = process.env[{name}]; if (v === undefined) "
                          f"throw new Error({msg}); return v; }})()")
    if len(chunks) == 1:
        return chunks[0]
    return "(" + " + ".join(chunks) + ")"
