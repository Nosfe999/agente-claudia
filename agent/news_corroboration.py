"""Conservative headline matching, not proof of event identity or independence."""
import re
from urllib.parse import urlsplit
from agent.breaking_news import detect
from agent.news_provenance import provenance

STOP = set("the a an of to in on for and as is was are by from at with after says said breaking news".split())
def tokens(title):
    return set(re.findall(r"[a-z0-9]+", str(title).lower())) - STOP

def publisher(item):
    # Google redirect URLs do not establish publisher identity.
    try:
        h = (urlsplit(item.get("link","")).hostname or "").lower()
        return h.removeprefix("www.") if h and not h.endswith("google.com") else ""
    except (ValueError, TypeError):
        return ""

def matches(a,b):
    if not a.get("dated") or not b.get("dated"):
        return False
    if abs(a["ts"]-b["ts"]) > 3600:
        return False
    ca,cb = a.get("breaking",{}),b.get("breaking",{})
    if not set(ca.get("categories",[])) & set(cb.get("categories",[])):
        return False
    x,y = tokens(a.get("title","")),tokens(b.get("title",""))
    # Different explicit numbers may refer to different events.
    if {t for t in x if t.isdigit()} != {t for t in y if t.isdigit()}:
        return False
    return len(x & y)>=4 and len(x & y)/max(1,len(x | y))>=0.6

def corroborate(items):
    candidates = [x for x in items if x.get("breaking",{}).get("candidate")]
    for a in candidates:
        related = [b for b in candidates if b is not a and matches(a,b)]
        reports = [r for b in [a]+related for r in b.get("reports", [b])]
        domains = sorted({publisher(b) for b in reports} - {""})
        a["provenance"] = provenance(reports)
        a["corroboration"] = {"related_ids": [b.get("id") for b in related],
                              "publisher_domains": domains,
                              "independence_verified": False,
                              "status": "matching_reports" if related or len(domains)>1 else "single_report",
                              "alert_allowed": False}
    return items
