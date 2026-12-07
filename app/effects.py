import copy
import random
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Protocol

WHITE, COLOR = "White", "Color"


class Fx(Protocol):
    temp_range: tuple[int, int]
    brightness: float

    async def white(self, bri: float, kelvin: float, t: float = 0) -> None: ...
    async def color(self, hue: float, sat: float, bri: float, t: float = 0) -> None: ...
    async def dim(self, bri: float, t: float = 0) -> None: ...
    async def power(self, on: bool, t: float = 0) -> None: ...
    async def sleep(self, seconds: float) -> None: ...
    def status(self, text: str) -> None: ...


@dataclass
class Param:
    key: str
    label: str
    kind: str
    default: object
    min: float = 0
    max: float = 100
    step: float = 1
    unit: str = ""
    choices: tuple = ()
    show_if: tuple | None = None


@dataclass
class Effect:
    key: str
    name: str
    description: str
    run: Callable[[Fx, dict], Awaitable[None]]
    params: list[Param] = field(default_factory=list)
    one_shot: bool = False

    def defaults(self) -> dict:
        return {p.key: copy.deepcopy(p.default) for p in self.params}


def p_mode(default=COLOR):
    return Param("mode", "Light type", "choice", default, choices=(COLOR, WHITE))


def p_color(default=(0.0, 100.0), label="Color"):
    return Param("color", label, "color", default, show_if=("mode", COLOR))


def p_temp(default=2700):
    return Param("temp", "Color temperature", "temp", default, unit="K", show_if=("mode", WHITE))


def p_bri(default=100, label="Brightness", key="bri", lo=1):
    return Param(key, label, "slider", default, lo, 100, 1, "%")


async def apply(fx: Fx, p: dict, bri: float, t: float = 0, color=None) -> None:
    if p.get("mode") == WHITE:
        await fx.white(bri, p.get("temp", 2700), t)
    else:
        h, s = color if color is not None else p.get("color", (0, 100))
        await fx.color(h, s, bri, t)


