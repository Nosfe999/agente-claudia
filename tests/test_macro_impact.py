from agent.macro_impact import interpret

def event(**changes):
    return dict({"kind":"us_cpi","unit":"pct","actual_source":"BLS",
                 "verified":True,"release_id":"example-cpi-yoy",
                 "forecast_source":"example-consensus","forecast_pre_release":True,
                 "actual":"3.5","forecast":"3.0"}, **changes)

def test_hot_inflation():
    r = interpret(event())
    assert r["surprise"] == "0.5"
    assert r["bias"]["NASDAQ"] == "bearish"
    assert not r["trade_signal"]

def test_cool_inflation():
    assert interpret(event(actual="2.5"))["bias"]["EURUSD"] == "bullish"

def test_missing_consensus():
    assert interpret(event(forecast=None))["status"] == "unknown"

def test_unverified():
    assert interpret(event(verified=False))["status"] == "unknown"

def test_wrong_unit():
    assert interpret(event(unit="jobs"))["status"] == "unknown"

def test_in_line():
    assert interpret(event(actual="3.0"))["status"] == "in_line"

def test_ambiguous_growth():
    r = interpret(event(kind="us_payrolls",unit="jobs"))
    assert set(r["bias"].values()) == {"unknown"}

def test_late_forecast():
    assert interpret(event(forecast_pre_release=False))["status"] == "unknown"
