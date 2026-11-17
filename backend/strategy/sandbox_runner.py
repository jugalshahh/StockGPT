"""
Child process for user strategies. Reads JSON from stdin, prints one JSON line to stdout.
Never import this from the API process.
"""
import json
import sys


def _limit_resources():
    try:
        import resource  # POSIX only
        resource.setrlimit(resource.RLIMIT_CPU, (15, 15))
        mem = 2 * 1024 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))      # no file writes
    except Exception:
        pass


def main():
    payload = json.loads(sys.stdin.read())
    import builtins
    import math
    import os

    import numpy as np
    import pandas as pd

    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from strategy import indicators as ta

    _limit_resources()

    allowed_modules = {"math": math, "numpy": np, "pandas": pd}
    for name in ("statistics", "itertools", "functools", "collections", "datetime"):
        allowed_modules[name] = __import__(name)

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        root = name.split(".")[0]
        if root not in allowed_modules or level != 0:
            raise ImportError(f"Import of '{name}' is not allowed")
        return allowed_modules[root]

    safe_names = [
        "abs", "all", "any", "bool", "dict", "divmod", "enumerate", "filter", "float", "int", "isinstance",
        "len", "list", "map", "max", "min", "pow", "range", "reversed", "round", "set", "slice", "sorted",
        "str", "sum", "tuple", "zip", "print", "ValueError", "Exception", "ZeroDivisionError", "KeyError",
        "IndexError", "TypeError", "True", "False", "None",
    ]
    safe_builtins = {n: getattr(builtins, n) for n in safe_names if hasattr(builtins, n)}
    safe_builtins["__import__"] = guarded_import

    idx = pd.DatetimeIndex(pd.to_datetime(payload["index"]))
    df = pd.DataFrame(payload["columns"], index=idx).astype(float)

    namespace = {"__builtins__": safe_builtins, "np": np, "pd": pd, "math": math, "ta": ta, "__name__": "strategy"}
    # Silence user prints so stdout stays one clean JSON line
    import io
    real_stdout = sys.stdout
    sys.stdout = io.StringIO()
    try:
        exec(compile(payload["code"], "<strategy>", "exec"), namespace)
        fn = namespace.get("generate_signals")
        if not callable(fn):
            raise ValueError("generate_signals(df) was not defined")
        result = fn(df.copy())
    finally:
        sys.stdout = real_stdout

    n = len(df)

    def to_list(values, kind):
        if isinstance(values, pd.Series):
            values = values.reindex(df.index) if not values.index.equals(df.index) else values
            values = values.to_numpy()
        arr = np.asarray(values)
        if arr.shape[0] != n:
            raise ValueError(f"'{kind}' has {arr.shape[0]} values but the data has {n} bars")
        if kind == "position":
            arr = np.nan_to_num(arr.astype(float), nan=0.0)
            return [int(np.sign(v)) for v in arr]
        return [bool(v) if v == v else False for v in arr]

    if isinstance(result, pd.DataFrame) or isinstance(result, dict):
        cols = result.columns if isinstance(result, pd.DataFrame) else result.keys()
        if "entry" not in cols and "short_entry" not in cols:
            if "position" in cols:
                print(json.dumps({"position": to_list(result["position"], "position")}))
                return
            raise ValueError("Returned DataFrame/dict needs 'entry'/'exit' columns or a 'position' column")
        out = {}
        for key in ("entry", "exit", "short_entry", "short_exit"):
            if key in cols:
                out[key] = to_list(result[key], key)
        print(json.dumps(out))
    else:
        print(json.dumps({"position": to_list(result, "position")}))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # report cleanly to the parent
        sys.stdout = sys.__stdout__
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}))
