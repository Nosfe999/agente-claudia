"""Experimental magnitude metrics; not a calibrated alert or direction model."""
import math

def positive(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) and x>0

def assess(candidate, context=None):
    context = context or {}
    result = {"status":"unknown","metrics":{},"direction":"unknown","alert_allowed":False}
    if not candidate.get("candidate"):
        return result
    categories = candidate.get("categories",[])
    if "crypto_sale" in categories:
        amount, volume = context.get("executed_sale_usd"), context.get("reference_volume_usd")
        if (context.get("sale_verified") is True and context.get("comparable_scope") is True
                and positive(amount) and positive(volume) and positive(context.get("window_minutes"))):
            result["metrics"]["sale_to_reference_volume"] = amount/volume
    if "corporate" in categories:
        for asset in ("NASDAQ","SP500"):
            weight = context.get("index_weights",{}).get(asset)
            if context.get("weights_verified") is True and positive(weight) and weight<=1:
                result["metrics"][asset+"_weight"] = weight
    if result["metrics"]:
        result["status"]="measured_uncalibrated"
    return result
