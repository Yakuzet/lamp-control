import colorsys
import math


def hs_to_hex(hue: float, sat: float, value: float = 1.0) -> str:
    r, g, b = colorsys.hsv_to_rgb((hue % 360) / 360, max(0, min(100, sat)) / 100, value)
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def hex_to_hs(hex_color: str) -> tuple[float, float]:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hh, s, _v = colorsys.rgb_to_hsv(r, g, b)
    return hh * 360, s * 100


def kelvin_to_hex(k: float) -> str:
    t = k / 100
    if t <= 66:
        r = 255
        g = 99.4708025861 * math.log(t) - 161.1195681661
        b = 0 if t <= 19 else 138.5177312231 * math.log(t - 10) - 305.0447927307
    else:
        r = 329.698727446 * ((t - 60) ** -0.1332047592)
        g = 288.1221695283 * ((t - 60) ** -0.0755148492)
        b = 255
    c = [max(0, min(255, round(x))) for x in (r, g, b)]
    return "#%02x%02x%02x" % tuple(c)


def dim_hex(hex_color: str, factor: float) -> str:
    f = 0.25 + 0.75 * max(0.0, min(1.0, factor))
    h = hex_color.lstrip("#")
    r, g, b = (int(int(h[i:i + 2], 16) * f) for i in (0, 2, 4))
    return "#%02x%02x%02x" % (r, g, b)
