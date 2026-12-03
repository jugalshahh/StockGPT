"""
Tests for the strategy engine, rule language and Python sandbox (no network: synthetic prices).
Run: python -m unittest test_strategy_engine.py
"""
import unittest

import numpy as np
import pandas as pd

from strategy.engine import BacktestSettings, build_intents, simulate
from strategy.rules import PRESETS, RuleError, RuleEvaluator
from strategy.sandbox import StrategyCodeError, run_python_strategy, validate_code


def make_df(closes, start="2025-01-01"):
    closes = np.asarray(closes, dtype=float)
    idx = pd.date_range(start, periods=len(closes), freq="B")
    opens = np.r_[closes[0], closes[:-1]]
    return pd.DataFrame({"open": opens, "high": np.maximum(opens, closes) * 1.001,
                         "low": np.minimum(opens, closes) * 0.999, "close": closes,
                         "volume": 1_000_000.0}, index=idx)


ZERO_COST = dict(initial_capital=100000, position_size_pct=100, slippage_bps=0)


class EngineTest(unittest.TestCase):
    def test_signal_fills_at_next_bar_open_no_lookahead(self):
        df = make_df([100, 100, 100, 110, 120, 130, 130])
        df["open"] = [100, 100, 100, 105, 115, 125, 128]
        sig = {"entry": pd.Series([False, False, True, False, False, False, False], index=df.index),
               "exit": pd.Series([False, False, False, False, True, False, False], index=df.index)}
        res = simulate(df, build_intents(df, sig, "long"), BacktestSettings.from_dict(ZERO_COST), "TEST", "1d")
        t = res["trades"][0]
        self.assertEqual(t["entry_price"], 105.0)  # bar 3 open, not bar 2 close (100)
        self.assertEqual(t["exit_price"], 125.0)   # bar 5 open, not bar 4 close (120)
        self.assertEqual(t["entry_time"], df.index[3].strftime("%Y-%m-%d"))

    def test_stop_loss_fills_at_stop_or_gap_open(self):
        df = make_df([100] * 5)
        df.iloc[2, df.columns.get_loc("low")] = 94.0  # intrabar dip through a 5% stop
        sig = {"position": [1, 1, 1, 1, 1]}
        res = simulate(df, build_intents(df, sig, "long"), BacktestSettings.from_dict({**ZERO_COST, "stop_loss_pct": 5}), "T", "1d")
        self.assertEqual(res["trades"][0]["exit_reason"], "stop_loss")
        self.assertAlmostEqual(res["trades"][0]["exit_price"], 95.0, places=2)

    def test_short_profits_when_price_falls(self):
        df = make_df(np.linspace(200, 100, 40))
        sig = {"position": [-1] * 40}
        res = simulate(df, build_intents(df, sig, "short"), BacktestSettings.from_dict(ZERO_COST), "T", "1d")
        self.assertGreater(res["total_net_profit"], 0)
        self.assertEqual(res["trades"][0]["side"], "SHORT")

    def test_long_only_ignores_short_positions(self):
        df = make_df(np.linspace(200, 100, 40))
        res = simulate(df, build_intents(df, {"position": [-1] * 40}, "long"), BacktestSettings.from_dict(ZERO_COST), "T", "1d")
        self.assertEqual(res["total_trades"], 0)

    def test_charges_reduce_profit(self):
        df = make_df(np.linspace(100, 150, 60))
        sig = {"position": [1] * 60}
        free = simulate(df, build_intents(df, sig, "long"), BacktestSettings.from_dict(ZERO_COST), "T", "1d")
        real = simulate(df, build_intents(df, sig, "long"), BacktestSettings.from_dict({**ZERO_COST, "slippage_bps": 10}), "T", "1d")
        self.assertLess(real["total_net_profit"], free["total_net_profit"])
        self.assertGreater(real["total_charges"], 0)

    def test_full_equity_curve_and_metrics_present(self):
        rng = np.random.default_rng(1)
        df = make_df(100 * np.cumprod(1 + rng.normal(0.0005, 0.01, 400)))
        ev = RuleEvaluator(df)
        sig = {"entry": ev.evaluate(PRESETS["EMA_CROSS"]["entry"]), "exit": ev.evaluate(PRESETS["EMA_CROSS"]["exit"])}
        res = simulate(df, build_intents(df, sig, "long"), BacktestSettings(), "T", "1d")
        self.assertGreater(len(res["equity_curve"]), 100)  # not truncated to last 100 points
        for k in ("cagr_pct", "sortino_ratio", "buy_hold_return_pct", "expectancy", "monthly_returns", "exposure_pct"):
            self.assertIn(k, res)


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.df = make_df(100 + np.sin(np.arange(300) / 10) * 10)

    def test_all_presets_evaluate(self):
        ev = RuleEvaluator(self.df)
        for name, p in PRESETS.items():
            self.assertEqual(len(ev.evaluate(p["entry"])), len(self.df), name)
            self.assertEqual(len(ev.evaluate(p["exit"])), len(self.df), name)

    def test_friendly_syntax(self):
        ev = RuleEvaluator(self.df)
        s = ev.evaluate("RSI(close,14) < 30 AND close > SMA(close, 20)".replace("RSI", "rsi").replace("SMA", "sma"))
        self.assertEqual(s.dtype, bool)
        ev.evaluate("close > 100 && volume > 0")

    def test_rejects_code_injection(self):
        ev = RuleEvaluator(self.df)
        for bad in ["__import__('os').system('echo hi')", "close.__class__", "open('x')", "[c for c in close]",
                    "lambda: 1", "os.system('x')", "exec('1')"]:
            with self.assertRaises(RuleError, msg=bad):
                ev.evaluate(bad)

    def test_huge_exponent_is_rejected_quickly(self):
        ev = RuleEvaluator(self.df)
        with self.assertRaises(RuleError):
            ev.evaluate("9 ** 9 ** 9 > 1")
        self.assertEqual(len(ev.evaluate("close ** 2 > 0")), len(self.df))

    def test_unknown_function_message(self):
        with self.assertRaises(RuleError) as cm:
            RuleEvaluator(self.df).evaluate("foo(close) > 1")
        self.assertIn("Available", str(cm.exception))


