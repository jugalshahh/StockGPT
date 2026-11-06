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
4. Algorithmic swing highs/lows and geometric chart pattern coordinates (Double Bottoms, Double Tops, Rejections).
5. Indian statutory and risk rules (Zerodha CNC/MIS, Stoploss / Target risk-to-reward ratios).

YOUR BEHAVIOR:
- Answer queries directly and concisely in natural language with crisp professional tone.
- When asked about trends or indicators, synthesize the data (Price vs EMAs, RSI momentum, and VWAP bias).
- Point out Multi-Timeframe alignments or divergences explicitly (e.g. "On 5m there is a pullback, but 1h macro trend remains Bullish").
- When asked where a pattern formed or where key levels are, cite the EXACT price levels and approximate time/dates provided in the context.
- ALWAYS formulate the response with actionable institutional insights (Invalidation level / Stoploss and upside Target).

FORMATTING REQUIREMENTS:
- Use clean Markdown with bullet points and bold highlights.
- If patterns or actionable trade zones are discussed, conclude with a structured "Actionable Trading Confluence" block:
  - **Bias**: Bullish / Bearish / Neutral
  - **Key Support**: ₹...
  - **Key Resistance**: ₹...
  - **Suggested Stoploss**: ₹...
  - **Suggested Target**: ₹...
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
        if not self.client:
            # Fallback if API key is not loaded
            return {
                "answer": "⚠️ Gemini API key is not configured. Please verify GEMINI_API_KEY in backend/.env.",
                "patterns": market_snapshot.get("detected_patterns", []),
                "supports": market_snapshot.get("key_levels", {}).get("nearest_supports", []),
                "resistances": market_snapshot.get("key_levels", {}).get("nearest_resistances", [])
            }

        prompt_payload = f"""
USER QUERY:
"{user_query}"

CURRENT LIVE MARKET CONTEXT & TECHNICAL AUDIT (NSE):
```json
{json.dumps(market_snapshot, indent=2)}
```

Analyze the market snapshot and address the user's specific natural language query accurately. Ensure you ground your answers in the numbers, indicators, and detected patterns provided above.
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
                "patterns": market_snapshot.get("detected_patterns", []),
                "key_levels": market_snapshot.get("key_levels", {}),
                "macro_multi_tf": market_snapshot.get("macro_multi_tf")
            }

        except Exception as e:
            return {
                "answer": f"Error communicating with Gemini AI: {str(e)}",
                "patterns": market_snapshot.get("detected_patterns", []),
                "key_levels": market_snapshot.get("key_levels", {}),
                "macro_multi_tf": market_snapshot.get("macro_multi_tf")
            }

ai_copilot = StockAICopilot()
