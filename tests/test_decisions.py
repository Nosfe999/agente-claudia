import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Lock
from unittest.mock import Mock

from agent import claims, config, decision, delivery, evaluation, run, sessions, verified_news

WINDOW = sessions.SESSIONS[1].on(date(2026,12,3))
NOW = int(WINDOW.notice_ts)
URL = "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261203a.htm"


def market():
    return {"news_sources":{"ok":40,"total":40}, "snapshots":{"XAUUSD":{
        "asset":"XAUUSD", "price":2010, "ts":NOW-300, "stale":False, "atr15":10, "chg_4h":1,
        "asia_l":2000, "asia_ts":NOW-600, "source":"yahoo"}}}


def fact():
    return {"asset":"XAUUSD","kind":"noticia","document_sha256":"abc","severity":5,"source":"Fed",
            "evidence_verified":True,"verified_ts":NOW-120,"published_ts":NOW-300,
            "title":"La Fed recorta la tasa","link":URL}


def report(m, news, previous=None):
    return decision.build(m,news,previous or {},WINDOW.session,NOW,NOW-60)


def test_real_anonymous_push_to_final_ntfy_json(monkeypatch,tmp_path):
    old=json.loads((Path(__file__).parent/"fixtures/ny_20261203.json").read_text())
    assert "🔴 bajista · técnica" in old["body"]
    monkeypatch.setattr(config,"DATA_DIR",tmp_path)
    monkeypatch.setattr(config,"NTFY_TOPIC","simulado")
    ctx=run.Ctx()
    ctx.now=NOW
    ctx.closed=False
    ctx.market=market()
    ctx.alerts=[fact()]
    ctx.st["last"]["noticias_fetch"]=NOW
    monkeypatch.setattr(ctx,"clock",lambda: NOW)
    monkeypatch.setattr(run.llm,"digest",lambda *args:old["body"])
    monkeypatch.setattr(run,"digest_plans",lambda ctx:{})
    post=Mock()
    monkeypatch.setattr(run.notify.requests,"post",post)
    run.digest_job(ctx,fast=True)
    payload=post.call_args.kwargs["json"]
    assert payload["title"].startswith("XAUUSD") and "XAUUSD" in payload["message"][:12]
    assert payload["message"]==ctx.alerts[0]["body"] and "entrada" not in payload["message"]
    assert "GC=F" in payload["message"] and ctx.alerts[0]["android_received_ts"] is None
    assert ctx.bias_book


def test_stale_ambiguous_quiet_and_coverage(caplog):
    m=market()
    assert "sin catalizador confirmado" in report(m,[])["text"]
    m["snapshots"]["XAUUSD"]["ts"]-=5000
    assert "precio vencido" in report(m,[fact()])["text"]
    m["snapshots"]["XAUUSD"]["asset"]="BTC"
    assert "ambigua" in report(m,[fact()])["text"] and "ambiguo" in caplog.text
    m["news_sources"]["ok"]=0
    assert "fuentes vencidas" in report(m,[])["text"]
    first=report(market(),[fact()])
    assert "sin cambios" in report(market(),[fact()],first)["text"]
    assert "pierde prioridad" in report(market(),[],first)["text"]


def test_rumor_percentage_and_wire_copies():
    item={"title":"Rumor: Bitcoin fell 15% in 1 hour after X", "dated":True, "ts":NOW,
          "reports":[{"source":"Reuters","link":"https://a.org/x"},{"source":"Reuters","link":"https://b.org/y"}]}
    assert claims.classify(item)["claim_status"]=="sin verificar"
    assert claims.classify(item)["provenance"]["independent_confirmations"]==0
    assert claims.verify_price_claim(item,{})=={"status":"sin verificar"}
    obs=claims.verify_price_claim(item,{"BTC":{"source":"kraken","closed_prices":[[NOW-3600,100],[NOW,97]]}})
    assert round(obs["observed_pct"])==-3 and obs["reported_pct"]==-15 and obs["causality"]=="sin verificar"
    item["title"]="Senator calls for investigation"
    assert claims.classify(item)["claim_scope"]=="declaración"


def test_late_correction_and_duplicate(monkeypatch,tmp_path):
    monkeypatch.setattr(config,"DATA_DIR",tmp_path)
    ctx=run.Ctx()
    ctx.now=NOW
    monkeypatch.setattr(ctx,"clock",lambda:NOW)
    sent=Mock(return_value=True)
    monkeypatch.setattr(run.notify,"push",sent)
    item={"id":"f","reports":[{"feed_url":verified_news.FED_FEED,"date_basis":"published","ts":NOW-1800,"link":URL}]}
    event={"title":"La Fed recorta la tasa","published_ts":NOW-1800,"sha256":"abc","impact":"condicional"}
    monkeypatch.setattr(verified_news,"verify_rate_change",lambda *a:event)
    run.verified_news_job(ctx,[item,item])
    assert sent.call_count==1 and "hace 30 min" in sent.call_args.args[0]
    assert "sin precios fiables" in sent.call_args.args[1]
    event.update(title="La Fed sube la tasa",sha256="def")
    run.verified_news_job(ctx,[item])
    assert sent.call_count==2 and ctx.alerts[0]["supersedes"]==ctx.alerts[1]["event_id"]
    assert "Rectificación" in sent.call_args.args[1]


