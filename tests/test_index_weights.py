from datetime import date

from agent.index_weights import corporate_weights, qqq_weights, sp500_weights


def test_qqq_combines_both_alphabet_share_classes():
    payload = {"cusip": "QQQ", "effectiveDate": "2026-11-30", "holdings": [
        {"ticker": "GOOG", "percentageOfTotalNetAssets": 2.5},
        {"ticker": "GOOGL", "percentageOfTotalNetAssets": 2.5},
    ]}
    assert qqq_weights(payload) == (date(2026, 11, 30), {"alphabet": 0.05})
    assert qqq_weights({**payload, "holdings": payload["holdings"][:1]})[1] == {}


def test_index_weights_use_index_table_and_company_names():
    html = """<h3>Fund Top Holdings <span>as of Nov 30 2026</span></h3>
    <div><table><td data-label="Name:">NVIDIA Corp</td><td data-label="Weight:">50%</td></table></div>
    <h3>Index Top Holdings <span>as of Nov 30 2026</span></h3>
    <div><table><td data-label="Name:">NVIDIA Corp</td><td data-label="Weight:">5%</td></table></div>"""
    _, weights = sp500_weights(html)
    observations = corporate_weights("Nvidia CEO resigns", {
        "SP500": {"status": "observed", "weights": weights},
        "NASDAQ": {"status": "outside_freshness_window", "weights": {"nvidia": 0.09}},
    })
    assert observations == {"nvidia": {"SP500": 0.05}}
