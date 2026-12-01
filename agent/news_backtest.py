"""Out-of-sample evaluation of archived, timestamped macro scenarios."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from statistics import mean

from .macro_impact import ASSETS, interpret
from .news_market import num


def evaluate(records, cutoff, horizon=3600):
    """Only use archived inputs available at decision time and prices from the same horizon."""
    counts = Counter()
    samples = defaultdict(list)
    seen = set()
    for row in sorted(records, key=lambda row: row["decision_ts"]):
        decision = row["decision_ts"]
        event = row["event"]
        if decision < cutoff:
            counts["before_cutoff"] += 1
            continue
        published = row["release_ts"]
        forecast = row["forecast_ts"]
        available = row["actual_available_ts"]
        if (not all(num(t) for t in (decision, published, forecast, available))
                or not forecast < published <= available <= decision):
            counts["invalid_timing"] += 1
            continue
        key = (event.get("kind"), event.get("release_id"))
        if key in seen:
            counts["duplicate_release"] += 1
            continue
        bias = interpret(event)["bias"]
        seen.add(key)
        for asset in ASSETS:
            direction = bias[asset]
            if direction not in ("bullish", "bearish"):
                counts["abstentions"] += 1
                continue
            prices = row.get("prices", {}).get(asset, {})
            entry, exit_ = prices.get("entry"), prices.get("exit")
            entry_ts, exit_ts = prices.get("entry_ts"), prices.get("exit_ts")
            if (not all(num(x) for x in (entry, exit_, entry_ts, exit_ts))
                    or min(entry, exit_) <= 0 or not decision <= entry_ts <= decision + 900
                    or exit_ts - entry_ts != horizon):
                counts["missing_or_misaligned_prices"] += 1
                continue
            change = exit_ / entry - 1
            if change == 0:
                counts["flat"] += 1
                continue
            samples[asset].append((direction == "bullish", change > 0))
    stats = {}
    for asset, rows in samples.items():
        up_frequency = mean(up for _, up in rows)
        stats[asset] = {
            "observations": len(rows),
            "directional_accuracy": mean(prediction == up for prediction, up in rows),
            "always_up_accuracy": up_frequency,
            "always_down_accuracy": 1 - up_frequency,
        }
    return {"status": "descriptive_only" if stats else "insufficient_data", "horizon_seconds": horizon,
            "cutoff_utc": datetime.fromtimestamp(cutoff, timezone.utc).isoformat(),
            "counts": dict(counts), "assets": stats, "edge_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", help="JSON Lines of archived releases and timestamped prices")
    parser.add_argument("--cutoff", required=True, help="ISO date for the held-out period, at 00:00 UTC")
    args = parser.parse_args()
    cutoff = datetime.strptime(args.cutoff, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    with open(args.archive, encoding="utf-8") as source:
        report = evaluate([json.loads(line) for line in source if line.strip()], cutoff)
    print(json.dumps(report, indent=2))
    return int(report["status"] == "insufficient_data")


if __name__ == "__main__":
    raise SystemExit(main())
