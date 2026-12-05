"""Strict UTC timestamps and an injectable clock.

Only the form YYYY-MM-DDTHH:MM:SSZ is accepted, and the date must exist on the calendar
(2030-02-30 is refused, not rolled over). Demos and tests use FixedClock so results are
deterministic.
"""
import datetime as dt
import re

_RX = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class ClockError(ValueError):
    pass


def parse(value) -> dt.datetime:
    if not isinstance(value, str) or not _RX.match(value):
        raise ClockError(f"not a strict UTC timestamp: {value!r}")
    try:
        return dt.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError as e:
        raise ClockError(f"impossible date or time: {value!r}") from e


def valid(value) -> bool:
    try:
        parse(value)
        return True
    except ClockError:
        return False


def fmt(moment: dt.datetime) -> str:
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class FixedClock:
    def __init__(self, start: str):
        self._now = parse(start)

    def now(self) -> dt.datetime:
        return self._now

    def iso(self) -> str:
        return fmt(self._now)

    def advance(self, minutes: int = 0, days: int = 0) -> str:
        self._now += dt.timedelta(minutes=minutes, days=days)
        return self.iso()
