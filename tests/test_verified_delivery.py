from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from agent import config, run, sessions, verified_news


def timestamp(hour, minute):
    return datetime(2026, 12, 2, hour, minute, tzinfo=ZoneInfo("America/Asuncion")).timestamp()


def test_official_alert_retries_deduplicates_and_measures_acceptance(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "NEWS_PUSH", 1)
    monkeypatch.setattr(config, "DIGEST_ONLY", 0)
    ctx = run.Ctx()
    ctx.now = timestamp(11, 0)
    ctx.closed = True
    monkeypatch.setattr(ctx, "clock", lambda: ctx.now + 8)
    official = "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261202a.htm"
    report = {"feed_url": verified_news.FED_FEED, "date_basis": "published",
              "ts": ctx.now - 60, "link": official + "?tracking=1"}
    item = {"id": "official", "reports": [report]}
    rumor = {"id": "rumor", "reports": [dict(report, feed_url="https://news.google.com/rss")]}
    attempts = []
    outcomes = iter([False, True])
    monkeypatch.setattr(run.notify, "push", lambda *a, **kw: attempts.append((a, kw)) or next(outcomes))
    monkeypatch.setattr(verified_news.primary_evidence, "retrieve", lambda url: {
        "status": "retrieved_for_review", "sha256": "hash",
        "excerpt": "In support of its goals, the Committee decided to lower the target range for the federal funds rate.",
    })
    assert run.verified_news_job(ctx, [rumor, item]) == {"official"}
    assert ctx.alerts[0]["pushed"] == 0
    assert run.verified_news_job(ctx, [item]) == {"official"}
    assert run.verified_news_job(ctx, [item]) == {"official"}
    assert len(attempts) == 2 and len(ctx.alerts) == 1
    assert attempts[-1][1]["click"] == official
    assert "EUR/USD" in attempts[-1][0][1] and "BTC" in attempts[-1][0][1]
    assert ctx.alerts[0]["publication_to_ntfy_s"] == 68


def test_official_release_requires_fresh_dated_decision(monkeypatch):
    now = timestamp(11, 0)
    url = "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261202a.htm"
    report = {"feed_url": verified_news.FED_FEED, "date_basis": "published", "ts": now, "link": url}
    assert verified_news.candidate_report(report, now, 7200) == url
    assert verified_news.candidate_report(dict(report, date_basis="updated"), now, 7200) is None
    assert verified_news.candidate_report(report, now + 7201, 7200) is None
    assert verified_news.candidate_report(dict(report, link=url.replace("20261202", "20261201")), now, 7200) is None
    monkeypatch.setattr(verified_news.primary_evidence, "retrieve", lambda url: {
        "status": "retrieved_for_review", "excerpt": "The Committee could lower rates in the future.", "sha256": "hash",
    })
    assert verified_news.verify_rate_change(url, report) is None


@pytest.mark.parametrize(("index", "key"), [(0, "asia"), (1, "lon"), (2, "ny")])
def test_session_fast_delivery_and_timing(monkeypatch, tmp_path, index, key):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DIGEST_ONLY", 1)
    ctx = run.Ctx()
    day = datetime(2026, 12, 2).date()
    window = sessions.SESSIONS[index].on(day)
    ctx.now = window.reference.timestamp() - 10
    ctx.closed = False
    elapsed = iter([0, 2, 4, 4])
    monkeypatch.setattr(ctx, "clock", lambda: ctx.now + next(elapsed))
    monkeypatch.setattr(run.notify, "push", lambda *a, **kw: True)
    run.digest_job(ctx, fast=True)
    run.digest_job(ctx, fast=True)
    alert, = ctx.alerts
    assert alert["session_key"] == f"{key}:{day}"
    assert alert["generated_ts"] == ctx.now + 2
    assert alert["ntfy_accepted_ts"] == ctx.now + 4
    assert alert["on_time"]


def test_london_gap_is_recorded_without_a_late_push(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    ctx = run.Ctx()
    ctx.now = timestamp(5, 13)
    assert sessions.due_window(timestamp(2, 53)) is None
    assert sessions.due_window(ctx.now) is None
    run.audit_digest_windows(ctx)
    assert ctx.st["digest_windows"]["lon:2026-12-02"]["status"] == "no_recorded_attempt"
