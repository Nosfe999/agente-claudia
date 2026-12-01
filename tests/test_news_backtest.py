from copy import deepcopy

from agent.news_backtest import evaluate


def release():
    return {
        "release_ts": 1000, "actual_available_ts": 1005, "forecast_ts": 900, "decision_ts": 1010,
        "event": {"kind": "us_cpi", "unit": "pct", "actual_source": "BLS", "verified": True,
                  "release_id": "cpi-example", "forecast_source": "archived", "forecast_pre_release": True,
                  "actual": "0.4", "forecast": "0.3"},
        "prices": {"BTC": {"entry": 100, "exit": 99, "entry_ts": 1200, "exit_ts": 4800}},
    }


def test_evaluation_uses_holdout_and_counts_duplicate_releases_once():
    report = evaluate([release(), deepcopy(release())], 1000)
    assert report["counts"]["duplicate_release"] == 1
    assert report["assets"]["BTC"] == {"observations": 1, "directional_accuracy": 1,
                                      "always_up_accuracy": 0, "always_down_accuracy": 1}
    assert report["edge_verified"] is False
    assert evaluate([release()], 1100)["counts"]["before_cutoff"] == 1


def test_evaluation_disallows_post_release_forecast_and_predecision_entry():
    row = release()
    row["forecast_ts"] = row["release_ts"]
    assert evaluate([row], 0)["counts"]["invalid_timing"] == 1
    row = release()
    row["prices"]["BTC"]["entry_ts"] = 1000
    assert evaluate([row], 0)["status"] == "insufficient_data"
