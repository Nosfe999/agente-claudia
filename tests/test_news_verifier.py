from agent.news_verifier import verify, host

def test_no_evidence():
    assert not verify({"candidate":True})["alert_allowed"]

def test_rumor():
    assert verify({"candidate":True,"uncertain_language":True})["reason"] == "ambiguous headline"

def test_stale():
    assert not verify({"candidate":False})["alert_allowed"]

def test_evidence_requires_review():
    r=verify({"candidate":True},[{"url":"https://www.sec.gov/example","event_ts":100}],now=101)
    assert r["review_domains"] == ["www.sec.gov"]
    assert not r["alert_allowed"]

def test_invalid_url():
    assert host("http://sec.gov") == ""
    assert host("https://sec.gov@fake.example") == "fake.example"
