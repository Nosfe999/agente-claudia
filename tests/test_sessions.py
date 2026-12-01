from datetime import datetime

from agent.sessions import due_window, scheduled_windows


def ts(value):
    return datetime.fromisoformat(value).timestamp()


def test_each_market_follows_its_time_zone_during_dst_mismatch():
    samples = [
        ("2026-11-09T23:15:00+00:00", "asia"),
        ("2026-07-06T23:15:00+00:00", "asia"),
        ("2026-03-20T07:15:00+00:00", "lon"),  # US already on DST
        ("2026-07-07T06:15:00+00:00", "lon"),
        ("2026-11-10T12:45:00+00:00", "ny"),
        ("2026-07-07T11:45:00+00:00", "ny"),
    ]
    for value, key in samples:
        now = ts(value)
        window = due_window(now)
        assert window.session.key == key
        assert due_window(now - 1) is None
        assert due_window(window.reference.timestamp()) is None
        assert list(scheduled_windows(now, now, 1)) == [window]


def test_sunday_evening_in_paraguay_is_monday_in_tokyo():
    window = due_window(ts("2026-11-15T23:15:00+00:00"))
    assert window.key == "asia:2026-11-16"
    assert due_window(ts("2026-11-13T23:15:00+00:00")) is None
