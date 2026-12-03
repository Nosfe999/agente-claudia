"""Classify the headline as a claim. Publisher copies never verify causation."""
import re
from .news_provenance import provenance

UNCERTAIN = re.compile(r'\b(rumou?r|alleged|may|might|could|unconfirmed|podría|rumor|presunto)\b', re.I)
REQUEST = re.compile(r'\b(calls? for|urges?|asks?|pide|solicita)\b', re.I)


def classify(item):
    reports = item.get("reports") or [item]
    origins = provenance(reports)
    uncertain = UNCERTAIN.search(item["title"]) or item.get("breaking", {}).get("uncertain_language")
    attributed = bool(origins["publisher_domains"] or origins["possible_shared_origins"])
    status = "reportada por una fuente" if attributed and not uncertain else "sin verificar"
    return {"claim_status":status, "claim_scope":"declaración" if REQUEST.search(item["title"]) else "titular",
            "original_url":item.get("link"), "provenance":origins, "price_claim":"sin verificar",
            "causality":"sin verificar"}


def verify_price_claim(item, snaps):
    """Compare explicitly timed BTC moves with closed endpoints at publication."""
    title = item["title"]
    hours = re.search(r'\b(1|4|24)\s*(?:h\b|hours?\b|horas?\b)', title, re.I)
    pct = re.search(r'(\d+(?:[.,]\d+)?)\s*%', title)
    down = re.search(r'\b(falls?|fell|drops?|dropped|cae|cayó|baja)\b', title, re.I)
    up = re.search(r'\b(rises?|rose|gains?|sube|subió)\b', title, re.I)
    missing = {"status":"sin verificar"}
    if not (item.get("dated") and hours and pct and bool(down) != bool(up) and re.search(r'\b(BTC|bitcoin)\b',title,re.I)):
        return missing
    snap = snaps.get("BTC", {})
    closes = dict(snap.get("closed_prices", []))
    end = max((t for t in closes if 0 <= item["ts"]-t < 900), default=0)
    start = end - int(hours[1])*3600
    if not closes.get(start) or not end:
        return missing
    value = (closes[end]/closes[start]-1)*100
    return {"status":"observada", "symbol":"BTC", "source":snap.get("source"), "start":start, "end":end,
            "open":closes[start], "close":closes[end], "observed_pct":value,
            "reported_pct":float(pct[1].replace(",","."))*(-1 if down else 1), "causality":"sin verificar"}