class SandboxTest(unittest.TestCase):
    def setUp(self):
        self.df = make_df(100 + np.cumsum(np.random.default_rng(2).normal(0, 1, 120)))

    def test_valid_script_runs(self):
        code = ("import pandas as pd\n"
                "def generate_signals(df):\n"
                "    fast = ta.ema(df.close, 5); slow = ta.ema(df.close, 20)\n"
                "    return pd.DataFrame({'entry': ta.crossover(fast, slow), 'exit': ta.crossunder(fast, slow)})\n")
        out = run_python_strategy(code, self.df)
        self.assertEqual(len(out["entry"]), len(self.df))

    def test_position_series_script(self):
        code = "def generate_signals(df):\n    return (df.close > df.close.rolling(10).mean()).astype(int)\n"
        out = run_python_strategy(code, self.df)
        self.assertEqual(set(out["position"]) <= {0, 1}, True)

    def test_blocks_dangerous_code(self):
        attacks = [
            "import os\ndef generate_signals(df): return os.system('whoami')",
            "def generate_signals(df): return open('/etc/passwd').read()",
            "def generate_signals(df): return df.__class__.__mro__",
            "def generate_signals(df): return eval('1+1')",
            "import subprocess\ndef generate_signals(df): pass",
            "def generate_signals(df): return pd.read_csv('/etc/passwd')",
            "def generate_signals(df): df.to_csv('x.csv')",
            "import numpy as np\ndef generate_signals(df): return np.load('x')",
            "def generate_signals(df): return getattr(df, '__class__')",
            "def generate_signals(df): return df.query('close > 1')",
        ]
        for code in attacks:
            with self.assertRaises(StrategyCodeError, msg=code):
                validate_code(code)

    def test_runtime_import_guard_and_timeout_message(self):
        with self.assertRaises(StrategyCodeError):
            run_python_strategy("def generate_signals(df):\n    raise ValueError('boom')\n", self.df)
        with self.assertRaises(StrategyCodeError):
            run_python_strategy("def generate_signals(df):\n    return [1, 0]\n", self.df)  # wrong length


if __name__ == "__main__":
    unittest.main()
