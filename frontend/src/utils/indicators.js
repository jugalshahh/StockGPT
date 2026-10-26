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
