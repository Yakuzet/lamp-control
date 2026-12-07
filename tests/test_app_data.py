import json
import os
import sys
import tempfile
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.scheduler import due, next_run, parse_time
from app.store import (COLOR, EFFECT, WHITE, Store, days_summary, effect_params, make_mode,
                       make_schedule, mode_color)


def tmp_store() -> Store:
    d = tempfile.mkdtemp()
    return Store(os.path.join(d, "lamp_control_data.json"))


def test_parse_time():
    assert parse_time("07:30") == (7, 30) and parse_time(" 0:05 ") == (0, 5)
    assert parse_time("24:00") is None and parse_time("7") is None and parse_time("aa:bb") is None


def test_due_basic_and_days():
    mon = datetime(2026, 12, 7, 7, 29, 55)
    assert mon.weekday() == 0
    s = make_schedule(time="07:30", days=[0])
    assert due([s], mon, mon + timedelta(seconds=10)) == [s]
    assert due([s], mon + timedelta(seconds=10), mon + timedelta(seconds=20)) == []
    s2 = make_schedule(time="07:30", days=[1])
    assert due([s2], mon, mon + timedelta(seconds=10)) == []
    s3 = make_schedule(time="07:30", enabled=False)
    assert due([s3], mon, mon + timedelta(seconds=10)) == []


def test_due_midnight_and_sleep_gap():
    sun = datetime(2026, 12, 6, 23, 59, 58)
    s = make_schedule(time="00:00", days=[0])
    assert due([s], sun, sun + timedelta(seconds=5)) == [s]
    s_sun = make_schedule(time="00:00", days=[6])
    assert due([s_sun], sun, sun + timedelta(seconds=5)) == []
    t = datetime(2026, 12, 7, 6, 0)
    assert due([make_schedule(time="07:00")], t, t + timedelta(hours=2)) == []
    assert due([make_schedule(time="07:00")], t, t) == []


def test_next_run():
    now = datetime(2026, 12, 7, 8, 0)
    assert next_run(make_schedule(time="07:30", days=[0]), now) == datetime(2026, 12, 14, 7, 30)
    assert next_run(make_schedule(time="09:00", days=[0]), now) == datetime(2026, 12, 7, 9, 0)
    assert next_run(make_schedule(time="07:30", days=[1]), now) == datetime(2026, 12, 8, 7, 30)
    assert next_run(make_schedule(time="07:30", days=[]), now) is None


def test_store_defaults_and_roundtrip():
    st = tmp_store()
    assert [m["name"] for m in st.modes][:2] == ["Reading", "Evening"]
    assert all(m["id"] for m in st.modes) and len({m["id"] for m in st.modes}) == len(st.modes)
    assert [m["name"] for m in st.widget_modes()] == ["Reading", "Evening", "Night", "Movie"]
    m = make_mode(name="Work", kind=WHITE, temp=5000, bri=90)
    st.upsert_mode(m)
    sch = make_schedule(time="22:30", action=f"mode:{m['id']}")
    st.upsert_schedule(sch)
    st.upsert_schedule(make_schedule(time="06:45", action="on"))
    st.settings["white"]["bri"] = 33
    st.save()
    st2 = Store(st.path)
    assert st2.mode(m["id"])["name"] == "Work"
    assert [s["time"] for s in st2.schedules] == ["06:45", "22:30"]
    assert st2.settings["white"]["bri"] == 33 and st2.settings["widget"] is True
    with open(st.path, encoding="utf-8") as f:
        raw = f.read()
    assert "key" not in json.loads(raw)
    assert st2.action_label(f"mode:{m['id']}") == "Mode: Work"


def test_delete_mode_disables_schedules_and_move():
    st = tmp_store()
    night = next(m for m in st.modes if m["name"] == "Night")
    s = make_schedule(action=f"mode:{night['id']}")
    st.upsert_schedule(s)
    st.delete_mode(night["id"])
    assert st.mode(night["id"]) is None
    assert st.schedules[0]["enabled"] is False
    assert st.action_label(s["action"]) == "Mode: (deleted)"
    first = st.modes[0]["id"]
    st.move_mode(first, 1)
    assert st.modes[1]["id"] == first
    st.move_mode(first, -10)
    assert st.modes[0]["id"] == first


def test_mode_helpers():
    assert mode_color(make_mode(kind=COLOR, hue=0, sat=100)).lower() in ("#ff0000",)
    assert mode_color(make_mode(kind=WHITE, temp=2700)).startswith("#")
    fx = make_mode(kind=EFFECT, effect="candle", params={})
    p = effect_params(fx)
    assert isinstance(p, dict) and p
    assert days_summary(list(range(7))) == "Every day" and days_summary([0, 1, 2, 3, 4]) == "Weekdays"
    assert days_summary([5, 6]) == "Weekends" and days_summary([0, 2]) == "Mon Wed"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
