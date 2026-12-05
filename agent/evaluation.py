"""Forward bias observations, independent of simulated entries and stops."""
from .decision import VERSION


def observe(book, market, now):
    for r in book.values():
        if r["version"] != VERSION or r.get("outcome") or now < r["end"]:
            continue
        snap = market.get("snapshots", {}).get(r["symbol"], {})
        close = dict(snap.get("closed_prices", [])).get(r["end"])
        if close and snap.get("source") == r["source"]:
            move = (close / r["start_price"] - 1) * 100
            signed = move if r["direction"] == "alcista" else -move
            r.update(return_pct=move, outcome="favorable" if signed > 0 else "adverso" if signed < 0 else "plano")
        elif now > r["end"] + 86400:
            r["outcome"] = "sin datos"


def record(book, report, market, window, accepted):
    for row in report["rows"]:
        if not row["priority"]:
            continue
        sym = row["symbol"]
        snap = market["snapshots"][sym]
        key = f"{VERSION}/{window.key}/{sym}"
        book.setdefault(key, {"version":VERSION, "symbol":sym, "start_price":snap["price"],
                              "price_ts":snap["ts"], "source":snap["source"], "as_of":int(accepted),
                              "direction":row["direction"], "evidence":row["evidence"],
                              "session":window.session.key, "end":int(window.end.timestamp())})
