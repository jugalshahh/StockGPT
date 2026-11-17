import numpy as np
import pandas as pd
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone, timedelta

# IST timezone helper
IST = timezone(timedelta(hours=5, minutes=30))

def format_timestamp_ist(ts: Any) -> str:
    """Formats unix timestamp (seconds or ms) or string into a human-readable IST Date & Time."""
    try:
        ts_val = float(ts)
        # If timestamp in milliseconds, convert to seconds
        if ts_val > 1e11:
            ts_val = ts_val / 1000.0
        dt = datetime.fromtimestamp(ts_val, tz=IST)
        return dt.strftime("%d %b %Y, %I:%M %p IST")
    except Exception:
        return str(ts)

def calculate_ema(series: pd.Series, period: int) -> pd.Series:
    """Calculates Exponential Moving Average."""
    return series.ewm(span=period, adjust=False).mean()

def calculate_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """Calculates Relative Strength Index."""
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -1 * delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1/period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1/period, min_periods=period, adjust=False).mean()
    rs = avg_gain / (avg_loss + 1e-10)
    rsi = 100 - (100 / (1 + rs))
    return rsi

def calculate_vwap(df: pd.DataFrame) -> pd.Series:
    """Calculates Volume Weighted Average Price."""
    v = df['volume']
    typical_price = (df['high'] + df['low'] + df['close']) / 3
    cum_vol_price = (typical_price * v).cumsum()
    cum_vol = v.cumsum()
    vwap = cum_vol_price / (cum_vol + 1e-10)
    return vwap

