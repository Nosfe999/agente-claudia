"""Read-only public source smoke test. No credentials or paid endpoints."""
import json
import time
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

SOURCES = [
 ("FED", "https://www.federalreserve.gov/feeds/press_all.xml", "rss"),
 ("BLS", "https://api.bls.gov/publicAPI/v2/timeseries/data/CUUR0000SA0", "json"),
 ("BEA", "https://apps.bea.gov/rss/rss.xml", "rss"),
 ("ECB", "https://www.ecb.europa.eu/rss/press.html", "rss"),
 ("Eurostat", "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_manr?lang=EN&geo=EA20&coicop=CP00&lastTimePeriod=1", "json"),
 ("SEC", "https://data.sec.gov/submissions/CIK0000320193.json", "json"),
 ("SEC RSS", "https://www.sec.gov/news/pressreleases.rss", "rss"),
 ("FRED", "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFII10", "csv"),
 ("CFTC", "https://publicreporting.cftc.gov/resource/6dca-aqww.json?$limit=1&$order=report_date_as_yyyy_mm_dd%20DESC", "json"),
 ("OKX", "https://www.okx.com/api/v5/public/open-interest?instId=BTC-USDT-SWAP", "json"),
 ("GDELT", "https://api.gdeltproject.org/api/v2/doc/doc?query=central%20bank&mode=artlist&format=json&maxrecords=5", "json"),
 ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", "rss"),
 ("Cointelegraph", "https://cointelegraph.com/rss", "rss"),
 ("Google News", "https://news.google.com/rss/search?q=Federal+Reserve+when:1d&hl=en-US&gl=US&ceid=US:en", "rss"),
 ("Forex Factory", "https://nfs.faireconomy.media/ff_calendar_thisweek.json", "json"),
]

from agent.breaking_sources import FEEDS, MARKET_ENDPOINTS, ALTERNATIVES
SOURCES += [(n,u,"rss") for n,u in FEEDS.items() if n != "SEC press"]
SOURCES += [(n,u,"json") for n,u in MARKET_ENDPOINTS.items()]

SOURCES += [(n,u,"json" if n=="FDIC failures API" else "rss") for n,u in ALTERNATIVES.items()]

from agent.official_documents import OFAC_URL, FDIC_URL, ofac_records, fdic_records
SOURCES += [("OFAC documents", OFAC_URL, "ofac"), ("FDIC documents", FDIC_URL, "fdic")]

def probe(source):
    name, url, fmt = source
    start = time.monotonic()
    result = {"source": name, "url": url, "checked_at": datetime.now(timezone.utc).isoformat(), "ok": False}
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "AgenteClaudia source audit (github.com/Nosfe999/agente-claudia)"})
        with urllib.request.urlopen(req, timeout=15) as response:
            result["http"] = response.status
            body = response.read(5_000_001)
        if len(body) > 5_000_000:
            raise ValueError("response exceeds size limit")
        if fmt in ("ofac", "fdic"):
            records = ofac_records(body.decode("utf-8")) if fmt == "ofac" else fdic_records(json.loads(body))
            result["records"] = len(records)
        elif fmt == "rss":
            root = ET.fromstring(body)
            items = root.findall(".//item") + root.findall(".//{http://www.w3.org/2005/Atom}entry")
            result["records"] = len(items)
            result["sample_dates"] = [e.text for item in items[:3] for e in item if e.tag.split("}")[-1] in ("pubDate","published","updated")]
            if not items:
                raise ValueError("empty or unrecognized feed")
        elif fmt == "json":
            data = json.loads(body)
            if not data or (isinstance(data, dict) and (data.get("error") or str(data.get("code", "0")) != "0" or data.get("status") == "error" or data.get("status") == 400)):
                raise ValueError("empty or error payload")
            if name == "FDIC failures API" and (not isinstance(data, dict) or not data.get("data")):
                raise ValueError("missing FDIC records")
            if name == "BLS" and data.get("status") != "REQUEST_SUCCEEDED":
                raise ValueError("BLS request failed")
            if name == "OKX" and not data.get("data"):
                raise ValueError("empty OKX data")
            result["schema"] = list(data)[:15] if isinstance(data, dict) else "list"
            result["records"] = len(data)
        else:
            import csv
            rows = list(csv.reader(body.decode("utf-8-sig").splitlines()))
            if len(rows) < 2 or rows[0] != ["observation_date", "DFII10"]:
                raise ValueError("unexpected CSV schema")
            result["records"] = len(rows)-1
            result["sample_dates"] = [rows[-1][0]]
        result["ok"] = result["http"] == 200
    except Exception as exc:
        if isinstance(exc, urllib.error.HTTPError):
            result["http"] = exc.code
            result["retry_after"] = exc.headers.get("Retry-After")
        result["error"] = str(exc)[:300]
    result["elapsed_ms"] = round((time.monotonic()-start)*1000)
    return result

def main():
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(probe, SOURCES))
    report = {"results": results, "passed": sum(r["ok"] for r in results), "total": len(results)}
    with open("source-audit.json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    main()
