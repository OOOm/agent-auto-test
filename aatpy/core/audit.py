"""审计日志：只追加的 JSONL，一次命令一个 run-id。

与 Node 版 `agent-auto-test/src/core/audit.mjs` 同形状（见 docs/04-AUDIT-LOG.md）：

  1. 每条事件带 runId + seq（从 1 连续），缺号即"有事件没落盘"，视为损坏
  2. 凭据始终脱敏（URL userinfo、password/token 等字段），不依赖 redact 开关；
     其余内容默认原样（DECISION-003，测试环境），只有显式 redact 时才整体裁剪
  3. 无论是否 redact，单条字符串超过 2KB 都截断，防一次事件把日志撑爆

日志落到 `<root>/.aat/logs/<runId>.jsonl`；`--no-log` 时不创建 logger（由 cli 决定）。
"""
import json
import os
import platform
import random
import re
import sys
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
        self.run_id = create_run_id()
        self.file = logs_dir(self.root) / f"{self.run_id}.jsonl"
        self._seq = 0
        self.file.parent.mkdir(parents=True, exist_ok=True)

    @property
    def seq(self) -> int:
        return self._seq

    def _write(self, event: str, data: dict | None = None) -> dict:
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


def _fingerprint() -> dict:
    return {
        "python": platform.python_version(),
        "platform": f"{sys.platform}-{platform.machine()}",
        "runner": "pytest",
    }


SENSITIVE_FLAGS = ("password", "passwd", "pwd", "token", "secret", "captcha")


def redact_argv(argv) -> list:
    """把 `--password x` 这类参数的值打码；日志不能留明文凭据。"""
    out, mask_next = [], False
    for item in argv or []:
        s = str(item)
        if mask_next:
            out.append("***")
            mask_next = False
            continue
        if s.startswith("-"):
            name = s.lstrip("-").split("=", 1)[0].lower()
            if any(k in name for k in SENSITIVE_FLAGS):
                if "=" in s:
                    out.append(s.split("=", 1)[0] + "=***")
                else:
                    out.append(s)
                    mask_next = True
                continue
        out.append(item)
    return out


def create_logger(root, command: str, argv=None, redact: bool = False) -> Logger:
    """建 logger 并落第一条 command.start（与 Node 版字段对齐）。"""
    logger = Logger(root, command, argv, redact_payload=redact)
    logger.event("command.start", {
        "cmd": command,
        "argv": redact_argv(argv),
        "cwd": str(Path(root).resolve()),
        "actor": os.environ.get("AAT_ACTOR", "agent"),
        "redacted": bool(redact),
        "fingerprint": _fingerprint(),
    })
    return logger
