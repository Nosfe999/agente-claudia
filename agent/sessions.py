"""Session coverage and briefing deadlines, defined in each market's local time."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Session:
    key: str
    name: str
    emoji: str
    tz: ZoneInfo
    start: time
    end: time
    reference: time

    def on(self, day):
        if day.weekday() >= 5:
            return None
        start = datetime.combine(day, self.start, self.tz)
        end = datetime.combine(day, self.end, self.tz)
        reference = datetime.combine(day, self.reference, self.tz)
        return Window(self, day, start, end, reference)


@dataclass(frozen=True)
class Window:
    session: Session
    day: date
    start: datetime
    end: datetime
    reference: datetime

    @property
    def key(self):
        return f"{self.session.key}:{self.day.isoformat()}"

    @property
    def notice_ts(self):
        return self.reference.timestamp() - 45 * 60


SESSIONS = (
    Session("asia", "Asia", "🌏", ZoneInfo("Asia/Tokyo"), time(9), time(14), time(9)),
    Session("lon", "Londres", "🇬🇧", ZoneInfo("Europe/London"), time(8), time(11), time(8)),
    # The briefing precedes the 08:30 ET macro slot and covers 90 minutes after the cash open.
    Session("ny", "Nueva York", "🇺🇸", ZoneInfo("America/New_York"), time(7), time(11), time(8, 30)),
)


def due_window(ts):
    for session in SESSIONS:
        window = session.on(datetime.fromtimestamp(ts, session.tz).date())
        if window and window.notice_ts <= ts < window.reference.timestamp():
            return window
    return None


def scheduled_windows(first_ts, last_ts, days):
    for session in SESSIONS:
        last_day = datetime.fromtimestamp(last_ts, session.tz).date()
        first_day = max(datetime.fromtimestamp(first_ts, session.tz).date(), last_day - timedelta(days=days))
        for offset in range((last_day - first_day).days + 1):
            window = session.on(first_day + timedelta(days=offset))
            if window and first_ts <= window.notice_ts <= last_ts:
                yield window
