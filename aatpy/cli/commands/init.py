"""init —— 把 Python 版测试工程模板写进目标目录。"""
from pathlib import Path

from aatpy.core.errors import EXIT, content, usage

meta = {"name": "init", "summary": "初始化测试工程",
        "usage": "aatpy init [--dir <路径>] [--force] [--base-url <url>] [--profile batch-smoke] [--json]"}

PYTEST_INI = """[pytest]
testpaths = tests
addopts = -q --tracing=retain-on-failure
markers =
    smoke: 冒烟用例（aatpy run --smoke 只跑这些）
"""

CONFTEST = '''"""pytest 入口：把证据层挂上（console / pageerror / xhr 采集）。"""
import pytest
from playwright.sync_api import Page, expect  # noqa: F401

from support import evidence

evidence.install(pytest)
'''

EXAMPLE_TEST = '''"""示例：把生成器产出的测试换成你自己的也行（gen 会覆盖同名文件）。"""
from playwright.sync_api import expect
from support.evidence import shot


@pytest.mark.skip(reason="scaffold 示例：确认工程能跑后用你自己的用例替换它")
def test_example(page):
    page.goto("/")
    shot(page, "CASE-001", 1, "完成：goto /")
    expect(page.locator("body")).to_be_visible()
'''

CONFIG = """{
  "schemaVersion": 1,
  "baseUrl": "http://127.0.0.1:4173",
  "browser": { "driver": "cli", "channel": "chrome", "cli": "npx -y @playwright/cli" },
  "runner": { "kind": "playwright-node", "testDir": "tests", "options": { "tracing": "off", "workers": 1 } },
  "report": { "kind": "markdown", "outDir": "test-report" },
  "guards": { "maxP0": 8 }
}
"""

SCOPE = """{
  "url": "https://uat.example.com/order/list",
  "env": "测试环境",
  "account": "test01 / ******（或写：需要人工登录一次）",
  "scope": ["登录后进入订单列表", "列表首屏有数据", "搜索能过滤"],
  "notInScope": ["审批流（需要审批人手机确认）", "导出（本轮不验证格式）"],
  "acceptance": "进入列表后能看到第一页 10 条订单，表头含「订单号/状态/创建时间」",
  "canWriteData": "否：只读验证，不新建/不修改",
  "headed": false,
  "rationale": "这次只验证列表页能否正常打开与查询，写入类操作留到下一轮，避免在生产数据上留下脏数据。"
}
"""

PLAN = """{
  "schemaVersion": 1,
  "feature": "示例",
  "notCovered": [
    { "what": "search paging boundary permission flow", "reason": "示例工程只验证渲染" }
  ],
  "cases": [
    {
      "id": "CASE-01",
      "title": "首页能打开",
      "priority": "P0",
      "category": "render",
      "page": "index",
      "steps": [{ "action": "goto", "value": "/" }],
      "assert": { "type": "visible", "anchorId": "anchor-index-1" }
    }
  ]
}
"""

# 新工程默认安全档（tracing off + workers 1，避开 safe-delete 钩子引起的 trace 清理假红）；
# --profile batch-smoke 兼容保留（与默认等价）。
PROFILES = {"batch-smoke": {"tracing": "off", "workers": 1}}


def scaffold_files() -> dict:
    """模板文件（相对路径 → 内容）。init 与 session 共用同一份，避免两处漂移。"""
    from aatpy.core.gen import _evidence_source
    return {
        "scope.example.json": SCOPE,
        "pytest.ini": PYTEST_INI,
        "conftest.py": CONFTEST,
        "tests/test_example.py": EXAMPLE_TEST,
        "support/__init__.py": "",
        "support/evidence.py": _evidence_source(),
        ".aat/config.json": CONFIG,
        "plan.example.json": PLAN,
        ".gitignore": ".aat/\ntest-report/\ntest-results/\n__pycache__/\n",
    }


def _config_with_options(base_url: str | None, profile: str | None) -> str:
    """模板 config 里写进 --base-url / --profile；都没给就保持 CONFIG 逐字节不变。"""
    if not base_url and not profile:
        return CONFIG
    import json as _json
    doc = _json.loads(CONFIG)
    if base_url:
        doc["baseUrl"] = base_url
    if profile:
        doc.setdefault("runner", {}).setdefault("options", {}).update(PROFILES[profile])
    return _json.dumps(doc, ensure_ascii=False, indent=2) + "\n"


def _config_with_base_url(base_url: str | None) -> str:
    """模板 config 里写进 --base-url（没给就保持模板默认 127.0.0.1:4173）。"""
    return _config_with_options(base_url, None)


