"""演示站点：只用标准库起一个静态服务器（替代原来的 Node server.mjs）。"""
import argparse
import http.server
import os
import socketserver

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "app")


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def log_message(self, fmt, *a):   # 静音
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("DEMO_PORT", 4173)))
    args = ap.parse_args()
    with socketserver.TCPServer(("127.0.0.1", args.port), Handler) as httpd:
        print(f"演示站点：http://127.0.0.1:{args.port}/index.html")
        httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
