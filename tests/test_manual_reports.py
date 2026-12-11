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

    def test_fed_cutover_is_explicit_and_publication_based(self):
        from agent.verified_news import fed_owner
        from datetime import datetime, timezone
        cutoff = "2026-12-11T18:00:00Z"
        ts = datetime(2026, 12, 11, 18, tzinfo=timezone.utc).timestamp()
        self.assertEqual(fed_owner(ts, ""), "github")
        self.assertEqual(fed_owner(ts, "invalid"), "github")
        self.assertEqual(fed_owner(ts-1, cutoff), "github")
        self.assertEqual(fed_owner(ts, cutoff), "cloudflare")

    def test_delegated_news_retains_evidence_without_push(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory, patch.object(run.config, "DATA_DIR", directory):
            ctx = run.Ctx()
            with patch.object(run.notify, "push") as push:
                result = ctx.emit("BTC", "noticia", "neutral", 5, "test",
                                  link="https://example.com", ts=ctx.now,
                                  evidence={"delivery_owner": "cloudflare"},
                                  delivery_owner="cloudflare")
            push.assert_not_called()
            self.assertFalse(result)
            self.assertTrue(ctx.alerts[0]["evidence_verified"])
            self.assertEqual(ctx.alerts[0]["delivery_owner"], "cloudflare")

    def test_retired_openrouter_model_rediscovery(self):
        from agent import llm
        with patch.object(run.config, "OPENROUTER_MODEL", "retired:free"), \
             patch.object(llm, "_discover_compat", return_value=["replacement:free"]), \
             patch.object(llm, "_chat", side_effect=[FileNotFoundError("410"), "ok"]) as chat, \
             patch.object(llm.time, "sleep"):
            state = {}
            self.assertEqual(llm._call_compat("openrouter", state, "s", "u", False, 10), "ok")
            self.assertEqual(state["models"]["openrouter"], "replacement:free")
            self.assertEqual(chat.call_count, 2)

    def test_paid_fixed_openrouter_model_is_not_called(self):
        from agent import llm
        with patch.object(run.config, "OPENROUTER_MODEL", "paid/model"), \
             patch.object(llm, "_discover_compat", return_value=["replacement:free"]), \
             patch.object(llm, "_chat", return_value="ok") as chat, \
             patch.object(llm.time, "sleep"):
            self.assertEqual(llm._call_compat("openrouter", {}, "s", "u", False, 10), "ok")
            self.assertEqual(chat.call_args.args[1], "replacement:free")
