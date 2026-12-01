from agent.event_magnitude import assess

BTC={"candidate":True,"categories":["crypto_sale"]}
def test_relative_sale():
    c={"executed_sale_usd":10e6,"reference_volume_usd":100e6,"window_minutes":15,"sale_verified":True,"comparable_scope":True}
    assert assess(BTC,c)["metrics"]["sale_to_reference_volume"]==0.1
    c["reference_volume_usd"]=1e9
    assert assess(BTC,c)["metrics"]["sale_to_reference_volume"]==0.01

def test_unverified_sale():
    assert assess(BTC,{"executed_sale_usd":1e9})["status"]=="unknown"

def test_corporate_weight():
    r=assess({"candidate":True,"categories":["corporate"]},{"weights_verified":True,"index_weights":{"NASDAQ":0.08,"SP500":0.04}})
    assert r["metrics"]=={"NASDAQ_weight":0.08,"SP500_weight":0.04}
    assert not r["alert_allowed"]

def test_invalid_volume():
    assert assess(BTC,{"executed_sale_usd":1,"reference_volume_usd":0,"sale_verified":True,"comparable_scope":True,"window_minutes":15})["status"]=="unknown"
