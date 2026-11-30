"""Provisional source registry. Eligibility is not a guarantee of uptime."""
ALL = ("BTC", "XAUUSD", "EURUSD", "NASDAQ", "SP500")
# name: (tier, kind, assets, polling minutes, status)
REGISTRY = {
    "FED": ("A", "rss", ALL, 10, "provisional"),
    "BLS": ("A", "macro", ALL, 60, "provisional"),
    "BEA": ("A", "rss", ALL, 10, "provisional"),
    "ECB": ("A", "rss", ALL, 10, "provisional"),
    "Eurostat": ("A", "macro", ("EURUSD",), 60, "provisional"),
    "SEC": ("A", "corporate", ("BTC", "NASDAQ", "SP500"), 15, "quarantined"),
    "FRED": ("B", "macro", ALL, 60, "provisional"),
    "CFTC": ("A", "positioning", ALL, 1440, "provisional"),
    "OKX": ("B", "positioning", ("BTC",), 15, "provisional"),
    "GDELT": ("C", "news", ALL, 60, "quarantined"),
    "CoinDesk": ("C", "rss", ("BTC",), 10, "provisional"),
    "Cointelegraph": ("C", "rss", ("BTC",), 10, "provisional"),
    "Google News": ("C", "news", ALL, 10, "provisional"),
    "Forex Factory": ("C", "calendar", ALL, 360, "provisional"),
}
OFFICIAL_FEEDS = {
    "FED": "https://www.federalreserve.gov/feeds/press_all.xml",
    "BEA": "https://apps.bea.gov/rss/rss.xml",
    "ECB": "https://www.ecb.europa.eu/rss/press.html",
}

def eligible(asset, kind=None):
    return tuple(name for name, (_, category, assets, _, status) in REGISTRY.items()
                 if asset in assets and status == "provisional"
                 and (kind is None or kind == category))
