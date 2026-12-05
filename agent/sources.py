"""Fuentes 100 % gratuitas: Google News/RSS, Yahoo Finance (+ Kraken y Twelve Data de respaldo),
calendario económico de Forex Factory y Fear & Greed de cripto."""
import calendar as pycal
import hashlib
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import quote

import feedparser
import requests

from . import config, sessions

log = logging.getLogger("sources")
UA = {"User-Agent": "Mozilla/5.0 (compatible; agente-claudia/2.0)"}


def get(url, timeout=15, tries=2, **kw):
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=timeout, **kw)
            r.raise_for_status()
            return r
        except Exception as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise last


# ---------------- noticias ----------------
def _clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def _news_id(title):
    t = re.sub(r"\s+-\s+[^-]+$", "", title.lower().strip())  # quita " - Fuente" de Google News
    t = re.sub(r"[^a-z0-9 ]", "", t)
    return hashlib.sha1(t.encode()).hexdigest()[:16]


def parse_feed(content, hint, default_source="", limit=15):
    d = feedparser.parse(content)
    out = []
    for e in d.entries[:limit]:
        title = _clean(e.get("title", ""))
        if not title:
            continue
        pp = e.get("published_parsed") or e.get("updated_parsed")
        ts = pycal.timegm(pp) if pp else time.time()  # sin fecha: ts ficticio, "dated" False
        src = (e.get("source") or {}).get("title") or default_source or d.feed.get("title", "")
        out.append({"id": _news_id(title), "title": title, "link": e.get("link", ""),
                    "source": src, "ts": ts, "dated": bool(pp),
                    "date_basis": "published" if e.get("published_parsed") else "updated" if pp else "unknown", "summary": _clean(e.get("summary", ""))[:220], "hint": hint})
    return out


def _google_url(q):
    return f"https://news.google.com/rss/search?q={quote(q + ' when:1d')}&hl=en-US&gl=US&ceid=US:en"


def _fetch_feed(args):
    url, hint, src = args
    try:
        items = parse_feed(get(url, tries=1).content, hint, src)
        for item in items:
            item["feed_url"] = url
        return bool(items), items
    except Exception as e:
        log.warning("feed falló %s: %s", url[:70], e)
        return False, []


def fetch_news():
    jobs = [(_google_url(q), a, "") for a, c in config.ASSETS.items() for q in c["queries"]]
    jobs += [(_google_url(q), "MACRO", "") for q in config.MACRO_QUERIES]
    from agent.breaking_sources import QUERIES, FEEDS
    jobs += [(FEEDS[n], "MACRO", n) for n in ("SEC press", "US Defense", "Apple newsroom", "Nvidia newsroom")]
    jobs += [(_google_url(q), a, "") for a, queries in QUERIES.items() for q in queries]
    jobs += [(u, "MACRO", n) for n, u in config.EXTRA_FEEDS.items()]
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(_fetch_feed, jobs))
    ok = sum(1 for k, _ in results if k)
    if ok == 0:
        raise RuntimeError("todas las fuentes de noticias fallaron")
    from agent.news_filter import classify
    from agent.breaking_news import detect
    from agent.news_verifier import verify
    from agent.news_corroboration import corroborate
    from agent.event_magnitude import assess
    seen = {}
    for _, items in results:
        for it in items:
            evidence = {k: it.get(k) for k in ("title","source","link","ts","dated","date_basis","summary","feed_url")}
            if it["id"] not in seen:
                it["reports"] = [evidence]
                it["hints"] = [it["hint"]]
                seen[it["id"]] = it
            else:
                old = seen[it["id"]]
                if evidence not in old["reports"]:
                    old["reports"].append(evidence)
                if it["hint"] not in old["hints"]:
                    old["hints"].append(it["hint"])
                if it["dated"] and not old["dated"]:
                    old.update(it)
    out = list(seen.values())
    for it in out:
        it["triage"] = classify(it)
        it["breaking"] = detect(it)
        it["verification"] = verify(it["breaking"])
        it["magnitude"] = assess(it["breaking"])
    corroborate(out)
    out.sort(key=lambda it: (it["triage"]["candidate"], it["triage"]["fresh"],
                             it["triage"]["importance"], it["ts"]), reverse=True)
    return out, ok, len(jobs)


