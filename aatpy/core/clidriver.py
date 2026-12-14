"""用 @playwright/cli 驱动浏览器（不依赖 greenlet，公司机被应用控制拦时可用）。

CLI 的 `run-code` 能在它的 Node 环境里跑任意 Playwright JS，
所以我们用「Python 编排 + JS 执行」：Python 负责流程与证据，浏览器动作交给 CLI。

命令解析成**列表**（Windows 路径常带空格，拼字符串会被拆坏）：
- 随包带了 vendored 的 `@playwright/cli` → 直接 `node <包>/playwright-cli.js`
- 否则按配置的命令（默认 `npx -y @playwright/cli`）
"""
import json
import os
import shlex
import subprocess
from pathlib import Path

from aatpy.core.errors import env

DEFAULT_CLI = "npx -y @playwright/cli"


def vendored_cli(node_root: str | None = None) -> list[str] | None:
    """随包的 @playwright/cli；没有就返回 None。"""
    node_root = node_root or os.environ.get("AATPY_NODE") or ""
    if not node_root:
        return None
    js = Path(node_root) / "@playwright" / "cli" / "playwright-cli.js"
    return ["node", str(js)] if js.is_file() else None


def resolve_command(configured: str | None = None, node_root: str | None = None,
                    session: str | None = None) -> list[str]:
    """解析 CLI 命令；`session` 会作为 `-s=<name>` 插到子命令之前。"""
    argv = vendored_cli(node_root) or shlex.split(configured or DEFAULT_CLI)
    if not session:
        return argv
    flag = f"-s={session}"
    # `node <cli.js>` → 插在脚本之后；`npx -y <pkg>` → 插在包名之后
    if len(argv) >= 2 and argv[0] == "node":
        head = 2
    elif argv[:2] == ["npx", "-y"] and len(argv) >= 3:
        head = 3
    else:
        head = 1
    return argv[:head] + [flag] + argv[head:]


class CliError(Exception):
    pass


class CliDriver:
    def __init__(self, command: str | list[str] | None = None, timeout: int = 120,
                 node_root: str | None = None, session: str | None = None):
        self.argv = (list(command) if isinstance(command, list)
                     else resolve_command(command, node_root, session))
        self.timeout = timeout

    def _run(self, *args: str, timeout: int | None = None) -> str:
        cmd = list(self.argv) + list(args)
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=timeout or self.timeout)
        except FileNotFoundError:
            raise env(f"找不到 CLI 命令：{cmd[0]}", code="env.cli-missing",
                      fix="确认装了 Node（或随包 node/ 目录完整），也可在 .aat/config.json 写 browser.cli")
        except subprocess.TimeoutExpired:
            raise env(f"CLI 超时（>{timeout or self.timeout}s）：{' '.join(args[:2])}",
                      code="env.cli-timeout", fix="调大 .aat/config.json 的 browser.timeout")
        if proc.returncode != 0:
            raise CliError((proc.stderr or proc.stdout).strip()[:500])
        return proc.stdout

    def open(self, url: str, headed: bool = False) -> None:
        self._run(*(("open", url, "--headed") if headed else ("open", url)))

    def run_code(self, js: str):
        """跑一段 `async page => {...}`，返回它的返回值（CLI 会打印成 JSON 字符串）。"""
        out = self._run("run-code", js)
        for line in out.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("```"):
                continue
            try:
                value = json.loads(line)
            except Exception:
                continue
            if isinstance(value, str):
                try:
                    return json.loads(value)
                except Exception:
                    return value
            return value
        return None

    def apply_storage_state(self, state_path: Path, url: str) -> None:
        """把 Playwright 的 storageState 注入当前会话。

        不用 CLI 的 `state-load`：实测在已打开会话上会挂到超时（120s 无返回）。
        这里直接调 `run-code` 用 Playwright API 注入，行为确定、报错可见。
        """
        state = json.loads(Path(state_path).read_text(encoding="utf-8"))
        cookies = state.get("cookies") or []
        origins = state.get("origins") or []
        self._run("open", url)                       # 先打开目标页，拿到同源上下文
        if cookies:
            js = ("async page => { const st = " + json.dumps(cookies, ensure_ascii=False) +
                  "; await page.context().addCookies(st); return st.length; }")
            self.run_code(js)
        if origins:
            for origin in origins:
                items = origin.get("localStorage") or []
                if not items:
                    continue
                js = ("async page => { const o = " + json.dumps(origin.get("origin", ""), ensure_ascii=False) +
                      "; const items = " + json.dumps(items, ensure_ascii=False) +
                      "; if (!page.url().startsWith(o)) await page.goto(o);"
                      " await page.evaluate((kv) => { for (const [k, v] of kv) localStorage.setItem(k, v); },"
                      " items.map(i => [i.name, i.value])); return items.length; }")
                self.run_code(js)
        self._run("goto", url)                       # 带上登录态重新进入

    def save_state(self, path: Path) -> None:
        """把当前会话的 cookies + localStorage 存成 Playwright storageState。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        self._run("state-save", str(path), timeout=120)

    def screenshot(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._run("screenshot", f"--filename={path}")

    def close(self) -> None:
        try:
            self._run("close", timeout=30)
        except Exception:
            pass
