"""Evidence gate. RSS headlines alone never authorize an alert."""
import math
import time
from urllib.parse import urlsplit

OFFICIAL = {
    "military": ("defense.gov", "state.gov", "whitehouse.gov"),
    "sanctions": ("treasury.gov", "state.gov", "eia.gov"),
    "corporate": ("sec.gov", "nvidianews.nvidia.com", "news.microsoft.com", "apple.com"),
    "central_bank_emergency": ("federalreserve.gov", "ecb.europa.eu"),
    "financial_crisis": ("fdic.gov", "federalreserve.gov", "ecb.europa.eu"),
    "crypto_security": ("sec.gov", "binance.com", "coinbase.com"),
    "crypto_regulation": ("sec.gov", "treasury.gov", "cftc.gov"),
}
def host(url):
    try:
        p = urlsplit(url)
        return (p.hostname or "").lower() if p.scheme == "https" else ""
    except (ValueError, TypeError):
        return ""

def verify(candidate, evidence=(), now=None):
    """Evidence must come from a trusted retrieval/review pipeline, not an LLM assertion."""
    now = time.time() if now is None else now
    result = {"status":"unverified", "alert_allowed":False, "reason":"missing verified evidence"}
    if not candidate.get("candidate"):
        return dict(result, reason="not a fresh candidate")
    if candidate.get("uncertain_language") or candidate.get("transfer_ambiguity"):
        return dict(result, reason="ambiguous headline")
    # Until an authenticated evidence collector and event matching exist,
    # even supplied evidence is retained for review, never promoted automatically.
    domains = set()
    for e in evidence:
        if not isinstance(e, dict):
            continue
        domain = host(e.get("url",""))
        ts = e.get("event_ts")
        if domain and isinstance(ts,(int,float)) and math.isfinite(ts) and 0 <= now-ts <= 7200:
            domains.add(domain)
    result["review_domains"] = sorted(domains)
    result["reason"] = "manual evidence review required" if domains else result["reason"]
    return result
