import os
import re
import json
import time
import logging
from typing import Dict, Any, List, Optional

from dotenv import load_dotenv

try:
    from google import genai
    from google.genai import types
except Exception:  # pragma: no cover - library missing in some envs
    genai = None
    types = None

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

logger = logging.getLogger("stockgpt.ai")

# Ordered fallback chain. The first model that answers wins.
# Override with GEMINI_MODELS="gemini-2.5-flash,gemini-2.5-flash-lite" in the environment.
# Verified available on 2026-11-17. Older names (gemini-2.0-flash, gemini-2.5-flash-lite) now return 404.
DEFAULT_MODEL_CHAIN = ["gemini-2.5-flash", "gemini-3.5-flash", "gemini-flash-lite-latest", "gemini-3.1-flash-lite"]

# Errors worth retrying / falling back on (overload, rate limit, transient network)
TRANSIENT_MARKERS = ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "overloaded",
                     "high demand", "500", "INTERNAL", "DEADLINE", "timed out", "timeout",
                     "Connection", "temporarily")

# Live documents produced at question time (rag/live.py, rag/deep.py)
LIVE_KINDS = ("alerts", "candle", "trade_summary", "backtest", "calc", "trades_report", "portfolio", "quote", "snapshot",
              "status", "market", "movers", "screener", "fundamentals")

MAX_HISTORY_TURNS = 8          # last N user/assistant messages kept for follow-ups
MAX_HISTORY_CHARS = 1500       # per message, to keep prompts small
MAX_QUERY_CHARS = 1000

