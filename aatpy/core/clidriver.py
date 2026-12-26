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
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from aatpy.core.errors import AatError, env
from aatpy.core.redact import auth_state_secrets, scrub_text
from aatpy.core.triage import strip_ansi

DEFAULT_CLI = "npx -y @playwright/cli"

# run-code 的 JS 超过这个长度就写临时文件、用 `run-code --filename=` 传。
# 原因：Windows CreateProcess 命令行上限约 32767 字符；auth-state 大（如 72 KB，
# 含 sessionStorage）时整段 JS 拼在 argv 里会 WinError 206 —— 曾被误报成「找不到 CLI 命令：node」。
RUN_CODE_ARGV_MAX = 6000

# 弹窗重试：页面加载数据后可能连续/再次弹 alert（dismiss 一次还会再弹），
# 因此被 dialog 挡住时最多 dismiss + 重试 3 次；只对 dialog_blocked 生效。
DIALOG_RETRY_ATTEMPTS = 3
DIALOG_RETRY_DELAY = 0.3


def _parse_run_code_output(out: str):
    """run-code 的 stdout：CLI 把返回值打成 JSON 字符串（可能夹着日志行）。"""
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


def _cli_arg_too_long(exc: BaseException) -> bool:
    """Windows 命令行过长（WinError 206）会被 Python 映射成 FileNotFoundError/OSError。"""
    return getattr(exc, "winerror", None) == 206 or "too long" in str(exc).lower() or "太长" in str(exc)


def _is_batch_command(executable: str) -> bool:
    """Windows 上这个命令是不是 .cmd/.bat（经 cmd.exe 执行，元字符有特殊含义）。"""
    if executable.lower().endswith((".cmd", ".bat")):
        return True
    # 默认命令是 `npx`（无扩展名）；Windows 经 PATHEXT 会落到 npx.cmd
    return (shutil.which(executable) or "").lower().endswith((".cmd", ".bat"))


def _windows_batch_cmdline(argv: list[str]) -> str:
    """给 .cmd 拼 cmd.exe 安全的命令行：参数里的 & | < > ^ ( ) 必须包在双引号里。

    subprocess.list2cmdline 只按 C runtime 规则给含空格的参数加引号；像
    `...?token=x&phone=y` 这种没空格但带 cmd 元字符的参数会被 cmd.exe 当命令
    分隔符拆开（Windows CI 实测 `'phone' is not recognized...`）。run-code 的 JS
    在 Windows 一律走 --filename 文件，因此这里不需要处理嵌套引号的 JS。
    """
    parts = []
    for arg in argv:
        if any(ch in arg for ch in "&|<>^()") and '"' not in arg:
            parts.append(f'"{arg}"')
        else:
            parts.append(subprocess.list2cmdline([arg]))
    return " ".join(parts)


def dialog_blocked(exc: BaseException) -> bool:
    """CLI 报错是不是「有弹窗挡着」。真 CLI 原文：run-code is blocked by an open
    "alert" dialog with message "…"; run dialog-accept or dialog-dismiss first."""
    text = str(exc).lower()
    return "dialog" in text and ("blocked by an open" in text or "dialog-accept or dialog-dismiss" in text)


def dialog_absent(exc: BaseException) -> bool:
    """CLI 报「当前没有弹窗」：requires an open dialog / no dialog is open（大小写不敏感）。"""
    text = strip_ansi(str(exc)).lower()
    return "requires an open dialog" in text or "no dialog is open" in text


def vendored_cli(node_root: str | None = None) -> list[str] | None:
    """随包的 @playwright/cli；没有就返回 None。"""
    node_root = node_root or os.environ.get("AATPY_NODE") or ""
    if not node_root:
        return None
    js = Path(node_root) / "@playwright" / "cli" / "playwright-cli.js"
    return ["node", str(js)] if js.is_file() else None


_SCRIPT_INTERPRETERS = frozenset({"node", "node.exe", "python", "python.exe",
                                  "bash", "sh", "zsh", "cmd", "cmd.exe"})