def test_cross_runner_reservation_and_restart(monkeypatch):
    lock=Lock()
    refs=set()
    def post(url, json, **kw):
        with lock:
            status=422 if json["ref"] in refs else 201
            refs.add(json["ref"])
        return Mock(status_code=status)
    monkeypatch.setenv("CLAUDIA_RESERVATION_TOKEN","testing")
    monkeypatch.setenv("GITHUB_REPOSITORY","test/local")
    monkeypatch.setenv("GITHUB_SHA","abc")
    monkeypatch.setattr(delivery.requests,"post",post)
    monkeypatch.setattr(delivery.requests,"get",lambda *a,**kw:Mock(ok=True,json=lambda:{"ref":next(iter(refs))}))
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(delivery.reserve,["same","same"]))==[False,True]
    assert delivery.reserve("same") is False


def test_bias_endpoint_is_dated_and_separate():
    m=market()
    book={}
    evaluation.record(book,report(m,[fact()]),m,WINDOW,NOW)
    end=int(WINDOW.end.timestamp())
    m["snapshots"]["XAUUSD"]["closed_prices"]=[[end,2015]]
    evaluation.observe(book,m,end-1)
    assert "outcome" not in next(iter(book.values()))
    evaluation.observe(book,m,end)
    assert next(iter(book.values()))["outcome"]=="favorable"


def test_corporate_release_is_the_fact_not_the_price_move(monkeypatch):
    from agent import issuer_release
    feed="https://nvidianews.nvidia.com/cats/press_release.xml"
    url="https://nvidianews.nvidia.com/news/quarterly-report"
    title="NVIDIA Announces Financial Results for Third Quarter Fiscal 2027"
    rec={"title":title,"feed_url":feed,"link":url,"ts":NOW,"date_basis":"published"}
    assert issuer_release.candidate(rec,NOW,7200)==url
    assert issuer_release.candidate(dict(rec,link="https://other.example/news/a"),NOW,7200) is None
    monkeypatch.setattr(issuer_release.primary_evidence,"retrieve",lambda url:{"status":"retrieved_for_review","sha256":"sha","excerpt":title})
    event=issuer_release.verify(url,rec)
    assert event["symbols"]==["NASDAQ","SP500"] and "resultados" in event["title"]
    assert issuer_release.verify(url,dict(rec,title=title+" shares fell 15%")) is None


def test_missing_ai_symbol_uses_only_unambiguous_original(caplog):
    from agent import llm
    raw='[{"i":0,"direction":"bajista"}]'
    assert llm.parse_classification(raw,[{"asset":"BTC"}])[0]["assets"]==["BTC"]
    assert not llm.parse_classification(raw,[{"hints":["BTC","XAUUSD"],"price":51000}])
    assert "ambiguo" in caplog.text


def test_only_explicit_rejection_releases_reservation(monkeypatch):
    import requests
    from agent import notify
    monkeypatch.setattr(config,"NTFY_TOPIC","mock")
    release=Mock()
    monkeypatch.setattr(delivery,"release_rejected",release)
    response=Mock(status_code=429)
    response.raise_for_status.side_effect=requests.HTTPError()
    monkeypatch.setattr(notify.requests,"post",Mock(return_value=response))
    assert not notify.push("x","x",reservation="key")
    release.assert_called_once_with("key")
    monkeypatch.setattr(notify.requests,"post",Mock(side_effect=requests.Timeout()))
    assert not notify.push("x","x",reservation="unknown")
    release.assert_called_once()


def test_historical_report_outside_push_window_is_audited(monkeypatch,tmp_path):
    monkeypatch.setattr(config,"DATA_DIR",tmp_path)
    ctx=run.Ctx()
    ctx.now=NOW
    monkeypatch.setattr(ctx,"clock",lambda:NOW)
    sent=Mock()
    monkeypatch.setattr(run.notify,"push",sent)
    from agent import issuer_release
    feed="https://www.apple.com/newsroom/rss-feed.rss"
    url="https://www.apple.com/newsroom/2026/12/apple-reports"
    title="Apple reports fourth quarter results"
    report={"feed_url":feed,"date_basis":"published","link":url,"ts":NOW-10800,"title":title}
    monkeypatch.setattr(issuer_release.primary_evidence,"retrieve",lambda url:{"status":"retrieved_for_review","sha256":"x","excerpt":title})
    run.verified_news_job(ctx,[{"id":"a","reports":[report]}])
    assert not sent.called
    assert delivery.metrics({},ctx.st["urgent_audit"])["urgent_without_acceptance"]==1
