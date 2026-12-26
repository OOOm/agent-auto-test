"""审计日志：只追加的 JSONL，一次命令一个 run-id。

与 Node 版 `agent-auto-test/src/core/audit.mjs` 同形状（见 docs/archive/04-AUDIT-LOG.md）：

  1. 每条事件带 runId + seq（从 1 连续），缺号即"有事件没落盘"，视为损坏
  2. 凭据始终脱敏（URL userinfo、password/token 等字段），不依赖 redact 开关；
     其余内容默认原样（DECISION-003，测试环境），只有显式 redact 时才整体裁剪
  3. 无论是否 redact，单条字符串超过 2KB 都截断，防一次事件把日志撑爆

日志落到 `<root>/.aat/logs/<runId>.jsonl`；`--no-log` 时不创建 logger（由 cli 决定）。

事件共 6 类（`EVENTS` 是代码事实源，docs/02 与 docs/04 由漂移检查对账）：
`command.start` / `command.end` / `file.write` / `browser.session` / `browser.action` /
`human.intervention`。浏览器动作与人工介入统一走 `BrowserAudit`，不再另起证据日志。
"""
import json
import os
import platform
import random
import re
import sys
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from aatpy.core.paths import logs_dir
from aatpy.core.redact import redact_record

REDACT_KEY = re.compile(r"token|password|passwd|secret|authorization|cookie|session", re.I)
MAX_STR = 2048


def create_run_id(now: datetime | None = None) -> str:
    """`YYYYMMDD-HHMMSS-xxxx`，与 Node 版同格式。"""
    now = now or datetime.now()
    stamp = now.strftime("%Y%m%d-%H%M%S")
    suffix = "".join(random.choices("0123456789abcdef", k=4))
    return f"{stamp}-{suffix}"