def calculate_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Average True Range (Wilder smoothing) for volatility-aware levels."""
    prev_close = df['close'].shift(1)
    tr = pd.concat([
        df['high'] - df['low'],
        (df['high'] - prev_close).abs(),
        (df['low'] - prev_close).abs()
    ], axis=1).max(axis=1)
    return tr.ewm(alpha=1/period, min_periods=1, adjust=False).mean()

def detect_chart_patterns_and_swings(candles: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Detects swing highs, swing lows, support/resistance levels, 
    and classic patterns (Double Bottom, Double Top, Rejections, Consolidation)
    along with exact timestamps and price levels for chart highlighting.
    """
    if len(candles) < 15:
        return {"patterns": [], "support_resistance": [], "swing_points": []}

    df = pd.DataFrame(candles)
    n = len(df)
    
    # 1. Identify local swing highs and lows (window of 3-5 candles)
    swing_highs = []
    swing_lows = []
    window = 3

    for i in range(window, n - window):
        high_val = df.loc[i, 'high']
        low_val = df.loc[i, 'low']
        
        # Check local high
        if all(high_val >= df.loc[i - j, 'high'] for j in range(1, window + 1)) and \
           all(high_val >= df.loc[i + j, 'high'] for j in range(1, window + 1)):
            swing_highs.append({
                "index": i,
                "time": int(df.loc[i, 'time']),
                "price": round(float(high_val), 2)
            })

        # Check local low
        if all(low_val <= df.loc[i - j, 'low'] for j in range(1, window + 1)) and \
           all(low_val <= df.loc[i + j, 'low'] for j in range(1, window + 1)):
            swing_lows.append({
                "index": i,
                "time": int(df.loc[i, 'time']),
                "price": round(float(low_val), 2)
            })

    detected_patterns = []

    # 2. Check Double Bottom in recent swing lows
    if len(swing_lows) >= 2:
        for a in range(len(swing_lows) - 1):
            low1 = swing_lows[a]
            low2 = swing_lows[a+1]
            # Between 4 and 40 bars apart, prices within 0.4%
            bars_apart = low2["index"] - low1["index"]
            if 4 <= bars_apart <= 40:
                price_diff_pct = abs(low1["price"] - low2["price"]) / low1["price"]
                if price_diff_pct < 0.005:  # Within 0.5%
                    # Find neckline in between
                    inter_df = df.iloc[low1["index"]:low2["index"]+1]
                    neckline = float(inter_df['high'].max())
                    start_t = low1["time"]
                    end_t = int(df.loc[min(n-1, low2["index"] + 5), 'time'])
                    start_str = format_timestamp_ist(start_t)
                    end_str = format_timestamp_ist(end_t)
                    detected_patterns.append({
                        "name": "Double Bottom (W-Pattern)",
                        "type": "bullish_reversal",
                        "confidence": 0.82,
                        "time_start": start_t,
                        "time_end": end_t,
                        "time_start_formatted": start_str,
                        "time_end_formatted": end_str,
                        "time_range_ist": f"Between {start_str} and {end_str}",
                        "price_level": round((low1["price"] + low2["price"]) / 2, 2),
                        "target_level": round(neckline + (neckline - low1["price"]), 2),
                        "neckline": round(neckline, 2),
                        "coordinates": [
                            {"time": low1["time"], "price": low1["price"], "label": f"Bottom 1 ({format_timestamp_ist(low1['time'])})"},
                            {"time": low2["time"], "price": low2["price"], "label": f"Bottom 2 ({format_timestamp_ist(low2['time'])})"}
                        ],
                        "description": f"Double bottom established near ₹{low1['price']} with neckline at ₹{neckline:.2f} observed between {start_str} and {end_str}."
                    })

    # 3. Check Double Top in recent swing highs
    if len(swing_highs) >= 2:
        for a in range(len(swing_highs) - 1):
            high1 = swing_highs[a]
            high2 = swing_highs[a+1]
            bars_apart = high2["index"] - high1["index"]
            if 4 <= bars_apart <= 40:
                price_diff_pct = abs(high1["price"] - high2["price"]) / high1["price"]
                if price_diff_pct < 0.005:
                    inter_df = df.iloc[high1["index"]:high2["index"]+1]
                    neckline = float(inter_df['low'].min())
                    start_t = high1["time"]
                    end_t = int(df.loc[min(n-1, high2["index"] + 5), 'time'])
                    start_str = format_timestamp_ist(start_t)
                    end_str = format_timestamp_ist(end_t)
                    detected_patterns.append({
                        "name": "Double Top (M-Pattern)",
                        "type": "bearish_reversal",
                        "confidence": 0.80,
                        "time_start": start_t,
                        "time_end": end_t,
                        "time_start_formatted": start_str,
                        "time_end_formatted": end_str,
                        "time_range_ist": f"Between {start_str} and {end_str}",
                        "price_level": round((high1["price"] + high2["price"]) / 2, 2),
                        "target_level": round(neckline - (high1["price"] - neckline), 2),
                        "neckline": round(neckline, 2),
                        "coordinates": [
                            {"time": high1["time"], "price": high1["price"], "label": f"Top 1 ({format_timestamp_ist(high1['time'])})"},
                            {"time": high2["time"], "price": high2["price"], "label": f"Top 2 ({format_timestamp_ist(high2['time'])})"}
                        ],
                        "description": f"Double top resistance rejection around ₹{high1['price']} with neckline at ₹{neckline:.2f} observed between {start_str} and {end_str}."
                    })

    # 4. Support and Resistance zones
    recent_swings = sorted(swing_highs + swing_lows, key=lambda x: x["time"], reverse=True)[:10]
    prices = [s["price"] for s in recent_swings]
    last_close = float(df.iloc[-1]['close'])

    def _dedupe(levels: List[float]) -> List[float]:
        # Merge levels within 0.15% of each other so the same zone isn't listed twice
        out: List[float] = []
        for lv in levels:
            if all(abs(lv - o) / o > 0.0015 for o in out):
                out.append(lv)
        return out

    supports = _dedupe(sorted([p for p in prices if p <= last_close], reverse=True))[:3]
    resistances = _dedupe(sorted([p for p in prices if p > last_close]))[:3]

    return {
        "patterns": detected_patterns,
        "supports": supports,
        "resistances": resistances,
        "recent_swings": recent_swings[:6]
    }

