"""Observed market context, not event attribution or a trade signal."""
import math
from statistics import median

def num(x):
    return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)

def reaction(bars, now, event_ts=None):
    rows = {b["t"]: b for b in bars if all(num(b.get(k)) for k in ("t","c","h","l")) and b["c"]>0 and b["h"]>=b["l"] and b["t"]+900<=now}
    seq = [rows[t] for t in sorted(rows)]
    if len(seq)<21 or now-seq[-1]["t"]-900>1800:
        return {"status":"unavailable"}
    recent=seq[-21:]
    if any(b["t"]-a["t"]!=900 for a,b in zip(recent,recent[1:])):
        return {"status":"gap"}
    baseline=median(b["h"]-b["l"] for b in recent[:-1])
    out={"status":"observed","bar_end":recent[-1]["t"]+900,
         "return_15m_pct":100*(recent[-1]["c"]/recent[-2]["c"]-1),
         "return_1h_pct":100*(recent[-1]["c"]/recent[-5]["c"]-1),
         "range_ratio":(recent[-1]["h"]-recent[-1]["l"])/baseline if baseline>0 else None,
         "causality_verified":False}
    if num(event_ts):
        before=[b for b in seq if b["t"]+900<=event_ts]
        if before and 0<=event_ts-before[-1]["t"]-900<=900 and recent[-1]["t"]+900>event_ts:
            out["since_publication_pct"]=100*(recent[-1]["c"]/before[-1]["c"]-1)
    return out

def _flow(rows, now, venue, quote):
    trades = {}
    for trade_id, ts, price, quantity, side in rows:
        if not (all(num(x) for x in (ts, price, quantity)) and 0 <= now - ts <= 900
                and price > 0 and quantity > 0 and side in ("buy", "sell")):
            continue
        notional = price * quantity
        if math.isfinite(notional) and notional > 0:
            trades[trade_id] = (ts, notional, side)
    if not trades:
        return {"status": "unavailable", "venue": venue, "quote": quote}
    sample = list(trades.values())
    total = sum(row[1] for row in sample)
    if not math.isfinite(total):
        return {"status": "unavailable", "venue": venue, "quote": quote}
    return {
        "status": "sample_only", "venue": venue, "quote": quote, "trades": len(sample),
        "sample_start": min(row[0] for row in sample), "sample_end": max(row[0] for row in sample),
        "notional": total, "sell_share": sum(row[1] for row in sample if row[2] == "sell") / total,
        "complete_window": False, "seller_identity_verified": False,
    }


def _okx_rows(data):
    for row in data:
        try:
            yield str(row["tradeId"]), float(row["ts"]) / 1000, float(row["px"]), float(row["sz"]), row["side"]
        except (KeyError, TypeError, ValueError, OverflowError):
            continue


def okx_flow(payload, now):
    data = payload.get("data") if str(payload.get("code")) == "0" else None
    return _flow(_okx_rows(data if isinstance(data, list) else []), now, "OKX BTC-USDT", "USDT")


def _kraken_rows(data):
    for row in data:
        try:
            yield str(row[6]), float(row[2]), float(row[0]), float(row[1]), {"b": "buy", "s": "sell"}[row[3]]
        except (IndexError, KeyError, TypeError, ValueError, OverflowError):
            continue


def kraken_flow(payload, now):
    result = payload.get("result")
    data = []
    if not payload.get("error") and isinstance(result, dict):
        pairs = [rows for key, rows in result.items() if key in ("XXBTZUSD", "XBTUSD") and isinstance(rows, list)]
        if len(pairs) == 1:
            data = pairs[0]
    return _flow(_kraken_rows(data), now, "Kraken BTC-USD", "USD")


def btc_flow(get, clock):
    from concurrent.futures import ThreadPoolExecutor
    from agent.breaking_sources import MARKET_ENDPOINTS

    def sample(entry):
        name, parse = entry
        try:
            payload = get(MARKET_ENDPOINTS[name], timeout=(10, 12), tries=1).json()
            if not isinstance(payload, dict):
                raise ValueError("Expected object")
            return name, parse(payload, clock())
        except (ValueError, OSError):
            return name, {"status": "unavailable"}

    with ThreadPoolExecutor(max_workers=2) as pool:
        venues = dict(pool.map(sample, [("OKX BTC trades", okx_flow), ("Kraken BTC trades", kraken_flow)]))
    return {"venues": venues, "coverage": "venue_samples", "market_total_verified": False}
