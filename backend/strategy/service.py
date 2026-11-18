"""Glue between the API and the strategy engine: data → signals (preset / rules / python) → simulation."""
from typing import Any, Dict, Optional

from .engine import BacktestSettings, build_intents, load_ohlcv, simulate
from .indicators import CATALOGUE
from .rules import PRESETS, RuleError, RuleEvaluator
from .sandbox import TEMPLATE, StrategyCodeError, run_python_strategy

VALID_INTERVALS = ["5m", "15m", "30m", "1h", "1d", "1wk"]
VALID_PERIODS = ["1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "max"]


class BacktestError(ValueError):
    pass


def catalogue() -> Dict[str, Any]:
    return {
        "presets": [{"id": k, **v} for k, v in PRESETS.items()],
        "functions": [{"name": k, "signature": v[1]} for k, v in CATALOGUE.items()],
        "variables": ["open", "high", "low", "close", "volume", "hl2", "hlc3"],
        "operators": ["and", "or", "not", ">", ">=", "<", "<=", "==", "!=", "+", "-", "*", "/"],
        "python_template": TEMPLATE,
        "intervals": VALID_INTERVALS,
        "periods": VALID_PERIODS,
    }


def run(
    symbol: str,
    interval: str = "1d",
    period: str = "1y",
    mode: str = "preset",                 # preset | rules | python
    preset: Optional[str] = None,
    entry_rule: str = "",
    exit_rule: str = "",
    short_entry_rule: str = "",
    short_exit_rule: str = "",
    code: str = "",
    settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if interval not in VALID_INTERVALS:
        raise BacktestError(f"Interval must be one of {', '.join(VALID_INTERVALS)}")
    if period not in VALID_PERIODS:
        raise BacktestError(f"Period must be one of {', '.join(VALID_PERIODS)}")
    cfg = BacktestSettings.from_dict(settings)

    try:
        df, note = load_ohlcv(symbol, interval, period)
    except ValueError as e:
        raise BacktestError(str(e))

    signals, label, entry_rule, exit_rule, short_entry_rule, short_exit_rule = compute_signals(
        df, mode, preset, entry_rule, exit_rule, short_entry_rule, short_exit_rule, code, cfg)

    want = build_intents(df, signals, cfg.direction)
    result = simulate(df, want, cfg, symbol, interval)
    result.update({
        "strategy": label,
        "mode": mode,
        "period": period,
        "rules": {"entry": entry_rule, "exit": exit_rule, "short_entry": short_entry_rule, "short_exit": short_exit_rule} if mode != "python" else None,
        "notes": [n for n in [note] if n],
    })
    if result["total_trades"] == 0:
        result["notes"].append("No trades were triggered. Loosen the entry rule or test a longer period.")
    return result


def compute_signals(df, mode: str, preset: Optional[str], entry_rule: str, exit_rule: str, short_entry_rule: str,
                    short_exit_rule: str, code: str, cfg: BacktestSettings):
    """Strategy -> raw signals. Shared by the backtester and live strategy alerts so both see identical signals.
    Returns (signals, label, entry_rule, exit_rule, short_entry_rule, short_exit_rule)."""
    label = ""
    try:
        if mode == "python":
            signals = run_python_strategy(code, df)
            label = "Custom Python strategy"
        else:
            if mode == "preset":
                p = PRESETS.get((preset or "EMA_CROSS").upper())
                if not p:
                    raise BacktestError(f"Unknown preset '{preset}'.")
                entry_rule, exit_rule, label = p["entry"], p["exit"], p["label"]
                short_entry_rule = short_exit_rule = ""
            else:
                label = "Custom rules"
            if not (entry_rule or "").strip():
                raise BacktestError("Please write an entry rule.")
            ev = RuleEvaluator(df)
            signals = {"entry": ev.evaluate(entry_rule)}
            if (exit_rule or "").strip():
                signals["exit"] = ev.evaluate(exit_rule)
            elif not (cfg.stop_loss_pct or cfg.take_profit_pct or cfg.trailing_stop_pct or cfg.max_bars_in_trade):
                raise BacktestError("Add an exit rule, or a stop-loss / target / time exit so trades can close.")
            if (short_entry_rule or "").strip():
                signals["short_entry"] = ev.evaluate(short_entry_rule)
                if (short_exit_rule or "").strip():
                    signals["short_exit"] = ev.evaluate(short_exit_rule)
    except (RuleError, StrategyCodeError) as e:
        raise BacktestError(str(e))
    return signals, label, entry_rule, exit_rule, short_entry_rule, short_exit_rule
