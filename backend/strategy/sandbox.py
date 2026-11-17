"""
Runs user-uploaded Python strategies in an isolated subprocess.

Defence in depth:
  1. Static AST validation (import whitelist, no dunder/private attributes, no file/OS/eval APIs).
  2. Separate `python -I` process with a stripped environment and a temp working directory.
  3. Restricted builtins + guarded __import__ inside the child.
  4. Resource limits on Linux (CPU, memory, no file writes, few file descriptors) and a wall-clock timeout.

The user's script must define:   def generate_signals(df) -> ...
  df has columns: open, high, low, close, volume (DatetimeIndex, oldest first).
  Return either
    - a Series/list of positions per bar: 1 = long, -1 = short, 0 = flat, or
    - a DataFrame/dict with boolean columns 'entry' and 'exit' (optionally 'short_entry', 'short_exit').
"""
import ast
import json
import os
import subprocess
import sys
import tempfile
from typing import Any, Dict

import pandas as pd

MAX_CODE_CHARS = 20_000
TIMEOUT_SECONDS = 20
ALLOWED_IMPORTS = {"math", "statistics", "numpy", "pandas", "itertools", "functools", "collections", "datetime"}
FORBIDDEN_NAMES = {
    "eval", "exec", "compile", "open", "__import__", "globals", "locals", "vars", "getattr", "setattr",
    "delattr", "input", "breakpoint", "exit", "quit", "help", "memoryview", "__builtins__", "classmethod",
    "staticmethod", "super", "object", "type",
}
FORBIDDEN_ATTRS = {
    "eval", "query", "load", "loads", "save", "savez", "savetxt", "loadtxt", "fromfile", "tofile", "memmap",
    "ctypeslib", "ctypes", "lib", "os", "sys", "system", "popen", "subprocess", "f2py", "distutils", "testing",
    "pipe", "style", "plot", "io", "DataSource", "genfromtxt", "recfromcsv", "fromregex", "frombuffer",
    "pickle", "shelve", "builtins",
}
ALLOWED_TO_ATTRS = {"to_numpy", "to_list", "to_frame", "to_dict", "tolist", "to_series", "to_period", "to_timestamp"}

RUNNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sandbox_runner.py")


class StrategyCodeError(ValueError):
    pass


def validate_code(code: str) -> None:
    if not code or not code.strip():
        raise StrategyCodeError("The script is empty.")
    if len(code) > MAX_CODE_CHARS:
        raise StrategyCodeError(f"Script is too long (max {MAX_CODE_CHARS:,} characters).")
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise StrategyCodeError(f"Syntax error on line {e.lineno}: {e.msg}")

    has_entry = False
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for n in names:
                if n.split(".")[0] not in ALLOWED_IMPORTS:
                    raise StrategyCodeError(f"Import of '{n}' is not allowed. Allowed: {', '.join(sorted(ALLOWED_IMPORTS))}.")
                if "." in n:
                    raise StrategyCodeError(f"Sub-module imports like '{n}' are not allowed; import the top-level package.")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            raise StrategyCodeError(f"'{node.id}' is not allowed in strategy scripts (line {node.lineno}).")
        elif isinstance(node, ast.Attribute):
            attr = node.attr
            if attr.startswith("_"):
                raise StrategyCodeError(f"Private/dunder attribute '{attr}' is not allowed (line {node.lineno}).")
            if attr in FORBIDDEN_ATTRS or attr.startswith("read_") or (attr.startswith("to_") and attr not in ALLOWED_TO_ATTRS):
                raise StrategyCodeError(f"'.{attr}' is not allowed in strategy scripts (line {node.lineno}).")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            raise StrategyCodeError("global/nonlocal statements are not allowed.")
        elif isinstance(node, ast.FunctionDef) and node.name == "generate_signals":
            has_entry = True
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and "__" in node.value:
            raise StrategyCodeError("Strings containing '__' are not allowed.")
    if not has_entry:
        raise StrategyCodeError("Your script must define a function: def generate_signals(df):")


def run_python_strategy(code: str, df: pd.DataFrame) -> Dict[str, Any]:
    """Returns {'position': [...]} or {'entry': [...], 'exit': [...], ...} aligned to df rows."""
    validate_code(code)
    payload = {
        "code": code,
        "index": [ts.isoformat() for ts in df.index],
        "columns": {c: [None if pd.isna(v) else float(v) for v in df[c].tolist()] for c in ("open", "high", "low", "close", "volume")},
    }
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONHASHSEED": "0", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    if os.name == "nt":  # Windows needs these to start Python at all
        for k in ("SYSTEMROOT", "TEMP", "TMP"):
            if os.environ.get(k):
                env[k] = os.environ[k]
    with tempfile.TemporaryDirectory() as workdir:
        try:
            proc = subprocess.run(
                [sys.executable, "-I", RUNNER],
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                timeout=TIMEOUT_SECONDS,
                cwd=workdir,
                env=env,
            )
        except subprocess.TimeoutExpired:
            raise StrategyCodeError(f"Your script took longer than {TIMEOUT_SECONDS}s and was stopped. Avoid slow Python loops; use vectorised pandas.")
    out = (proc.stdout or "").strip().splitlines()
    last = out[-1] if out else ""
    try:
        result = json.loads(last)
    except Exception:
        err = (proc.stderr or "").strip().splitlines()
        raise StrategyCodeError("Script crashed: " + (err[-1] if err else "no output"))
    if result.get("error"):
        raise StrategyCodeError(result["error"])
    return result


TEMPLATE = '''import numpy as np
import pandas as pd

def generate_signals(df):
    """
    df: DataFrame with columns open, high, low, close, volume (oldest bar first).
    Built-in helpers are available as `ta`, e.g. ta.ema(df.close, 20), ta.rsi(df.close, 14),
    ta.atr(df.high, df.low, df.close, 14), ta.crossover(a, b), ta.supertrend(df.high, df.low, df.close).

    Return ONE of:
      * a Series of target positions per bar: 1 = long, -1 = short, 0 = flat
      * a DataFrame with boolean columns 'entry' and 'exit' (+ optional 'short_entry', 'short_exit')
    Signals are acted on at the NEXT bar's open, so there is no look-ahead.
    """
    fast = ta.ema(df.close, 20)
    slow = ta.ema(df.close, 50)
    trend_up = fast > slow
    momentum_ok = ta.rsi(df.close, 14) < 70

    position = pd.Series(0, index=df.index)
    position[trend_up & momentum_ok] = 1
    return position
'''