def _is_script_interpreter(arg: str) -> bool:
    base = Path(str(arg)).name.lower()
    if base in _SCRIPT_INTERPRETERS:
        return True
    stem = base[:-4] if base.endswith(".exe") else base
    return stem == "python" or stem.startswith("python3") or stem.startswith("python.")


def _has_session_flag(args: list[str]) -> bool:
    """配置命令里是否已经显式带了会话参数（`-s=…` / `-s …` / `--session=…` / `--session …`）。"""
    return any(arg in ("-s", "--session") or arg.startswith("-s=") or arg.startswith("--session=")
               for arg in args)


def _with_session(argv: list[str], session: str | None) -> list[str]:
    """把 `-s=<name>` 插到子命令之前（node/npx/python 脚本等识别脚本位置）。

    若配置命令已显式含 `-s=`/`-s`/`--session`，以配置为准、不再注入（避免重复的 `-s`；
    `browser.cli` 里硬编码 `-s=` 会让并行 worker 共用该会话，隔离请用 `--session`/
    `browser.cliSession`）。
    """
    argv = list(argv)
    if not session or not argv:
        return argv
    first = Path(str(argv[0])).name.lower()
    if len(argv) >= 3 and first in ("npx", "npx.cmd") and argv[1] == "-y":
        head = 3
    elif len(argv) >= 2 and _is_script_interpreter(argv[0]):
        head = 2
    else:
        head = 1
    if _has_session_flag(argv[head:]):
        return argv
    flag = f"-s={session}"
    return argv[:head] + [flag] + argv[head:]


def resolve_command(configured: str | None = None, node_root: str | None = None,
                    session: str | None = None) -> list[str]:
    """解析 CLI 命令；`session` 会作为 `-s=<name>` 插到子命令之前（已有 `-s`/`--session` 不重复注入）。"""
    # On Windows `shlex.split(..., posix=True)` treats the backslashes in a path
    # like C:\Users\... as quote escapes and strips them, so every configured
    # CLI path becomes unusable. Keep Windows path separators intact.
    raw = configured or DEFAULT_CLI
    argv = vendored_cli(node_root) or (
        [part.strip('"') for part in shlex.split(raw, posix=False)]
        if os.name == "nt" else shlex.split(raw)
    )
    return _with_session(argv, session)


class CliError(Exception):
    pass


