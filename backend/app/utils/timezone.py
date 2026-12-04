"""Timezone utilities: store naive UTC in DB, display in Asia/Kolkata."""

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

IST_ZONE = ZoneInfo("Asia/Kolkata")
UTC_ZONE = timezone.utc


def utc_now() -> datetime:
    """Return current UTC datetime as naive datetime (for MySQL DATETIME storage)."""
    return datetime.now(UTC_ZONE).replace(tzinfo=None)


def ist_now() -> datetime:
    """Return current aware datetime in Asia/Kolkata."""
    return datetime.now(IST_ZONE)


def ist_today() -> date:
    """Return current date in Asia/Kolkata."""
    return ist_now().date()


def ensure_utc_aware(dt: datetime) -> datetime:
    """Attach UTC timezone if naive, or convert to UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC_ZONE)
    return dt.astimezone(UTC_ZONE)


def utc_to_ist(dt: datetime | None) -> datetime | None:
    """Convert a UTC datetime (naive or aware) to aware Asia/Kolkata datetime."""
    if dt is None:
        return None
    return ensure_utc_aware(dt).astimezone(IST_ZONE)


def ist_to_utc(dt: datetime) -> datetime:
    """Convert an Asia/Kolkata datetime (naive or aware) to naive UTC datetime."""
    if dt.tzinfo is None:
        aware = dt.replace(tzinfo=IST_ZONE)
    else:
        aware = dt.astimezone(IST_ZONE)
    return aware.astimezone(UTC_ZONE).replace(tzinfo=None)


def ist_date_time_to_utc(d: date, t: time) -> datetime:
    """Combine a local Asia/Kolkata date and time into naive UTC datetime."""
    return ist_to_utc(datetime.combine(d, t))


def format_ist_iso(dt: datetime | None) -> str | None:
    """Return ISO-8601 string in Asia/Kolkata (+05:30)."""
    converted = utc_to_ist(dt)
    return converted.isoformat() if converted else None


def format_ist_human(dt: datetime | None) -> str | None:
    """Return human-readable Asia/Kolkata timestamp string."""
    converted = utc_to_ist(dt)
    if not converted:
        return None
    return converted.strftime("%d %b %Y, %I:%M %p IST")
