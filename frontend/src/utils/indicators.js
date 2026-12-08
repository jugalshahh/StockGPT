/**
 * Technical Indicators Calculation Engine
 */

export function calculateEMA(data, period) {
  if (!data || data.length < period) return [];
  const k = 2 / (period + 1);
  const emaData = [];
  
  // Initial SMA as first EMA
  let sum = 0;
  for (let i = 0; i < period; i++) {
    sum += data[i].close;
  }
  let prevEma = sum / period;
  emaData.push({ time: data[period - 1].time, value: prevEma });

  for (let i = period; i < data.length; i++) {
    const val = data[i].close * k + prevEma * (1 - k);
    emaData.push({ time: data[i].time, value: val });
    prevEma = val;
  }
  return emaData;
}

export function calculateVWAP(data) {
  if (!data || data.length === 0) return [];
  const vwapData = [];
  let cumulativeTypicalVol = 0;
  let cumulativeVol = 0;

  for (let i = 0; i < data.length; i++) {
    const c = data[i];
    const typicalPrice = (c.high + c.low + c.close) / 3;
    const vol = c.volume || 1000;
    
    cumulativeTypicalVol += typicalPrice * vol;
    cumulativeVol += vol;

    const vwapVal = cumulativeTypicalVol / (cumulativeVol || 1);
    vwapData.push({ time: c.time, value: vwapVal });
  }
  return vwapData;
}

export function calculateRSI(data, period = 14) {
  if (!data || data.length <= period) return [];
  const rsiData = [];

  let gains = 0;
  let losses = 0;

  for (let i = 1; i <= period; i++) {
    const diff = data[i].close - data[i - 1].close;
    if (diff >= 0) gains += diff;
    else losses -= diff;
  }

  let avgGain = gains / period;
  let avgLoss = losses / period;
  let rs = avgGain / (avgLoss || 1e-9);
  rsiData.push({ time: data[period].time, value: 100 - (100 / (1 + rs)) });

  for (let i = period + 1; i < data.length; i++) {
    const diff = data[i].close - data[i - 1].close;
    const gain = diff > 0 ? diff : 0;
    const loss = diff < 0 ? -diff : 0;

    avgGain = (avgGain * (period - 1) + gain) / period;
    avgLoss = (avgLoss * (period - 1) + loss) / period;
    rs = avgGain / (avgLoss || 1e-9);
    rsiData.push({ time: data[i].time, value: 100 - (100 / (1 + rs)) });
  }

  return rsiData;
}

// ------------------------------------------------------------------ added indicators

const istDay = (t) => Math.floor((t + 19800) / 86400); // calendar day in IST for unix seconds

/** Session VWAP: resets at the start of every trading day (the standard intraday definition). */
export function calculateSessionVWAP(data) {
  if (!data || !data.length) return [];
  const intraday = data.length > 1 && data[1].time - data[0].time < 86400;
  if (!intraday) return calculateVWAP(data);
  const out = [];
  let day = null, pv = 0, vol = 0;
  for (const c of data) {
    const d = istDay(c.time);
    if (d !== day) { day = d; pv = 0; vol = 0; }
    const v = c.volume || 0;
    pv += ((c.high + c.low + c.close) / 3) * v;
    vol += v;
    out.push({ time: c.time, value: vol ? pv / vol : c.close });
  }
  return out;
}

/**
 * VWAP that restarts at the start of every anchor period (IST calendar): 'D' day/session, 'W' week (Mon),
 * 'M' month, 'Y' year, 'ALL' never (cumulative over the loaded history). Bars with no volume don't move it.
 */
export function calculateAnchoredVWAP(data, anchor = 'D') {
  if (!data || !data.length) return [];
  const periodKey = (t) => {
    if (anchor === 'ALL') return 0;
    const day = istDay(t);
    if (anchor === 'D') return day;
    if (anchor === 'W') return Math.floor((day + 3) / 7);           // epoch day 0 is a Thursday
    const dt = new Date((t + 19800) * 1000);                        // shift to IST, then read UTC fields
    return anchor === 'M' ? dt.getUTCFullYear() * 12 + dt.getUTCMonth() : dt.getUTCFullYear();
  };
  const out = [];
  let key = null, pv = 0, vol = 0;
  for (const c of data) {
    const k = periodKey(c.time);
    if (k !== key) { key = k; pv = 0; vol = 0; }
    const v = c.volume || 0;
    pv += ((c.high + c.low + c.close) / 3) * v;
    vol += v;
    out.push({ time: c.time, value: vol ? pv / vol : (c.high + c.low + c.close) / 3 });
  }
  return out;
}

function emaValues(values, period) {
  const out = new Array(values.length).fill(null);
  const k = 2 / (period + 1);
  let prev = null, sum = 0, n = 0;
  for (let i = 0; i < values.length; i++) {
    const v = values[i];
    if (v == null) continue;
    if (prev === null) {
      sum += v; n += 1;
      if (n === period) { prev = sum / period; out[i] = prev; }
    } else {
      prev = v * k + prev * (1 - k);
      out[i] = prev;
    }
  }
  return out;
}

