"""Scenario hypotheses only. Inputs must be verified, same release and units."""
from decimal import Decimal, InvalidOperation

ASSETS = ("BTC", "XAUUSD", "EURUSD", "NASDAQ", "SP500")
RULES = {
    "us_cpi": ("pct", "BLS", (-1,-1,-1,-1,-1)),
    "us_core_cpi": ("pct", "BLS", (-1,-1,-1,-1,-1)),
    "us_core_pce": ("pct", "BEA", (-1,-1,-1,-1,-1)),
    "fed_rate": ("pct", "FED", (-1,-1,-1,-1,-1)),
    "ecb_rate": ("pct", "ECB", (0,0,1,0,0)),
    "euro_cpi": ("pct", "Eurostat", (0,0,1,0,0)),
    "us_payrolls": ("jobs", "BLS", (0,0,0,0,0)),
    "us_gdp": ("pct", "BEA", (0,0,0,0,0)),
}

def interpret(event):
    result = {"status": "unknown", "surprise": None,
              "bias": dict.fromkeys(ASSETS, "unknown"),
              "trade_signal": False}
    rule = RULES.get(event.get("kind"))
    if not rule:
        return result
    unit, source, signs = rule
    if (event.get("unit") != unit or event.get("actual_source") != source
        or event.get("verified") is not True or not event.get("release_id")
        or not event.get("forecast_source") or event.get("forecast_pre_release") is not True):
        return result
    try:
        actual = Decimal(str(event["actual"]))
        forecast = Decimal(str(event["forecast"]))
        if not actual.is_finite() or not forecast.is_finite():
            return result
        delta = actual - forecast
    except (KeyError, InvalidOperation, ValueError, TypeError):
        return result
    result["surprise"] = str(delta)
    result["status"] = "in_line" if delta == 0 else "conditional"
    result["assumption"] = "Rate-expectations channel dominates; no conflicting guidance or growth shock."
    if delta:
        for asset, sign in zip(ASSETS, signs):
            if sign:
                result["bias"][asset] = "bullish" if (delta > 0) == (sign > 0) else "bearish"
    return result
