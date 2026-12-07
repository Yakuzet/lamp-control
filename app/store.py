import copy
import json
import os
import tempfile
import uuid

from .colorutil import hs_to_hex, kelvin_to_hex
from .effects import BY_KEY

WHITE, COLOR, EFFECT = "white", "color", "effect"
KIND_NAMES = {WHITE: "White", COLOR: "Color", EFFECT: "Effect"}
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

DEFAULT_SETTINGS = {
    "transition": 0.4,
    "hsl_scale": "auto",
    "verbose": False,
    "widget": True,
    "widget_top": True,
    "widget_pos": None,
    "close_to_tray": True,
    "idle_release": 60,
    "tray_hint_shown": False,
    "white": {"bri": 80, "temp": 2700},
    "color": {"hue": 30, "sat": 100, "bri": 80},
    "geometry": "",
    "page": "white",
}

DEFAULT_MODES = [
    {"name": "Reading", "kind": WHITE, "temp": 4500, "bri": 100},
    {"name": "Evening", "kind": WHITE, "temp": 2700, "bri": 45},
    {"name": "Night", "kind": COLOR, "hue": 24, "sat": 100, "bri": 6},
    {"name": "Movie", "kind": COLOR, "hue": 235, "sat": 85, "bri": 18},
    {"name": "Candle", "kind": EFFECT, "effect": "candle", "params": {}, "widget": False},
    {"name": "Rainbow", "kind": EFFECT, "effect": "spectrum", "params": {}, "widget": False},
]


def new_id() -> str:
    return uuid.uuid4().hex[:8]


def make_mode(**kw) -> dict:
    m = {"id": new_id(), "name": "New mode", "kind": WHITE, "temp": 2700, "hue": 30, "sat": 100,
         "bri": 80, "effect": "breath", "params": {}, "widget": True}
    m.update(kw)
    return m


def make_schedule(**kw) -> dict:
    s = {"id": new_id(), "enabled": True, "time": "07:30", "days": list(range(7)), "action": "on"}
    s.update(kw)
    return s


def effect_params(mode: dict) -> dict:
    eff = BY_KEY.get(mode.get("effect", ""), None)
    if eff is None:
        return {}
    p = eff.defaults()
    for k, v in (mode.get("params") or {}).items():
        if k in p:
            p[k] = copy.deepcopy(v)
    return p


def mode_color(mode: dict) -> str:
    kind = mode.get("kind")
    if kind == WHITE:
        return kelvin_to_hex(mode.get("temp", 2700))
    if kind == COLOR:
        return hs_to_hex(mode.get("hue", 0), mode.get("sat", 100))
    p = effect_params(mode)
    if p.get("mode") == "White":
        return kelvin_to_hex(p.get("temp", 2700))
    if "color" in p:
        h, s = p["color"]
        return hs_to_hex(h, s)
    if "colors" in p and p["colors"]:
        h, s = p["colors"][0]
        return hs_to_hex(h, s)
    return {"candle": "#ff9a3c", "sunrise": "#ffb46b", "sunset": "#ff8a50"}.get(mode.get("effect"), "#b48cff")


def mode_summary(mode: dict) -> str:
    kind = mode.get("kind")
    if kind == WHITE:
        return f"White · {mode.get('temp', 2700)} K · {mode.get('bri', 80):.0f}%"
    if kind == COLOR:
        return f"Color · {mode.get('hue', 0):.0f}° · {mode.get('bri', 80):.0f}%"
    eff = BY_KEY.get(mode.get("effect", ""))
    return f"Effect · {eff.name if eff else '?'}"


def days_summary(days: list[int]) -> str:
    d = sorted(set(days))
    if len(d) == 7:
        return "Every day"
    if d == [0, 1, 2, 3, 4]:
        return "Weekdays"
    if d == [5, 6]:
        return "Weekends"
    if not d:
        return "No days"
    return " ".join(DAY_NAMES[i] for i in d)


class Store:
    def __init__(self, path: str):
        self.path = path
        data: dict = {}
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            pass
        self.settings = copy.deepcopy(DEFAULT_SETTINGS)
        self.settings.update(data.get("settings", {}))
        if "modes" in data:
            self.modes = [make_mode(**m) for m in data["modes"]]
        else:
            self.modes = [make_mode(**m) for m in DEFAULT_MODES]
        self.schedules = [make_schedule(**s) for s in data.get("schedules", [])]

    def mode(self, mode_id: str) -> dict | None:
        return next((m for m in self.modes if m["id"] == mode_id), None)

    def widget_modes(self) -> list[dict]:
        return [m for m in self.modes if m.get("widget")]

    def upsert_mode(self, mode: dict) -> None:
        for i, m in enumerate(self.modes):
            if m["id"] == mode["id"]:
                self.modes[i] = mode
                break
        else:
            self.modes.append(mode)
        self.save()

    def delete_mode(self, mode_id: str) -> None:
        self.modes = [m for m in self.modes if m["id"] != mode_id]
        for s in self.schedules:
            if s["action"] == f"mode:{mode_id}":
                s["enabled"] = False
        self.save()

    def move_mode(self, mode_id: str, delta: int) -> None:
        i = next((k for k, m in enumerate(self.modes) if m["id"] == mode_id), None)
        if i is None:
            return
        j = max(0, min(len(self.modes) - 1, i + delta))
        self.modes.insert(j, self.modes.pop(i))
        self.save()

    def upsert_schedule(self, sch: dict) -> None:
        for i, s in enumerate(self.schedules):
            if s["id"] == sch["id"]:
                self.schedules[i] = sch
                break
        else:
            self.schedules.append(sch)
        self.schedules.sort(key=lambda s: s["time"])
        self.save()

    def delete_schedule(self, sch_id: str) -> None:
        self.schedules = [s for s in self.schedules if s["id"] != sch_id]
        self.save()

    def action_label(self, action: str) -> str:
        if action == "on":
            return "Turn on"
        if action == "off":
            return "Turn off"
        if action.startswith("mode:"):
            m = self.mode(action[5:])
            return f"Mode: {m['name']}" if m else "Mode: (deleted)"
        return action

    def save(self) -> None:
        d = {"settings": self.settings, "modes": self.modes, "schedules": self.schedules}
        folder = os.path.dirname(os.path.abspath(self.path))
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)
