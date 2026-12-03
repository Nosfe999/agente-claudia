"""Versioned, source-bound session decisions. All times stored as Unix seconds."""
from datetime import datetime
from zoneinfo import ZoneInfo
import logging

from . import config

VERSION = "sweep-m5-v1"
PY_TZ = ZoneInfo("America/Asuncion")


def local(ts):
    return datetime.fromtimestamp(ts, PY_TZ).strftime("%d/%m %H:%M PY")


def build(market, alerts, previous, session, now, fetched):
    feed = market.get("news_sources", {})
    total, ok = feed.get("total", 0), feed.get("ok", 0)
    current = total and ok and 0 <= now - fetched <= 1800
    coverage = "fuentes vencidas o sin respuesta" if not current else f"{ok}/{total} fuentes"
    facts = [a for a in alerts if a.get("kind") == "noticia" and a.get("document_sha256")
             and a.get("evidence_verified") and a.get("severity", 0) >= 4
             and 0 <= now - a.get("published_ts", 0) <= 36000 and a.get("verified_ts", 0) <= now]
    revoked = {a["supersedes"] for a in facts if a.get("supersedes")}
    facts = [a for a in facts if a.get("event_id") not in revoked]
    facts.sort(key=lambda a: a["verified_ts"], reverse=True)
    rows = []
    ref = {"lon": "asia", "ny": "lon", "asia": "ny"}[session.key]
    for symbol, meta in config.ASSETS.items():
        snap = market.get("snapshots", {}).get(symbol, {})
        fact = next((a for a in facts if symbol in a.get("asset", "").split(",")), None)
        row = {"symbol": symbol, "priority": False, "direction": "neutral", "evidence": "ninguna"}
        rows.append(row)
        if snap.get("asset", symbol) != symbol:
            logging.warning("Activo ambiguo: clave %s, registro %s", symbol, snap.get("asset"))
            reason = "identidad ambigua"
        elif snap.get("stale", True) or not 0 <= now - snap.get("ts", 0) <= 1800:
            reason = "precio vencido o ausente"
        elif not current:
            reason = coverage
        elif not fact:
            reason = "sin catalizador confirmado"
        else:
            delta = snap.get("chg_4h", 0)
            up = delta > 0
            level = snap.get(ref + ("_l" if up else "_h"))
            stamp = snap.get(ref + "_ts", 0)
            distance = abs(snap["price"] - level) if level is not None else None
            atr = snap.get("atr15", 0)
            hint = market.get("macro", {})
            macro = hint.get("hints", {}).get(symbol, ["neutral"])[0] if 0 <= now-hint.get("ts",0) < 21600 else "neutral"
            if (up and macro == "bajista") or (not up and macro == "alcista"):
                reason = "precio y contexto macro contradictorios"
            elif abs(delta) < meta["daily_pct"] / 10:
                reason = "precio sin dirección en 4 h"
            elif distance is None or not 0 <= now - stamp <= 86400 or atr <= 0 or distance > 2 * atr:
                reason = "sin nivel reciente a distancia de barrido"
            else:
                source = meta.get({"yahoo":"yf","kraken":"kraken","twelvedata":"td"}.get(snap.get("source")))
                if not source:
                    row["reason"] = "instrumento de referencia desconocido"
                    continue
                row.update(direction="alcista" if up else "bajista", distance=distance / atr,
                           level=level, level_ts=stamp, instrument=source, reference=ref,
                           reason=fact["title"], evidence="confirmada", url=fact["link"],
                           source=fact["source"], fact_ts=fact["published_ts"], change_4h=delta)
                continue
        row["reason"] = reason
    ranked = sorted((r for r in rows if "distance" in r), key=lambda r:r["distance"])
    for row in ranked[:2]:
        row["priority"] = True
    for row in ranked[2:]:
        row["reason"] = "otros dos activos están más cerca de su nivel"
    signature = {r["symbol"]: [r["priority"], r["direction"], r["reason"], r.get("level")] for r in rows}
    prior = previous.get("signature", {})
    changed = [s for s,v in signature.items() if prior.get(s) != v]
    delta = ("primera lectura comparable" if not prior else ", ".join(changed) if changed else "sin cambios")
    ordered = ranked[:2] + [r for r in rows if not r["priority"]]
    first = ranked[0]["symbol"] if ranked else "Sin prioridad operativa"
    changes = []
    for symbol in changed:
        if symbol in prior:
            before, after = prior[symbol], signature[symbol]
            if before[:2] != after[:2]:
                changes.append(f"{symbol} {'vigilar '+after[1] if after[0] else 'pierde prioridad'}")
            elif before[2] != after[2]:
                changes.append(f"{symbol} {after[2]}")
            else:
                changes.append(f"{symbol} cambió el nivel")
    if changes:
        delta = ", ".join(changes)
    if ranked:
        top = ranked[0]
        extreme = "mín." if top["direction"] == "alcista" else "máx."
        first += f" · {extreme} {top['level']:g} ({top['instrument']})"
    lines = [f"{first} · Δ {delta} · {coverage}"]
    if facts and not ranked:
        lines.append(f"{facts[0]['asset']} · {facts[0]['title']} · {facts[0]['source']} {local(facts[0]['published_ts'])}")
    for r in ordered:
        symbol = r["symbol"]
        if not r["priority"]:
            lines.append(f"{symbol} · {r['reason']}")
            continue
        up = r["direction"] == "alcista"
        side, extreme = ("largo", "mínimo") if up else ("corto", "máximo")
        name = {"lon":"Londres","asia":"Asia","ny":"NY"}[ref]
        lines.extend([f"{symbol} · {session.name} · {side} condicional",
                      f"{r['reason']} ({r['source']}, {local(r['fact_ts'])}). Precio 4 h {r['change_4h']:+.2f}%.",
                      f"{extreme} de {name} {r['level']:g} · {r['instrument']} · corte {local(r['level_ts'])}.",
                      f"En MT5: barrido del {extreme} equivalente, rechazo y cierre M5 dentro. Descartar si retestea desde fuera y falla."])
    return {"version":VERSION, "as_of":int(now), "session":session.key, "signature":signature,
            "rows":ordered, "text":"\n".join(lines)}
