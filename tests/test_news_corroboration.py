from agent.news_corroboration import corroborate, matches, publisher

def item(title, domain, ts=100, id="a"):
    return {"title":title,"link":"https://"+domain+"/article","dated":True,"ts":ts,"id":id,
            "breaking":{"candidate":True,"categories":["corporate"]}}

def test_matching():
    a=item("Nvidia CEO fired by company board","example.com")
    b=item("Nvidia CEO fired by company board today","example.org",id="b")
    corroborate([a,b])
    assert a["corroboration"]["status"]=="matching_reports"
    assert not a["corroboration"]["independence_verified"]
    assert not a["corroboration"]["alert_allowed"]

def test_different_numbers():
    assert not matches(item("Nvidia CEO fired after 20 years","example.com"),
                       item("Nvidia CEO fired after 10 years","example.org"))

def test_old():
    assert not matches(item("Nvidia CEO fired by company board","example.com"),
                       item("Nvidia CEO fired by company board","example.org",ts=5000))

def test_google():
    assert publisher(item("headline","news.google.com"))==""

def test_same_publisher():
    a=item("Nvidia CEO fired by company board","example.com")
    b=item("Nvidia CEO fired by company board today","www.example.com",id="b")
    corroborate([a,b])
    assert len(a["corroboration"]["publisher_domains"])==1