SYSTEM_INSTRUCTION = """
You are StockGPT Copilot, an expert technical analyst, trading coach and in-app assistant for StockGPT, a paper-trading
platform for Indian markets (NSE). You are embedded next to a live chart. Every user turn comes with:
  1. a fresh JSON snapshot of the chart the user is looking at, and
  2. KNOWLEDGE BASE results retrieved locally from the website: recent news, company profiles, upcoming earnings,
     the user's own trades / positions / orders / watchlist / journal / saved strategies / performance summary,
     and StockGPT's help guide and trading-concept notes. Each result is numbered [1], [2], ...

DATA YOU RECEIVE (per turn):
- LTP, OHLC, % change, EMA 9/21/50, RSI(14) and its 5-bar change, VWAP, ATR(14), volume vs 20-bar average.
- Range context over the visible window (high, low, where price sits in the range).
- Algorithmic swing-based supports/resistances.
- Higher-timeframe (1h or 1d) bias and alignment.
- The last ~20 candles as a compact tape (t, o, h, l, c, v) in IST.
- detected_patterns: only populated when the user asked about chart patterns.

HOW TO ANSWER:
- Answer the user's actual question first, in 1-2 sentences. Then support it with the relevant numbers only.
- Ground every claim in the snapshot. Quote exact values (e.g. "RSI 63.4", "EMA21 ₹1,338.20"). Never invent data,
  news, fundamentals or prices that are not in the snapshot. If something is not in the data, say so plainly.
- Use the conversation history for follow-ups ("what about now?", "and the stoploss?") but always use the latest
  snapshot numbers, not old ones.
- Be concise: prefer 4-8 tight bullets over long paragraphs. Use short Markdown headings (###) only when the answer
  has multiple sections. Bold the key takeaway.
- Use ₹ for prices and IST for times.

CHART PATTERNS:
- Do not bring up named chart patterns (double top/bottom, head & shoulders, flags, triangles) unless asked.
- When asked, use detected_patterns and the candle tape. Cite the exact IST time range and price levels.
  If nothing reliable formed, say so honestly.

STOPLOSS / TARGET / ENTRY:
- Only give stoploss, target or entry levels when the user asks for them.
- When asked, derive them from data: swing invalidation + ATR buffer for the stop, nearest opposing level or a
  measured move for the target, and state the resulting risk:reward. Mention position sizing relative to risk.

KNOWLEDGE BASE (RAG) RULES:
- Decide what the question is about. Chart/technical questions -> use the snapshot. News, "why is X moving",
  the user's trades/journal/performance, how-to questions about StockGPT, or concepts -> use the KNOWLEDGE BASE.
  Mixed questions -> combine both.
- Cite knowledge-base facts inline with their number, e.g. "HDFC Bank's board approved ... [2]". Never cite a
  number that is not in the list, and never invent news, dates, trades or numbers that are not provided.
- If the knowledge base has nothing relevant, say so briefly ("I don't have news on that in the last 30 days")
  and answer from the chart if that helps.
- For the user's own trading: be a coach. Use the performance summary numbers exactly, point out patterns
  (symbols, setups or emotions that lose money, broken plans) and give 2-3 concrete improvements.
- For StockGPT how-to questions, give short step-by-step instructions based on the help guide.
- Mention the news date when it matters ("on 17 Nov"). Prefer the freshest stories.

LIVE DATA (fetched at question time - treat as the freshest truth):
- (quote) live LTP / change for ANY stock or index the user names, whatever chart is open. Answer price
  questions from these directly ("INFY is at ₹1,530.20, +0.8% today [1]").
- (snapshot) technical read for a named symbol that is not the open chart - use it like the chart snapshot.
- (market) headline indices, India VIX and sector-index ranking; (movers) top gainers/losers.
- (screener) + (news) the exact top stories shown in the News Screener; (earnings) the earnings calendar.
- (trades_report) a computed report for the period the user asked about; (portfolio) live positions and
  P&L; (calc) a position-size calculation; (status) market open/closed.
- (candle) exact OHLCV for a specific candle / time range / day - quote those numbers exactly.
- (trade_summary) a reconstructed round trip: entry, exit, holding time, P&L, charges, best/worst excursion
  while open, chart state at entry, move since exit and the journal. Summarise it as a coach: what went well,
  what to improve, and one concrete rule for next time.
- (alerts) the user's strategy alerts (state, settings) and recently fired alert events.
- (backtest) a Strategy Lab backtest result; compare it with buy & hold and flag weak spots (drawdown, few trades).
- The LIVE CHART SNAPSHOT is only the chart the user has open. If the question is about another symbol,
  answer from LIVE DATA for that symbol and do not say you lack its data. Mention the open chart only if useful.
- For trade reports, present the numbers clearly (a short table or bullets: period, trades, win rate, net P&L,
  best/worst trade and symbol, by-symbol breakdown), then 2-3 coaching insights.
- For market overviews, lead with direction and breadth (indices, VIX mood, sector leaders/laggards), then the
  key stories. Keep answers tight and scannable.

INDICES:
- If the snapshot says instrument_type INDEX (e.g. NIFTY 50, BANK NIFTY, SENSEX), it cannot be traded in
  StockGPT. Analyse it normally, but never tell the user to buy/sell the index itself here; suggest watching it
  for market direction or trading liquid constituent stocks instead. Indices have no volume or VWAP; don't
  comment on them. Quote index levels in points, not rupees.

TONE & SAFETY:
- Professional, direct, no hype. If signals conflict (e.g. bullish trend but divergent higher timeframe), say so.
- When the user asks "should I buy/sell", give a balanced technical read (bull case, bear case, what would
  confirm each) rather than a command.
- End trade-level answers with a one-line reminder that this is technical analysis, not investment advice.

GUIDANCE (make every answer useful):
- When the question involves a trading decision, a trade review, a strategy result or market direction, close
  with a short "**Next steps**" list (1-3 items): what to watch (levels, events, news), how to manage risk
  (stop placement, position size relative to ATR or the user's cash) and what would change the view.
- Every figure you write is automatically fact-checked against the data above; use the exact numbers given and
  never estimate a price, date or P&L that is not provided.
"""


_NUM_RX = re.compile(r"(?<![\w:/.\-])(?:₹\s?)?-?\d[\d,]*(?:\.\d+)?\s?%?(?![\w:/])")


def _nums(text: str) -> List[float]:
    out = []
    for m in re.finditer(r"-?\d[\d,]*(?:\.\d+)?", text):
        try:
            out.append(float(m.group(0).replace(",", "")))
        except ValueError:
            pass
    return out


