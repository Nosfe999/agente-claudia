"""Verify policy-rate changes against a dated Federal Reserve release."""
import re
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from . import primary_evidence

FED_FEED = "https://www.federalreserve.gov/feeds/press_all.xml"
FED_PATH = re.compile(r"/newsevents/pressreleases/monetary(\d{8})[a-z]\.htm")
RATE_DECISION = re.compile(
    r"\bthe committee decided to (lower|raise) the target range for the federal funds rate\b",
    re.I,
)
CONDITIONAL_IMPACT = {
    "lower": "USD podría debilitarse si el recorte sorprende. EUR/USD y oro tendrían sesgo "
             "alcista si ceden el dólar y los rendimientos. BTC, Nasdaq y S&P 500 podrían subir "
             "si mejora el apetito por riesgo, o caer si domina el temor a una recesión.",
    "raise": "USD podría fortalecerse si la suba sorprende. EUR/USD y oro tendrían sesgo "
             "bajista si suben el dólar y los rendimientos. BTC, Nasdaq y S&P 500 podrían "
             "retroceder si se endurecen las condiciones financieras.",
}


def candidate_report(report, now, max_age):
    if report.get("feed_url") != FED_FEED or report.get("date_basis") != "published":
        return None
    link = report.get("link", "")
    if not primary_evidence.allowed(link):
        return None
    url = urlsplit(link)
    match = FED_PATH.fullmatch(url.path)
    if url.hostname != "www.federalreserve.gov" or not match:
        return None
    ts = report["ts"]
    if not 0 <= now - ts <= max_age:
        return None
    if datetime.fromtimestamp(ts, ZoneInfo("America/New_York")).strftime("%Y%m%d") != match[1]:
        return None
    return f"https://{url.hostname}{url.path}"


def verify_rate_change(url, report):
    document = primary_evidence.retrieve(url)
    if document["status"] != "retrieved_for_review":
        return None
    decisions = {m.lower() for m in RATE_DECISION.findall(document["excerpt"])}
    if len(decisions) != 1:
        return None
    decision = decisions.pop()
    return {
        "url": url,
        "published_ts": report["ts"],
        "sha256": document["sha256"],
        "title": "La Fed recorta la tasa" if decision == "lower" else "La Fed sube la tasa",
        "impact": CONDITIONAL_IMPACT[decision],
    }

def fed_owner(published_ts, cutoff_utc=""):
    """Partition events by publication timestamp, with GitHub as the safe default."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", cutoff_utc or ""):
        return "github"
    try:
        cutoff = datetime.fromisoformat(cutoff_utc.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return "github"
    return "cloudflare" if published_ts >= cutoff else "github"
