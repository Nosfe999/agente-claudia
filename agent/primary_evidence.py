"""Retrieve primary documents for review; never infer confirmation from domain alone."""
import hashlib
from html.parser import HTMLParser
from urllib.parse import urlsplit
import requests

HOSTS={"www.bea.gov","nvidianews.nvidia.com","www.apple.com","www.federalreserve.gov","www.ecb.europa.eu","www.sec.gov","ofac.treasury.gov","www.fdic.gov","www.defense.gov"}
def allowed(url):
    try:
        p=urlsplit(url)
        return p.scheme=="https" and p.hostname in HOSTS and not p.username and not p.password and p.port in (None,443)
    except (ValueError,TypeError):return False

class Document(HTMLParser):
    def __init__(self):
        super().__init__();self.parts=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style","noscript"):self.skip+=1
    def handle_endtag(self,tag):
        if tag in ("script","style","noscript"):self.skip=max(0,self.skip-1)
    def handle_data(self,data):
        if not self.skip:self.parts.append(data)

def retrieve(url,session=None):
    if not allowed(url):return {"status":"unsupported_url","alert_allowed":False}
    client=session or requests
    try:
        with client.get(url,timeout=(10,12),stream=True,allow_redirects=False,headers={"User-Agent":"Claudia evidence review/1.0"}) as r:
            if r.status_code!=200 or "text/html" not in r.headers.get("Content-Type","").lower():
                return {"status":"unsupported_response","http":r.status_code,"content_type":r.headers.get("Content-Type",""),"alert_allowed":False}
            body=bytearray()
            for chunk in r.iter_content(16384):
                body.extend(chunk)
                if len(body)>1000000:return {"status":"too_large","alert_allowed":False}
        p=Document();p.feed(body.decode("utf-8",errors="replace"))
        text=" ".join(" ".join(p.parts).split())
        if len(text)<100:return {"status":"insufficient_content","alert_allowed":False}
        return {"status":"retrieved_for_review","url":url,"sha256":hashlib.sha256(body).hexdigest(),"excerpt":text[:12000],"event_verified":False,"alert_allowed":False}
    except (requests.RequestException, ValueError) as exc:
        return {"status":"retrieval_failed","error_type":type(exc).__name__,"alert_allowed":False}

def review_candidates(items,limit=2):
    seen=set();out=[]
    for item in items:
        if not item.get("breaking",{}).get("candidate"):continue
        for report in item.get("reports",[item]):
            url=report.get("link","")
            if not allowed(url) or url in seen:continue
            seen.add(url)
            from agent.evidence_match import compare
            doc=retrieve(url)
            out.append({"item_id":item.get("id"),**doc,"comparison":compare(item,doc)})
            if len(out)>=limit:return out
    return out