# ---------------- velas (OHLC) ----------------
def _bars(rows):
    """rows: [(t,o,h,l,c)] -> lista de dicts ordenada, sin huecos None."""
    out = [{"t": t, "o": o, "h": h, "l": l, "c": c} for t, o, h, l, c in rows
           if None not in (t, o, h, l, c)]
    out.sort(key=lambda b: b["t"])
    return out


def yahoo_candles(sym, rng, interval):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(sym)}?range={rng}&interval={interval}"
    res = get(url).json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    return _bars(zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"]))


def kraken_candles(pair, interval_min):
    d = get(f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval={interval_min}").json()
    if d.get("error"):
        raise RuntimeError(d["error"])
    key = next(k for k in d["result"] if k != "last")
    return _bars((int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4])) for r in d["result"][key])


def twelve_candles(sym, interval, size):
    d = get("https://api.twelvedata.com/time_series?symbol=%s&interval=%s&outputsize=%d&timezone=UTC&apikey=%s"
            % (quote(sym), interval, size, config.TWELVEDATA_KEY)).json()
    if "values" not in d:
        raise RuntimeError(d.get("message", "sin datos"))
    rows = []
    for v in d["values"]:
        t = v["datetime"] if " " in v["datetime"] else v["datetime"] + " 00:00:00"
        ts = pycal.timegm(datetime.strptime(t, "%Y-%m-%d %H:%M:%S").timetuple())
        rows.append((ts, float(v["open"]), float(v["high"]), float(v["low"]), float(v["close"])))
    return _bars(rows)


def candles(asset):
    """Cadena de respaldo. Devuelve (velas_15m, velas_diarias, fuente)."""
    c, errs = config.ASSETS[asset], []
    chain = [("yahoo", lambda: (yahoo_candles(c["yf"], "5d", "15m"), yahoo_candles(c["yf"], "1mo", "1d")))]
    if c.get("kraken"):
        chain.append(("kraken", lambda: (kraken_candles(c["kraken"], 15), kraken_candles(c["kraken"], 1440))))
    if config.TWELVEDATA_KEY and c.get("td"):
        chain.append(("twelvedata", lambda: (twelve_candles(c["td"], "15min", 200),
                                             twelve_candles(c["td"], "1day", 10))))
    for name, fn in chain:
        try:
            intra, daily = fn()
            if len(intra) >= 30 and len(daily) >= 3:
                return intra, daily, name
            errs.append(f"{name}: pocas velas ({len(intra)}/{len(daily)})")
        except Exception as e:
            errs.append(f"{name}: {str(e)[:80]}")
    raise RuntimeError("; ".join(errs))


def chart_levels(intra):
    """Niveles calculados de velas 15m: rango 24h, rango de la última killzone de cada sesión y
    el FVG (3 velas) sin rellenar más cercano al precio. Función pura."""
    last24 = intra[-96:]
    out = {"h24": max(b["h"] for b in last24), "l24": min(b["l"] for b in last24)}
    for session in sessions.SESSIONS:
        groups = {}
        for bar in intra:
            t = datetime.fromtimestamp(bar["t"], session.tz)
            if t.weekday() < 5 and session.start <= t.time() < session.end:
                groups.setdefault(t.date(), []).append(bar)
        if groups:
            latest = groups[max(groups)]
            out[f"{session.key}_ts"] = latest[-1]["t"]
            out[f"{session.key}_h"] = max(b["h"] for b in latest)
            out[f"{session.key}_l"] = min(b["l"] for b in latest)
    price, best = intra[-1]["c"], None
    seg = intra[-96:]
    for i in range(2, len(seg)):
        a, c = seg[i - 2], seg[i]
        if c["l"] > a["h"]:
            kind, lo, hi = "alcista", a["h"], c["l"]
        elif c["h"] < a["l"]:
            kind, lo, hi = "bajista", c["h"], a["l"]
        else:
            continue
        later = seg[i + 1:]
        if kind == "alcista" and any(b["l"] <= lo for b in later):
            continue  # ya rellenado
        if kind == "bajista" and any(b["h"] >= hi for b in later):
            continue
        dist = 0 if lo <= price <= hi else min(abs(price - lo), abs(price - hi))
        if best is None or dist < best[0]:
            best = (dist, {"fvg": kind, "fvg_lo": lo, "fvg_hi": hi})
    if best:
        out.update(best[1])
    return out


