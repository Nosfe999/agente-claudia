"""Atomic cross-run reservations. An ambiguous POST must not be replayed."""
import hashlib
import os
from collections import Counter
from math import ceil
from statistics import median

import requests


def reserve(event):
    token = os.getenv("CLAUDIA_RESERVATION_TOKEN")
    if not token:
        if os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_WORKFLOW") == "agente":
            raise RuntimeError("Falta la credencial de reserva")
        return True
    root = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/git"
    tag = "tags/claudia-delivery/" + hashlib.sha256(event.encode()).hexdigest()
    headers = {"Authorization": "Bearer " + token}
    r = requests.post(root + "/refs", headers=headers, timeout=6,
                      json={"ref": "refs/" + tag, "sha": os.environ["GITHUB_SHA"]})
    if r.status_code == 422:
        existing = requests.get(root + "/ref/" + tag, headers=headers, timeout=6)
        if existing.ok and existing.json().get("ref") == "refs/" + tag:
            return False
    r.raise_for_status()
    return True


def release_rejected(event):
    """Only the holder calls this after an explicit ntfy rejection."""
    token = os.getenv("CLAUDIA_RESERVATION_TOKEN")
    if token:
        root = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/git/refs"
        digest = hashlib.sha256(event.encode()).hexdigest()
        response = requests.delete(f"{root}/tags/claudia-delivery/{digest}",
                                   headers={"Authorization": "Bearer " + token}, timeout=6)
        response.raise_for_status()


def distribution(values):
    ordered = sorted(values)
    return {"n":len(ordered), "median_s":median(ordered) if ordered else None,
            "p95_s":ordered[ceil(.95 * len(ordered))-1] if ordered else None,
            "worst_s":max(ordered, default=None)}


def metrics(windows, urgent):
    counts = Counter(row["status"] for row in windows.values())
    delays = [r["ntfy_accepted_ts"] - r["deadline_ts"] for r in windows.values() if r.get("ntfy_accepted_ts")]
    return {"session_count":len(windows), "session_status":dict(counts),
            "session_relative_to_deadline":distribution(delays),
            "urgent_publication_to_acceptance":distribution([r["latency"] for r in urgent.values() if "latency" in r]),
            "urgent_without_acceptance":sum("latency" not in r for r in urgent.values()),
            "duplicate_session_acceptances":sum(r.get("duplicate_acceptances",0) for r in windows.values()),
            "urgent_reservations_prevented":sum(bool(r.get("reservation_exists")) for r in urgent.values()),
            "android":"desconocida"}
