"""Documentary context only: date-only records cannot trigger immediate alerts."""
OFAC_URL="https://ofac.treasury.gov/recent-actions"
FDIC_URL="https://api.fdic.gov/banks/failures?limit=20&sort_by=FAILDATE&sort_order=DESC"
def fdic_records(payload):
    rows=[]
    for row in payload.get("data",[]):
        d=row.get("data",{})
        if d.get("NAME") and d.get("FAILDATE"):
            rows.append({"name":d["NAME"],"date":d["FAILDATE"],"certificate":d.get("CERT"),"source":"FDIC","alert_allowed":False})
    if not rows:
        raise ValueError("no valid FDIC records")
    return rows

def ofac_records(html):
    from html.parser import HTMLParser
    import re
    class Parser(HTMLParser):
        def __init__(self):
            super().__init__(); self.href=None; self.parts=[]; self.rows={}
        def handle_starttag(self,tag,attrs):
            if tag=="a":
                href=dict(attrs).get("href","")
                self.href=href if re.fullmatch(r"/recent-actions/\d{8}[a-z]?",href) else None
                self.parts=[]
        def handle_data(self,data):
            if self.href:self.parts.append(data)
        def handle_endtag(self,tag):
            if tag=="a" and self.href:
                title=" ".join(" ".join(self.parts).split())
                if title:self.rows[self.href]={"title":title,"link":"https://ofac.treasury.gov"+self.href,"date_id":self.href.split("/")[-1],"source":"OFAC","alert_allowed":False}
                self.href=None
    p=Parser();p.feed(html)
    if not p.rows:raise ValueError("no recognized OFAC action links")
    return list(p.rows.values())
