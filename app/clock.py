import re
from datetime import date, datetime, timedelta
from os import getenv
from typing import Optional
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("America/Sao_Paulo")

_CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")


def parse_clock(value: str) -> Optional[str]:
    """A 24-hour time as zero-padded HH:MM, or None when it is not a real time of day."""
    match = _CLOCK.fullmatch(value.strip())
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def daily_time(stored: Optional[str], env_name: str, default: str = "08:00") -> str:
    """A daily clock time: the stored setting wins over the environment, which wins over the default."""
    return parse_clock(stored or "") or parse_clock(getenv(env_name, "")) or default


def at_clock(now: datetime, clock: str) -> datetime:
    hour, minute = (int(part) for part in clock.split(":"))
    return now.replace(hour=hour, minute=minute, second=0, microsecond=0)


def next_midnight(now: datetime) -> datetime:
    return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def day_label(day: date) -> str:
    return f"{day.day} {day.strftime('%b')}"


def heading_date(day: date) -> str:
    return f"{day.strftime('%A')}, {day_label(day)}"
