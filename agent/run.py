"""Un ciclo del agente (lo ejecuta GitHub Actions cada ~5 min). Estado y resultados en DATA_DIR (JSON)."""
from collections import Counter
import json
import logging
import os
import re
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .claims import verify_price_claim
from . import decision, delivery, evaluation, config, llm, notify, positioning, scorecard, sessions, signals, sources, structure

log = logging.getLogger("run")
EMOJI = {"alcista": "🟢", "bajista": "🔴", "neutral": "⚪"}
TAG = {"alcista": "chart_with_upwards_trend", "bajista": "chart_with_downwards_trend", "neutral": "warning"}
MAX_ALERTS = 300


# ---------------- cierre semanal del mercado ----------------
def market_window(now):
    """(cerrado, ts_reapertura). Cerrado de viernes 17:00 a domingo 18:00 (hora de Nueva York, con horario de verano)."""
    tz = ZoneInfo(config.MARKET_TZ)
    t = datetime.fromtimestamp(now, tz)
    mins = (t.weekday() * 24 + t.hour) * 60 + t.minute
    close = (config.CLOSE_WEEKDAY * 24 + config.CLOSE_HOUR) * 60
    open_ = (config.OPEN_WEEKDAY * 24 + config.OPEN_HOUR) * 60
    if not close <= mins < open_:
        return False, None
    reopen = (t + timedelta(minutes=open_ - mins)).replace(second=0, microsecond=0)
    return True, int(reopen.timestamp())


# ---------------- persistencia ----------------
def _path(name):
    return os.path.join(config.DATA_DIR, name)


