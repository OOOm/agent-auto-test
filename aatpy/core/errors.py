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


class UnsupportedAssert(ValueError):
    """plan 已通过 lint、但当前执行器/生成器不支持的断言或取值。

    带上 fix，命令层把它映射成 content.assert-unsupported（而不是 internal.unexpected）。
    """

    def __init__(self, message: str, fix: str = ""):
        super().__init__(message)
        self.fix = fix


def content(message, code="content.generic", fix="", detail=None):
    return AatError(code, message, fix, detail)


def usage(message, code="usage.generic", fix="", detail=None):
    return AatError(code, message, fix, detail)


def env(message, code="env.generic", fix="", detail=None):
    return AatError(code, message, fix, detail)
