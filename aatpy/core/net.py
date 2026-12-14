"""目标站点连通性检查。

只判"服务器有没有响应"：401/403/500 都算可达（站点在跑，只是要登录或本身报错），
只有连不上（DNS/拒绝连接/超时）才算不可达。
"""
import socket
import urllib.error
import urllib.request

from aatpy.core.redact import scrub_text, url_secrets


def reachable(url: str, timeout: float = 5.0) -> tuple[bool, str]:
    if not url:
        return False, "没有配置 baseUrl"
    # R7：urllib 的异常文本可能只回显无 scheme 的凭据片段（如
    # `InvalidURL: nonnumeric port: 'secret@fake.example'`）——先把 URL 里的
    # userinfo / 凭据 query / fragment 值收集起来，返回 why 前统一清洗。
    secrets = url_secrets(url)
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "aatpy-reachability"})
    # 直连：内网/UAT 地址不该经过系统代理，否则探测结果会被代理的 502/503 顶掉
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            return True, f"HTTP {resp.status}"
    except urllib.error.HTTPError as e:
        return True, f"HTTP {e.code}"          # 有响应就算可达
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, ConnectionRefusedError):
            return False, "连接被拒绝（服务没起？）"
        if isinstance(reason, socket.timeout):
            return False, f"超时（>{timeout}s）"
        return False, scrub_text(str(reason), secrets)[:120]
    except Exception as e:
        return False, scrub_text(f"{type(e).__name__}: {e}", secrets)[:120]