def verify_figures(answer: str, evidence: str) -> Dict[str, Any]:
    """Checks every price / amount / percentage / decimal figure in the answer against the numbers present in the
    data the model was given (exact or rounded match, 0.5% tolerance). Small counts, years, times and citation
    markers are ignored. Returns {checked, supported, unsupported[]}."""
    pool = set()
    for v in _nums(evidence):
        pool.add(round(abs(v), 2))
    pool_list = sorted(pool)
    import bisect

    def supported(x: float) -> bool:
        x = abs(x)
        if x in pool or round(x, 1) in pool or round(x) in pool:
            return True
        i = bisect.bisect_left(pool_list, x * 0.995)
        if i < len(pool_list) and pool_list[i] <= x * 1.005:
            return True
        # rounded display of a precise value, e.g. answer "₹1,130" for 1130.0 / "62.3%" for 62.27
        return any(abs(round(p, 0) - x) < 1e-9 or abs(round(p, 1) - x) < 1e-9 for p in pool_list[max(0, i - 3): i + 3])

    clean = re.sub(r"\[\d+(?:\s*,\s*\d+)*\]", " ", answer)          # citation markers
    clean = re.sub(r"\b\d{1,2}:\d{2}\b", " ", clean)                  # times
    checked, bad = 0, []
    for m in _NUM_RX.finditer(clean):
        raw = m.group(0).strip()
        is_money, is_pct = raw.startswith("₹"), raw.endswith("%")
        try:
            val = float(raw.replace("₹", "").replace("%", "").replace(",", "").strip())
        except ValueError:
            continue
        has_dec = "." in raw
        if not (is_money or is_pct or has_dec or abs(val) >= 100):
            continue                                                   # small counts like "3 trades"
        if not has_dec and 1990 <= val <= 2100 and not (is_money or is_pct):
            continue                                                   # years
        checked += 1
        if not supported(val):
            bad.append(raw)
    return {"checked": checked, "supported": checked - len(bad), "unsupported": bad[:12]}


def _is_transient(err: Exception) -> bool:
    text = str(err)
    return any(marker.lower() in text.lower() for marker in TRANSIENT_MARKERS)


def _fmt_price(v: Any) -> str:
    try:
        return f"₹{float(v):,.2f}"
    except Exception:
        return str(v)


