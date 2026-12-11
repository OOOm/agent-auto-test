"""错误与退出码。契约见 docs/02：0 成功 / 1 内容不达标 / 2 用法 / 3 环境 / 4 需人工。"""

EXIT = {"OK": 0, "CONTENT": 1, "USAGE": 2, "ENV": 3, "HUMAN": 4}


class AatError(Exception):
    def __init__(self, code: str, message: str, fix: str = "", detail=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.fix = fix
        self.detail = detail

    @property
    def exit_code(self) -> int:
        prefix = self.code.split(".")[0]
        return {"content": EXIT["CONTENT"], "usage": EXIT["USAGE"], "env": EXIT["ENV"],
                "human": EXIT["HUMAN"], "internal": EXIT["CONTENT"]}.get(prefix, EXIT["CONTENT"])


def content(message, code="content.generic", fix="", detail=None):
    return AatError(code, message, fix, detail)


def usage(message, code="usage.generic", fix="", detail=None):
    return AatError(code, message, fix, detail)


def env(message, code="env.generic", fix="", detail=None):
    return AatError(code, message, fix, detail)
