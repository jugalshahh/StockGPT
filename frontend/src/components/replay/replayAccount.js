/**
 * Practice account used during bar replay. Pure functions so every fill is deterministic.
 * Position is a signed quantity (negative = short). Charges come from the server's tax engine.
 */
export const REPLAY_CAPITAL = 1000000;
export const AUTO_SQUAREOFF_FEE = 59; // ₹50 + GST, same as the live broker
export const MIS_LEVERAGE = 5;

export const freshAccount = () => ({ cash: REPLAY_CAPITAL, qty: 0, avg: 0, realized: 0, charges: 0, trades: [], wins: 0, losses: 0, peak: REPLAY_CAPITAL, maxDD: 0 });

/** IST minutes since midnight for a unix-seconds bar time. */
export const istMinutes = (t) => {
  const d = new Date((t + 19800) * 1000);
  return d.getUTCHours() * 60 + d.getUTCMinutes();
};
export const istDay = (t) => Math.floor((t + 19800) / 86400);

/** Validate an order before asking the server for charges. Returns an error string or null. */
export function checkOrder(acc, side, qty, price, product, afterCutoff = false) {
  if (!Number.isInteger(qty) || qty <= 0) return 'Enter a whole-number quantity';
  const signed = side === 'BUY' ? qty : -qty;
  const next = acc.qty + signed;
  if (product === 'CNC' && next < 0) return 'Delivery (CNC) cannot short sell. Use Intraday (MIS) to short.';
  if (product === 'MIS' && afterCutoff && (Math.abs(next) > Math.abs(acc.qty) || Math.sign(next) * Math.sign(acc.qty) < 0)) return 'New intraday (MIS) positions are blocked after 15:20; you can only reduce.';
  const sameWay = acc.qty === 0 || Math.sign(acc.qty) === Math.sign(signed);
  const opening = sameWay ? qty : Math.max(0, qty - Math.abs(acc.qty));   // units that add exposure
  if (opening > 0) {
    const equity = acc.cash + acc.qty * price;
    const lev = product === 'MIS' ? MIS_LEVERAGE : 1;
    if ((Math.abs(next) * price) / lev > equity + 1e-6) return `Not enough buying power (${product === 'MIS' ? '5x intraday leverage' : 'delivery needs full cash'})`;
  }
  return null;
}

/** Apply a fill. `charges` is the server's total for this order. Returns the new account. */
export function applyFill(acc, { side, qty, price, charges, time, reason = '' }) {
  const signed = side === 'BUY' ? qty : -qty;
  let { qty: pos, avg, realized } = acc;
  let closedPnl = null;
  if (pos === 0 || Math.sign(pos) === Math.sign(signed)) {
    avg = (avg * Math.abs(pos) + price * qty) / (Math.abs(pos) + qty);
    pos += signed;
  } else {
    const closing = Math.min(Math.abs(pos), qty);
    closedPnl = (price - avg) * closing * Math.sign(pos);
    realized += closedPnl;
    pos += signed;
    if (pos === 0) avg = 0;
    else if (Math.sign(pos) === Math.sign(signed)) avg = price; // flipped: remainder opens at this price
  }
  realized -= charges;
  const cash = acc.cash - signed * price - charges;
  const net = closedPnl === null ? null : closedPnl - charges;
  const trade = { side, qty, price, charges, time, reason, pnl: net };
  const equity = cash + pos * price;
  const peak = Math.max(acc.peak, equity);
  return {
    ...acc, cash, qty: pos, avg, realized, charges: acc.charges + charges, trades: [trade, ...acc.trades],
    wins: acc.wins + (net !== null && net > 0 ? 1 : 0), losses: acc.losses + (net !== null && net <= 0 ? 1 : 0),
    peak, maxDD: Math.min(acc.maxDD, equity / peak - 1),
  };
}

/** Mark-to-market at a price (for the drawdown curve between trades). */
export function markToMarket(acc, price) {
  const equity = acc.cash + acc.qty * price;
  const peak = Math.max(acc.peak, equity);
  return peak === acc.peak && equity / peak - 1 >= acc.maxDD ? acc : { ...acc, peak, maxDD: Math.min(acc.maxDD, equity / peak - 1) };
}