def structure_candles(asset):
    """Velas 1h (~1 mes) para la estructura 4h. Yahoo; Kraken de respaldo (BTC)."""
    c, errs = config.ASSETS[asset], []
    chain = [lambda: yahoo_candles(c["yf"], "1mo", "1h")]
    if c.get("kraken"):
        chain.append(lambda: kraken_candles(c["kraken"], 60))
    for fn in chain:
        try:
            bars = fn()
            if len(bars) >= 120:
                return bars
            errs.append(f"pocas velas ({len(bars)})")
        except Exception as e:
            errs.append(str(e)[:80])
    raise RuntimeError("; ".join(errs))


def build_snapshot(asset, intra, daily, source="", now=None):
    """Función pura (testeable): métricas intradía a partir de velas 15m y diarias."""
    if not intra or not daily or len(intra) < 30 or len(daily) < 3:
        return None
    now = now or time.time()
    n = len(intra)
    trs = []
    for i in range(n - 15, n - 1):
        b, p = intra[i], intra[i - 1]
        trs.append(max(b["h"] - b["l"], abs(b["h"] - p["c"]), abs(b["l"] - p["c"])))
    atr = sum(trs) / len(trs)
    ranges = [b["h"] - b["l"] for b in intra]
    price = intra[-1]["c"]

    def move(k):
        ref = intra[-1 - k]["c"]
        return price - ref, (price / ref - 1) * 100

    d1h, p1h = move(4)
    _, p4h = move(16)
    prev = daily[-2]
    last_ts = intra[-1]["t"]
    age = (now - last_ts) / 60
    max_age = 90 if config.ASSETS[asset].get("h24") else 180
    return {
        **chart_levels(intra),
        "asset": asset, "price": round(price, 5), "atr15": round(atr, 5),
        "d_1h": d1h, "chg_1h": round(p1h, 3), "chg_4h": round(p4h, 3),
        "chg_day": round((price / prev["c"] - 1) * 100, 3),
        "last_range": ranges[-1], "avg_range": sum(ranges[-41:-1]) / 40,
        "pdh": prev["h"], "pdl": prev["l"], "pdc": prev["c"],
        "ts": last_ts, "age_min": round(age, 1), "stale": age > max_age, "source": source,
    }


def snapshot(asset):
    intra, daily, src = candles(asset)
    from agent.news_market import reaction
    snap = build_snapshot(asset, intra, daily, src)
    if snap:
        snap["news_market"] = reaction(intra, time.time())
        snap["closed_prices"] = [[b["t"]+900,b["c"]] for b in intra if b["t"]+900 <= time.time()][-100:]
    return snap


# ---------------- calendario económico ----------------
def fetch_calendar():
    raw = get("https://nfs.faireconomy.media/ff_calendar_thisweek.json").json()
    out = []
    for e in raw:
        if e.get("impact") != "High" or e.get("country") not in ("USD", "EUR"):
            continue
        try:
            ts = datetime.fromisoformat(e["date"]).timestamp()
        except (KeyError, ValueError):
            continue
        out.append({"title": e.get("title", ""), "country": e["country"], "ts": ts,
                    "actual": e.get("actual"), "revised": e.get("revised"),
                    "forecast": e.get("forecast", ""), "previous": e.get("previous", "")})
    out.sort(key=lambda x: x["ts"])
    return out


# ---------------- sentimiento cripto ----------------
def fetch_fear_greed():
    d = get("https://api.alternative.me/fng/?limit=1").json()["data"][0]
    return {"value": int(d["value"]), "label": d["value_classification"]}
