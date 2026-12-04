"""
A small, safe expression language for writing strategies in plain text, e.g.

    entry: crossover(ema(close, 9), ema(close, 21)) and rsi(close, 14) < 70
    exit:  crossunder(ema(close, 9), ema(close, 21)) or close < lowest(low, 10)

Expressions are parsed with Python's `ast` and evaluated by walking a whitelist of node types.
Nothing is ever passed to eval/exec, so arbitrary code cannot run.
"""
import ast
import operator
from typing import Any, Dict

import numpy as np
import pandas as pd

from .indicators import CATALOGUE

MAX_RULE_LENGTH = 600
MAX_EXPONENT = 100
SERIES_NAMES = ("open", "high", "low", "close", "volume")
CONSTANTS = {"true": True, "false": False, "True": True, "False": False}

_BIN_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
            ast.Mod: operator.mod, ast.Pow: operator.pow}
_CMP_OPS = {ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Lt: operator.lt, ast.LtE: operator.le,
            ast.Eq: operator.eq, ast.NotEq: operator.ne}


class RuleError(ValueError):
    pass


def _as_bool(x, index):
    if isinstance(x, pd.Series):
        return x.fillna(False).astype(bool)
    return pd.Series(bool(x), index=index)


class RuleEvaluator:
    def __init__(self, df: pd.DataFrame):
        self.df = df
        self.index = df.index
        self.series = {name: df[name] for name in SERIES_NAMES if name in df.columns}
        self.series["hl2"] = (df["high"] + df["low"]) / 2
        self.series["hlc3"] = (df["high"] + df["low"] + df["close"]) / 3
        self._cache: Dict[str, Any] = {}

    def evaluate(self, expression: str) -> pd.Series:
        expression = (expression or "").strip()
        if not expression:
            raise RuleError("Rule is empty.")
        if len(expression) > MAX_RULE_LENGTH:
            raise RuleError(f"Rule is too long (max {MAX_RULE_LENGTH} characters).")
        # Friendly aliases: AND/OR/NOT in any case, and && || !
        normalised = (expression.replace("&&", " and ").replace("||", " or "))
        tokens = []
        for tok in normalised.replace("(", " ( ").replace(")", " ) ").replace(",", " , ").split():
            low = tok.lower()
            tokens.append(low if low in ("and", "or", "not") else tok)
        normalised = " ".join(tokens)
        try:
            tree = ast.parse(normalised, mode="eval")
        except SyntaxError as e:
            raise RuleError(f"Couldn't understand the rule near character {e.offset}: {expression!r}")
        result = self._eval(tree.body)
        return _as_bool(result, self.index)

    # ------------------------------------------------------------------ walker
    def _eval(self, node):
        if isinstance(node, ast.BoolOp):
            vals = [_as_bool(self._eval(v), self.index) for v in node.values]
            out = vals[0]
            for v in vals[1:]:
                out = (out & v) if isinstance(node.op, ast.And) else (out | v)
            return out
        if isinstance(node, ast.UnaryOp):
            val = self._eval(node.operand)
            if isinstance(node.op, ast.Not):
                return ~_as_bool(val, self.index)
            if isinstance(node.op, ast.USub):
                return -val
            if isinstance(node.op, ast.UAdd):
                return val
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left, right = self._eval(node.left), self._eval(node.right)
            # 9**9**9 would make Python build a number with hundreds of millions of digits and freeze the server
            if isinstance(node.op, ast.Pow) and not isinstance(right, pd.Series) and abs(right) > MAX_EXPONENT:
                raise RuleError(f"Exponent too large (max {MAX_EXPONENT}).")
            if isinstance(node.op, ast.Div) and isinstance(right, pd.Series):
                right = right.replace(0, np.nan)
            return _BIN_OPS[type(node.op)](left, right)
        if isinstance(node, ast.BinOp):
            raise RuleError("Only + - * / % ** operators are supported in rules.")
        if isinstance(node, ast.Compare):
            left = self._eval(node.left)
            result = None
            for op, comp in zip(node.ops, node.comparators):
                if type(op) not in _CMP_OPS:
                    raise RuleError("Unsupported comparison.")
                right = self._eval(comp)
                part = _CMP_OPS[type(op)](left, right)
                result = part if result is None else (_as_bool(result, self.index) & _as_bool(part, self.index))
                left = right
            return result
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in CATALOGUE:
                name = getattr(node.func, "id", "?")
                raise RuleError(f"Unknown function '{name}'. Available: {', '.join(sorted(CATALOGUE))}")
            fn = CATALOGUE[node.func.id][0]
            args = [self._eval(a) for a in node.args]
            kwargs = {kw.arg: self._eval(kw.value) for kw in node.keywords if kw.arg}
            for v in list(args) + list(kwargs.values()):
                if not isinstance(v, pd.Series) and isinstance(v, (int, float)) and abs(v) > 100000:
                    raise RuleError("Indicator period too large.")
            key = ast.dump(node)
            if key not in self._cache:
                try:
                    self._cache[key] = fn(*args, **kwargs)
                except TypeError as e:
                    raise RuleError(f"Wrong arguments for {node.func.id}: {CATALOGUE[node.func.id][1]} ({e})")
            return self._cache[key]
        if isinstance(node, ast.Name):
            if node.id in self.series:
                return self.series[node.id]
            if node.id in CONSTANTS:
                return CONSTANTS[node.id]
            raise RuleError(f"Unknown name '{node.id}'. Use open, high, low, close, volume, hl2, hlc3.")
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, bool)):
            return node.value
        raise RuleError(f"'{type(node).__name__}' is not allowed in rules.")


def validate_rule(expression: str, df: pd.DataFrame) -> None:
    RuleEvaluator(df).evaluate(expression)


PRESETS = {
    "EMA_CROSS": {
        "label": "EMA 9/21 crossover",
        "entry": "crossover(ema(close, 9), ema(close, 21))",
        "exit": "crossunder(ema(close, 9), ema(close, 21))",
    },
    "GOLDEN_CROSS": {
        "label": "Golden cross (SMA 50/200)",
        "entry": "crossover(sma(close, 50), sma(close, 200))",
        "exit": "crossunder(sma(close, 50), sma(close, 200))",
    },
    "RSI": {
        "label": "RSI mean reversion (30/70)",
        "entry": "crossover(rsi(close, 14), 30)",
        "exit": "crossover(rsi(close, 14), 70)",
    },
    "BREAKOUT": {
        "label": "20-bar Donchian breakout",
        "entry": "close > prev(highest(high, 20))",
        "exit": "close < prev(lowest(low, 10))",
    },
    "MACD": {
        "label": "MACD signal cross",
        "entry": "crossover(macd(close), macd_signal(close))",
        "exit": "crossunder(macd(close), macd_signal(close))",
    },
    "BOLLINGER": {
        "label": "Bollinger band reversion",
        "entry": "crossover(close, bb_lower(close, 20, 2))",
        "exit": "close > bb_mid(close, 20)",
    },
    "SUPERTREND": {
        "label": "Supertrend (10, 3)",
        "entry": "supertrend(high, low, close, 10, 3) == 1 and prev(supertrend(high, low, close, 10, 3)) == -1",
        "exit": "supertrend(high, low, close, 10, 3) == -1",
    },
    "TREND_PULLBACK": {
        "label": "Trend pullback (above EMA50, RSI dip)",
        "entry": "close > ema(close, 50) and crossover(rsi(close, 14), 40)",
        "exit": "close < ema(close, 50) or rsi(close, 14) > 75",
    },
}