/** Bollinger Bands: SMA(period) +/- mult x population std-dev (as on TradingView / Kite). */
export function calculateBollinger(data, period = 20, mult = 2) {
  const upper = [], middle = [], lower = [];
  if (!data || data.length < period) return { upper, middle, lower };
  for (let i = period - 1; i < data.length; i++) {
    let sum = 0;
    for (let j = i - period + 1; j <= i; j++) sum += data[j].close;
    const mean = sum / period;
    let sq = 0;
    for (let j = i - period + 1; j <= i; j++) sq += (data[j].close - mean) ** 2;
    const sd = Math.sqrt(sq / period);
    const t = data[i].time;
    middle.push({ time: t, value: mean });
    upper.push({ time: t, value: mean + mult * sd });
    lower.push({ time: t, value: mean - mult * sd });
  }
  return { upper, middle, lower };
}

/** MACD(fast, slow, signal): line, signal and histogram. */
export function calculateMACD(data, fast = 12, slow = 26, signal = 9) {
  if (!data || data.length < slow + signal) return { macd: [], signal: [], hist: [] };
  const closes = data.map((c) => c.close);
  const ef = emaValues(closes, fast);
  const es = emaValues(closes, slow);
  const line = closes.map((_, i) => (ef[i] != null && es[i] != null ? ef[i] - es[i] : null));
  const sig = emaValues(line, signal);
  const macd = [], sigOut = [], hist = [];
  for (let i = 0; i < data.length; i++) {
    if (line[i] == null) continue;
    macd.push({ time: data[i].time, value: line[i] });
    if (sig[i] != null) {
      sigOut.push({ time: data[i].time, value: sig[i] });
      const h = line[i] - sig[i];
      const prevH = i > 0 && sig[i - 1] != null && line[i - 1] != null ? line[i - 1] - sig[i - 1] : h;
      hist.push({ time: data[i].time, value: h,
        color: h >= 0 ? (h >= prevH ? 'rgba(8,153,129,0.85)' : 'rgba(8,153,129,0.45)') : (h <= prevH ? 'rgba(242,54,69,0.85)' : 'rgba(242,54,69,0.45)') });
    }
  }
  return { macd, signal: sigOut, hist };
}

/** ATR = Wilder RMA of true range, seeded with the SMA of the first `period` values (TradingView ta.atr). */
export function calculateATR(data, period = 14) {
  const out = new Array(data.length).fill(null);
  if (!data || data.length < period) return out;
  const tr = data.map((c, i) => (i === 0 ? c.high - c.low
    : Math.max(c.high - c.low, Math.abs(c.high - data[i - 1].close), Math.abs(c.low - data[i - 1].close))));
  let atr = tr.slice(0, period).reduce((a, b) => a + b, 0) / period;
  out[period - 1] = atr;
  for (let i = period; i < data.length; i++) {
    atr = (atr * (period - 1) + tr[i]) / period;
    out[i] = atr;
  }
  return out;
}

/**
 * Supertrend(period, multiplier) - the standard formulation used by TradingView/Kite:
 * bands = HL2 +/- mult x ATR, with final bands that only tighten, and trend flips when close crosses the band.
 * Returns points coloured green (uptrend, line below price) or red (downtrend, line above price).
 */
export function calculateSupertrend(data, period = 10, mult = 3) {
  const out = [];
  if (!data || data.length <= period + 1) return out;
  const atr = calculateATR(data, period);
  let finalUpper = null, finalLower = null, trend = 1;
  for (let i = 0; i < data.length; i++) {
    if (atr[i] == null) continue;
    const c = data[i];
    const hl2 = (c.high + c.low) / 2;
    const basicUpper = hl2 + mult * atr[i];
    const basicLower = hl2 - mult * atr[i];
    const prevClose = i > 0 ? data[i - 1].close : c.close;
    const prevUpper = finalUpper === null ? basicUpper : finalUpper;   // dn1 in TradingView's script
    const prevLower = finalLower === null ? basicLower : finalLower;   // up1
    finalUpper = prevClose < prevUpper ? Math.min(basicUpper, prevUpper) : basicUpper;
    finalLower = prevClose > prevLower ? Math.max(basicLower, prevLower) : basicLower;
    // trend flips are decided against the PREVIOUS bar's bands, exactly like TradingView's built-in Supertrend
    if (trend === -1 && c.close > prevUpper) trend = 1;
    else if (trend === 1 && c.close < prevLower) trend = -1;
    const value = trend === 1 ? finalLower : finalUpper;
    out.push({ time: c.time, value, color: trend === 1 ? '#16a34a' : '#dc2626', trend });
  }
  return out;
}

/** Pads an indicator series with whitespace so a sub-pane has one point per candle (keeps panes aligned). */
export function padToCandles(candles, series) {
  const map = new Map(series.map((p) => [p.time, p]));
  return candles.map((c) => map.get(c.time) || { time: c.time });
}
