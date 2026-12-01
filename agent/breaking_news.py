"""Candidate detection only; never authorizes a push or a trade."""
import re
import time

ALL = ("BTC", "XAUUSD", "EURUSD", "NASDAQ", "SP500")
RULES = (
    ("military", r"\b(declares war|declared war|launches (?:military |air)?strikes|invades|military invasion|military escalation)\b", ALL),
    ("sanctions", r"\b(imposes sanctions|new sanctions|trade embargo|closes (?:the )?strait of hormuz|oil supply disruption)\b", ALL),
    ("crypto_security", r"\b(bitcoin|crypto|binance|coinbase|stablecoin|exchange)\b.{0,100}\b(hacked|hack|exploit|insolvent|insolvency|depeg|bankruptcy|withdrawals suspended)\b", ("BTC",)),
    ("crypto_sale", r"\b(bitcoin|btc|crypto whale|whale)\b.{0,100}\b(sells|sold|sell-off|dumped|liquidated|liquidations)\b|\b(sells|sold|dumped|liquidated)\b.{0,100}\b(bitcoin|btc)\b", ("BTC",)),
    ("crypto_regulation", r"\b(bans|prohibits|outlaws)\b.{0,80}\b(bitcoin|crypto)\b", ("BTC",)),
    ("corporate", r"\b(nvidia|microsoft|apple|alphabet|amazon|meta platforms|broadcom|tesla)\b.{0,120}\b(ceo|chief executive|bankruptcy|fraud|insolvency|merger)\b|\b(ceo|chief executive)\b.{0,120}\b(nvidia|microsoft|apple|alphabet|amazon|meta platforms|broadcom|tesla)\b", ("NASDAQ","SP500")),
    ("financial_crisis", r"\b(bank collapse|bank failure|bank run|sovereign default|systemic liquidity crisis)\b", ALL),
    ("central_bank_emergency", r"\b(emergency rate cut|emergency rate hike|emergency rate decision|emergency liquidity intervention)\b", ALL),
)
UNCERTAIN = r"\b(rumou?r|unconfirmed|could|might|may|reportedly|denies|denied|false|hypothetical|if|not|no plans|anniversary)\b|\?"
CORPORATE_EVENT = r"\b(fired|ousted|dismissed|resigns|resigned|steps down|removed|fraud|bankruptcy|insolvency|merger)\b"
TRANSFER = r"\b(transfer|transferred|moves|moved|deposit|deposited|wallet)\b"

def detect(item, now=None):
    now = time.time() if now is None else now
    title = str(item.get("title") or "").lower()
    ts = item.get("ts")
    fresh = item.get("dated") is True and isinstance(ts,(int,float)) and 0 <= now-ts <= 7200
    categories, assets = [], set()
    for category, pattern, affected in RULES:
        if not re.search(pattern, title):
            continue
        if category == "corporate" and not re.search(CORPORATE_EVENT, title):
            continue
        categories.append(category)
        assets.update(affected)
    uncertain = bool(re.search(UNCERTAIN, title))
    transfer = bool(re.search(TRANSFER, title)) and "crypto_sale" in categories
    return {"categories": categories, "assets": sorted(assets), "fresh": fresh,
            "candidate": bool(categories) and fresh,
            "uncertain_language": uncertain, "transfer_ambiguity": transfer,
            "verification_required": True, "magnitude_verified": False,
            "alert_allowed": False, "direction": "unknown"}
