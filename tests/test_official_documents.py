from agent.sources import parse_feed
from agent.official_documents import fdic_records, ofac_records
import pytest

def test_nvidia_rss():
    xml=b"""<rss version="2.0"><channel><title>NVIDIA</title><item><title>NVIDIA CEO resigns</title><link>https://nvidianews.nvidia.com/news/example</link><pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>"""
    r=parse_feed(xml,"NASDAQ","Nvidia newsroom")[0]
    assert r["dated"] and r["source"]=="Nvidia newsroom" and r["link"].startswith("https://nvidianews.nvidia.com/")

def test_fdic():
    r=fdic_records({"data":[{"data":{"NAME":"Example Bank","FAILDATE":"2026-01-01","CERT":123}}]})
    assert not r[0]["alert_allowed"]

def test_ofac():
    r=ofac_records('<a href="/recent-actions/20261201">New designations</a>')
    assert r[0]["date_id"]=="20261201" and not r[0]["alert_allowed"]

def test_empty():
    with pytest.raises(ValueError):ofac_records("<html>error</html>")
    with pytest.raises(ValueError):fdic_records({"data":[]})
