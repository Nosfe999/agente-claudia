"""Conservative relevance triage; not a directional signal."""
import re
import time

ALL = ("BTC", "XAUUSD", "EURUSD", "NASDAQ", "SP500")
RULES = (
    ("monetary_policy", r"\b(fomc|federal reserve|fed rate|fed chair|interest rate decision|rate cut|rate hike)\b", ALL, 4),
    ("us_macro", r"\b(nonfarm payrolls|non-farm payrolls|us inflation|u\.s\. inflation|consumer price index|core pce|us jobs report|us cpi)\b", ALL, 4),
    ("euro_macro", r"\b(ecb|european central bank|eurozone inflation|euro area inflation)\b", ("EURUSD","XAUUSD"), 3),
    ("crypto_risk", r"\b(crypto|bitcoin|btc)\b.{0,100}\b(hack|hacked|exploit|liquidations|insolvency|etf flows|etf approval)\b|\b(hack|exploit|liquidations)\b.{0,100}\b(crypto|bitcoin|btc)\b", ("BTC",), 4),
    ("gold", r"\b(gold purchases|gold buying|gold reserves|central bank gold)\b", ("XAUUSD",), 3),
    ("corporate", r"\b(nvidia|microsoft|apple|alphabet|amazon|meta platforms|broadcom)\b.{0,100}\b(earnings|guidance|revenue|profit warning)\b", ("NASDAQ","SP500"), 3),
    ("systemic", r"\b(bank failure|sovereign default|trade war|tariff announcement|military escalation)\b", ALL, 4),
)
DIRECT = {
    "BTC": r"\b(bitcoin|btc)\b",
    "XAUUSD": r"\b(gold|xauusd)\b",
    "EURUSD": r"\b(eur/usd|eurusd|eurozone)\b",
    "NASDAQ": r"\b(nasdaq|nas100|nasdaq 100)\b",
    "SP500": r"\b(s&p 500|sp500|s&p500)\b",
}

def classify(item, now=None):
    now = time.time() if now is None else now
    title = str(item.get("title") or "").lower()
    summary = str(item.get("summary") or "").lower()
    text = title + " " + summary
    scores, reasons = {}, []
    for category, pattern, assets, level in RULES:
        if re.search(pattern, text):
            reasons.append(category)
            for asset in assets:
                scores[asset] = max(scores.get(asset, 0), level)
    for asset, pattern in DIRECT.items():
        if re.search(pattern, title):
            scores[asset] = max(scores.get(asset, 0), 1)
    ts = item.get("ts")
    dated = bool(item.get("dated")) and isinstance(ts, (int, float)) and 0 <= now-ts <= 8*3600
    # Keywords alone never justify a confirmed high-impact alert.
    return {"assets": scores, "categories": reasons, "importance": max(scores.values(), default=0),
            "fresh": dated, "review_required": True, "direction": "unknown",
            "candidate": dated and max(scores.values(), default=0) >= 3}
