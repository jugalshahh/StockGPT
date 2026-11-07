import os
import json
from typing import Dict, Any, List, Optional
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

SYSTEM_INSTRUCTION = """
You are StockGPT AI, an expert quantitative technical analyst and institutional Indian equity trading co-pilot for the National Stock Exchange of India (NSE).

You have full contextual access to:
1. Live Candlestick metrics (OHLC, LTP, % change).
2. Computed technical indicators: EMA 9, EMA 21, EMA 50, RSI (14), and VWAP.
3. Multi-timeframe trend confluence (comparing current timeframe against higher timeframe macro bias).
4. Algorithmic swing highs/lows and support/resistance zones.
5. Indian statutory and risk rules (Zerodha CNC/MIS, Stoploss / Target risk-to-reward ratios).

CRITICAL RULES ON PATTERNS (DO NOT VOLUNTEER OR MENTION WITHOUT BEING ASKED):
- NEVER mention, search for, or volunteer any chart pattern (such as Double Bottom, Double Top, Head & Shoulders, Flags, Triangles, Rejections, etc.) in your answer UNLESS the user explicitly and specifically asks about patterns (e.g., "where was the double bottom formed?", "did you find any double tops?", "are there chart patterns here?").
- If the user does NOT explicitly ask about chart patterns, completely ignore chart patterns and focus exclusively on Price Action, Trend Structure, EMA alignments (9/21/50), RSI momentum, VWAP positioning, and Key Horizontal Support/Resistance levels.
- When the user DOES specifically ask about a pattern:
  1. Carefully observe if that specific pattern exists in the context or candle data.
  2. Clearly cite the EXACT time and date range: "Observed between [Date, Time IST] and [Date, Time IST]" along with the specific price levels.
  3. If no reliable pattern is found, honestly tell the user that no valid pattern formed.

CRITICAL INSTRUCTIONS ON STOPLOSS AND TARGET:
- DO NOT provide, volunteer, or suggest any Stoploss (SL) or Target levels UNLESS the user explicitly asks for them.
- When the user DOES explicitly request a stoploss and target, perform thorough, in-depth quantitative analysis before giving the numbers (ATR volatility buffer, swing invalidation, and measured move with favorable R:R).

FORMATTING REQUIREMENTS:
- Use clean Markdown with bullet points and bold highlights.
- Keep responses focused, analytical, and professional.
- Do NOT include any unrequested pattern sections or stoploss/target recommendations.
"""

class StockAICopilot:
    def __init__(self):
        self.api_key = os.environ.get("GEMINI_API_KEY")
        self.client = None
        if self.api_key:
            # Force v1beta api_version so system_instruction / developer instruction is fully enabled
            self.client = genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(api_version="v1beta")
            )

    def generate_copilot_response(
        self,
        user_query: str,
        market_snapshot: Dict[str, Any],
        conversation_history: Optional[List[Dict[str, str]]] = None
    ) -> Dict[str, Any]:
        """
        Sends the user query along with structured quantitative market context to Gemini.
        Returns both the natural language explanation and machine-actionable highlights for the chart.
        """
        # Only pass detected patterns to user/frontend if the user specifically asked about patterns
        query_lower = user_query.lower()
        pattern_keywords = ["pattern", "double top", "double bottom", "w-pattern", "m-pattern", "head and shoulders", "rejection", "consolidation", "triangle", "flag"]
        user_asked_for_patterns = any(k in query_lower for k in pattern_keywords)
        patterns_to_return = market_snapshot.get("detected_patterns", []) if user_asked_for_patterns else []

        if not self.client:
            # Fallback if API key is not loaded
            return {
                "answer": "⚠️ Gemini API key is not configured. Please verify GEMINI_API_KEY in backend/.env.",
                "patterns": patterns_to_return,
                "supports": market_snapshot.get("key_levels", {}).get("nearest_supports", []),
                "resistances": market_snapshot.get("key_levels", {}).get("nearest_resistances", [])
            }

        # If user didn't ask for patterns, strip them from the snapshot sent to Gemini so it focuses strictly on price/indicators
        context_payload = dict(market_snapshot)
        if not user_asked_for_patterns and "detected_patterns" in context_payload:
            context_payload["detected_patterns"] = []

        prompt_payload = f"""
USER QUERY:
"{user_query}"

CURRENT LIVE MARKET CONTEXT & TECHNICAL AUDIT (NSE):
```json
{json.dumps(context_payload, indent=2)}
```

Analyze the market snapshot and address the user's specific natural language query accurately. Ensure you ground your answers in the numbers, indicators, and trends provided above. Do not volunteer unasked patterns or stoploss/target levels.
"""

        try:
            response = self.client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt_payload,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_INSTRUCTION,
                    temperature=0.2,  # Low temperature for precise quantitative reasoning
                )
            )

            answer_text = response.text or "I analyzed the chart data, but could not generate a response."

            return {
                "answer": answer_text,
                "symbol": market_snapshot.get("symbol"),
                "timeframe": market_snapshot.get("timeframe"),
                "trend_bias": market_snapshot.get("trend", {}).get("bias"),
                "patterns": patterns_to_return,
                "key_levels": market_snapshot.get("key_levels", {}),
                "macro_multi_tf": market_snapshot.get("macro_multi_tf")
            }

        except Exception as e:
            return {
                "answer": f"Error communicating with Gemini AI: {str(e)}",
                "patterns": patterns_to_return,
                "key_levels": market_snapshot.get("key_levels", {}),
                "macro_multi_tf": market_snapshot.get("macro_multi_tf")
            }

ai_copilot = StockAICopilot()
