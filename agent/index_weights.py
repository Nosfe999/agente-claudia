"""Dated issuer weights for corporate event context."""
from datetime import date, datetime
from html import unescape
import re

from .news_market import num

QQQ_URL = ("https://dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/QQQ/holdings/fund"
           "?idType=ticker&interval=monthly&productType=ETF&loadType=initial")
SP500_URL = "https://www.ssga.com/us/en/intermediary/etfs/state-street-spdr-sp-500-etf-trust-spy"

COMPANIES = {
    "nvidia": ("NVDA",), "microsoft": ("MSFT",), "apple": ("AAPL",),
    "alphabet": ("GOOG", "GOOGL"), "amazon": ("AMZN",), "meta platforms": ("META",),
    "broadcom": ("AVGO",), "tesla": ("TSLA",),
}


def qqq_weights(payload):
    if payload.get("cusip") != "QQQ":
        raise ValueError("unexpected Invesco instrument")
    entries = {}
    for row in payload["holdings"]:
        ticker = row["ticker"]
        percent = row["percentageOfTotalNetAssets"]
        if ticker in entries or not num(percent) or not 0 < percent <= 100:
            raise ValueError("invalid or repeated QQQ weight")
        entries[ticker] = percent / 100
    weights = {company: sum(entries[ticker] for ticker in tickers)
               for company, tickers in COMPANIES.items() if all(ticker in entries for ticker in tickers)}
    return date.fromisoformat(payload["effectiveDate"]), weights


def sp500_weights(html):
    section = re.search(r"Index Top Holdings\s*<span[^>]*>\s*as of ([^<]+)</span></h3>\s*"
                        r'<div[^>]*>\s*<table[^>]*>(.*?)</table>', html, re.S)
    if not section:
        raise ValueError("index table not found")
    as_of = datetime.strptime(section[1].strip(), "%b %d %Y").date()
    rows = re.findall(r'<td[^>]*data-label="Name:"[^>]*>([^<]+)</td>\s*'
                      r'<td[^>]*data-label="Weight:"[^>]*>\s*([0-9.]+)%\s*</td>', section[2])
    weights = {}
    names = set()
    for name, percent in rows:
        name = unescape(name).strip().lower()
        if name in names or not 0 < float(percent) <= 100:
            raise ValueError("invalid or repeated S&P 500 weight")
        names.add(name)
        for company in COMPANIES:
            if re.match(rf"{company}\b", name):
                weights[company] = weights.get(company, 0) + float(percent) / 100
    if not any("alphabet" in n and "class a" in n for n in names) or not any(
            "alphabet" in n and "class c" in n for n in names):
        weights.pop("alphabet", None)
    return as_of, weights


def fetch(get, today):
    from concurrent.futures import ThreadPoolExecutor

    def read(entry):
        asset, url, basis = entry
        try:
            response = get(url, timeout=(10, 12), tries=1)
            as_of, weights = qqq_weights(response.json()) if asset == "NASDAQ" else sp500_weights(response.text)
            if not weights or not 0 < sum(weights.values()) <= 1:
                raise ValueError("no usable weights")
            age = (today - as_of).days
            status = "observed" if 0 <= age <= 7 else "outside_freshness_window"
            return asset, {"status": status, "as_of": as_of.isoformat(), "basis": basis, "source_url": url,
                           "weights": weights if status == "observed" else {}}
        except (OSError, ValueError, AttributeError, KeyError, TypeError) as exc:
            return asset, {"status": "unavailable", "basis": basis, "source_url": url, "error_type": type(exc).__name__}

    with ThreadPoolExecutor(max_workers=2) as pool:
        return dict(pool.map(read, [("NASDAQ", QQQ_URL, "QQQ fund proxy"),
                                    ("SP500", SP500_URL, "S&P 500 index top holdings")]))


def corporate_weights(title, snapshots):
    """Return observed weights by issuer without assuming absence means zero."""
    return {company: {asset: data["weights"][company] for asset, data in snapshots.items()
                      if data["status"] == "observed" and company in data["weights"]}
            for company in COMPANIES if re.search(rf"\b{company}\b", title, re.I)}
