from datetime import datetime, timedelta

MAX_GAP = timedelta(minutes=5)


def parse_time(text: str) -> tuple[int, int] | None:
    try:
        h, m = text.strip().split(":")
        h, m = int(h), int(m)
    except ValueError:
        return None
    if 0 <= h < 24 and 0 <= m < 60:
        return h, m
    return None


def due(schedules: list[dict], last: datetime, now: datetime) -> list[dict]:
    if now <= last or now - last > MAX_GAP:
        return []
    out = []
    for s in schedules:
        if not s.get("enabled", True):
            continue
        hm = parse_time(s.get("time", ""))
        if hm is None:
            continue
        for day in {last.date(), now.date()}:
            t = datetime(day.year, day.month, day.day, hm[0], hm[1])
            if last < t <= now and t.weekday() in s.get("days", []):
                out.append(s)
                break
    return out


def next_run(s: dict, now: datetime) -> datetime | None:
    hm = parse_time(s.get("time", ""))
    if hm is None or not s.get("days"):
        return None
    for add in range(8):
        d = (now + timedelta(days=add)).date()
        t = datetime(d.year, d.month, d.day, hm[0], hm[1])
        if t > now and t.weekday() in s["days"]:
            return t
    return None
