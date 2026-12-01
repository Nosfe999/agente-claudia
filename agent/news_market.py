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

def okx_flow(payload, now):
    if str(payload.get("code"))!="0":
        return {"status":"unavailable"}
    rows={}
    for r in payload.get("data",[]):
        try:
            t=float(r["ts"])/1000; p=float(r["px"]); q=float(r["sz"])
            if all(math.isfinite(x) for x in (t,p,q)) and 0<=now-t<=900 and p>0 and q>0 and r["side"] in ("buy","sell"):
                rows[r["tradeId"]]=(t,p*q,r["side"])
        except (KeyError,ValueError,TypeError):
            continue
    if not rows:return {"status":"unavailable"}
    v=list(rows.values())
    total=sum(x[1] for x in v)
    return {"status":"sample_only","venue":"OKX BTC-USDT","quote":"USDT","trades":len(v),
            "sample_start":min(x[0] for x in v),"sample_end":max(x[0] for x in v),
            "notional":total,"sell_share":sum(x[1] for x in v if x[2]=="sell")/total,
            "complete_window":False,"seller_identity_verified":False}
