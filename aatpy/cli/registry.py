"""命令注册表：实现的命令 + 懒加载。"""
from importlib import import_module

COMMANDS = {
    "version": "aatpy.cli.commands.version",
    "doctor": "aatpy.cli.commands.doctor",
    "plan": "aatpy.cli.commands.plan",
}

def load(name: str):
    if name not in COMMANDS:
        raise KeyError(name)
    return import_module(COMMANDS[name])

def implemented():
    return sorted(COMMANDS)
