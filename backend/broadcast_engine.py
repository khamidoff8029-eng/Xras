"""Server-clock scheduling; no credentials, client clocks or background writes."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAYS = ("Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz")
CATCHUP_SECONDS = 300


def schedule_window(schedule, now):
    """Invalid historical data fails closed; date and weekdays intersect.

    DST gaps are skipped. A repeated wall minute uses fold=0 once per local date.
    Playlist without an end lasts until local midnight; announcements have a
    five-minute start/catch-up window, capped by an explicit end.
    """
    try:
        zone = ZoneInfo(schedule.get("timezone") or "Europe/Istanbul")
        local = now.astimezone(zone)
        day = local.date()
        if not schedule.get("active", True):
            return None
        if schedule.get("date") and schedule["date"] != day.isoformat():
            return None
        if schedule.get("days") and DAYS[day.weekday()] not in schedule["days"]:
            return None
        start = datetime.strptime(day.isoformat() + " " + schedule["start_time"], "%Y-%m-%d %H:%M").replace(tzinfo=zone, fold=0)
        start_utc = start.astimezone(timezone.utc)
        if start_utc.astimezone(zone).replace(tzinfo=None) != start.replace(tzinfo=None):
            return None  # Nonexistent DST wall time.
        end = datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=zone)
        if schedule.get("end_time"):
            end = datetime.strptime(day.isoformat() + " " + schedule["end_time"], "%Y-%m-%d %H:%M").replace(tzinfo=zone, fold=0)
        end_utc = end.astimezone(timezone.utc)
        if schedule.get("type") == "announcement":
            end_utc = min(end_utc, start_utc + timedelta(seconds=CATCHUP_SECONDS))
        if not start_utc <= now < end_utc:
            return None
        return start_utc, end_utc, day.isoformat()
    except (KeyError, TypeError, ValueError, ZoneInfoNotFoundError):
        return None


def targets_match(document, device):
    branches = document.get("target_branch_ids") or []
    devices = document.get("target_device_ids") or []
    return (not branches and not devices) or device["id"] in devices or (
        bool(device.get("branch_id")) and device["branch_id"] in branches)


def playlist_rank(schedule, window):
    # High priority, then latest start; stable ID breaks exact ties.
    return (-priority(schedule), -window[0].timestamp(), schedule["id"])


def priority(document, fallback=5):
    value = document.get("priority", fallback)
    return value if type(value) is int and 1 <= value <= 10 else fallback


def manual_window(announcement, now):
    try:
        start = datetime.fromisoformat(announcement["broadcast_at"])
        if announcement.get("broadcast_id") and start <= now < start + timedelta(seconds=CATCHUP_SECONDS):
            return start, start + timedelta(seconds=CATCHUP_SECONDS)
    except (KeyError, TypeError, ValueError):
        pass
    return None
