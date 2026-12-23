"""登录态过期时间（auth-state 里的 JWT exp）的纯函数。

v0.9.18 / #184（P0-4）：只读、只在内存用；不 import 网络/浏览器，不写任何 token/原值。
数据来源：auth-state JSON 的 cookies[].value 与 origins[].{localStorage,sessionStorage}[].value。
"""
import base64
import json
import math
import re
import time
from datetime import datetime, timezone
from pathlib import Path

# 只做形状匹配（3 段 base64url）；取不到可解 JSON 就当作没有。
JWT_RE = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_JWT_FULL = re.compile(r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")

EXPIRY_WARN_HOURS = 24


def _is_number(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def jwt_exp(value: str) -> int | None:
    """JWT（3 段 base64url）payload 的 exp → epoch 秒；解不出/非数字 → None。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not _JWT_FULL.match(text):
        return None
    parts = text.split(".")
    if len(parts) != 3:
        return None
    payload = parts[1]
    try:
        padded = payload + "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    exp = data.get("exp")
    if not _is_number(exp):
        return None
    return int(exp)


def _exps_in_json(node, depth: int) -> list[int]:
    if depth > 4:
        return []
    out: list[int] = []
    if isinstance(node, dict):
        for value in node.values():
            out += _exps_in_json(value, depth)
    elif isinstance(node, list):
        for value in node:
            out += _exps_in_json(value, depth)
    elif isinstance(node, str):
        exp = jwt_exp(node)
        if exp is not None:
            out.append(exp)
        try:
            inner = json.loads(node)
        except Exception:
            inner = None
        if isinstance(inner, (dict, list)):
            out += _exps_in_json(inner, depth + 1)
        for match in JWT_RE.finditer(node):
            exp = jwt_exp(match.group(0))
            if exp is not None:
                out.append(exp)
    return out


def _exps_in_value(value) -> list[int]:
    """一个存储值里的所有 JWT exp：本身是 JWT / JSON 字符串递归 / 文本里 findall。"""
    if not isinstance(value, str):
        return []
    exp = jwt_exp(value)
    if exp is not None:
        return [exp]
    out: list[int] = []
    parsed = None
    stripped = value.strip()
    if stripped[:1] in ("{", "["):
        try:
            parsed = json.loads(stripped)
        except Exception:
            parsed = None
    if isinstance(parsed, (dict, list)):
        out += _exps_in_json(parsed, 1)
    for match in JWT_RE.finditer(value):
        exp = jwt_exp(match.group(0))
        if exp is not None:
            out.append(exp)
    return out


def document_exp(doc: dict) -> int | None:
    """auth-state 文档里所有 JWT exp 的最早值（epoch 秒）；没有 → None。"""
    if not isinstance(doc, dict):
        return None
    exps: list[int] = []
    for cookie in doc.get("cookies") or []:
        if isinstance(cookie, dict):
            exps += _exps_in_value(cookie.get("value"))
    for origin in doc.get("origins") or []:
        if not isinstance(origin, dict):
            continue
        for store in ("localStorage", "sessionStorage"):
            for item in origin.get(store) or []:
                if isinstance(item, dict):
                    exps += _exps_in_value(item.get("value"))
    return min(exps) if exps else None


def expiry_iso(epoch: int) -> str:
    return datetime.fromtimestamp(int(epoch), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def expiry_from_file(path: Path) -> int | None:
    """容错读文件：缺/坏/无 exp → None；永不抛。"""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return None
    return document_exp(data)


def warning_for(epoch, now=None) -> dict | None:
    """过期 → auth-state-expired；24h 内 → auth-state-expiring；否则 None。"""
    if not _is_number(epoch):
        return None
    if isinstance(now, datetime):
        now = now.timestamp()
    if now is None:
        now = time.time()
    epoch = int(epoch)
    iso = expiry_iso(epoch)
    if epoch <= now:
        return {"code": "auth-state-expired", "expiresAt": iso,
                "message": f"登录态已过期（expiresAt={iso}）；页面可能是空壳或跳登录页，"
                           "请重新 aatpy login（或更新 auth-state）"}
    if epoch <= now + EXPIRY_WARN_HOURS * 3600:
        return {"code": "auth-state-expiring", "expiresAt": iso,
                "message": f"登录态将在 24 小时内过期（expiresAt={iso}）；建议重新登录"}
    return None


def parse_iso(text) -> datetime | None:
    """读 login/state.json 的 expiresAt（尾部 Z → +00:00，兼容 Python 3.10）。"""
    if not isinstance(text, str) or not text.strip():
        return None
    value = text.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(value)
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt
