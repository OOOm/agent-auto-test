"""步骤文字 → 锚点匹配。拿不准就产出一个"问题"，不猜。"""
import re

# 动词 → 允许的角色（角色约束是准确率的关键）
ROLE_HINTS = {
    "click": {"button", "link", "menuitem", "tab", "checkbox", "radio"},
    "fill": {"textbox", "searchbox", "combobox", "spinbutton"},
    "select": {"combobox", "listbox"},
    "check": {"checkbox", "radio"},
    "upload": {"button", "textbox"},
    "hover": {"button", "link", "menuitem"},
}

VERBS = [
    ("goto", r"进入|打开|访问|跳转到"),
    ("fill", r"输入|填写|键入"),
    ("click", r"点击|按下|单击|点一下"),
    ("select", r"选择|下拉选"),
    ("check", r"勾选|选中|勾上"),
    ("upload", r"上传"),
    ("hover", r"悬停|移动到"),
]

ACTION_WORDS = {v: k for k, pattern, in [(k, p) for k, p in VERBS] for v in [pattern]}


def normalize(text: str) -> str:
    t = str(text or "")
    t = t.replace("「", "").replace("」", "").replace("“", "").replace("”", "").replace('"', "")
    t = re.sub(r"\s+", "", t)
    return t


def parse_step(text: str) -> dict:
    """把一条中文步骤拆成 {action, target, value}；拆不出动词返回 {}。

    取**最先出现**的动词（"状态选择「已审批」后点击查询" 的主动作是"选择"）。
    """
    raw = str(text or "").strip()
    hits = []
    for action, pattern in VERBS:
        for m in re.finditer(pattern, raw):
            # "输入框"/"选择框" 里的动词是名词的一部分，跳过
            if re.match(r"[框栏区列表]", raw[m.end():m.end() + 1] or " "):
                continue
            hits.append((m.start(), action, m.end()))
    if not hits:
        return {}
    hits.sort(key=lambda h: (h[0], -(h[2] - h[0])))
    _, action, verb_end = hits[0]

    quoted = re.findall(r"[「“\"]([^」”\"]+)[」”\"]", raw)
    after = raw[verb_end:].strip(" ：:，,。.")

    if action == "goto":
        return {"action": "goto", "target": normalize(quoted[0] if quoted else after), "value": ""}

    if action == "fill":
        # 目标 = 动词之前那段（去掉"在/把/向"），值 = 动词之后第一个词
        before = re.split(r"输入|填写|键入", raw, maxsplit=1)[0]
        target = normalize(quoted[0] if quoted else before.strip(" 在把向：:"))
        value = re.split(r"[\s，,。；;]", after, maxsplit=1)[0] if after else ""
        return {"action": "fill", "target": target, "value": value}

    if action == "select":
        before = re.split(r"选择|下拉选", raw, maxsplit=1)[0].strip(" 在把向：:")
        target = normalize(before) if before else normalize(quoted[0] if quoted else after)
        return {"action": "select", "target": target, "value": (quoted[0] if quoted else "")}

    return {"action": action, "target": normalize(quoted[0] if quoted else after), "value": ""}


def _score(target: str, anchor: dict) -> tuple[float, str]:
    name = normalize(anchor.get("name") or "")
    if not name or not target:
        return 0.0, ""
    if name == target:
        return 1.0, "name 完全相等"
    if target in name or name in target:
        return 0.8, "name 互相包含"
    return 0.0, ""


def match(target: str, action: str, anchors: list[dict], top: int = 3) -> dict:
    """返回 {anchorId, score, why, candidates}。

    - 唯一且 score ≥ 0.8 → 采用
    - score ≥ 0.8 但有多个同分 → 不猜，给候选（ambiguous）
    - 都不到 0.8 → 给最接近的候选（weak）
    - 一个都没有 → missing
    """
    allowed = ROLE_HINTS.get(action)
    pool = [a for a in anchors if (not allowed or a.get("role") in allowed)]
    scored = []
    for a in anchors:
        s, why = _score(target, a)
        if s > 0:
            scored.append((s, why, a, a in pool))
    scored.sort(key=lambda x: (-x[0], not x[3], x[2].get("id", "")))
    strong = [x for x in scored if x[0] >= 0.8 and x[3]] or [x for x in scored if x[0] >= 0.8]

    if len(strong) == 1:
        s, why, a, _ = strong[0]
        return {"status": "matched", "anchorId": a["id"], "score": s, "why": why, "candidates": []}
    if len(strong) > 1:
        return {"status": "ambiguous", "anchorId": None, "score": strong[0][0], "why": "多个同名元素",
                "candidates": [_cand(x) for x in strong[:top]]}
    if scored:
        return {"status": "weak", "anchorId": None, "score": scored[0][0], "why": "没有把握",
                "candidates": [_cand(x) for x in scored[:top]]}
    return {"status": "missing", "anchorId": None, "score": 0.0, "why": "没有匹配到元素", "candidates": []}


def _cand(row) -> dict:
    s, why, a, _ = row
    return {"anchorId": a["id"], "name": a.get("name", ""), "role": a.get("role", ""),
            "score": s, "rect": a.get("rect"), "locator": a.get("locator", "")}