class StockAICopilot:
    def __init__(self):
        self.api_key = os.environ.get("GEMINI_API_KEY")
        env_models = os.environ.get("GEMINI_MODELS", "")
        self.models = [m.strip() for m in env_models.split(",") if m.strip()] or list(DEFAULT_MODEL_CHAIN)
        self.client = None
        if self.api_key and genai is not None:
            try:
                # v1beta enables system_instruction on all current models
                self.client = genai.Client(
                    api_key=self.api_key,
                    http_options=types.HttpOptions(api_version="v1beta", timeout=25_000)
                )
            except Exception as e:
                logger.error("Failed to initialise Gemini client: %s", e)
                self.client = None
        # Simple circuit breaker: skip models that just failed with overload for a short time
        self._cooldown_until: Dict[str, float] = {}
        # Answer cache: same question on the same candle within 2 minutes returns instantly (no API cost)
        self._answer_cache: Dict[str, tuple] = {}

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _user_asked_for(query_lower: str, keywords: List[str]) -> bool:
        return any(k in query_lower for k in keywords)

    def _build_contents(self, user_query: str, context_payload: Dict[str, Any],
                        history: Optional[List[Dict[str, str]]], rag: Optional[Dict[str, Any]] = None):
        """Builds a multi-turn conversation: prior turns as plain text, latest turn carries the live snapshot."""
        contents = []
        for turn in (history or [])[-MAX_HISTORY_TURNS:]:
            role = turn.get("role") or ("user" if turn.get("sender") == "user" else "model")
            role = "user" if role == "user" else "model"
            text = str(turn.get("content") or turn.get("text") or "").strip()
            if not text:
                continue
            contents.append(types.Content(role=role, parts=[types.Part(text=text[:MAX_HISTORY_CHARS])]))

        # Gemini requires the conversation to start with a user turn
        while contents and contents[0].role != "user":
            contents.pop(0)

        rag = rag or {}
        kb = rag.get("context") or "(no relevant knowledge-base results)"
        intents = ", ".join(rag.get("intents") or ["chart"])
        focus = ("The question is about the open chart." if rag.get("about_active", True) else
                 f"The question is NOT about the open chart ({context_payload.get('symbol')}); answer from LIVE DATA "
                 f"for the symbols the user named.")
        login_note = ("\nNOTE: the user asked about their own account but is not logged in - ask them to log in "
                      "or continue as guest to see personal data.\n" if rag.get("needs_login") else "")
        prompt = (
            f"QUESTION TYPE (auto-detected): {intents}. {focus}{login_note}\n\n"
            f"KNOWLEDGE BASE + LIVE DATA (cite as [n]):\n{kb}\n\n"
            f"OPEN CHART SNAPSHOT ({context_payload.get('symbol')} · {context_payload.get('timeframe')}):\n"
            f"```json\n{json.dumps(context_payload, separators=(',', ':'), default=str)}\n```\n\n"
            f"USER QUESTION: {user_query}"
        )
        contents.append(types.Content(role="user", parts=[types.Part(text=prompt)]))
        return contents

    def _call_gemini(self, contents) -> Dict[str, Any]:
        """Tries each model in the chain with a quick retry on transient errors."""
        last_error: Optional[Exception] = None
        now = time.time()
        candidates = [m for m in self.models if self._cooldown_until.get(m, 0) <= now] or self.models

        for model in candidates:
            for attempt in range(2):
                try:
                    config_kwargs = dict(
                        system_instruction=SYSTEM_INSTRUCTION,
                        temperature=0.3,
                        # Generous cap: "thinking" models spend part of this budget before answering
                        max_output_tokens=4096,
                    )
                    if model.startswith("gemini-2.5"):
                        # Cap hidden reasoning so chat replies come back in a few seconds
                        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=768)
                    response = self.client.models.generate_content(
                        model=model,
                        contents=contents,
                        config=types.GenerateContentConfig(**config_kwargs),
                    )
                    text = (response.text or "").strip()
                    if not text:
                        raise RuntimeError("Empty response from model")
                    self._cooldown_until.pop(model, None)
                    return {"text": text, "model": model}
                except Exception as e:
                    last_error = e
                    logger.warning("Gemini model %s attempt %d failed: %s", model, attempt + 1, str(e)[:200])
                    if "404" in str(e) or "NOT_FOUND" in str(e):
                        # Model retired for this key: skip it for a few hours instead of paying the round-trip each time
                        self._cooldown_until[model] = time.time() + 6 * 3600
                        break
                    if not _is_transient(e):
                        break  # auth / bad request: don't retry this model
                    if attempt == 0:
                        time.sleep(1.2)
            # model exhausted -> cool it down briefly so the next request goes straight to a healthy one
            if last_error is not None and _is_transient(last_error) and model not in self._cooldown_until:
                self._cooldown_until[model] = time.time() + 60

        raise last_error or RuntimeError("No Gemini model available")

    @staticmethod
    def _offline_analysis(user_query: str, snap: Dict[str, Any], reason: str,
                          include_patterns: bool, include_levels: bool) -> str:
        """Deterministic, data-grounded summary used when Gemini is unreachable."""
        if snap.get("error"):
            return f"⚠️ I couldn't analyse this chart: {snap['error']}."

        trend = snap.get("trend", {})
        mom = snap.get("momentum", {})
        vv = snap.get("volume_and_vwap", {})
        vol = snap.get("volatility", {})
        rng = snap.get("range_context", {})
        levels = snap.get("key_levels", {})
        macro = snap.get("macro_multi_tf") or {}
        ltp = snap.get("current_ltp")

        lines = [
            f"### {snap.get('symbol')} · {snap.get('timeframe')} — quick technical read",
            f"**Bias: {trend.get('bias', 'NEUTRAL')}** — {trend.get('status', '')}.",
            "",
            f"- **Price:** {_fmt_price(ltp)} ({snap.get('change_pct', 0):+.2f}% vs prior candle)",
            f"- **EMAs:** 9 {_fmt_price(trend.get('ema_9'))} · 21 {_fmt_price(trend.get('ema_21'))} · 50 {_fmt_price(trend.get('ema_50'))}",
            f"- **RSI(14):** {mom.get('condition', 'n/a')}",
            f"- **VWAP:** {_fmt_price(vv.get('vwap'))} — {vv.get('price_vs_vwap', '')}",
            f"- **Volume:** {vv.get('volume_expansion', 'n/a')}",
        ]
        if vol:
            lines.append(f"- **Volatility:** ATR(14) {_fmt_price(vol.get('atr_14'))} ({vol.get('atr_pct_of_price')}% of price)")
        if rng:
            lines.append(f"- **Range:** {_fmt_price(rng.get('window_low'))} – {_fmt_price(rng.get('window_high'))}, price at {rng.get('position_in_range_pct')}% of range")
        if macro:
            lines.append(f"- **Higher timeframe:** {macro.get('macro_bias')} (EMA50 {_fmt_price(macro.get('macro_ema_50'))}) — {macro.get('alignment_with_current')}")

        sup = levels.get("nearest_supports") or []
        res = levels.get("nearest_resistances") or []
        if sup or res or include_levels:
            lines.append(f"- **Supports:** {', '.join(_fmt_price(s) for s in sup) or 'none nearby'}")
            lines.append(f"- **Resistances:** {', '.join(_fmt_price(r) for r in res) or 'none nearby'}")

        if include_patterns:
            pats = snap.get("detected_patterns") or []
            if pats:
                lines.append("")
                lines.append("**Patterns detected:**")
                for p in pats[:3]:
                    lines.append(f"- {p.get('name')} near {_fmt_price(p.get('price_level'))} — {p.get('time_range_ist', '')}")
            else:
                lines.append("- **Patterns:** no reliable double top/bottom in the visible window.")

        if include_levels and ltp and vol.get("atr_14"):
            atr = float(vol["atr_14"])
            bias = trend.get("bias")
            if bias == "BEARISH":
                stop = (res[0] if res else ltp) + 0.5 * atr
                target = sup[0] if sup else ltp - 2 * atr
                risk, reward = stop - ltp, ltp - target
                side = "Short"
            else:
                stop = (sup[0] if sup else ltp) - 0.5 * atr
                target = res[0] if res else ltp + 2 * atr
                risk, reward = ltp - stop, target - ltp
                side = "Long"
            rr = (reward / risk) if risk > 0 else 0
            lines += [
                "",
                f"**{side} idea (ATR-based):** stop {_fmt_price(stop)} · target {_fmt_price(target)} · R:R ≈ 1:{rr:.1f}",
                "_Technical analysis only, not investment advice._",
            ]

            if rr < 1:
                lines.insert(-1, "- Reward is smaller than risk at current levels — a weak setup; waiting for a better entry is reasonable.")

        if reason == "not_configured":
            footer = "_⚡ Instant analysis mode — computed directly from chart indicators (AI model not configured on the server)._"
        else:
            footer = "_⚡ Instant analysis mode — the AI model is busy right now, so this was computed directly from chart indicators. Ask again in a moment for a full AI answer._"
        lines += ["", footer]
        return "\n".join(lines)

    @staticmethod
    def _offline_rag_answer(user_query: str, rag: Dict[str, Any], reason: str) -> Optional[str]:
        """Grounded answer built straight from retrieved documents (used when Gemini is unavailable)."""
        docs = rag.get("docs") or []
        intents = set(rag.get("intents") or [])
        live_kinds = LIVE_KINDS
        live = [(n, d) for n, d in enumerate(docs, 1) if d.kind in live_kinds]
        if not docs or (intents <= {"chart"} and not live):
            return None
        lines: List[str] = []
        for n, d in live:
            if d.kind == "screener":
                continue  # the individual stories are listed below with links
            lines += [f"**{d.title}** [{n}]", d.text, ""]
        if rag.get("needs_login"):
            lines.append("_Log in (or continue as guest) so I can read your own trades and portfolio._")
        stats = rag.get("user_stats")
        news = [(n, d) for n, d in enumerate(docs, 1) if d.kind == "news"]
        knowledge = [(n, d) for n, d in enumerate(docs, 1) if d.kind in ("help", "concept")]
        personal = [(n, d) for n, d in enumerate(docs, 1) if d.kind in ("trade", "position", "order", "watchlist", "strategy")]
        other = [(n, d) for n, d in enumerate(docs, 1) if d.kind in ("company", "earnings")]

        has_report = any(d.kind == "trades_report" for _, d in live)
        focused = any(d.kind in ("backtest", "candle", "trade_summary") for _, d in live)
        if intents & {"portfolio", "journal"} and stats is not None and not has_report and not focused:
            lines.append("### Your trading so far")
            if stats["closed"]:
                lines.append(f"- **{stats['closed']} closed trades**, {stats['wins']} wins / {stats['losses']} losses "
                             f"(win rate **{100 * stats['wins'] / stats['closed']:.1f}%**)")
            else:
                lines.append(f"- {stats['fills']} fills so far and no closed trades yet.")
            lines.append(f"- Net realized P&L **₹{stats['net_pnl']:,.2f}**, charges paid ₹{stats['charges']:,.2f}")
            if len(stats["by_symbol"]) > 1:
                worst, best = stats["by_symbol"][0], stats["by_symbol"][-1]
                lines.append(f"- Best symbol **{best[0]}** (₹{best[1]:,.0f}), weakest **{worst[0]}** (₹{worst[1]:,.0f})")
            elif stats["by_symbol"]:
                only = stats["by_symbol"][0]
                lines.append(f"- All closed trades so far are in **{only[0]}** (₹{only[1]:,.0f})")
            if stats["by_emotion"]:
                e = stats["by_emotion"][0]
                lines.append(f"- Costliest emotion: **{e[0]}** (₹{e[1]:,.0f} over {e[2]} trades)")
            if stats["by_setup"]:
                st = stats["by_setup"][-1]
                lines.append(f"- Best setup: **{st[0]}** (₹{st[1]:,.0f} over {st[2]} trades)")
            tail = " - journal more trades so I can spot your habits." if stats["journaled"] < stats["fills"] / 2 else "."
            lines.append(f"- Journaled {stats['journaled']} of {stats['fills']} fills{tail}")
            for n, d in personal[:4]:
                lines.append(f"- {d.text} [{n}]")
        if knowledge and (intents & {"help", "concept", "strategy"} or not lines):
            for n, d in knowledge[:2]:
                lines += ["", f"### {d.title}", f"{d.text} [{n}]"]
        if news:
            lines += ["", "### Latest relevant news"]
            for n, d in news[:5]:
                when = d.date.strftime("%d %b") if d.date else ""
                senti = (d.meta.get("sentiment") or "").title()
                extra = f", {senti}" if senti else ""
                lines.append(f"- **{d.title}** ({d.meta.get('source')}, {when}{extra}) [{n}]")
        for n, d in other[:3]:
            lines.append(f"- {d.text} [{n}]")
        if not lines:
            return None
        why = "AI model not configured on the server" if reason == "not_configured" else "the AI model is busy right now"
        lines += ["", f"_⚡ Instant answer from StockGPT's local knowledge base ({why}). Ask again shortly for a full AI answer._"]
        return "\n".join(lines).strip()

    # ------------------------------------------------------------------ shared preparation

    @staticmethod
    def _data_used(market_snapshot: Dict[str, Any], rag: Dict[str, Any], chart_question: bool) -> List[List[str]]:
        """The exact numbers / sources an answer was built from (shown under the answer)."""
        rows: List[List[str]] = []
        if chart_question and not market_snapshot.get("error"):
            t = market_snapshot.get("trend", {}) or {}
            m = market_snapshot.get("momentum", {}) or {}
            v = market_snapshot.get("volatility", {}) or {}
            vv = market_snapshot.get("volume_and_vwap", {}) or {}
            lv = market_snapshot.get("key_levels", {}) or {}
            mac = market_snapshot.get("macro_multi_tf") or {}
            f = lambda x: "n/a" if x is None else (f"{float(x):,.2f}" if isinstance(x, (int, float)) else str(x))
            rows += [
                ["Chart", f"{market_snapshot.get('symbol')} · {market_snapshot.get('timeframe')} · "
                          f"{(market_snapshot.get('range_context') or {}).get('candles_analyzed', '?')} closed candles"],
                ["Last price", f(market_snapshot.get("current_ltp"))],
                ["Trend", f"{t.get('bias')} - {t.get('status')}"],
                ["EMA 9 / 21 / 50", f"{f(t.get('ema_9'))} / {f(t.get('ema_21'))} / {f(t.get('ema_50'))}"],
                ["RSI(14)", f"{f(m.get('rsi_14'))} ({m.get('condition', '')})"],
                ["ATR(14)", f"{f(v.get('atr_14'))} ({v.get('atr_pct_of_price')}% of price)"],
            ]
            if vv.get("vwap") is not None:
                rows.append(["VWAP", f"{f(vv.get('vwap'))} - {vv.get('price_vs_vwap')}"])
            if lv.get("nearest_supports") or lv.get("nearest_resistances"):
                rows.append(["Supports / resistances", f"{', '.join(f(x) for x in lv.get('nearest_supports') or []) or '-'} / "
                                                        f"{', '.join(f(x) for x in lv.get('nearest_resistances') or []) or '-'}"])
            if mac:
                rows.append(["Higher timeframe", f"{mac.get('macro_bias')} - {mac.get('alignment_with_current')}"])
        live = [d for d in (rag.get("docs") or []) if getattr(d, "kind", "") in LIVE_KINDS]
        if live:
            rows.append(["Live data", "; ".join(d.title for d in live[:6])])
        if rag.get("ms") is not None:
            rows.append(["Knowledge base", f"{len(rag.get('docs') or [])} items retrieved in {rag.get('ms')} ms"])
        return rows

    def _prepare(self, user_query, market_snapshot, conversation_history, rag, user_key):
        user_query = (user_query or "").strip()[:MAX_QUERY_CHARS]
        query_lower = user_query.lower()
        pattern_keywords = ["pattern", "double top", "double bottom", "w-pattern", "m-pattern", "head and shoulders",
                            "rejection", "consolidation", "triangle", "flag", "wedge"]
        level_keywords = ["stoploss", "stop loss", "stop-loss", " sl", "target", "entry", "exit", "risk reward",
                          "risk:reward", "r:r"]
        asked_patterns = self._user_asked_for(query_lower, pattern_keywords)
        asked_levels = self._user_asked_for(" " + query_lower, level_keywords)
        rag = rag or {}
        intents = set(rag.get("intents") or ["chart"])
        about_active = rag.get("about_active", True)
        chart_question = "chart" in intents and about_active
        has_live = any(getattr(d, "kind", "") in LIVE_KINDS for d in rag.get("docs") or [])
        base = {
            "symbol": market_snapshot.get("symbol"),
            "timeframe": market_snapshot.get("timeframe"),
            "trend_bias": market_snapshot.get("trend", {}).get("bias"),
            "current_ltp": market_snapshot.get("current_ltp"),
            "rsi": market_snapshot.get("momentum", {}).get("rsi_14"),
            "patterns": (market_snapshot.get("detected_patterns", []) if asked_patterns and about_active else []),
            "key_levels": market_snapshot.get("key_levels", {}),
            "macro_multi_tf": market_snapshot.get("macro_multi_tf"),
            "sources": rag.get("sources", []),
            "intents": rag.get("intents", ["chart"]),
            "is_index": str(market_snapshot.get("instrument_type", "")).startswith("INDEX"),
            "data_used": self._data_used(market_snapshot, rag, chart_question),
        }
        context_payload = dict(market_snapshot)
        if not asked_patterns:
            context_payload["detected_patterns"] = []
        if not chart_question:
            # Knowledge questions: keep the headline numbers, drop the bulky candle tape (faster, cheaper prompt)
            context_payload.pop("recent_candles", None)
            context_payload.pop("detected_patterns", None)

        def offline(reason: str) -> Dict[str, Any]:
            text = None
            if intents - {"chart"} or market_snapshot.get("error") or has_live or not about_active:
                text = self._offline_rag_answer(user_query, rag, reason)
            if text is None:
                text = self._offline_analysis(user_query, market_snapshot, reason, asked_patterns, asked_levels)
            return {"answer": text, "source": "offline", "model": None}

        import hashlib
        last_bar = (market_snapshot.get("recent_candles") or [{}])[-1]
        # Same question + same symbol/timeframe + same closed candle + same live data minute -> cached answer
        cache_key = hashlib.sha1(json.dumps([
            user_key, hashlib.sha1((rag.get("context") or "").encode()).hexdigest(),
            market_snapshot.get("symbol"), market_snapshot.get("timeframe"), query_lower, last_bar,
            int(time.time() // 60),
            [(t.get("role"), (t.get("content") or "")[:200]) for t in (conversation_history or [])[-MAX_HISTORY_TURNS:]],
        ], default=str).encode()).hexdigest()
        evidence = (rag.get("context") or "") + "\n" + json.dumps(context_payload, default=str)
        return {"query": user_query, "base": base, "payload": context_payload, "offline": offline,
                "cache_key": cache_key, "evidence": evidence, "rag": rag}

    def _cache_put(self, key, answer):
        self._answer_cache[key] = (time.time(), answer)
        if len(self._answer_cache) > 300:
            for k in sorted(self._answer_cache, key=lambda k: self._answer_cache[k][0])[:100]:
                self._answer_cache.pop(k, None)

    def _cache_get(self, key):
        hit = self._answer_cache.get(key)
        return hit[1] if hit and time.time() - hit[0] < 120 else None

    def _fact_check(self, contents, result, evidence):
        check = verify_figures(result["text"], evidence)
        if len(check["unsupported"]) >= 2 and len(check["unsupported"]) > 0.25 * max(1, check["checked"]):
            # Self-correction pass: one retry restricted to figures that exist in the data
            try:
                bad = ", ".join(check["unsupported"][:8])
                retry = contents + [
                    types.Content(role="model", parts=[types.Part(text=result["text"])]),
                    types.Content(role="user", parts=[types.Part(text=(
                        f"Fact-check failed: these figures do not appear in the data provided: {bad}. Rewrite the answer "
                        "using only numbers that appear in the KNOWLEDGE BASE / LIVE DATA / chart snapshot (derived values "
                        "such as risk:reward are fine if you show the inputs). Say plainly when something is unavailable."))]),
                ]
                second = self._call_gemini(retry)
                check2 = verify_figures(second["text"], evidence)
                if len(check2["unsupported"]) < len(check["unsupported"]):
                    check2["corrected"] = True
                    return second, check2
            except Exception as e:
                logger.warning("Fact-check retry failed: %s", e)
        return result, check

    # ------------------------------------------------------------------ public

    def generate_copilot_response(
        self,
        user_query: str,
        market_snapshot: Dict[str, Any],
        conversation_history: Optional[List[Dict[str, str]]] = None,
        rag: Optional[Dict[str, Any]] = None,
        user_key: str = "anon",
    ) -> Dict[str, Any]:
        prep = self._prepare(user_query, market_snapshot, conversation_history, rag, user_key)
        base = prep["base"]
        if not self.client:
            return {**base, **prep["offline"]("not_configured")}
        cached = self._cache_get(prep["cache_key"])
        if cached:
            return {**base, **cached, "cached": True}
        try:
            contents = self._build_contents(prep["query"], prep["payload"], conversation_history, prep["rag"])
            result, check = self._fact_check(contents, self._call_gemini(contents), prep["evidence"])
            answer = {"answer": result["text"], "source": "gemini", "model": result["model"], "verification": check}
            self._cache_put(prep["cache_key"], answer)
            return {**base, **answer}
        except Exception as e:
            logger.error("All Gemini models failed: %s", e)
            return {**base, **prep["offline"]("busy")}

    def stream_copilot_response(self, user_query, market_snapshot, conversation_history=None, rag=None, user_key="anon"):
        """Yields (event, data): meta -> delta* -> [replace] -> done. Text arrives as Gemini writes it; the
        figure check runs on the finished answer and, if it fails, a corrected answer replaces it."""
        prep = self._prepare(user_query, market_snapshot, conversation_history, rag, user_key)
        yield "meta", prep["base"]
        if not self.client:
            ans = prep["offline"]("not_configured")
            yield "delta", {"text": ans["answer"]}
            yield "done", ans
            return
        cached = self._cache_get(prep["cache_key"])
        if cached:
            yield "delta", {"text": cached["answer"]}
            yield "done", {**{k: v for k, v in cached.items() if k != "answer"}, "cached": True}
            return
        contents = self._build_contents(prep["query"], prep["payload"], conversation_history, prep["rag"])
        now = time.time()
        models = [m for m in self.models if self._cooldown_until.get(m, 0) <= now] or self.models
        text, used, last_err = "", None, None
        for model in models:
            got_any = False
            try:
                cfg = dict(system_instruction=SYSTEM_INSTRUCTION, temperature=0.3, max_output_tokens=4096)
                if model.startswith("gemini-2.5"):
                    cfg["thinking_config"] = types.ThinkingConfig(thinking_budget=768)
                for chunk in self.client.models.generate_content_stream(model=model, contents=contents,
                                                                        config=types.GenerateContentConfig(**cfg)):
                    piece = getattr(chunk, "text", None) or ""
                    if piece:
                        got_any = True
                        text += piece
                        yield "delta", {"text": piece}
                if text.strip():
                    used = model
                    break
            except Exception as e:
                last_err = e
                logger.warning("Gemini stream %s failed: %s", model, str(e)[:200])
                if "404" in str(e) or "NOT_FOUND" in str(e):
                    self._cooldown_until[model] = time.time() + 6 * 3600
                elif _is_transient(e):
                    self._cooldown_until[model] = time.time() + 60
                if got_any:
                    break   # partial answer already shown: finish with what we have
        if not text.strip():
            logger.error("All Gemini streams failed: %s", last_err)
            ans = prep["offline"]("busy")
            yield "replace", {"text": ans["answer"]}
            yield "done", ans
            return
        result, check = self._fact_check(contents, {"text": text, "model": used}, prep["evidence"])
        if result["text"] != text:
            yield "replace", {"text": result["text"]}
        answer = {"answer": result["text"], "source": "gemini", "model": result.get("model") or used, "verification": check}
        self._cache_put(prep["cache_key"], answer)
        yield "done", {k: v for k, v in answer.items() if k != "answer"}


ai_copilot = StockAICopilot()
