import unittest
from types import SimpleNamespace
from unittest.mock import patch

from agent import run


class ManualReportTests(unittest.TestCase):
    def test_report_has_no_push_or_scorecard_mutation(self):
        ctx = SimpleNamespace(now=10000, clock=lambda: 10001,
                              st={"last": {"manual_structure": 9999}},
                              market={"structure": {"BTC": {}}})
        with patch.object(run, "digest_news", return_value=[{
            "asset": "BTC", "title": "News", "link": "https://example.com",
            "source": "source", "evidence_verified": True,
        }]), patch.object(run, "fallback_digest", return_value="Report"), \
             patch.object(run.notify, "push") as push, \
             patch.object(run, "structure_job") as structure:
            run.manual_report_job(ctx)
        push.assert_not_called()
        structure.assert_not_called()
        self.assertEqual(ctx.market["manual_report"]["generated_ts"], 10001)
        self.assertEqual(ctx.market["manual_report"]["text"], "Report")
        self.assertTrue(ctx.market["manual_report"]["news"][0]["verified"])

    def test_pending_news_retries_and_is_removed_after_acceptance(self):
        item = {"asset": "BTC", "direction": "neutral", "severity": 5,
                "body": "test", "link": "https://example.com", "published_ts": 9990}
        ctx = SimpleNamespace(clock=lambda: 10000, pushes=0, alerts=[],
                              st={"pending_news_push": {"event": item}})
        with patch.object(run.config, "NEWS_PUSH", 1), \
             patch.object(run.config, "NEWS_PUSH_MIN_SEV", 4), \
             patch.object(run.config, "NEWS_PUSH_MAX_AGE_MIN", 120), \
             patch.object(run.notify, "push", side_effect=[False, True]) as push:
            run.retry_news_pushes(ctx)
            self.assertIn("event", ctx.st["pending_news_push"])
            run.retry_news_pushes(ctx)
        self.assertEqual(push.call_count, 2)
        self.assertEqual(ctx.pushes, 1)
        self.assertEqual(ctx.st["pending_news_push"], {})