async def ramp(fx: Fx, seconds: float, step_fn, label: str) -> None:
    seconds = max(1.0, seconds)
    n = max(1, int(-(-seconds // 60)))
    seg = seconds / n
    for i in range(1, n + 1):
        await step_fn(i / n, seg)
        left = seconds - (i - 1) * seg
        sub = 0.0
        while sub < seg:
            fx.status(f"{label}: {(((i - 1) * seg + sub) / seconds) * 100:.0f}%  "
                      f"({int((left - sub) // 60)} min {int((left - sub) % 60)} s left)")
            d = min(1.0, seg - sub)
            await fx.sleep(d)
            sub += d


async def breath(fx: Fx, p: dict) -> None:
    await apply(fx, p, p["lo"], 0)
    await fx.sleep(0.3)
    up = True
    while True:
        half = p["period"] / 2
        await apply(fx, p, p["hi"] if up else p["lo"], half)
        await fx.sleep(half + p["hold"])
        up = not up


async def spectrum(fx: Fx, p: dict) -> None:
    h = 0.0
    while True:
        steps = max(6, min(36, int(p["period"] / 0.35)))
        dh, dt = 360 / steps, p["period"] / steps
        fwd = p["direction"] == "Forward"
        nh = h + dh if fwd else h - dh
        if fwd and nh >= 360:
            part = dt * (360 - h) / dh
            await fx.color(360, p["sat"], p["bri"], part)
            await fx.sleep(part)
            await fx.color(0, p["sat"], p["bri"], 0)
            h = 0.0
            continue
        if not fwd and nh <= 0:
            part = dt * h / dh
            await fx.color(0, p["sat"], p["bri"], part)
            await fx.sleep(part)
            await fx.color(360, p["sat"], p["bri"], 0)
            h = 360.0
            continue
        await fx.color(nh, p["sat"], p["bri"], dt)
        await fx.sleep(dt)
        h = nh


async def color_cycle(fx: Fx, p: dict) -> None:
    i = 0
    while True:
        cols = p["colors"] or [(0.0, 100.0)]
        h, s = cols[i % len(cols)]
        t = 0 if p["style"] == "Jump" else p["fade"]
        await fx.color(h, s, p["bri"], t)
        await fx.sleep(max(0.1, t + p["hold"]))
        i += 1


async def strobe(fx: Fx, p: dict) -> None:
    while True:
        await apply(fx, p, p["bri"], 0)
        await fx.sleep(p["on"])
        await apply(fx, p, 0, 0)
        await fx.sleep(p["off"])


async def candle(fx: Fx, p: dict) -> None:
    while True:
        speed = p["speed"]
        dt = max(0.1, random.uniform(0.1, 0.4) * (11 - speed) / 5)
        drop = (p["flicker"] / 100) * random.random() ** 2
        bri = max(1.0, p["bri"] * (1 - 0.85 * drop))
        if p["style"] == "Candle (warm white)":
            lo = fx.temp_range[0]
            await fx.white(bri, lo + random.uniform(0, 150), dt)
        else:
            await fx.color(random.uniform(14, 32), 100, bri, dt)
        await fx.sleep(dt)


async def party(fx: Fx, p: dict) -> None:
    h = random.uniform(0, 360)
    while True:
        h = (h + random.uniform(70, 290)) % 360
        t = 0 if p["style"] == "Instant" else min(p["interval"] * 0.7, 3)
        await fx.color(h, p["sat"], p["bri"], t)
        await fx.sleep(p["interval"])


async def police(fx: Fx, p: dict) -> None:
    while True:
        for hue in (0, 240):
            for _ in range(int(p["count"])):
                await fx.color(hue, 100, p["bri"], 0)
                await fx.sleep(p["flash"])
                await fx.color(hue, 100, 0, 0)
                await fx.sleep(p["flash"] * 0.7)
            await fx.sleep(p["flash"])


async def heartbeat(fx: Fx, p: dict) -> None:
    while True:
        beat = 60 / p["bpm"]
        lo = p["bri"] * 0.08
        await apply(fx, p, p["bri"], 0.1)
        await fx.sleep(0.15)
        await apply(fx, p, p["bri"] * 0.35, 0.15)
        await fx.sleep(0.2)
        await apply(fx, p, p["bri"], 0.1)
        await fx.sleep(0.15)
        await apply(fx, p, lo, 0.4)
        await fx.sleep(max(0.2, beat - 0.6))


async def sunrise(fx: Fx, p: dict) -> None:
    total = p["minutes"] * 60
    lo_k = fx.temp_range[0]
    fx.status("Sunrise starting (deep red)")
    await fx.color(0, 100, 1, 0)
    await fx.sleep(0.5)

    async def phase1(frac, seg):
        await fx.color(25 * frac, 100, 1 + 29 * frac, seg)
    await ramp(fx, total * 0.3, phase1, "Sunrise (red→orange)")

    await fx.white(30, lo_k, 0.5)
    await fx.sleep(0.5)

    async def phase2(frac, seg):
        await fx.white(30 + (p["end_bri"] - 30) * frac, lo_k + (p["end_temp"] - lo_k) * frac, seg)
    await ramp(fx, total * 0.7, phase2, "Sunrise (white)")
    fx.status("Good morning! Sunrise complete.")


async def sunset(fx: Fx, p: dict) -> None:
    start = max(1.0, fx.brightness)

    async def step(frac, seg):
        await fx.dim(max(1.0, start * (1 - frac)), seg)
    await ramp(fx, p["minutes"] * 60, step, "Sleep timer")
    if p["off"]:
        await fx.power(False, 1)
        fx.status("Good night. Lamp turned off.")
    else:
        fx.status("Sleep timer complete.")


EFFECTS: list[Effect] = [
    Effect("breath", "Breathe", "Light slowly dims and brightens, like breathing.", breath, [
        p_mode(), p_color(), p_temp(),
        Param("period", "Cycle length", "slider", 4.0, 1, 20, 0.5, "s"),
        p_bri(5, "Min brightness", "lo", 0), p_bri(100, "Max brightness", "hi"),
        Param("hold", "Hold at ends", "slider", 0.0, 0, 5, 0.1, "s"),
    ]),
    Effect("spectrum", "Spectrum", "Smooth, continuous sweep through all colors (rainbow).", spectrum, [
        Param("period", "Full cycle time", "slider", 20.0, 3, 300, 1, "s"),
        Param("sat", "Saturation", "slider", 100, 10, 100, 1, "%"),
        p_bri(),
        Param("direction", "Direction", "choice", "Forward", choices=("Forward", "Reverse")),
    ]),
    Effect("cycle", "Color cycle", "Steps through your chosen colors in order (smooth or jump).",
           color_cycle, [
               Param("colors", "Colors", "colors", [(0.0, 100.0), (120.0, 100.0), (240.0, 100.0)]),
               Param("style", "Transition style", "choice", "Smooth", choices=("Smooth", "Jump")),
               Param("fade", "Fade time", "slider", 2.0, 0.1, 20, 0.1, "s", show_if=("style", "Smooth")),
               Param("hold", "Hold per color", "slider", 1.0, 0, 60, 0.5, "s"),
               p_bri(),
           ]),
    Effect("strobe", "Strobe", "Fast flashing. Note: Bluetooth speed limits the shortest time to ~0.1 s.",
           strobe, [
               p_mode(WHITE), p_color(), p_temp(5000),
               Param("on", "On time", "slider", 0.15, 0.1, 2, 0.05, "s"),
               Param("off", "Off time", "slider", 0.25, 0.1, 2, 0.05, "s"),
               p_bri(),
           ]),
    Effect("candle", "Candle / Fireplace", "Warm light that flickers randomly.", candle, [
        Param("style", "Type", "choice", "Candle (warm white)", choices=("Candle (warm white)", "Fireplace (orange)")),
        p_bri(70),
        Param("flicker", "Flicker strength", "slider", 45, 0, 100, 1, "%"),
        Param("speed", "Speed", "slider", 5, 1, 10, 1),
    ]),
    Effect("party", "Party", "Random colors.", party, [
        Param("interval", "Color change interval", "slider", 1.0, 0.2, 10, 0.1, "s"),
        Param("style", "Transition", "choice", "Instant", choices=("Instant", "Smooth")),
        Param("sat", "Saturation", "slider", 100, 30, 100, 1, "%"),
        p_bri(),
    ]),
    Effect("police", "Police", "Red and blue emergency flashes.", police, [
        Param("flash", "Flash length", "slider", 0.12, 0.1, 1, 0.02, "s"),
        Param("count", "Flashes per color", "slider", 3, 1, 6, 1),
        p_bri(),
    ]),
    Effect("heartbeat", "Heartbeat", "Double-beat pulse.", heartbeat, [
        p_mode(), p_color((350.0, 100.0)), p_temp(),
        Param("bpm", "Heart rate", "slider", 60, 30, 140, 1, "bpm"),
        p_bri(),
    ]),
    Effect("sunrise", "Sunrise", "Wake-up light: slowly brightens from deep red to bright white.",
           sunrise, [
               Param("minutes", "Duration", "slider", 15, 1, 60, 1, "min"),
               Param("end_temp", "End temperature", "temp", 5000, unit="K"),
               p_bri(100, "End brightness", "end_bri"),
           ], one_shot=True),
    Effect("sunset", "Sleep timer", "Current light slowly dims and can turn off at the end.",
           sunset, [
               Param("minutes", "Duration", "slider", 20, 1, 120, 1, "min"),
               Param("off", "Turn off at end", "check", True),
           ], one_shot=True),
]

BY_KEY = {e.key: e for e in EFFECTS}
