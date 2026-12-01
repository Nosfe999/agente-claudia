from agent.primary_evidence import allowed,retrieve,review_candidates
from unittest.mock import MagicMock

def test_hosts():
    assert allowed("https://www.sec.gov/news/a")
    for u in ("https://www.sec.gov.evil.test/a","http://www.sec.gov/a","https://www.sec.gov@evil.test/a","https://www.sec.gov:8080/a"):
        assert not allowed(u)

def test_retrieve():
    s=MagicMock();r=s.get.return_value.__enter__.return_value
    r.status_code=200;r.headers={"Content-Type":"text/html"}
    r.iter_content.return_value=[b"<html><script>hidden</script><p>"+b"Official statement "*20+b"</p></html>"]
    out=retrieve("https://www.sec.gov/news/a",s)
    assert out["status"]=="retrieved_for_review" and not out["event_verified"]
    assert "hidden" not in out["excerpt"] and len(out["sha256"])==64
    assert s.get.call_args.kwargs["allow_redirects"] is False

def test_redirect():
    s=MagicMock();s.get.return_value.__enter__.return_value.status_code=302
    assert retrieve("https://www.sec.gov/news/a",s)["status"]=="unsupported_response"

def test_limit(monkeypatch):
    monkeypatch.setattr("agent.primary_evidence.retrieve",lambda u:{"url":u})
    items=[{"id":i,"breaking":{"candidate":True},"link":f"https://www.sec.gov/news/{i}"} for i in range(5)]
    assert len(review_candidates(items))==2