class CliDriver:
    def __init__(self, command: str | list[str] | None = None, timeout: int = 120,
                 node_root: str | None = None, session: str | None = None,
                 cwd: str | Path | None = None):
        self.argv = (_with_session(list(command), session) if isinstance(command, list)
                     else resolve_command(command, node_root, session))
        self.timeout = timeout
        # 真实 @playwright/cli 以进程 cwd 作为项目根查找 `.playwright/cli.config.json`、
        # 派生 daemon workspace hash / 会话身份；传项目 root，`--cwd` 与真实 CLI 行为对齐。
        self.cwd = str(cwd) if cwd is not None else None

    def _run(self, *args: str, timeout: int | None = None) -> str:
        argv = list(self.argv) + list(args)
        cmd: list[str] | str = argv
        if os.name == "nt" and _is_batch_command(argv[0]):
            cmd = _windows_batch_cmdline(argv)
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=timeout or self.timeout, cwd=self.cwd)
        except FileNotFoundError as e:
            if _cli_arg_too_long(e):
                raise env("CLI 调用参数过长（超过 Windows 命令行长度上限）", code="env.cli-too-long",
                          fix="run-code 的大段 JS 会自动改走 --filename；仍报这个错请附 .aat/logs/ 日志提 issue")
            raise env(f"找不到 CLI 命令：{argv[0]}", code="env.cli-missing",
                      fix="确认装了 Node（或随包 node/ 目录完整），也可在 .aat/config.json 写 browser.cli")
        except OSError as e:
            if _cli_arg_too_long(e):
                raise env("CLI 调用参数过长（超过 Windows 命令行长度上限）", code="env.cli-too-long",
                          fix="run-code 的大段 JS 会自动改走 --filename；仍报这个错请附 .aat/logs/ 日志提 issue")
            raise
        except subprocess.TimeoutExpired:
            # 安全摘要：只报子命令名。不要把 args 拼进消息——run-code 的 args[1] 是整段
            # JS（可能含 fill 值 / auth-state 内容），open/goto 的 args[1] 可能是带凭据的 URL。
            cmd_name = str(args[0]) if args else "?"
            raise env(f"CLI 超时（>{timeout or self.timeout}s）：{cmd_name}（参数已省略）",
                      code="env.cli-timeout", fix="调大 .aat/config.json 的 browser.timeout")
        if proc.returncode != 0:
            raise CliError((proc.stderr or proc.stdout).strip()[:500])
        return proc.stdout

    def open(self, url: str, headed: bool = False) -> None:
        self._run(*(("open", url, "--headed") if headed else ("open", url)))
        self.dismiss_dialog()

    def dismiss_dialog(self) -> bool:
        """关掉页面弹窗（"系统有新版本可用"这类 alert 会挡住后续点击）。

        自动兜底路径用（吞异常，返回是否成功发出 dialog-dismiss）；显式处理弹窗走
        `dialog(mode)`，失败必须抛错。
        """
        try:
            self._run("dialog-dismiss", timeout=15)
        except Exception:
            return False
        return True

    def dialog(self, mode: str) -> bool:
        """显式处理页面弹窗：`dismiss` → `dialog-dismiss`，`accept` → `dialog-accept`。

        与 `open()` 里自动 dismiss 的区别：这里失败必须抛 `CliError`（不吞），
        让命令层记 `browser.action(ok:false)` 并按 `env.do-failed` 报告。
        v0.9.18：没有弹窗（requires an open dialog / no dialog is open）→ 返回 False（不抛）。
        """
        command = {"dismiss": "dialog-dismiss", "accept": "dialog-accept"}.get(mode)
        if not command:
            raise ValueError(f"未知的 dialog 模式：{mode}（只支持 dismiss / accept）")
        try:
            self._run(command, timeout=30)
        except CliError as e:
            if dialog_absent(e):
                return False
            raise
        return True

    def _retry_after_dialog(self, call, *, retries: int = DIALOG_RETRY_ATTEMPTS,
                            delay: float = DIALOG_RETRY_DELAY):
        """被弹窗挡住 → dismiss 后重试（默认最多 3 次，间隔 0.3s）。

        只对 `dialog_blocked` 生效：普通错误立即原样上抛；重试用尽仍被挡 →
        上抛最后一次的原始错误。
        """
        for attempt in range(retries + 1):
            try:
                return call()
            except CliError as e:
                if not dialog_blocked(e) or attempt >= retries:
                    raise
                self.dismiss_dialog()
                if delay > 0:
                    time.sleep(delay)

    def _run_dialog_safe(self, *args: str, timeout: int | None = None) -> str:
        return self._retry_after_dialog(lambda: self._run(*args, timeout=timeout))

    def run_code(self, js: str, timeout: int | None = None, *, dialog_retry: bool = False):
        """跑一段 `async page => {...}`，返回它的返回值（CLI 会打印成 JSON 字符串）。

        超长 JS（> RUN_CODE_ARGV_MAX）走临时文件 + `run-code --filename=`，避开 Windows
        命令行 ~32K 上限（0.9.6 实测：72 KB auth-state 注入 → WinError 206 → 误报缺 node）。
        dialog_retry=True 时被弹窗挡会自动 dismiss 并重试（默认最多 3 次；默认 False：
        不改 `do` 的显式 dialog 语义）。
        """
        def once():
            # Windows .cmd wrappers go through cmd.exe, which splits arguments on
            # & | < > and mangles JS snippets. Always use the --filename form there.
            if os.name == "nt" or len(js) > RUN_CODE_ARGV_MAX:
                return self._run_code_from_file(js, timeout=timeout)
            return _parse_run_code_output(self._run("run-code", js, timeout=timeout))
        if dialog_retry:
            return self._retry_after_dialog(once)
        return once()

    def _run_code_from_file(self, js: str, timeout: int | None = None):
        fd, name = tempfile.mkstemp(prefix="aatpy-runcode-", suffix=".js")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(js)
            out = self._run("run-code", f"--filename={name}", timeout=timeout)
        finally:
            try:
                os.unlink(name)
            except OSError:
                pass
        return _parse_run_code_output(out)

    def current_url(self, timeout: int = 15) -> str | None:
        """当前页 URL；会话没有打开的页（CLI 报 `is not open`）→ None；其它错误原样抛。"""
        try:
            value = self.run_code("async page => await page.url()", timeout=timeout, dialog_retry=True)
        except Exception as e:
            if "is not open" in str(e).lower():
                return None
            raise
        if value is None:
            return None
        return str(value)

    def is_open(self, timeout: int = 15) -> bool:
        """会话里是否已经有一个打开的页面。"""
        return self.current_url(timeout=timeout) is not None

    def navigate(self, url: str, headed: bool = False) -> bool:
        """会话已开 → 在当前页 `goto`（保留 sessionStorage）并返回 False；未开 → `open` 返回 True。"""
        if self.is_open():
            self._run_dialog_safe("goto", url)
            self.dismiss_dialog()
            return False
        self.open(url, headed=headed)
        return True

    def add_init_script(self, script: str) -> None:
        """注册页面脚本执行前的初始化脚本（Context 级 → 所有 frame）；只注册一份组合脚本。"""
        js = ("async page => { await page.context().addInitScript({ content: "
              + json.dumps(script, ensure_ascii=False) + " }); return true; }")
        self.run_code(js, dialog_retry=True)

    def goto(self, url: str) -> None:
        """在当前会话页面 goto（与 navigate 的 goto 行为相同：被弹窗挡则 dismiss 后重试一次）。"""
        self._run_dialog_safe("goto", url)
        self.dismiss_dialog()

    def apply_storage_state(self, state_path: Path, url: str) -> None:
        """把登录态注入当前会话（比 Playwright 的 storageState 多支持 sessionStorage）。

        为什么不能只用 CLI 的 `state-load`：
          1) 它在已打开的会话上会挂到超时（实测 120s 无返回）
          2) Playwright 的 storageState **不含 sessionStorage**；这个业务系统的 token
             很可能就在 sessionStorage（保存下来的 localStorage 只有 userInfo/vmp_version）

        做法：先确认会话是否已开（已开复用当前页，未开先 open）→ addCookies +
        addInitScript（在每个页面脚本执行前恢复 localStorage/sessionStorage）→ goto。
        addInitScript 是 Playwright 官方推荐的 sessionStorage 恢复方式。
        """
        state = json.loads(Path(state_path).read_text(encoding="utf-8"))
        secrets = auth_state_secrets(state)
        cookies = state.get("cookies") or []
        origins = state.get("origins") or []

        # 每步记下步骤名：失败时能保留诊断（哪一步失败），但**绝不回显**带
        # auth-state 内容的 run-code JS / CLI 原文（R4）。open/goto 只脱 URL 凭据。
        step = "open"
        try:
            if not self.is_open():
                self.open(url)                       # 先打开目标页（open 后自动 dismiss 一次）
            step = "addCookies"
            if cookies:
                js = ("async page => { const st = " + json.dumps(cookies, ensure_ascii=False) +
                      "; await page.context().addCookies(st); return st.length; }")
                self.run_code(js, dialog_retry=True)

            step = "addInitScript"
            stores = [{"origin": o.get("origin", ""),
                       "localStorage": o.get("localStorage") or [],
                       "sessionStorage": o.get("sessionStorage") or []}
                      for o in origins]
            if stores:
                js = ("async page => { const stores = " + json.dumps(stores, ensure_ascii=False) + ";"
                      " await page.context().addInitScript((all) => {"
                      "   for (const s of all) {"
                      "     if (!location.origin.startsWith(s.origin)) continue;"
                      "     for (const i of s.localStorage) localStorage.setItem(i.name, i.value);"
                      "     for (const i of s.sessionStorage) sessionStorage.setItem(i.name, i.value);"
                      "   }"
                      " }, stores); return stores.length; }")
                self.run_code(js, dialog_retry=True)
            step = "goto"
            self._run_dialog_safe("goto", url)       # 带上登录态重新进入（被弹窗挡 → dismiss + 重试）
            self.dismiss_dialog()
            # hash-route SPA 的「同 URL goto」可能只是同文档导航（不重新加载文档），
            # addInitScript 不会执行 → 登录态没恢复、采到登录页。显式 reload 一次强制
            # 新文档走 init script；失败仍按 goto 步骤清洗（不含 auth-state 值）。
            self.run_code("async page => { await page.reload(); return true; }",
                          dialog_retry=True)
            self.dismiss_dialog()
        except AatError as e:
            if step in ("addCookies", "addInitScript"):
                raise AatError(e.code, f"auth-state 注入失败（{step} 步骤）：{e.message}",
                               e.fix, e.detail) from None
            raise
        except CliError as e:
            if step in ("addCookies", "addInitScript"):
                # CLI 报错文本可能回显 run-code 的 JS（含 cookie / localStorage /
                # sessionStorage 值）：一个字都不回显，只给步骤摘要；错误码仍是 env.cli-failed。
                raise CliError(
                    f"auth-state 注入失败（{step} 步骤）：CLI 报错，"
                    "原文已隐去以避免泄露 auth-state 内容"
                ) from None
            raise CliError(scrub_text(str(e), secrets)) from None

    def save_state(self, path: Path) -> None:
        """保存登录态：Playwright storageState（cookies + localStorage）+ sessionStorage。

        Playwright 的 storageState 不含 sessionStorage，所以额外 dump 一份并合并进去。
        没有 sessionStorage 时文件与原生格式完全一致，旧代码不受影响。
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        self._run("state-save", str(path), timeout=120)
        try:
            # run-code 的 JS 跑在 CLI 的 Node vm 里，只暴露 `page`，没有
            # `location` / `sessionStorage`；必须用 page.evaluate 进页面上下文读，
            # 否则会抛 ReferenceError 被下面的 catch 吞掉 → 永远返回 {}。
            extra = self.run_code(
                "async page => await page.evaluate(() => { const out = {};"
                " try { out.origin = location.origin;"
                " out.session = Object.entries(sessionStorage).map(([name, value]) => ({name, value})); }"
                " catch { } return out; })")
        except Exception:
            return
        if not isinstance(extra, dict) or not extra.get("session"):
            return
        state = json.loads(Path(path).read_text(encoding="utf-8"))
        for origin in state.setdefault("origins", []):
            if origin.get("origin") == extra.get("origin"):
                origin["sessionStorage"] = extra["session"]
                break
        else:
            state["origins"].append({"origin": extra.get("origin", ""), "localStorage": [],
                                     "sessionStorage": extra["session"]})
        Path(path).write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def element_screenshot(self, selector: str, path: Path) -> bool:
        """截取单个元素（验证码图片）；选择器无效返回 False。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        js = ("async page => { const el = page.locator(" + json.dumps(selector) + ").first();"
              " if (await el.count() === 0) return false;"
              " await el.screenshot({ path: " + json.dumps(str(path)) + " }); return true; }")
        try:
            return bool(self.run_code(js))
        except Exception:
            return False

    def screenshot(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._run("screenshot", f"--filename={path}")

    def close(self) -> None:
        try:
            self._run("close", timeout=30)
        except Exception:
            pass
