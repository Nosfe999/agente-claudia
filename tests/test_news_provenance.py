from agent.news_provenance import provenance

def test_wire_repetition():
    r=provenance([{"link":f"https://paper{i}.example/story","summary":"Reporting by Reuters"} for i in range(10)])
    assert r["possible_shared_origins"]==["reuters"]
    assert r["level"]==2 and r["independent_confirmations"]==0

def test_google_unknown():
    assert provenance([{"link":"https://news.google.com/rss/articles/a"}])["level"]==0

def test_primary_not_verified():
    r=provenance([{"link":"https://nvidianews.nvidia.com/news/a"}])
    assert r["primary_source_candidates"] and not r["alert_allowed"]

def test_fake_domain():
    assert not provenance([{"link":"https://sec.gov.example.com/a"}])["primary_source_candidates"]

def test_duplicates():
    r=provenance([{"link":"https://paper.example/a"}]*10)
    assert r["level"]==1 and not r["independence_verified"]
