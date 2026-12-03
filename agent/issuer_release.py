"""Confirm publication of a material issuer report via its official feed and document."""
import re
from urllib.parse import urlsplit
from . import primary_evidence, config

ISSUERS = {
    "https://nvidianews.nvidia.com/cats/press_release.xml": (
        "NVIDIA", "nvidianews.nvidia.com", "/news/", r"NVIDIA Announces Financial Results for (First|Second|Third|Fourth) Quarter"),
    "https://www.apple.com/newsroom/rss-feed.rss": (
        "Apple", "www.apple.com", "/newsroom/", r"Apple reports (first|second|third|fourth) quarter results"),
    "https://apps.bea.gov/rss/rss.xml": (
        "BEA", "www.bea.gov", "/news/", r"(Gross Domestic Product|Personal Income and Outlays)\b"),
}


def candidate(report, now, max_age):
    issuer = ISSUERS.get(report.get("feed_url"))
    if not issuer or report.get("date_basis") != "published" or not 0 <= now-report.get("ts",0) <= max_age:
        return None
    link = report.get("link","")
    if not primary_evidence.allowed(link):
        return None
    parsed = urlsplit(link)
    if parsed.hostname != issuer[1] or not parsed.path.startswith(issuer[2]):
        return None
    if re.match(issuer[3], report.get("title",""), re.I):
        return f"https://{parsed.hostname}{parsed.path}"


def verify(url, report):
    name = ISSUERS[report["feed_url"]][0]
    document = primary_evidence.retrieve(url)
    headline = " ".join(report["title"].split()).strip()
    if document.get("status") != "retrieved_for_review" or headline.casefold() not in document["excerpt"].casefold():
        return None
    if name == "BEA":
        label = "PIB" if headline.startswith("Gross Domestic Product") else "ingresos y gastos personales"
        title = f"BEA publica el informe de {label}"
        symbols = list(config.ASSETS)
        condition = "esperar dato frente al consenso y reacción del precio"
    else:
        title = f"{name} publica resultados trimestrales"
        symbols = ["NASDAQ","SP500"]
        condition = "vigilar si el índice acompaña al emisor tras los resultados; descartar si divergen"
    return {"url":url, "published_ts":report["ts"], "sha256":document["sha256"], "title":title,
            "headline":headline, "source":name, "symbols":symbols,
            "scenarios":"\n".join(f"{s} · {condition}." for s in symbols)}
