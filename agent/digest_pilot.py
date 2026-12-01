"""Replay all three session digests in an isolated Android delivery test."""
import argparse
from copy import deepcopy
from datetime import datetime
import json
import re
import tempfile
from unittest.mock import patch
from zoneinfo import ZoneInfo

from . import config, llm, run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", help="Optional market.json snapshot, marked historical in the replay")
    parser.add_argument("--send", action="store_true", help="Send to the configured claudia-piloto topic")
    args = parser.parse_args()
    if args.send and not re.fullmatch(r"claudia-piloto-[0-9a-f]{24}", config.NTFY_TOPIC):
        parser.error("Set NTFY_TOPIC to a fresh claudia-piloto topic with 24 hexadecimal characters")
    market = {}
    if args.market:
        with open(args.market, encoding="utf-8") as source:
            market = json.load(source)
    real_push = run.notify.push
    attempts = []

    def probe(title, body, **kwargs):
        title = f"PRUEBA · {title}"
        body = "Ensayo de entrega de Claudia. Horario simulado. Datos históricos si están disponibles.\n\n" + body
        accepted = real_push(title, body, **kwargs) if args.send else True
        attempts.append({"title": title, "accepted": accepted})
        return accepted

    tz = ZoneInfo(config.MARKET_TZ)
    with (
        tempfile.TemporaryDirectory() as directory,
        patch.object(config, "DATA_DIR", directory),
        patch.object(config, "DIGEST_ONLY", 1),
        patch.object(run.notify, "push", probe),
        patch.object(run, "structure_job"),
        patch.object(llm, "digest", side_effect=llm.LLMUnavailable("ensayo sin IA")),
    ):
        ctx = run.Ctx()
        for hour in (19, 1, 6):
            # A Monday evening and the following Tuesday, away from weekly close.
            ctx.now = datetime(2026, 11, 9 if hour == 19 else 10, hour, 59, tzinfo=tz).timestamp()
            ctx.closed = run.market_window(ctx.now)[0]
            ctx.market = {"snapshots": deepcopy(market.get("snapshots", {}))}
            for snapshot in ctx.market["snapshots"].values():
                snapshot["stale"] = True
            attempts_before = len(attempts)
            try:
                run.digest_job(ctx)
                run.digest_job(ctx)
            except RuntimeError:
                if len(attempts) == attempts_before or attempts[-1]["accepted"]:
                    raise
    print(json.dumps({"mode": "ntfy" if args.send else "simulation", "attempts": attempts},
                     ensure_ascii=False, indent=2))
    return int(len(attempts) != 3 or not all(row["accepted"] for row in attempts))


if __name__ == "__main__":
    raise SystemExit(main())
