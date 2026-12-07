import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mesh.models import Light


def native() -> Light:
    lt = Light(None, None)
    lt.light_range, lt.hue_range, lt.sat_range = (1, 50), (0, 360), (0, 100)
    lt.temp_range = (1000, 12000)
    return lt


def test_standard_units_unchanged():
    lt = Light(None, None)
    assert not lt.native_units
    assert lt.l_raw(100) == 0xFFFF and lt.l_raw(50) == 32768 and lt.l_raw(0) == 0
    assert lt.h_raw(0) == 0 and lt.h_raw(120) == 21845 and lt.h_raw(360) == 0xFFFF
    assert lt.s_raw(100) == 0xFFFF
    assert abs(lt.h_deg(21845) - 120) < 0.01 and abs(lt.l_pct(0xFFFF) - 100) < 1e-9


def test_native_units():
    lt = native()
    assert lt.native_units
    assert lt.l_raw(100) == 50 and lt.l_raw(30) == 15 and lt.l_raw(10) == 5
    assert lt.l_raw(0.5) == 1 and lt.l_raw(0) == 0 and lt.l_raw(150) == 50
    assert lt.h_raw(0) == 0 and lt.h_raw(120) == 120 and lt.h_raw(240) == 240
    assert lt.h_raw(360) == 360 and lt.h_raw(359.9) == 360
    assert lt.s_raw(100) == 100 and lt.s_raw(35) == 35 and lt.s_raw(0) == 0
    assert lt.l_pct(50) == 100 and lt.l_pct(25) == 50
    assert lt.h_deg(120) == 120 and lt.h_deg(360) == 0 and lt.s_pct(100) == 100


def test_hsl_params_native():
    lt = native()
    p = lt._hsl_params(120, 100, 100, None)
    assert p[0:2] == (50).to_bytes(2, "little")
    assert p[2:4] == (120).to_bytes(2, "little")
    assert p[4:6] == (100).to_bytes(2, "little")
    assert len(p) == 7


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
