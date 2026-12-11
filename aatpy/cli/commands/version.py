"""version —— 打印版本与已实现命令。"""
from aatpy import __version__
from aatpy.cli.registry import implemented

meta = {"name": "version", "summary": "打印版本与已实现命令", "usage": "aatpy version [--json]"}

def run(ctx):
    return {"data": {"version": __version__, "implemented": implemented()}, "exitCode": 0}

def render(d):
    return f"aatpy {d['version']}\n已实现：{', '.join(d['implemented'])}"
