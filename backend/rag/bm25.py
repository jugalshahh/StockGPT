"""
Tiny, dependency-free BM25 search engine used by the Copilot's local RAG.

Why BM25 and not embeddings: it runs in-process with zero extra packages or model downloads, indexes
thousands of documents in well under a second, answers queries in ~1 ms and is very strong on the
keyword-heavy questions traders ask (tickers, company names, "repo rate", "stop loss", "MIS").
Domain synonyms below cover the most common vocabulary gaps.
"""
import heapq
import math
import re
from collections import Counter, defaultdict
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

_TOKEN_RX = re.compile(r"[a-z0-9]+(?:[&.][a-z0-9]+)*")

STOPWORDS = frozenset("""
a an the and or but if then else of to in on at by for with from into onto over under about as is are was were be been
being am do does did doing have has had having i me my mine we our ours you your yours he him his she her they them their
it its this that these those there here what which who whom whose when where why how all any both each few more most other
some such no nor not only own same so than too very can will just should would could may might must shall s t don now
also get got give tell show let please want need like know think make much many one two us im ive whats hows
""".split())

# Query-time expansions: what users type -> words the documents actually use
SYNONYMS: Dict[str, List[str]] = {
    "rbi": ["reserve", "bank", "repo", "monetary"],
    "fed": ["federal", "reserve", "fomc", "powell"],
    "repo": ["rbi", "rate", "policy"],
    "inflation": ["cpi", "wpi", "price"],
    "result": ["earning", "quarter", "profit", "revenue"],
    "earning": ["result", "quarter", "profit"],
    "profit": ["pnl", "gain", "earning"],
    "pnl": ["profit", "loss", "realized"],
    "loss": ["pnl", "losing", "stop"],
    "sl": ["stop", "stoploss"],
    "stoploss": ["stop", "loss", "sl"],
    "intraday": ["mis", "square"],
    "mis": ["intraday"],
    "delivery": ["cnc"],
    "cnc": ["delivery"],
    "crude": ["oil", "brent"],
    "oil": ["crude", "brent"],
    "gold": ["bullion"],
    "rupee": ["inr", "usd", "currency"],
    "ipo": ["listing", "offer"],
    "tariff": ["trade", "duty", "export"],
    "backtest": ["strategy", "lab"],
    "strategy": ["backtest", "rule"],
    "journal": ["setup", "emotion", "lesson", "mistake"],
    "mistake": ["lesson", "journal"],
    "charge": ["brokerage", "stt", "tax", "fee"],
    "brokerage": ["charge", "fee"],
    "tax": ["stt", "gst", "charge"],
    "index": ["nifty", "sensex"],
    "nifty": ["index", "nifty50"],
    "bank": ["banking", "lender"],
    "it": ["software", "tech"],
    "pharma": ["drug", "healthcare"],
    "auto": ["vehicle", "car"],
}


def stem(tok: str) -> str:
    """Very light stemmer: enough to match 'earnings'/'earning', 'falls'/'fall', 'banking'/'bank'."""
    if len(tok) <= 3 or tok.isdigit():
        return tok
    for suf in ("ings", "ing", "edly", "ies", "es", "ed", "s"):
        if tok.endswith(suf) and len(tok) - len(suf) >= 3:
            base = tok[: -len(suf)]
            if suf == "ies":
                base += "y"
            return base
    return tok


def tokenize(text: str) -> List[str]:
    return [stem(t) for t in _TOKEN_RX.findall((text or "").lower()) if t not in STOPWORDS]


# Words that describe the *kind* of question, not its subject ("latest news on X") - dropped from search terms
QUERY_FILLER = frozenset(stem(w) for w in """
latest news update updates today recent recently current currently happening going happened headline headlines
anything something stuff info information detail details explain tell about regarding
""".split())


def expand_query(tokens: Sequence[str]) -> List[Tuple[str, float]]:
    """Original terms weigh 1.0, synonyms 0.4 (so they help recall without dominating ranking)."""
    seen: Dict[str, float] = {}
    tokens = [t for t in tokens if t not in QUERY_FILLER] or list(tokens)
    for t in tokens:
        seen[t] = max(seen.get(t, 0), 1.0)
        for syn in SYNONYMS.get(t, []):
            s = stem(syn)
            seen[s] = max(seen.get(s, 0), 0.4)
    return list(seen.items())


class BM25Index:
    """Inverted-index BM25 (Okapi). Build once, query many times; rebuild to refresh."""

    def __init__(self, k1: float = 1.4, b: float = 0.72):
        self.k1, self.b = k1, b
        self.postings: Dict[str, List[Tuple[int, int]]] = {}
        self.doc_len: List[int] = []
        self.avgdl = 1.0
        self.idf: Dict[str, float] = {}

    def build(self, docs_tokens: Iterable[List[str]]) -> "BM25Index":
        postings: Dict[str, List[Tuple[int, int]]] = defaultdict(list)
        lens = []
        for i, toks in enumerate(docs_tokens):
            lens.append(len(toks))
            for term, tf in Counter(toks).items():
                postings[term].append((i, tf))
        n = max(1, len(lens))
        self.postings = dict(postings)
        self.doc_len = lens
        self.avgdl = (sum(lens) / n) or 1.0
        self.idf = {t: math.log(1 + (n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in self.postings.items()}
        return self

    def __len__(self):
        return len(self.doc_len)

    def search(self, query_terms: List[Tuple[str, float]], k: int = 10,
               allow: Optional[Callable[[int], bool]] = None,
               boost: Optional[Callable[[int], float]] = None) -> List[Tuple[int, float]]:
        scores: Dict[int, float] = defaultdict(float)
        k1, b, avgdl = self.k1, self.b, self.avgdl
        for term, weight in query_terms:
            plist = self.postings.get(term)
            if not plist:
                continue
            idf = self.idf[term] * weight
            for doc, tf in plist:
                dl = self.doc_len[doc]
                scores[doc] += idf * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * dl / avgdl))
        if allow:
            scores = {d: s for d, s in scores.items() if allow(d)}
        if boost:
            scores = {d: s * boost(d) for d, s in scores.items()}
        return heapq.nlargest(k, scores.items(), key=lambda x: x[1])