def build_quantitative_market_snapshot(
    symbol: str,
    timeframe: str,
    candles: List[Dict[str, Any]],
    macro_candles: Optional[List[Dict[str, Any]]] = None
) -> Dict[str, Any]:
    """
    Computes technical indicators and quantitative summaries across timeframes.
    Prepares a clean context snapshot for the LLM.
    """
    if not candles:
        return {"symbol": symbol, "error": "No candle data available"}

    df = pd.DataFrame(candles)
    required = ['time', 'open', 'high', 'low', 'close']
    if any(c not in df.columns for c in required):
        return {"symbol": symbol, "error": "Candle data is missing OHLC fields"}
    if 'volume' not in df.columns:
        df['volume'] = 0
    for col in ['open', 'high', 'low', 'close', 'volume']:
        df[col] = pd.to_numeric(df[col], errors='coerce')
    df['volume'] = df['volume'].fillna(0)
    df = df.dropna(subset=['open', 'high', 'low', 'close'])
    df = df.drop_duplicates(subset='time', keep='last').sort_values('time').reset_index(drop=True)
    if df.empty:
        return {"symbol": symbol, "error": "No valid candle data available"}

    # Calculate indicators
    df['ema_9'] = calculate_ema(df['close'], 9)
    df['ema_21'] = calculate_ema(df['close'], 21)
    df['ema_50'] = calculate_ema(df['close'], 50)
    df['rsi_14'] = calculate_rsi(df['close'], 14)
    df['vwap'] = calculate_vwap(df)

    latest = df.iloc[-1]
    prev = df.iloc[-2] if len(df) > 1 else latest

    # Trend logic
    price = latest['close']
    ema9 = latest['ema_9']
    ema21 = latest['ema_21']
    ema50 = latest['ema_50']
    rsi = latest['rsi_14']
    vwap = latest['vwap']

    if price > ema9 > ema21 > ema50:
        trend_status = "Strong Uptrend (Bullish Moving Average Stack)"
        trend_bias = "BULLISH"
    elif price < ema9 < ema21 < ema50:
        trend_status = "Strong Downtrend (Bearish Moving Average Stack)"
        trend_bias = "BEARISH"
    elif price > ema21 and ema9 > ema21:
        trend_status = "Mild Uptrend"
        trend_bias = "BULLISH"
    elif price < ema21 and ema9 < ema21:
        trend_status = "Mild Downtrend"
        trend_bias = "BEARISH"
    else:
        trend_status = "Neutral / Sideways Range Consolidation"
        trend_bias = "NEUTRAL"

    # RSI condition
    if pd.isna(rsi):
        rsi = 50.0
        rsi_condition = "Insufficient data for RSI (treated as neutral 50)"
    elif rsi >= 70:
        rsi_condition = f"Overbought ({rsi:.1f}) - Potential mean-reversion or cooling off"
    elif rsi <= 30:
        rsi_condition = f"Oversold ({rsi:.1f}) - Potential relief bounce or deep weakness"
    elif 55 <= rsi < 70:
        rsi_condition = f"Bullish momentum ({rsi:.1f}) - Room for upward extension"
    elif 45 <= rsi < 55:
        rsi_condition = f"Neutral momentum ({rsi:.1f}) - No clear control"
    else:
        rsi_condition = f"Bearish momentum ({rsi:.1f}) - Seller control"

    # RSI slope over last 5 bars (momentum acceleration / fading)
    rsi_5_ago = df['rsi_14'].iloc[-6] if len(df) > 6 else rsi
    rsi_slope = float(rsi - rsi_5_ago) if not pd.isna(rsi_5_ago) else 0.0

    # Volatility
    atr_series = calculate_atr(df, 14)
    atr = float(atr_series.iloc[-1])
    atr_pct = (atr / price) * 100 if price else 0.0

    # Volume status
    avg_vol_20 = df['volume'].tail(20).mean()
    vol_ratio = (latest['volume'] / (avg_vol_20 + 1e-10))
    from indices import is_index as _is_index
    has_volume = float(df['volume'].sum()) > 0 and not _is_index(symbol)
    vol_expansion = (f"{vol_ratio:.1f}x of 20-period average volume" if has_volume
                     else "n/a - this is an index (no traded volume)")

    # Patterns & Key Levels
    pattern_data = detect_chart_patterns_and_swings(df[['time', 'open', 'high', 'low', 'close', 'volume']].to_dict('records'))

    # Range context over the supplied window
    range_high = float(df['high'].max())
    range_low = float(df['low'].min())
    range_pos_pct = ((price - range_low) / (range_high - range_low) * 100) if range_high > range_low else 50.0
    window_change_pct = ((price - float(df['close'].iloc[0])) / float(df['close'].iloc[0]) * 100) if float(df['close'].iloc[0]) else 0.0

    # Compact recent candle tape (most recent last) so the LLM can reason about price action
    recent_tape = []
    for _, row in df.tail(20).iterrows():
        recent_tape.append({
            "t": format_timestamp_ist(row['time']),
            "o": round(float(row['open']), 2),
            "h": round(float(row['high']), 2),
            "l": round(float(row['low']), 2),
            "c": round(float(row['close']), 2),
            "v": int(row['volume'])
        })

    # Macro Context (1h or 1d if provided)
    macro_summary = None
    if macro_candles and len(macro_candles) >= 15:
        mdf = pd.DataFrame(macro_candles)
        for col in ['open', 'high', 'low', 'close']:
            mdf[col] = pd.to_numeric(mdf[col], errors='coerce')
        mdf = mdf.dropna(subset=['close'])
        mdf['ema_21'] = calculate_ema(mdf['close'], 21)
        mdf['ema_50'] = calculate_ema(mdf['close'], 50)
        mdf['rsi_14'] = calculate_rsi(mdf['close'], 14)
        m_latest = mdf.iloc[-1]
        m_bias = "BULLISH" if m_latest['close'] > m_latest['ema_50'] else "BEARISH"
        macro_summary = {
            "macro_timeframe": "1h/1d",
            "macro_price": round(float(m_latest['close']), 2),
            "macro_bias": m_bias,
            "macro_ema_50": round(float(m_latest['ema_50']), 2),
            "macro_rsi_14": round(float(m_latest['rsi_14']), 1),
            "alignment_with_current": "ALIGNED" if m_bias == trend_bias else "DIVERGENT (Counter-Trend)"
        }

    return {
        "symbol": symbol.upper(),
        "timeframe": timeframe,
        "current_ltp": round(float(price), 2),
        "open": round(float(latest['open']), 2),
        "high": round(float(latest['high']), 2),
        "low": round(float(latest['low']), 2),
        "change_pct": round(float(((price - prev['close']) / prev['close']) * 100), 2) if prev['close'] else 0.0,
        "trend": {
            "bias": trend_bias,
            "status": trend_status,
            "ema_9": round(float(ema9), 2),
            "ema_21": round(float(ema21), 2),
            "ema_50": round(float(ema50), 2)
        },
        "momentum": {
            "rsi_14": round(float(rsi), 2),
            "rsi_change_last_5_bars": round(rsi_slope, 2),
            "condition": rsi_condition
        },
        "volatility": {
            "atr_14": round(atr, 2),
            "atr_pct_of_price": round(atr_pct, 2)
        },
        "range_context": {
            "candles_analyzed": int(len(df)),
            "window_high": round(range_high, 2),
            "window_low": round(range_low, 2),
            "position_in_range_pct": round(range_pos_pct, 1),
            "window_change_pct": round(window_change_pct, 2)
        },
        "volume_and_vwap": ({
            "vwap": round(float(vwap), 2),
            "price_vs_vwap": "ABOVE VWAP (Buyers dominate)" if price >= vwap else "BELOW VWAP (Sellers dominate)",
            "volume_expansion": vol_expansion
        } if has_volume else {
            "vwap": None,
            "price_vs_vwap": "n/a - indices have no volume, so VWAP can't be computed",
            "volume_expansion": vol_expansion
        }),
        "instrument_type": "INDEX (not tradable directly)" if _is_index(symbol) else "EQUITY",
        "key_levels": {
            "nearest_supports": pattern_data.get("supports", []),
            "nearest_resistances": pattern_data.get("resistances", [])
        },
        "detected_patterns": pattern_data.get("patterns", []),
        "macro_multi_tf": macro_summary,
        "recent_candles": recent_tape
    }