def write_scaffold(target: Path, with_example: bool = True, base_url: str | None = None,
                   profile: str | None = None) -> list:
    """把模板写进 target（已存在文件会被覆盖；是否允许覆盖由调用方判断）。

    with_example=False：不写 tests/test_example.py（会话目录用，避免占位用例混进真实统计）。
    base_url：写进 .aat/config.json 的 baseUrl（session new --base-url / init --base-url）。
    profile：写进 .aat/config.json 的 runner.options（init --profile / session new --profile）。
    """
    target = Path(target)
    files = scaffold_files()
    if base_url or profile:
        files[".aat/config.json"] = _config_with_options(base_url, profile)
    if not with_example:
        files.pop("tests/test_example.py", None)
    written = []
    for rel, text in files.items():
        p = target / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        written.append(rel)
    return written


def _base_url_flag(flags: dict) -> str | None:
    """--base-url：可选，写进 .aat/config.json 的 baseUrl；必须是 http(s) 地址。"""
    if "base-url" not in flags or flags.get("base-url") is None:
        return None
    value = flags["base-url"]
    if isinstance(value, bool) or not isinstance(value, str) or not value.strip():
        raise usage("--base-url 需要一个地址", code="usage.bad-value",
                    fix="如 --base-url http://test-vclmop-www.dev.veh")
    value = value.strip()
    if not value.lower().startswith(("http://", "https://")):
        raise usage(f"--base-url 要是 http(s) 地址：{value}", code="usage.bad-value",
                    fix="如 --base-url http://test-vclmop-www.dev.veh")
    return value.rstrip("/")


def _profile_flag(flags: dict) -> str | None:
    """--profile：可选；目前只支持 batch-smoke（写 runner.options.tracing=off + workers=1）。"""
    if "profile" not in flags or flags.get("profile") is None:
        return None
    value = flags["profile"]
    fix = ('aatpy session new --name <任务> --profile batch-smoke 或 aatpy init --profile batch-smoke：'
           '写 runner.options.tracing="off" + workers=1')
    if isinstance(value, bool) or not isinstance(value, str) or not value.strip():
        raise usage("--profile 需要一个值：batch-smoke", code="usage.bad-value", fix=fix)
    value = value.strip()
    if value not in PROFILES:
        raise usage(f"不认识的 --profile：{value}（只支持：batch-smoke）", code="usage.bad-value", fix=fix)
    return value


def run(ctx):
    root = Path(ctx["root"])
    # 严格：positional 一律拒绝。否则 `aatpy init my-e2e` 会静默在当前目录初始化，
    # 用户既没建出 my-e2e，还把当前目录污染成测试工程。
    extra = [str(p) for p in (ctx.get("positional") or [])[1:]]
    if extra:
        raise usage(f"init 不接受位置参数：{' '.join(extra)}", code="usage.unexpected-arg",
                    fix="用 aatpy init --dir my-e2e 指定目标目录（不会在当前目录初始化）")
    target = Path(ctx["flags"].get("dir") or root).resolve()
    force = bool(ctx["flags"].get("force"))
    base_url = _base_url_flag(ctx["flags"])
    profile = _profile_flag(ctx["flags"])   # 先于 content.already-initialized：usage 先于 content

    if (target / "pytest.ini").exists() and not force:
        raise content(f"目标目录已有测试工程（pytest.ini）：{target}", code="content.already-initialized",
                      fix="换一个空目录，或加 --force 覆盖")

    written = write_scaffold(target, base_url=base_url, profile=profile)
    import re as _re
    name_ok = bool(_re.match(r"^\d{8}-\d{6}-", target.name))
    hint = ("" if name_ok else
            "建议用 aatpy session new --name <任务> 建目录（名字形如 20261214-161530-订单冒烟）；"
            "已有目录可用 aatpy session adopt --name <任务> 规整")
    data = {"path": str(target), "written": written, "nameHint": hint}
    if profile is not None:
        data["profile"] = profile
    return {"data": data, "exitCode": EXIT["OK"]}


def render(d):
    lines = [f"工程已初始化：{d['path']}", ""]
    lines += [f"  + {w}" for w in d["written"]]
    if d.get("profile"):
        lines.append(f"已套用 profile：{d['profile']}（runner.options.tracing=off、workers=1）")
    if d.get("nameHint"):
        lines += ["", f"提示：{d['nameHint']}"]
    lines += ["", "下一步：", "  1) 把 plan.example.json 改成 plan.json 并写清 notCovered",
              "  2) aatpy plan lint && aatpy plan lock", "  3) aatpy gen && aatpy run"]
    return "\n".join(lines)
