"""Conservative provenance hints; no automatic proof of independence."""
import re
from urllib.parse import urlsplit

WIRES={"reuters":r"\breuters\b","associated_press":r"\bassociated press\b|\bAP News\b","afp":r"\bagence france-presse\b|\bAFP\b","bloomberg":r"\bbloomberg\b"}
def domain(url):
    try:
        p=urlsplit(url)
        h=(p.hostname or "").lower().removeprefix("www.")
        return h if p.scheme=="https" and h and not (h=="google.com" or h.endswith(".google.com")) else ""
    except (ValueError,TypeError):return ""

def provenance(reports):
    publishers=set(); origins=set(); unresolved=0; primary=set()
    by_origin = {}
    for r in reports:
        h=domain(r.get("link",""))
        if h:publishers.add(h)
        # Attribution hints are not authenticated; mentions may not be credits.
        s=" ".join(str(r.get(k) or "") for k in ("title","source","summary"))
        found={k for k,p in WIRES.items() if re.search(p,s,re.I)}
        origins.update(found)
        for origin in found:
            if h:
                by_origin.setdefault(origin, set()).add(h)
        if not found:unresolved+=1
        if h in {"nvidianews.nvidia.com","www.federalreserve.gov","federalreserve.gov","ofac.treasury.gov","sec.gov","fdic.gov","ecb.europa.eu","apple.com","defense.gov"}:
            primary.add(h)
    level=2 if len(publishers)>1 else 1 if publishers or origins else 0
    return {"level":level,"publisher_domains":sorted(publishers),"possible_shared_origins":sorted(origins),
            "shared_origin_publishers": {origin: sorted(domains) for origin, domains in sorted(by_origin.items()) if len(domains) > 1},
            "unresolved_reports":unresolved,"primary_source_candidates":sorted(primary),
            "independent_confirmations":0,"independence_verified":False,"alert_allowed":False}
