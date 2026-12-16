"""命令注册表：实现的命令 + 懒加载。"""
from importlib import import_module

COMMANDS = {
    "version": "aatpy.cli.commands.version",
    "doctor": "aatpy.cli.commands.doctor",
    "ingest": "aatpy.cli.commands.ingest",
    "gen": "aatpy.cli.commands.gen",
    "verify": "aatpy.cli.commands.verify",
    "run": "aatpy.cli.commands.run",
    "triage": "aatpy.cli.commands.triage",
    "decide": "aatpy.cli.commands.decide",
    "do": "aatpy.cli.commands.do",
    "login": "aatpy.cli.commands.login",
    "smoke": "aatpy.cli.commands.smoke",
    "report": "aatpy.cli.commands.report",
    "status": "aatpy.cli.commands.status",
    "pipeline": "aatpy.cli.commands.pipeline",
    "install": "aatpy.cli.commands.install",

    "init": "aatpy.cli.commands.init",

    "session": "aatpy.cli.commands.session",

    "replay": "aatpy.cli.commands.replay",

    "log": "aatpy.cli.commands.log",

    "recon": "aatpy.cli.commands.recon",

    "plan": "aatpy.cli.commands.plan",

    "assets": "aatpy.cli.commands.assets",
}

def load(name: str):
    if name not in COMMANDS:
        raise KeyError(name)
    return import_module(COMMANDS[name])

def implemented():
    return sorted(COMMANDS)