def sha256(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def truncate(value):
    """单条字符串最多 2KB，超出留前缀；数组/对象递归处理。"""
    if isinstance(value, str) and len(value) > MAX_STR:
        return f"{value[:MAX_STR]}…[+{len(value) - MAX_STR} chars]"
    if isinstance(value, (list, tuple)):
        return [truncate(v) for v in value]
    if isinstance(value, dict):
        return {k: truncate(v) for k, v in value.items()}
    return value


def redact(value, key: str = ""):
    """可选的裁剪：key 命中凭据黑名单整体替换；URL 只留 origin + path。

    URL 的 origin 与 Node 版 `new URL().origin` 对齐：只留 `scheme://host[:port]`，
    **丢掉 userinfo**（否则 `https://u:p@h/x` 会把 `u:p@` 写进日志）。
    解析不了（如 `http://[::1/x`）整体记 `***`，不猜。
    """
    if value is None:
        return value
    if key and REDACT_KEY.search(key):
        return "***"
    if isinstance(value, str):
        if re.match(r"^https?://", value, re.I):
            try:
                parts = urlsplit(value)
                # netloc 去掉 userinfo 后就是 host[:port]；IPv6 的方括号原样保留
                host = parts.netloc.rpartition("@")[2]
                if not host:
                    return "***"
                keys = [k for k, _ in parse_qsl(parts.query, keep_blank_values=True)]
                query = f"?{'&'.join(f'{k}=***' for k in keys)}" if keys else ""
                return f"{parts.scheme}://{host}{parts.path}{query}"
            except ValueError:
                return "***"
        return value
    if isinstance(value, (list, tuple)):
        return [redact(v, key) for v in value]
    if isinstance(value, dict):
        return {k: redact(v, k) for k, v in value.items()}
    return value


class Logger:
    """一次命令的审计流：event() 追加一条，end() 收口 command.end。"""

    def __init__(self, root, command: str, argv, redact_payload: bool = False):
        self.root = Path(root)
        self.command = command
        self.argv = list(argv or [])
        self.redact = redact_payload
        self._seq = 0
        # #238 C：并行 recon 的 worker 共用一个 Logger；写序加锁保证 seq 连续且不丢事件。
        self._lock = threading.Lock()
        base = logs_dir(self.root)
        base.mkdir(parents=True, exist_ok=True)
        # 同一秒 + 同 4 位随机会撞（CI 上 660 个测试里真出现过一次）。
        # 日志文件已存在就换一个 runId，绝不复用别人的流。
        for _ in range(100):
            run_id = create_run_id()
            candidate = base / f"{run_id}.jsonl"
            if not candidate.exists():
                self.run_id, self.file = run_id, candidate
                break
        else:
            raise RuntimeError("run id 连续碰撞，换个时钟或清一下 .aat/logs")

    @property
    def seq(self) -> int:
        return self._seq

    def _write(self, event: str, data: dict | None = None) -> dict:
        with self._lock:
            self._seq += 1
            # 先脱敏再截断：凭据始终洗掉；redact 开关只影响"其余内容是否整体裁剪"
            data = redact_record(data or {})
            clean = truncate(redact(data)) if self.redact else truncate(data)
            record = {
                "ts": datetime.now().astimezone().isoformat(timespec="milliseconds"),
                "runId": self.run_id,
                "seq": self._seq,
                "event": event,
                **clean,
            }
            with open(self.file, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            return record

    def event(self, event_type: str, payload: dict | None = None) -> dict:
        return self._write(event_type, payload)

    def end(self, exit_code: int, extra: dict | None = None) -> dict:
        payload = {"cmd": self.command, "exitCode": exit_code}
        payload.update(extra or {})
        return self._write("command.end", payload)


def _fingerprint(runner: str | None = None) -> dict:
    """环境指纹。runner = 本项目的执行器（runner.kind；v0.9.11 前写死 "pytest"）。"""
    return {
        "python": platform.python_version(),
        "platform": f"{sys.platform}-{platform.machine()}",
        "runner": runner or "pytest",
    }


SENSITIVE_FLAGS = ("password", "passwd", "pwd", "token", "secret", "captcha", "only-text")

# 事件总表：代码是唯一事实源（docs/04 的事件表由 tools/check_drift.py 对账）。
EVENTS = ("command.start", "command.end", "file.write",
          "browser.session", "browser.action", "human.intervention")

# 布尔参数：`--password-stdin` 后面不跟值，打码时不能把它后面的参数当密码吃掉。
BOOL_SENSITIVE_FLAGS = frozenset({"password-stdin"})

# 资产路径类参数：argv 里打码（路径可能含绝对 home/含 canary 的临时目录名；002 要求日志/argv 不落）
_PATH_MASK_FLAGS = {"assets": ("to", "from", "into"), "session": ("from-assets", "dir")}

# browser.action 允许的载荷（其余字段丢弃，防止把填充值/页面文本顺手写进日志）。
ACTION_FIELDS = ("target", "evidence", "field", "mode", "opened", "count",
                 "url", "durationMs", "error", "reason",
                 "handled", "dialogType", "dialogMessage")


def redact_argv(argv, command: str | None = None) -> list:
    """把 `--password x` 这类参数的值打码；日志不能留明文凭据。

    另外 `do fill <标签> <值>` 的**值**位置也打码为 `***`（标签保留用于审计）：
    填进页面的内容可能是密码/令牌，与 explore 记录的 `value:"***"` 保持一致。
    """
    out, mask_next = [], False
    for item in argv or []:
        s = str(item)
        if mask_next:
            out.append("***")
            mask_next = False
            continue
        if s.startswith("-"):
            name = s.lstrip("-").split("=", 1)[0].lower()
            if name in _PATH_MASK_FLAGS.get(command or "", ()):
                if "=" in s:
                    out.append(s.split("=", 1)[0] + "=***")
                else:
                    out.append(s)
                    mask_next = True
                continue
            if any(k in name for k in SENSITIVE_FLAGS):
                if "=" in s:
                    out.append(s.split("=", 1)[0] + "=***")
                elif name in BOOL_SENSITIVE_FLAGS:
                    # 布尔 flag：值在 stdin，后面那个参数是别人的，不能打码
                    out.append(s)
                else:
                    out.append(s)
                    mask_next = True
                continue
        out.append(s)
    _mask_do_fill(out, command)
    return out


# `do` 的布尔 flag（其余 `--x` 视为需要值的参数；与 args.BOOL/do 白名单保持同步）
_DO_BOOL_FLAGS = frozenset({"headed", "json", "no-log", "help", "all"})


def _mask_do_fill(items: list[str], command: str | None = None) -> None:
    """原地把 `do fill <标签> <值>` 的值位置打码为 `***`（支持 flag 出现在任意位置）。"""
    is_do = command == "do" or (command is None and bool(items) and items[0] == "do")
    if not is_do:
        return
    positional: list[int] = []
    skip_next = False
    for idx, token in enumerate(items):
        if skip_next:
            skip_next = False
            continue
        if token.startswith("--"):
            name = token[2:].split("=", 1)[0]
            if "=" not in token and name not in _DO_BOOL_FLAGS \
                    and idx + 1 < len(items) and not items[idx + 1].startswith("--"):
                skip_next = True
            continue
        if token.startswith("-") and token != "-":
            continue
        positional.append(idx)
    # positional: [do, fill, 标签, 值...] —— 标签之后的位置全部打码
    if len(positional) >= 4 and items[positional[1]] == "fill":
        for idx in positional[3:]:
            items[idx] = "***"


class BrowserAudit:
    """浏览器动作与人工介入的审计封装（`.aat/logs/<runId>.jsonl` 的唯一写入口）。

    - `log is None`（`--no-log`）时所有方法 no-op，完全不碰 `.aat/logs/`；
    - 事件只记语义动作与字段，**不记**填充值、密码、验证码答案、页面文本、原始 `run-code` JS；
    - `browserSessionId` / `browserSession` 由命令解析后注入，跨命令同名稳定。
    """

    def __init__(self, log, *, browser_session: str | None = None,
                 browser_session_id: str | None = None, driver: str = "cli"):
        self.log = log
        self.browser_session = browser_session
        self.browser_session_id = browser_session_id
        self.driver = driver

    @property
    def run_id(self) -> str | None:
        return getattr(self.log, "run_id", None)

    def _emit(self, event: str, payload: dict):
        if self.log is None:
            return None
        return self.log.event(event, payload)

    def session(self, source: str, *, driver: str | None = None,
                browser_session: str | None = None, browser_session_id: str | None = None):
        """命令开头一条：哪个浏览器会话、驱动是什么、名字从哪来。"""
        return self._emit("browser.session", {
            "driver": driver if driver is not None else self.driver,
            "browserSessionId": browser_session_id if browser_session_id is not None
            else self.browser_session_id,
            "browserSession": browser_session if browser_session is not None
            else self.browser_session,
            "source": source,
        })

    def action(self, action: str, ok: bool = True, **fields):
        """一条语义浏览器动作。只保留受控载荷字段；error 截断到 300 字。"""
        payload = {
            "driver": self.driver,
            "browserSessionId": self.browser_session_id,
            "browserSession": self.browser_session,
            "action": action,
            "ok": bool(ok),
        }
        for key in ACTION_FIELDS:
            if key in fields and fields[key] is not None:
                payload[key] = fields[key]
        if "error" in payload:
            payload["error"] = str(payload["error"])[:300]
        return self._emit("browser.action", payload)

    def human(self, kind: str, phase: str, **fields):
        """一条人工介入：验证码请求/完成/超时，或人工登录完成/超时。不记答案与密码。"""
        payload = {
            "kind": kind,
            "phase": phase,
            "browserSessionId": self.browser_session_id,
            "browserSession": self.browser_session,
        }
        if fields.get("image") is not None:
            payload["image"] = fields["image"]
        return self._emit("human.intervention", payload)


def create_logger(root, command: str, argv=None, redact: bool = False,
                  runner: str | None = None) -> Logger:
    """建 logger 并落第一条 command.start（与 Node 版字段对齐）。

    runner：真实执行器（runner.kind）。不传沿用旧默认 "pytest"（兼容旧调用点）。
    """
    logger = Logger(root, command, argv, redact_payload=redact)
    logger.event("command.start", {
        "cmd": command,
        "argv": redact_argv(argv, command=command),
        "cwd": str(Path(root).resolve()),
        "actor": os.environ.get("AAT_ACTOR", "agent"),
        "redacted": bool(redact),
        "fingerprint": _fingerprint(runner),
    })
    return logger