def load(name, default):
    try:
        with open(_path(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(name, data):
    os.makedirs(config.DATA_DIR, exist_ok=True)
    tmp = _path(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, _path(name))


def cooldown_ok(st, key, minutes, now):
    last = st["cooldown"].get(key)
    if last and now - last < minutes * 60:
        return False
    st["cooldown"][key] = now
    return True


# ---------------- alertas ----------------
class Ctx:
    def __init__(self):
        self.now = time.time()
        self.started = time.monotonic()
        self.st = load("state.json", {})
        for k, d in (("seen", {}), ("cooldown", {}), ("fails", {}), ("last", {}), ("err", {})):
            self.st.setdefault(k, d)
        self.alerts = load("alerts.json", [])
        self.market = load("market.json", {})
        self.score = scorecard.migrate(load("scorecard.json", {}))
        self.bias_book = load("bias_evaluation.json", {})
        self.pushes = 0
        self.fallback_pushes = 0
        self.llm_state = "ok"
        self.closed, self.reopen_ts = market_window(self.now)
        self.muted = 0  # push omitidos por mercado cerrado

    def clock(self):
        return self.now + time.monotonic() - self.started

    def _muted(self, asset):
        """Mercado cerrado: se silencian los activos que no operan 24/7 (BTC sigue, salvo WEEKEND_BTC_PUSH=0)."""
        if not self.closed:
            return False
        return any(a != "BTC" or not config.WEEKEND_BTC_PUSH for a in asset.split(","))

    def emit(self, asset, kind, direction, severity, title, body="", link="", source="", by="reglas",
             ts=None, dated=True, fresh=True, push_eligible=True, evidence=None):
        if kind == "noticia":
            symbols = (asset or "").split(",")
            if not all(s in config.ASSETS or s == "MACRO" for s in symbols):
                log.warning("Noticia omitida por activo ambiguo: %r", asset)
                return False
        pushed = False
        # push inmediato solo si el hecho es reciente (<= NEWS_PUSH_MAX_AGE_MIN, fecha real del feed y la IA no lo ve como viejo)
        recent = (kind != "noticia" or (dated and fresh and ts is not None
                  and 0 <= self.now - ts <= config.NEWS_PUSH_MAX_AGE_MIN * 60))
        verified = bool(evidence and evidence.get("document_sha256") and evidence.get("claim_status") == "confirmada")
        news_push = (kind == "noticia" and verified and push_eligible and recent and config.NEWS_PUSH and severity >= config.NEWS_PUSH_MIN_SEV
                     and not (by == "reglas-ia" and self.fallback_pushes >= config.MAX_FALLBACK_PUSH))
        if news_push:  # excepción: noticia de alto impacto => push inmediato, a cualquier hora (incluso con el mercado cerrado)
            age = int((self.now-ts)/60) if ts else 0
            timing = f"hace {age} min · " if age >= 15 else ""
            pushed = notify.push(f"{asset} · {timing}{title}"[:120], f"{asset} · {body or title}",
                                 priority=severity, tags=[TAG.get(direction, "warning")], click=link,
                                 reservation=(evidence or {}).get("event_id"))
            self.pushes += pushed
            if by == "reglas-ia":
                self.fallback_pushes += 1
        elif config.DIGEST_ONLY or kind == "noticia":
            pass  # modo resumen: la alerta solo se guarda; el aviso va en el resumen de la killzone
        elif severity >= config.MIN_SEVERITY and self._muted(asset):
            self.muted += 1
        elif severity >= config.MIN_SEVERITY:
            if by == "reglas-ia" and self.fallback_pushes >= config.MAX_FALLBACK_PUSH:
                pass
            else:
                head = (f"{EMOJI.get(direction, '⚪')} {asset} {direction} · {severity}/5" if kind == "noticia"
                        else f"{EMOJI.get(direction, '⚪')} {title}")
                pushed = notify.push(head[:120], body or title, priority=severity,
                                     tags=[TAG.get(direction, "warning")], click=link)
                self.pushes += pushed
                if by == "reglas-ia":
                    self.fallback_pushes += 1
        self.alerts.insert(0, {"ts": int(self.now), "asset": asset, "kind": kind, "direction": direction,
                               "severity": severity, "title": title, "body": body, "link": link,
                               "source": source, "pushed": int(pushed), "by": by,
                               **({"published_ts": ts if dated else 0, "evidence_verified": bool(evidence and evidence.get("document_sha256"))}
                                  if kind == "noticia" and ts is not None else {}),
                               **(evidence or {})})
        return pushed


def job(ctx, name, fn):
    try:
        fn()
        ctx.st["last"][name] = ctx.now
        ctx.st["fails"][name] = 0
        ctx.st["err"].pop(name, None)
    except Exception as e:
        log.exception("job %s", name)
        n = ctx.st["fails"].get(name, 0) + 1
        ctx.st["fails"][name] = n
        ctx.st["err"][name] = str(e)[:300]
        if n >= 3 and cooldown_ok(ctx.st, f"fail:{name}", 360, ctx.now):
            notify.push("⚠️ Agente con fallos", f"'{name}' falla {n} veces seguidas: {str(e)[:150]}",
                        priority=3, tags=["warning"])


# ---------------- trabajos ----------------
def price_job(ctx):
    snaps, status, ok = ctx.market.get("snapshots", {}), {}, 0
    for asset in config.ASSETS:
        try:
            s = sources.snapshot(asset)
            if not s:
                raise RuntimeError("datos insuficientes")
            snaps[asset] = s
            status[asset] = {"ok": True, "source": s["source"], "age_min": s["age_min"]}
            ok += 1
            for sig in signals.check_signals(asset, s):
                if cooldown_ok(ctx.st, f"{asset}:{sig['kind']}:{sig['direction']}", config.SIGNAL_COOLDOWN_MIN, ctx.now):
                    ctx.emit(asset, sig["kind"], sig["direction"], sig["severity"], sig["title"], sig["body"])
        except Exception as e:
            status[asset] = {"ok": False, "error": str(e)[:160]}
            log.warning("precio %s: %s", asset, e)
    ctx.market["snapshots"] = snaps
    ctx.market["price_status"] = status
    if ok == 0:
        raise RuntimeError("sin precios de ningún activo: " + "; ".join(
            f"{a}: {v.get('error', '')[:60]}" for a, v in status.items()))


def verified_news_job(ctx, items):
    from . import verified_news, issuer_release

    accepted = ctx.st.setdefault("verified_pushes", {})
    checked = set()
    matched = set()
    max_age = min(120, config.NEWS_PUSH_MAX_AGE_MIN) * 60
    for item in items:
        for report in item.get("reports", []):
            url = verified_news.candidate_report(report, ctx.now, 86400)
            verifier = verified_news.verify_rate_change
            if not url:
                url = issuer_release.candidate(report, ctx.now, 86400)
                verifier = issuer_release.verify
            if not url:
                continue
            if url in checked:
                if url in accepted:
                    matched.add(item["id"])
                continue
            checked.add(url)
            if url + "|expired" in ctx.st.get("urgent_audit", {}):
                matched.add(item["id"])
                continue
            first = ctx.st.setdefault("news_first_seen", {}).setdefault(url, int(ctx.clock()))
            event = verifier(url, report)
            if not event:
                continue
            matched.add(item["id"])
            source = event.get("source", "Federal Reserve")
            symbols = event.get("symbols", list(config.ASSETS))
            old = next((a for a in ctx.alerts if a.get("link") == url and a.get("pushed")
                        and a.get("document_sha256")), {})
            if url in accepted and (not old or (old["title"], old.get("actual")) == (event["title"], event.get("actual"))):
                continue
            published = datetime.fromtimestamp(event["published_ts"], ZoneInfo(config.LOCAL_TZ))
            detected = ctx.clock()
            if detected < event["published_ts"]:
                continue
            if detected - event["published_ts"] > max_age:
                missed = ctx.st.setdefault("urgent_audit", {})
                missed.setdefault(url + "|expired", {"published_ts":event["published_ts"], "detected_ts":first,
                                  "verified_ts":int(detected), "reason":"fuera de ventana"})
                continue
            age = int((detected - event["published_ts"]) / 60)
            late = f"Hace {age} min · " if age >= 15 else ""
            changes = []
            for symbol, snap in ctx.market.get("snapshots", {}).items():
                obs = snap.get("news_market", {})
                end = obs.get("bar_end", 0)
                if (symbol in symbols and snap.get("asset",symbol) == symbol and obs.get("status") == "observed"
                        and event["published_ts"] <= end - 900 and 0 <= detected-end <= 1800):
                    changes.append(f"{symbol} {obs['return_15m_pct']:+.2f}% 15 min hasta {decision.local(end)}")
            price = "; ".join(changes) or "sin precios fiables posteriores"
            update = f"Rectificación del aviso {decision.local(old['ts'])}. " if old else ""
            body = (f"{late}{update}{event['title']} · confirmada por {source} · {published:%d/%m %H:%M} PY\n"
                    f"Dato: {event.get('actual') or 's/d'} · consenso s/d · revisión previa s/d.\n"
                    f"Precio: {price}. Causalidad sin verificar.\n{event.get('scenarios') or verified_news.scenarios(event)}")
            event_id = url + "|" + event["title"] + "|" + str(event.get("actual")) + "|" + str(old.get("ntfy_accepted_ts", 0))
            ledger = ctx.st.setdefault("urgent_audit", {})
            audit = ledger.setdefault(event_id, {"published_ts":event["published_ts"], "detected_ts":first})
            evidence = {"document_sha256": event["sha256"], "verified_ts": int(detected),
                        "first_detected_ts":first, "android_received_ts":None, "claim_status":"confirmada",
                        "event_id":event_id, "supersedes":old.get("event_id"), "original_url":url, "actual":event.get("actual")}
            if config.NEWS_PUSH and config.NTFY_TOPIC and not delivery.reserve(event_id):
                audit["reservation_exists"] = True
                continue
            ctx.alerts = [a for a in ctx.alerts if not (a.get("event_id") == event_id and not a.get("pushed"))]
            pushed = ctx.emit(
                ",".join(symbols), "noticia", "neutral", 5, event["title"], body,
                url, source, by="documento oficial", ts=event["published_ts"],
                evidence=evidence,
            )
            if pushed:
                accepted_at = int(ctx.clock())
                audit.update(verified_ts=int(detected), ntfy_accepted_ts=accepted_at, android_received_ts=None)
                audit["latency"] = accepted_at - event["published_ts"]
                accepted[url] = accepted_at
                ctx.alerts[0].update(ntfy_accepted_ts=accepted_at,
                                     publication_to_ntfy_s=accepted_at - event["published_ts"])
    return matched


def news_job(ctx):
    if ctx.now - ctx.st["last"].get("noticias_fetch", 0) < config.NEWS_EVERY_MIN * 60:
        return
    items, ok, total = sources.fetch_news()
    ctx.st["last"]["noticias_fetch"] = ctx.now
    ctx.market["news_sources"] = {"ok": ok, "total": total}
    verified = verified_news_job(ctx, items)
    from agent.news_market import btc_flow
    from agent.primary_evidence import review_candidates

    candidates = [i for i in items if i["id"] not in verified and i.get("breaking", {}).get("candidate")][:25]
    review = {"ts": int(ctx.now), "items": candidates}
    review["primary_documents"] = review_candidates(candidates)
    if any("BTC" in i["breaking"]["assets"] for i in candidates):
        review["btc_flow"] = btc_flow(sources.get, time.time)
    categories = {category for item in candidates for category in item["breaking"]["categories"]}
    from agent.official_documents import FDIC_URL, OFAC_URL

    references = {}
    for category, key, url, max_age in (
        ("financial_crisis", "fdic_documents", FDIC_URL, 2 * 86400),
        ("sanctions", "ofac_documents", OFAC_URL, 3600),
    ):
        if category not in categories:
            continue
        cached = ctx.market.get(key, {})
        fresh = 0 <= ctx.now - cached.get("ts", 0) <= max_age
        references[key] = {"status": "reference_only" if fresh else "unavailable", "source_url": url,
                           "fetched_ts": cached.get("ts"), "records": cached.get("records", [])[:10] if fresh else []}
    if references:
        review["official_context"] = references
    if "corporate" in categories:
        from agent.index_weights import corporate_weights, fetch
        today = datetime.fromtimestamp(ctx.now, ZoneInfo(config.MARKET_TZ)).date()
        cached = ctx.market.get("corporate_weights", {})
        if not 0 <= ctx.now - cached.get("ts", 0) < 3600:
            cached = {"ts": int(ctx.now), "snapshots": fetch(sources.get, today)}
            ctx.market["corporate_weights"] = cached
        review["corporate_weights"] = [
            {"item_id": item["id"], "observations": corporate_weights(item["title"], cached["snapshots"])}
            for item in candidates if "corporate" in item["breaking"]["categories"]
        ]
    ctx.market["breaking_review"] = review
    cutoff = ctx.now - config.NEWS_MAX_AGE_H * 3600
    if not ctx.st["seen"]:  # primer arranque: no inundar con noticias viejas
        for i in items:
            ctx.st["seen"][i["id"]] = ctx.now
        log.info("bootstrap: %d titulares marcados como vistos", len(items))
        return
    new = [i for i in items if i["ts"] >= cutoff and i["id"] not in ctx.st["seen"] and i["id"] not in verified]
    new.sort(key=lambda i: (i.get("breaking", {}).get("candidate", False), i.get("triage", {}).get("importance", 0), i["ts"]), reverse=True)
    new = new[:config.MAX_NEWS_PER_CYCLE]
    if not new:
        return
    results, by = None, "ia"
    try:  # la cadena de IAs ya salta sola de un proveedor a otro y respeta sus tiempos de espera
        results = llm.classify(ctx.st, new)
        ctx.llm_state = f"ok ({ctx.st.get('llm_last', '?')})"
    except llm.LLMUnavailable as e:
        log.warning("Ninguna IA disponible: %s", e)
        ctx.llm_state = f"respaldo ({str(e)[:80]})"
    if results is None:
        results, by = llm.fallback_classify(new), "reglas-ia"
    for i in new:  # solo marcamos tras clasificar (si falla todo, reintenta)
        ctx.st["seen"][i["id"]] = ctx.now
    for r in results:
        sev = r["severity"]
        it = r["item"]
        # Experimental gate: unverified breaking candidates remain in review only.
        # Unconfirmed breaking candidates are retained in breaking_review and in the app.
        from .claims import classify
        claim = classify(it)
        claim["price_observation"] = verify_price_claim(it, ctx.market.get("snapshots", {}))
        body = f"{claim['claim_status']} · Hipótesis editorial: {r['reason']}\nFuente: {it['title']} ({it['source']})"
        ctx.emit(",".join(r["assets"]), "noticia", r["direction"], sev, it["title"], body, it["link"],
                 it["source"], by=by, ts=it["ts"], dated=it.get("dated", False), fresh=r.get("fresh", True),
                 push_eligible=False, evidence=claim)


def calendar_job(ctx):
    if ctx.now - ctx.st["last"].get("calendario_fetch", 0) > 3600 or not ctx.market.get("calendar"):
        ctx.market["calendar"] = sources.fetch_calendar()
        ctx.st["last"]["calendario_fetch"] = ctx.now
    for ev in ctx.market.get("calendar", []):
        mins = (ev["ts"] - ctx.now) / 60
        if 0 < mins <= config.CALENDAR_WARN_MIN and cooldown_ok(ctx.st, f"cal:{ev['ts']}:{ev['title']}", 1440, ctx.now):
            ctx.emit("MACRO", "calendario", "neutral", 3, f"En {int(mins)} min: {ev['country']} {ev['title']}",
                     f"Previo: {ev['previous'] or '–'} · Pronóstico: {ev['forecast'] or '–'}. Se espera volatilidad.")


def fear_greed_job(ctx):
    if ctx.now - ctx.st["last"].get("fg_fetch", 0) < 1800 and ctx.market.get("fear_greed"):
        return
    ctx.market["fear_greed"] = sources.fetch_fear_greed()
    ctx.st["last"]["fg_fetch"] = ctx.now


def pos_job(ctx, name, every_s, retry_s, fn):
    """Fuente auxiliar: nunca lanza (no cuenta como fallo del agente). Reintenta cada retry_s si no hay datos."""
    key, err = f"{name}_try", ctx.market.setdefault("pos_err", {})
    if ctx.now - ctx.st["last"].get(key, 0) < (every_s if ctx.market.get(name) else retry_s):
        return
    ctx.st["last"][key] = ctx.now
    try:
        ctx.market[name] = {"ts": int(ctx.now), **fn()}
        err.pop(name, None)
    except Exception as e:
        log.warning("posicionamiento %s: %s", name, e)
        err[name] = str(e)[:160]


def _macro():
    m = positioning.macro_snapshot()
    if not m:
        raise RuntimeError("DXY/10Y/VIX sin datos")
    return {"data": m, "regime": positioning.regime(m), "hints": positioning.macro_hints(m)}


def _deriv(ctx):
    d = positioning.fetch_deriv()
    hist = [h for h in ctx.market.get("deriv_hist", []) if ctx.now - h[0] < 48 * 3600]
    d["oi_chg_24h"] = positioning.oi_change_24h(hist, ctx.now, d.get("oi_usd"))
    if d.get("oi_usd"):
        hist.append([int(ctx.now), d["oi_usd"]])
    ctx.market["deriv_hist"] = hist
    d["read"] = positioning.deriv_read(d)
    return d


def documentary_job(ctx):
    from agent.official_documents import FDIC_URL, OFAC_URL, fdic_records, ofac_records
    pos_job(ctx, "fdic_documents", 86400, 3600, lambda: {"records": fdic_records(sources.get(FDIC_URL, tries=1).json())})
    pos_job(ctx, "ofac_documents", 1800, 3600, lambda: {"records": ofac_records(sources.get(OFAC_URL, tries=1).text)})


def positioning_job(ctx):
    pos_job(ctx, "macro", 1800, 600, _macro)
    pos_job(ctx, "cot", 12 * 3600, 3600, positioning.fetch_cot)
    pos_job(ctx, "deriv", 1800, 600, lambda: _deriv(ctx))


DXY_TF = {"5m": ("5d", "5m", 300, 1), "15m": ("5d", "15m", 900, 1), "1h": ("1mo", "1h", 3600, 1),
          "4h": ("3mo", "1h", 14400, 4), "1d": ("1y", "1d", 86400, 1)}   # rango, intervalo Yahoo, seg/vela, remuestreo


def dxy_zone(rsi_now, prev, hi, lo, margin=5):
    """Zona con histéresis: 'ob' (>= hi), 'os' (<= lo) o '' (neutral). Solo sale de la zona al volver `margin` puntos."""
    if rsi_now >= hi:
        return "ob"
    if rsi_now <= lo:
        return "os"
    if prev == "ob" and rsi_now > hi - margin:
        return "ob"
    if prev == "os" and rsi_now < lo + margin:
        return "os"
    return ""


def dxy_rsi_job(ctx):
    """Aviso push cuando el RSI(14) del DXY entra en sobrecompra/sobreventa. Fuente auxiliar: nunca lanza."""
    tf = config.DXY_RSI_TF if config.DXY_RSI_TF in DXY_TF else "1h"
    rng, itv, sec, rs = DXY_TF[tf]
    err = ctx.market.setdefault("pos_err", {})
    try:
        bars = sources.yahoo_candles(positioning.MACRO["DXY"], rng, itv)
        if rs > 1:
            bars = structure.resample(bars, sec)
        bars = [b for b in bars if b["t"] + sec <= ctx.now]      # solo velas cerradas
        val = positioning.rsi([b["c"] for b in bars])
        if val is None:
            raise RuntimeError("pocas velas para RSI14")
        err.pop("dxy_rsi", None)
    except Exception as e:
        log.warning("dxy_rsi: %s", e)
        err["dxy_rsi"] = str(e)[:160]
        return
    prev = ctx.st.get("dxy_zone", "")
    zone = dxy_zone(val, prev, config.DXY_RSI_HI, config.DXY_RSI_LO)
    ctx.market["dxy_rsi"] = {"ts": int(ctx.now), "rsi": val, "tf": tf, "zone": zone, "bar_ts": bars[-1]["t"]}
    if zone == prev:
        return
    ctx.st["dxy_zone"] = zone
    if not zone or ctx.closed or not config.DXY_RSI_ALERT:
        return
    ob = zone == "ob"
    title = f"DXY RSI14 {val:g} ({tf}): {'SOBRECOMPRA' if ob else 'SOBREVENTA'}"
    body = (f"El dólar entra en {'sobrecompra' if ob else 'sobreventa'} (RSI14 {'≥' if ob else '≤'} "
            f"{config.DXY_RSI_HI if ob else config.DXY_RSI_LO}). "
            + ("Posible agotamiento del dólar: ojo a rebote en XAUUSD/EURUSD." if ob
               else "Posible rebote del dólar: ojo a presión en XAUUSD/EURUSD.")
            + " Es contexto, no señal de entrada.")
    pushed = notify.push(title, body, priority=2, tags=["warning"])
    ctx.pushes += pushed
    ctx.alerts.insert(0, {"ts": int(ctx.now), "asset": "DXY", "kind": "señal", "direction": "neutral",
                          "severity": 3, "title": title, "body": body, "link": "", "source": "RSI14",
                          "pushed": int(pushed), "by": "reglas"})


def context_text(ctx):
    loc = ZoneInfo(config.LOCAL_TZ)
    L = [f"Hora local: {datetime.fromtimestamp(ctx.now, loc).strftime('%a %d/%m/%Y %H:%M')}"]
    for a, s in ctx.market.get("snapshots", {}).items():
        flag = " [DATOS DESACTUALIZADOS]" if s["stale"] else ""
        L.append(f"{a}: {s['price']} | 1h {s['chg_1h']:+.2f}% | 4h {s['chg_4h']:+.2f}% | día {s['chg_day']:+.2f}%"
                 f" | ATR15 {s['atr15']:.4g} | PDH {s['pdh']:g} PDL {s['pdl']:g}{flag}")
    fg = ctx.market.get("fear_greed")
    if fg:
        L.append(f"Miedo y codicia cripto: {fg['value']} ({fg['label']})")
    ev = [e for e in ctx.market.get("calendar", []) if ctx.now - 1800 < e["ts"] < ctx.now + 86400]
    if ev:
        L.append("Eventos de alto impacto (24h):")
        for e in ev:
            t = datetime.fromtimestamp(e["ts"], loc).strftime("%a %H:%M")
            L.append(f"- {t} {e['country']} {e['title']} (prev {e['previous'] or '–'}, pron {e['forecast'] or '–'})")
    recent = [a for a in ctx.alerts if a["severity"] >= 3 and a["kind"] != "briefing"][:12]
    if recent:
        L.append("Alertas recientes:")
        for a in recent:
            L.append(f"- {a['asset']} {a['direction']} {a['severity']}/5: {a['title'][:120]}")
    return "\n".join(L)


def _levels(s):
    parts = [f"PDH {s['pdh']:g} PDL {s['pdl']:g}"]
    if "h24" in s:
        parts.append(f"24h {s['h24']:g}-{s['l24']:g}")
    for k, n in (("asia", "Asia"), ("lon", "Londres"), ("ny", "NY")):
        if f"{k}_h" in s:
            parts.append(f"{n} {s[k + '_h']:g}-{s[k + '_l']:g}")
    if s.get("fvg"):
        parts.append(f"FVG {s['fvg']} {s['fvg_lo']:g}-{s['fvg_hi']:g}")
    return " | ".join(parts)


def _news_window(ctx):
    """Noticias clasificadas de las últimas DIGEST_NEWS_H horas, las más fuertes primero."""
    cut = ctx.now - config.DIGEST_NEWS_H * 3600
    news = [a for a in ctx.alerts if a["kind"] == "noticia" and cut <= a.get("published_ts", a["ts"]) <= ctx.now]
    news.sort(key=lambda a: (-a["severity"], -a["ts"]))
    return news


def digest_news(ctx):
    news = _news_window(ctx)
    review = ctx.market.get("breaking_review", {})
    pending = []
    for item in review.get("items", []):
        age = ctx.now - item["ts"]
        detection = item["breaking"]
        if not (item.get("dated") and 0 <= age <= 7200):
            continue
        pending.append({
            "asset": ",".join(detection["assets"]), "title": item["title"],
            "direction": "neutral", "severity": None, "evidence_verified": False,
            "body": f"En revisión · {item['source']}",
        })
    return pending[:3] + news[:12 - len(pending[:3])]


def structure_job(ctx):
    """Estructura 4h (swings, cuñas, zonas) de cada activo. Un activo sin datos se omite."""
    out = {}
    for a in config.ASSETS:
        try:
            snap = ctx.market.get("snapshots", {}).get(a)
            price = snap["price"] if snap and not snap["stale"] else None
            res = structure.analyze(structure.resample(sources.structure_candles(a)), price)
            if res:
                out[a] = res
        except Exception as e:
            log.warning("estructura %s: %s", a, e)
    ctx.market["structure"] = out


def structure_text(st):
    parts = [f"tendencia {st['trend']}"]
    if st["pattern"]:
        parts.append(f"{st['pattern']} (línea {st['line']:g})")
    if st["res"]:
        parts.append("resistencias " + ", ".join(f"{x:g}" for x in st["res"]))
    if st["sup"]:
        parts.append("soportes " + ", ".join(f"{x:g}" for x in st["sup"]))
    if st["wedge_target"] is not None:
        parts.append(f"objetivo de la cuña {st['wedge_target']:g}")
    return " | ".join(parts)


def confluence_of(ctx, asset):
    """(sesgo técnico, sesgo noticias, neto, etiqueta, sesgo final) cruzando estructura 4h y noticias."""
    st = ctx.market.get("structure", {}).get(asset)
    tech = st["bias"] if st else "neutral"
    news = [item for item in _news_window(ctx) if item.get("evidence_verified", True)]
    nb, net = structure.news_bias(news, asset)
    label, final = structure.confluence(tech, nb)
    return tech, nb, net, label, final


def digest_bias(ctx, asset):
    """(etiqueta, sesgo final) que usa el resumen: confluencia técnica+noticias, o solo precio sin estructura."""
    if ctx.market.get("structure", {}).get(asset):
        _, _, _, label, final = confluence_of(ctx, asset)
        return label, final
    s = ctx.market["snapshots"][asset]
    thr = config.ASSETS[asset]["daily_pct"] / 10
    return "solo precio", "alcista" if s["chg_4h"] > thr else "bajista" if s["chg_4h"] < -thr else "neutral"


def kz_header(window):
    """Encabezado con el rango de seguimiento en hora local."""
    loc = ZoneInfo(config.LOCAL_TZ)
    start, end = window.start.astimezone(loc), window.end.astimezone(loc)
    return f"{window.session.emoji} {window.session.name} ({start:%H:%M}–{end:%H:%M})"


def digest_context(ctx, header, plans=None):
    loc = ZoneInfo(config.LOCAL_TZ)
    L = [header + " (horas locales)", f"Hora local: {datetime.fromtimestamp(ctx.now, loc):%a %d/%m/%Y %H:%M}"]
    for a, s in ctx.market.get("snapshots", {}).items():
        flag = " [DATOS DESACTUALIZADOS]" if s["stale"] else ""
        L.append(f"{a}: {s['price']} | 1h {s['chg_1h']:+.2f}% | 4h {s['chg_4h']:+.2f}% | día {s['chg_day']:+.2f}%"
                 f" | ATR15 {s['atr15']:.4g} | {_levels(s)}{flag}")
        st = ctx.market.get("structure", {}).get(a)
        L.append("  ESTRUCTURA 4h: " + (structure_text(st) if st else "no disponible"))
        tech, nb, net, label, final = confluence_of(ctx, a)
        L.append(f"  CONFLUENCIA: técnica {tech} + noticias {nb} (neto {net:+d}) => {label}; sesgo final {final}")
    if plans:
        L.append("PLAN 1:2 calculado (copia estas cifras exactas):")
        L += [f"- {a} {p['dir']}: {plan_line(p)}" for a, p in plans.items()]
    pos = positioning.lines(ctx.market, ctx.now)
    if pos:
        L.append("CONTEXTO DE POSICIONAMIENTO (solo informativo, no cambia el sesgo):")
        L += pos
    fg = ctx.market.get("fear_greed")
    if fg:
        L.append(f"Miedo y codicia cripto: {fg['value']} ({fg['label']})")
    ev = [e for e in ctx.market.get("calendar", []) if ctx.now - 1800 < e["ts"] < ctx.now + 12 * 3600]
    if ev:
        L.append("Eventos de alto impacto (próximas 12h):")
        for e in ev:
            t = datetime.fromtimestamp(e["ts"], loc).strftime("%a %H:%M")
            L.append(f"- {t} {e['country']} {e['title']} (prev {e['previous'] or '–'}, pron {e['forecast'] or '–'})")
    news = digest_news(ctx)
    L.append(f"Noticias clasificadas ({len(news)}):" if news else "Noticias clasificadas: ninguna relevante.")
    for a in news:
        status = " · sin verificación" if a.get("evidence_verified") is False else ""
        rating = f" {a['severity']}/5" if a["severity"] is not None else ""
        L.append(f"- {a['asset']} {a['direction']}{rating}{status}: {a['title'][:110]} | {a['body'].split(chr(10))[0][:120]}")
    return "\n".join(L)


def fallback_digest(ctx):
    """Resumen por reglas cuando falta tiempo o la IA no está disponible."""
    L = ["NOTICIAS"]
    news = digest_news(ctx)[:4]
    for item in news:
        status = " [sin verificación]" if item.get("evidence_verified") is False else ""
        L.append(f"• {item['asset']}{status}: {item['title'][:100]}")
    if not news:
        L.append("• Sin noticias relevantes")
    L.append("ANÁLISIS (sin IA)")
    plans = digest_plans(ctx)
    snapshots = ctx.market.get("snapshots", {})
    for a in config.ASSETS:
        s = snapshots.get(a)
        if not s or s["stale"]:
            reason = "datos desactualizados" if s else "sin datos"
            L.append(f"⚪ {a} neutral · {reason} · sin plan")
            continue
        st = ctx.market.get("structure", {}).get(a)
        px = s["price"]
        label, d = digest_bias(ctx, a)
        if st:
            lv_all = st["res"] + st["sup"] + ([st["wedge_target"]] if st["wedge_target"] is not None else [])
            extra = f" · {st['pattern']}" if st["pattern"] else ""
        else:
            extra = ""
            lv_all = [s[k] for k in ("pdh", "pdl", "h24", "l24") if k in s]
        up, down = [x for x in lv_all if x > px], [x for x in lv_all if x < px]
        above = f"{min(up):g}" if up else "sin nivel"
        below = f"{max(down):g}" if down else "sin nivel"
        pl = plans.get(a)
        if pl:
            lv = plan_line(pl)
        else:
            lv = f"rango {below}–{above}" if label != "en conflicto" else "esperar confirmación"
        L.append(f"{EMOJI[d]} {a} {d} · {label}{' (datos viejos)' if s['stale'] else ''}\n   {px:g}{extra} · {lv}")
    pos = positioning.lines(ctx.market, ctx.now, full=False)
    if pos:
        L += ["CONTEXTO"] + pos
    return "\n".join(L)


def px(x):
    return f"{x:.5f}" if abs(x) < 10 else f"{x:.2f}"


def plan_line(pl):
    return f"entrada {px(pl['entry'])} · SL {px(pl['sl'])} · TP {px(pl['tp'])} (1:{pl['rr']:g})"


def levels_for(ctx, asset):
    """Niveles estructurales reales (zonas 4h, PDH/PDL, rango 24h, rangos de sesión) para ubicar el SL."""
    s = ctx.market["snapshots"][asset]
    st = ctx.market.get("structure", {}).get(asset)
    lv = list(st["res"] + st["sup"]) if st else []
    for k in ("pdh", "pdl", "h24", "l24", "asia_h", "asia_l", "lon_h", "lon_l", "ny_h", "ny_l"):
        if k in s:
            lv.append(s[k])
    return lv


def macro_tags(ctx, asset, direction):
    """Etiquetas para medir después si el contexto macro aportó: régimen y alineación del viento macro con el plan."""
    mac = ctx.market.get("macro")
    if not mac or ctx.now - mac["ts"] > 6 * 3600:
        return {}
    hint = mac["hints"].get(asset, ["neutral"])[0]
    return {"regime": mac.get("regime") or "n/d",
            "macro": "neutral" if hint == "neutral" else "a favor" if hint == direction else "en contra"}


def digest_plans(ctx):
    """{activo: plan + sesgo} para los sesgos direccionales con datos al día. Es lo que se envía y se mide."""
    out = {}
    for a, s in ctx.market.get("snapshots", {}).items():
        if a not in config.ASSETS or s.get("asset", a) != a or s["stale"]:
            continue
        label, d = digest_bias(ctx, a)
        pl = scorecard.plan(d, s["price"], s["atr15"], levels_for(ctx, a))
        if pl:
            out[a] = {**pl, "dir": d, "label": label, "bar_ts": s["ts"], **macro_tags(ctx, a, d)}
    return out


def valid_digest_analysis(text, expected, plans):
    """Valida símbolos, sesgos y planes dentro del bloque de cada activo."""
    section = re.search(
        r"^\s*\**ANÁLISIS\**[ \t]*\n(.*?)(?=^[ \t]*(?:⚠️[ \t]*)?\**(?:CONTEXTO|AGENDA)\**[ \t]*$|\Z)",
        text, re.MULTILINE | re.DOTALL,
    )
    if not section:
        return False
    blocks = re.split(r"(?m)(?=^[ \t]*[🟢🔴⚪])", section[1])
    seen = set()
    for block in filter(str.strip, blocks):
        match = re.match(r"[ \t]*([🟢🔴⚪])\s+(\w+)\s+(alcista|bajista|neutral)\s*·", block)
        if not match:
            return False
        icon, asset, direction = match.groups()
        if asset in seen or expected.get(asset) != direction or EMOJI[direction] != icon:
            return False
        plan = plans.get(asset)
        details = re.findall(r"entrada[^\n]*", block, re.IGNORECASE)
        if details != ([plan_line(plan)] if plan else []):
            return False
        seen.add(asset)
    return seen == set(expected)


def _day(ts):
    return datetime.fromtimestamp(ts, ZoneInfo(config.LOCAL_TZ)).strftime("%Y-%m-%d")


def score_lines(ctx):
    """Resultado de la última sesión medida y aciertos de hoy/semana/mes/año (a/(a+f)). Vacío si no hay nada."""
    L = []
    done = [d for d in ctx.score["done"] if d["outcome"] != "sin_datos" and ctx.now - d["ts"] < 48 * 3600]
    if done:
        last = max(d["ts"] for d in done)
        grp = [d for d in done if d["ts"] == last]
        ic = {"acierto": "✅TP", "fallo": "❌SL", "sin_movimiento": "➖"}
        L.append(f"RESULTADO {grp[0]['slot']}: " + " · ".join(f"{d['asset']} {ic[d['outcome']]}" for d in grp))
    per = scorecard.periods(ctx.score["days"], _day(ctx.now))
    parts = []
    for p, n in (("day", "hoy"), ("week", "sem"), ("month", "mes"), ("year", "año")):
        x = per[p][0]
        if x["a"] + x["f"]:
            parts.append(f"{n} {x['a']}/{x['a'] + x['f']} ({x['hit']:.0f}%)")
    if parts:
        L.append("🎯 Aciertos: " + " · ".join(parts))
    return "\n".join(L)


def score_record(ctx, window, plans):
    """Guarda los planes del resumen recién enviado para verificarlos al terminar la killzone."""
    name = window.session.name
    hz = (window.end.timestamp() - int(ctx.now)) / 3600
    for a, p in plans.items():
        core = {k: p[k] for k in ("entry", "sl", "tp", "risk", "basis", "rr", "regime", "macro") if k in p}
        scorecard.add(ctx.score, ctx.now, a, p["dir"], p["label"], name, core, p["bar_ts"], hz)


def score_job(ctx):
    """Mide los sesgos cuya killzone ya terminó, con velas de 15m. Sin velas suficientes se reintenta."""
    pend = [r for r in ctx.score["open"] if scorecard.due(r, ctx.now)]
    bars = {}
    for r in pend:
        try:
            if r["asset"] not in bars:
                bars[r["asset"]] = sources.candles(r["asset"])[0]
            res = scorecard.evaluate(r, bars[r["asset"]])
        except Exception as e:
            log.warning("aciertos %s: %s", r["asset"], e)
            res = None
        if res is None and ctx.now - (r["ts"] + r["hz"] * 3600) > scorecard.EXPIRE_H * 3600:
            res = {"outcome": "sin_datos", "r": 0.0}
        if res:
            scorecard.close(ctx.score, r, res, _day(r["ts"]))


def digest_job(ctx, fast=False):
    """Emite un resumen por sesión entre la hora prevista y su apertura de referencia."""
    if not config.DIGEST_ONLY or ctx.closed:
        return
    window = sessions.due_window(ctx.clock())
    if not window or ctx.st.get("last_digest") == window.key:
        return
    header = kz_header(window)
    if not fast:
        structure_job(ctx)
    plans = digest_plans(ctx)
    report = decision.build(ctx.market, ctx.alerts, ctx.st.get("decision", {}), window.session,
                            ctx.now, ctx.st["last"].get("noticias_fetch", 0))
    text, by = report["text"], "reglas"
    generated = ctx.clock()
    ctx.st.setdefault("digest_attempts", {})[window.key] = int(generated)
    deadline = window.reference.timestamp()
    if generated >= deadline:
        log.warning("Resumen %s venció antes de enviarse", window.key)
        return
    if config.NTFY_TOPIC and not delivery.reserve(window.key):
        ctx.st.setdefault("reserved_sessions", {})[window.key] = int(generated)
        return
    lead = next((r["symbol"] for r in report["rows"] if r["priority"]), None)
    if lead:
        header = lead + " · " + header
    pushed = notify.push(header, text, priority=4, tags=["newspaper"], reservation=window.key)
    accepted = ctx.clock() if pushed else None
    if not pushed and config.NTFY_TOPIC:
        raise RuntimeError("ntfy no aceptó el resumen")  # sin marcar: reintenta en el próximo ciclo
    if pushed:
        ctx.st["decision"] = report
        evaluation.record(ctx.bias_book, report, ctx.market, window, accepted)
    ctx.st["last_digest"] = window.key
    ctx.pushes += pushed
    ctx.alerts.insert(0, {"ts": int(ctx.now), "asset": "MACRO", "kind": "briefing", "direction": "neutral",
                          "severity": 1, "title": header, "body": text, "link": "",
                          "source": "IA" if by == "ia" else "reglas", "pushed": int(pushed), "by": by,
                          "study_start": int(window.start.timestamp()), "study_end": int(window.end.timestamp()),
                          "decision": report, "android_received_ts": None,
                          "session_key": window.key, "generated_ts": int(generated),
                          "deadline_ts": int(deadline), "ntfy_accepted_ts": int(accepted) if accepted else None,
                          "on_time": accepted < deadline if accepted else False})
    try:
        score_record(ctx, window, plans)
    except Exception:  # el registro de aciertos nunca debe afectar al resumen ya enviado
        log.exception("registro de aciertos")


def audit_digest_windows(ctx):
    """Report recent missed deadlines even when no runner started during the window."""
    history = ctx.st.setdefault("digest_windows", {})
    attempts = ctx.st.setdefault("digest_attempts", {})
    end = ctx.clock()
    for window in sessions.scheduled_windows(end - 3 * 86400, end, 4):
        deadline = window.reference.timestamp()
        if deadline > end or window.key in history:
            continue
        record = next((a for a in ctx.alerts if a.get("session_key") == window.key), {})
        accepted = record.get("ntfy_accepted_ts")
        if accepted:
            status = "on_time" if record["on_time"] else "accepted_late"
        elif window.key in attempts:
            status = "attempted_without_acceptance"
        else:
            status = "no_recorded_attempt"
        copies = sum(bool(a.get("ntfy_accepted_ts")) for a in ctx.alerts if a.get("session_key") == window.key)
        history[window.key] = {"duplicate_acceptances":max(0,copies-1),"deadline_ts": int(deadline), "status": status,
                               "ntfy_accepted_ts": accepted}
        if status != "on_time":
            log.warning("Resumen %s: %s", window.key, status)
    ctx.st["digest_windows"] = {key: row for key, row in history.items()
                                if row["deadline_ts"] >= end - 14 * 86400}
    ctx.st["digest_attempts"] = {key: ts for key, ts in attempts.items() if ts >= end - 14 * 86400}


def briefing_job(ctx):
    if config.DIGEST_ONLY:  # el resumen por killzone reemplaza al briefing de la mañana
        return
    loc = datetime.fromtimestamp(ctx.now, ZoneInfo(config.LOCAL_TZ))
    today = loc.strftime("%Y-%m-%d")
    due = loc.weekday() < 5 and (loc.hour, loc.minute) >= (config.BRIEFING_HOUR, 30) and loc.hour < config.BRIEFING_HOUR + 3
    if not due or ctx.st.get("last_briefing") == today:
        return
    report = decision.build(ctx.market, ctx.alerts, ctx.st.get("decision", {}), sessions.SESSIONS[2],
                            ctx.now, ctx.st["last"].get("noticias_fetch", 0))
    title = report["text"].split(" · ")[0] + " · Briefing de la mañana"
    key = "morning:" + today
    if config.NTFY_TOPIC and not delivery.reserve(key):
        return
    pushed = notify.push(title, report["text"], priority=3, tags=["newspaper"], reservation=key)
    if not pushed:
        return
    ctx.st["last_briefing"] = today
    ctx.st["decision"] = report
    ctx.pushes += 1
    ctx.alerts.insert(0, {"ts": int(ctx.now), "asset": "MACRO", "kind": "briefing", "direction": "neutral",
                          "severity": 1, "title": title, "body": report["text"], "link": "",
                          "source": "reglas", "pushed": 1, "by": "reglas", "decision":report,
                          "ntfy_accepted_ts":int(ctx.clock()), "android_received_ts":None})


# ---------------- principal ----------------
def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    ctx = Ctx()
    window = sessions.due_window(ctx.clock())
    if window and window.reference.timestamp() - ctx.clock() < 180:
        job(ctx, "resumen", lambda: digest_job(ctx, fast=True))
    job(ctx, "precios", lambda: price_job(ctx))
    window = sessions.due_window(ctx.clock())
    if window:
        job(ctx, "resumen", lambda: digest_job(ctx, fast=window.reference.timestamp()-ctx.clock() < 180))
    job(ctx, "noticias", lambda: news_job(ctx))
    job(ctx, "calendario", lambda: calendar_job(ctx))
    job(ctx, "documentos", lambda: documentary_job(ctx))
    job(ctx, "sentimiento", lambda: fear_greed_job(ctx))
    job(ctx, "posicionamiento", lambda: positioning_job(ctx))
    dxy_rsi_job(ctx)
    job(ctx, "briefing", lambda: briefing_job(ctx))
    job(ctx, "aciertos", lambda: score_job(ctx))
    job(ctx, "resumen", lambda: digest_job(ctx, fast=True))

    if config.DIGEST_ONLY:
        audit_digest_windows(ctx)
    ctx.alerts = ctx.alerts[:MAX_ALERTS]
    cut = ctx.now - 3 * 86400
    ctx.st["seen"] = {k: v for k, v in ctx.st["seen"].items() if v >= cut}
    ctx.st["cooldown"] = {k: v for k, v in ctx.st["cooldown"].items() if v >= ctx.now - 2 * 86400}
    ctx.st["verified_pushes"] = {url: ts for url, ts in ctx.st.get("verified_pushes", {}).items() if ts >= cut}
    ctx.market["updated"] = int(ctx.now)
    ctx.market["calendar"] = [e for e in ctx.market.get("calendar", []) if ctx.now - 7200 < e["ts"] < ctx.now + 172800]

    ctx.score["stats"] = scorecard.summary(ctx.score["totals"])
    ctx.score["periods"] = scorecard.periods(ctx.score["days"], _day(ctx.now))
    ctx.score["rr"], ctx.score["break_even"] = scorecard.RR, scorecard.BREAK_EVEN
    ctx.score["updated"] = int(ctx.now)
    evaluation.observe(ctx.bias_book, ctx.market, ctx.now)
    save("bias_evaluation.json", ctx.bias_book)
    save("scorecard.json", ctx.score)
    save("alerts.json", ctx.alerts)
    save("market.json", ctx.market)
    save("state.json", ctx.st)
    save("health.json", {
        "updated": int(ctx.now), "last": ctx.st["last"], "fails": ctx.st["fails"], "errors": ctx.st["err"],
        "llm": ctx.llm_state, "llm_last": ctx.st.get("llm_last", ""), "llm_providers": llm.status(ctx.st),
        "model": config.GEMINI_MODEL or ctx.st.get("model", ""),
        "ia_configured": llm.configured(), "gemini_configured": llm.configured(),  # gemini_configured: compat. app
        "ntfy_configured": bool(config.NTFY_TOPIC),
        "delivery": delivery.metrics(ctx.st.get("digest_windows", {}), ctx.st.get("urgent_audit", {})),
        "bias_outcomes": dict(Counter(r.get("outcome","abierto") for r in ctx.bias_book.values() if r["version"] == decision.VERSION)),
        "claim_counts_recent": dict(Counter(a.get("claim_status","sin verificar") for a in ctx.alerts if a["kind"] == "noticia")),
        "pushes": ctx.pushes, "digest_windows": ctx.st.get("digest_windows", {}),
        "market_closed": ctx.closed, "reopen_ts": ctx.reopen_ts, "muted": ctx.muted,
        "btc_push": bool(config.WEEKEND_BTC_PUSH), "digest_only": bool(config.DIGEST_ONLY),
    })
    log.info("ciclo OK · alertas=%d push=%d ia=%s", len(ctx.alerts), ctx.pushes, ctx.llm_state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
