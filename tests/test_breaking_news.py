import pytest
from agent.breaking_news import detect

def check(title, dated=True, ts=100000):
    return detect({"title":title,"dated":dated,"ts":ts},now=100000)

@pytest.mark.parametrize("title,category", [
    ("US declares war on another country","military"),
    ("Nvidia CEO fired","corporate"),
    ("Whale sold 200 million dollars in Bitcoin","crypto_sale"),
    ("Binance hacked","crypto_security"),
    ("Central bank announces emergency rate cut","central_bank_emergency"),
    ("Country closes the Strait of Hormuz","sanctions"),
    ("Major bank collapse","financial_crisis"),
])
def test_candidates(title,category):
    r=check(title)
    assert r["candidate"] and category in r["categories"]
    assert not r["alert_allowed"]

def test_rumor():
    assert check("Rumor: Nvidia CEO fired")["uncertain_language"]

def test_transfer():
    assert not check("Whale transferred Bitcoin to exchange")["candidate"]

def test_stale():
    assert not check("US declares war",ts=1)["candidate"]

def test_undated():
    assert not check("Nvidia CEO fired",dated=False)["candidate"]

def test_generic_ceo():
    assert not check("Nvidia CEO discusses AI")["candidate"]
