"""Lexical evidence screening, not semantic entailment or event confirmation."""
import re
from agent.news_corroboration import tokens

def compare(item,doc):
    result={"status":"unresolved","event_verified":False,"alert_allowed":False}
    if doc.get("status")!="retrieved_for_review":return result
    title=str(item.get("title",""));body=str(doc.get("excerpt",""))
    words=tokens(title)
    if len(words)<4:return result
    sentences=re.split(r"(?<=[.!?])\s+",body)
    best=max(sentences,key=lambda s:len(words & tokens(s)),default="")
    overlap=words & tokens(best)
    nums=set(re.findall(r"\d+(?:[.,]\d+)*",title))
    missing=nums-set(re.findall(r"\d+(?:[.,]\d+)*",best))
    result.update({"overlap":round(len(overlap)/len(words),3),"missing_numbers":sorted(missing),"matched_excerpt":best[:500],"date_verified":False,"actor_verified":False})
    uncertainty = re.search(r"\b(denies|denied|deny|not|never|rumou?r|unconfirmed|could|might|may|would|plans|proposed|expected|alleged|if)\b", best, re.I)
    if uncertainty:
        result["status"]="uncertain_or_contradicted"
        result["uncertainty_term"]=uncertainty.group(0).lower()
        return result
    if len(overlap)>=4 and len(overlap)/len(words)>=0.75 and not missing:
        result["status"]="text_match_requires_review"
    return result
