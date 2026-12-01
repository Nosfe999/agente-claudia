from agent.news_market import reaction, okx_flow

def bars():
    return [{"t":i*900,"c":100+i,"h":102+i,"l":99+i} for i in range(22)]

def test_closed():
    r=reaction(bars(),21*900)
    assert r["status"]=="observed" and r["bar_end"]==21*900
    assert not r["causality_verified"]

def test_stale():
    assert reaction(bars(),30*900)["status"]=="unavailable"

def test_gap():
    assert reaction(bars()[:10]+bars()[11:],22*900)["status"]=="gap"

def test_flow():
    row={"ts":"100000","px":"100","sz":"2","side":"sell","tradeId":"1"}
    r=okx_flow({"code":"0","data":[row,row]},101)
    assert r["notional"]==200 and r["trades"]==1 and not r["complete_window"]


def test_kraken_deduplicates_and_preserves_quote():
    from agent.news_market import kraken_flow

    buy = ["100", "1", 100, "b", "l", "", 3]
    sell = ["100", "3", 101, "s", "m", "", 4]
    future = ["100", "10", 103, "s", "m", "", 5]
    result = kraken_flow({"error": [], "result": {"XXBTZUSD": [buy, buy, sell, future], "last": "x"}}, 102)
    assert result["quote"] == "USD"
    assert result["trades"] == 2
    assert result["sell_share"] == 0.75
    assert result["complete_window"] is False
    assert kraken_flow({"error": ["unavailable"]}, 102)["status"] == "unavailable"
