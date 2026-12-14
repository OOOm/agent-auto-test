"""用 @playwright/cli 驱动浏览器（不依赖 greenlet，公司机被应用控制拦时可用）。

CLI 的 `run-code` 能在它的 Node 环境里跑任意 Playwright JS，
所以我们用「Python 编排 + JS 执行」：Python 负责流程与证据，浏览器动作交给 CLI。
"""
import json
import shlex
import subprocess
from pathlib import Path

from aatpy.core.errors import env

DEFAULT_CLI = "npx -y @playwright/cli"


class CliError(Exception):
    pass


class CliDriver:
    def __init__(self, command: str = DEFAULT_CLI, timeout: int = 120):
        self.command = command or DEFAULT_CLI
        self.timeout = timeout

    def _run(self, *args: str, timeout: int | None = None) -> str:
        cmd = shlex.split(self.command) + list(args)
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=timeout or self.timeout)
        except FileNotFoundError:
            raise env(f"找不到 CLI 命令：{self.command}", code="env.cli-missing",
                      fix="确认装了 Node，或把 browser.cli 设成 npx -y @playwright/cli")
        except subprocess.TimeoutExpired:
            raise env(f"CLI 超时（>{timeout or self.timeout}s）：{' '.join(args[:2])}",
                      code="env.cli-timeout", fix="调大 .aat/config.json 的 browser.timeout")
        if proc.returncode != 0:
            raise CliError((proc.stderr or proc.stdout).strip()[:500])
        return proc.stdout

    def open(self, url: str) -> None:
        self._run("open", url)

    def run_code(self, js: str) -> dict | list | str | None:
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

    def screenshot(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._run("screenshot", f"--filename={path}")

    def close(self) -> None:
        try:
            self._run("close", timeout=30)
        except Exception:
            pass
