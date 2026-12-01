"""Live diagnostic; no alerts or trading actions."""
import json
from agent.primary_evidence import retrieve,allowed
from agent.sources import get,parse_feed
from agent.breaking_sources import FEEDS

def main():
    results=[]
    for name,url in {"Nvidia":FEEDS["Nvidia newsroom"],"Apple":FEEDS["Apple newsroom"],"FED":"https://www.federalreserve.gov/feeds/press_all.xml","SEC":FEEDS["SEC press"]}.items():
        try:
            response=get(url,tries=1)
            items=parse_feed(response.content,"MACRO",name)
            link=next((i["link"] for i in items if allowed(i.get("link",""))),None)
            doc=retrieve(link) if link else {"status":"no_allowed_link"}
            results.append({"source":name,"url":link,"status":doc["status"],"sha256":doc.get("sha256"),"characters":len(doc.get("excerpt","")),"http":doc.get("http"),"error_type":doc.get("error_type"),"content_type":doc.get("content_type")})
        except Exception as e:
            results.append({"source":name,"status":"failed","error":str(e)[:200]})
    print(json.dumps(results,indent=2))
    if not all(r["status"]=="retrieved_for_review" for r in results):raise SystemExit(1)
if __name__=="__main__":main()
