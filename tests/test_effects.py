import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.effects import EFFECTS, BY_KEY
from mesh.models import encode_transition


class Stop(Exception):
    pass


class FakeFx:
    temp_range = (2700, 6500)

    def __init__(self, limit_s: float):
        self.t = 0.0
        self.limit = limit_s
        self.calls: list[tuple] = []
        self.brightness = 80.0
        self.statuses: list[str] = []

    def _rec(self, *c):
        kind, *vals = c
        for v in vals[:-1]:
            assert v == v and v >= 0, c
        assert vals[-1] >= 0, c
        self.calls.append((round(self.t, 3),) + c)

    async def white(self, bri, kelvin, t=0):
        assert 0 <= bri <= 100 and 800 <= kelvin <= 20000, (bri, kelvin)
        self._rec("white", bri, kelvin, t)

    async def color(self, hue, sat, bri, t=0):
        assert 0 <= hue <= 360 and 0 <= sat <= 100 and 0 <= bri <= 100, (hue, sat, bri)
        self._rec("color", hue, sat, bri, t)

    async def dim(self, bri, t=0):
        assert 0 <= bri <= 100
        self._rec("dim", bri, t)

    async def power(self, on, t=0):
        self._rec("power", on, t)

    async def sleep(self, s):
        assert s >= 0
        self.t += s
        if self.t > self.limit:
            raise Stop
        await asyncio.sleep(0)

    def status(self, text):
        self.statuses.append(text)


def run(key, limit=120.0, **overrides):
    eff = BY_KEY[key]
    p = eff.defaults()
    p.update(overrides)
    fx = FakeFx(limit)
    done = True
    try:
        asyncio.run(eff.run(fx, p))
    except Stop:
        done = False
    return fx, done


def test_all_effects_run():
    for eff in EFFECTS:
        fx, done = run(eff.key, limit=90 * 60)
        assert fx.calls, eff.key
        rate = len(fx.calls) / max(fx.t, 0.001)
        assert rate <= 12, (eff.key, rate)
        if eff.one_shot:
            assert done, f"{eff.key} did not finish"
        print(f"OK {eff.name:<20} {len(fx.calls):5d} commands, virtual {fx.t:7.1f} s, {rate:.1f} commands/s")


def test_spectrum_wrap():
    fx, _ = run("spectrum", limit=60, period=12)
    hues = [c[2] for c in fx.calls if c[1] == "color"]
    for i, c in enumerate(fx.calls):
        if c[1] == "color" and c[2] == 360:
            nxt = fx.calls[i + 1]
            assert nxt[2] == 0 and nxt[-1] == 0, nxt
    assert 360 in hues and 0 in hues
    fx, _ = run("spectrum", limit=60, period=12, direction="Reverse")
    for i, c in enumerate(fx.calls):
        if c[1] == "color" and c[2] == 0 and i + 1 < len(fx.calls):
            assert fx.calls[i + 1][2] == 360 and fx.calls[i + 1][-1] == 0
    print("OK spectrum 360°/0° wrap")


def test_breath_uses_transitions():
    fx, _ = run("breath", limit=20, period=4)
    trans = [c[-1] for c in fx.calls[1:]]
    assert all(abs(t - 2.0) < 1e-9 for t in trans), trans
    assert len(fx.calls) <= 12
    print(f"OK breathe: {len(fx.calls)} commands in 20 s (the bulb does the transition)")


def test_sunrise_chunks():
    fx, done = run("sunrise", limit=3600, minutes=30)
    assert done
    assert max(c[-1] for c in fx.calls) <= 60
    assert abs(fx.t - 30 * 60) < 5, fx.t
    last = fx.calls[-1]
    assert last[1] == "white" and round(last[2]) == 100 and round(last[3]) == 5000, last
    print(f"OK sunrise: {len(fx.calls)} chunks, end {last}")


def test_sunset_turns_off():
    fx, done = run("sunset", limit=3600, minutes=5)
    assert done and fx.calls[-1][1] == "power" and fx.calls[-1][2] is False
    print("OK sleep timer turns off at the end")


def test_transition_encoding():
    assert encode_transition(0) == 0
    assert encode_transition(0.3) == 0x03
    assert encode_transition(2) == 0x14
    assert encode_transition(60) == (1 << 6) | 60
    assert encode_transition(600) == (2 << 6) | 60
    print("OK transition time encoding")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
