"""Candidate endpoints: require runtime diagnosis before production use."""
FEEDS = {
    "SEC press": "https://www.sec.gov/news/pressreleases.rss",
    "US Defense": "https://www.defense.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=945",
    "US Treasury": "https://home.treasury.gov/news/press-releases/rss",
    "Nvidia newsroom": "https://nvidianews.nvidia.com/cats/press_release.xml",
    "Apple newsroom": "https://www.apple.com/newsroom/rss-feed.rss",
    "FDIC": "https://www.fdic.gov/news/press-releases/rss.xml",
}
QUERIES = {
    "MACRO": ("US military strikes OR declares war OR invasion",
              "emergency rate cut OR bank collapse OR sovereign default",
              "Strait of Hormuz closure OR oil supply disruption OR sanctions"),
    "BTC": ("bitcoin whale sold OR exchange insolvency OR withdrawals suspended",
            "bitcoin exchange hacked OR stablecoin depeg OR crypto ban"),
    "NASDAQ": ("Nvidia OR Microsoft OR Apple CEO fired OR resigns OR fraud",
               "semiconductor export ban OR chip supply disruption"),
    "SP500": ("major US company CEO ousted OR bankruptcy OR accounting fraud",),
}
# These public APIs provide market observations, not proof of a whale's sale.
MARKET_ENDPOINTS = {
    "OKX BTC trades": "https://www.okx.com/api/v5/market/trades?instId=BTC-USDT",
    "Kraken BTC trades": "https://api.kraken.com/0/public/Trades?pair=XBTUSD",
}

# Diagnostic only; date precision and update delay must be checked before ingestion.
ALTERNATIVES = {"FDIC failures API": "https://api.fdic.gov/banks/failures?limit=1", "OFAC RSS candidate": "https://ofac.treasury.gov/recent-actions/rss"}
