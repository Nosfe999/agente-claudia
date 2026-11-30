import unittest
from agent.news_filter import classify

class NewsFilterTests(unittest.TestCase):
    def check(self, title, dated=True, ts=100000):
        return classify({"title": title, "dated": dated, "ts": ts}, now=100000)

    def test_fed_multimarket(self):
        self.assertEqual(len(self.check("Federal Reserve announces rate cut")["assets"]), 5)

    def test_crypto(self):
        self.assertEqual(self.check("Bitcoin exchange hacked")["assets"], {"BTC": 4})

    def test_corporate(self):
        self.assertEqual(set(self.check("Nvidia earnings beat forecasts")["assets"]), {"NASDAQ", "SP500"})

    def test_generic(self):
        self.assertFalse(self.check("Bitcoin price prediction")["candidate"])

    def test_undated(self):
        self.assertFalse(self.check("FOMC decision", dated=False)["candidate"])

    def test_stale(self):
        self.assertFalse(self.check("FOMC decision", ts=1)["candidate"])

    def test_no_direction(self):
        self.assertEqual(self.check("Federal Reserve rate cut")["direction"], "unknown")

if __name__ == "__main__":
    unittest.main()
