import colorsys
import math
import tkinter as tk
from tkinter import font as tkfont

from PIL import Image, ImageDraw, ImageFilter, ImageTk

BG = "#101114"
SURFACE = "#1a1b1f"
SURFACE2 = "#25272d"
SURFACE3 = "#30333a"
FG = "#f1f1f3"
MUTED = "#8b8e98"
FAINT = "#5b5e68"
ACCENT = "#ffb020"
ON_ACCENT = "#1c1400"
OK, WARN, ERR = "#3ecf6e", "#f0a030", "#ef5350"

ICONS = {
    "power": "", "settings": "", "add": "", "edit": "", "delete": "",
    "clock": "", "bulb": "", "close": "", "more": "", "pin": "",
    "up": "", "down": "", "check": "", "play": "", "sync": "",
    "link": "", "color": "", "sun": "", "widget": "", "stop": "",
}

SS = 3


class T:
    scale = 1.0
    text = "Segoe UI"
    semibold: str | None = "Segoe UI Semibold"
    icons = "Segoe MDL2 Assets"


def init(root: tk.Misc) -> None:
    T.scale = max(1.0, root.winfo_fpixels("1i") / 96.0)
    fams = set(tkfont.families(root))
    T.semibold = "Segoe UI Semibold" if "Segoe UI Semibold" in fams else None
    T.icons = "Segoe Fluent Icons" if "Segoe Fluent Icons" in fams else "Segoe MDL2 Assets"
    root.option_add("*Menu.background", SURFACE2)
    root.option_add("*Menu.foreground", FG)
    root.option_add("*Menu.activeBackground", SURFACE3)
    root.option_add("*Menu.activeForeground", FG)
    root.option_add("*Menu.relief", "flat")


def px(v: float) -> int:
    return int(round(v * T.scale))


def font(size: float, weight: str = "normal") -> tuple:
    if weight == "semibold":
        return (T.semibold, int(size)) if T.semibold else (T.text, int(size), "bold")
    return (T.text, int(size), weight)


def icon_font(size: float) -> tuple:
    return (T.icons, int(size))


def rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def hexc(r: float, g: float, b: float) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(x))) for x in (r, g, b))


def mix(a: str, b: str, t: float) -> str:
    ra, rb = rgb(a), rgb(b)
    return hexc(*(ra[i] + (rb[i] - ra[i]) * t for i in range(3)))


def readable_on(c: str) -> str:
    r, g, b = rgb(c)
    return ON_ACCENT if 0.299 * r + 0.587 * g + 0.114 * b > 150 else FG


_cache: dict = {}


def _rr(w: int, h: int, r: int, fill: str, bg: str | None, outline: str | None = None, ow: int = 1) -> Image.Image:
    mode, base = ("RGB", bg) if bg else ("RGBA", (0, 0, 0, 0))
    img = Image.new(mode, (w * SS, h * SS), base)
    r = max(0, min(r, w // 2, h // 2))
    ImageDraw.Draw(img).rounded_rectangle((0, 0, w * SS - 1, h * SS - 1), radius=r * SS, fill=fill,
                                          outline=outline, width=(ow * SS) if outline else 0)
    return img.resize((w, h), Image.LANCZOS)


def rrect(w: int, h: int, r: int, fill: str, bg: str | None, outline: str | None = None, ow: int = 1):
    key = ("rr", w, h, r, fill, bg, outline, ow)
    im = _cache.get(key)
    if im is None:
        im = _cache[key] = ImageTk.PhotoImage(_rr(w, h, r, fill, bg, outline, ow))
    return im


def circle(d: int, fill: str, bg: str | None = None, ring: str | None = None, ring_w: float = 0,
           shadow: bool = False):
    key = ("c", d, fill, bg, ring, ring_w, shadow)
    im = _cache.get(key)
    if im is None:
        pad = px(3) if shadow else 0
        size = (d + 2 * pad) * SS
        img = Image.new("RGBA" if bg is None else "RGB", (size, size), (0, 0, 0, 0) if bg is None else bg)
        if shadow:
            sh = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            ImageDraw.Draw(sh).ellipse((pad * SS, pad * SS + SS, size - pad * SS, size - pad * SS + SS),
                                       fill=(0, 0, 0, 150))
            sh = sh.filter(ImageFilter.GaussianBlur(SS * 1.5))
            img = Image.alpha_composite(img.convert("RGBA"), sh)
        dr = ImageDraw.Draw(img)
        box = (pad * SS, pad * SS, size - pad * SS - 1, size - pad * SS - 1)
        dr.ellipse(box, fill=fill, outline=ring, width=int(ring_w * SS) if ring else 0)
        im = _cache[key] = ImageTk.PhotoImage(img.resize((d + 2 * pad, d + 2 * pad), Image.LANCZOS))
    return im


def gradient_bar(w: int, h: int, stops: list[str], bg: str) -> ImageTk.PhotoImage:
    W, H = w * SS, h * SS
    cols = [rgb(c) for c in stops] if len(stops) > 1 else [rgb(stops[0])] * 2
    n = len(cols) - 1
    line = []
    for x in range(W):
        t = x / max(1, W - 1) * n
        i = min(int(t), n - 1)
        f = t - i
        a, b = cols[i], cols[i + 1]
        line.append(tuple(int(a[k] + (b[k] - a[k]) * f) for k in range(3)))
    strip = Image.new("RGB", (W, 1))
    strip.putdata(line)
    grad = strip.resize((W, H))
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), radius=H // 2, fill=255)
    base = Image.new("RGB", (W, H), bg)
    base.paste(grad, (0, 0), mask)
    return ImageTk.PhotoImage(base.resize((w, h), Image.LANCZOS))


def glow(d: int, color: str, bg: str, strength: float = 1.0) -> ImageTk.PhotoImage:
    size = d * SS
    img = Image.new("RGB", (size, size), bg)
    halo = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    r, g, b = rgb(color)
    a = int(170 * strength)
    ImageDraw.Draw(halo).ellipse((size * 0.18, size * 0.18, size * 0.82, size * 0.82), fill=(r, g, b, a))
    halo = halo.filter(ImageFilter.GaussianBlur(size * 0.09))
    img = Image.alpha_composite(img.convert("RGBA"), halo)
    core = mix(bg, color, 0.35 + 0.65 * strength)
    ImageDraw.Draw(img).ellipse((size * 0.3, size * 0.3, size * 0.7, size * 0.7), fill=core)
    return ImageTk.PhotoImage(img.convert("RGB").resize((d, d), Image.LANCZOS))


def app_icon(size: int = 64, color: str = ACCENT) -> Image.Image:
    S = size * SS
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, S - 1, S - 1), radius=S * 0.24, fill=SURFACE2)
    r, g, b = rgb(color)
    halo = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(halo).ellipse((S * 0.2, S * 0.16, S * 0.8, S * 0.76), fill=(r, g, b, 140))
    img = Image.alpha_composite(img, halo.filter(ImageFilter.GaussianBlur(S * 0.06)))
    d = ImageDraw.Draw(img)
    d.ellipse((S * 0.3, S * 0.24, S * 0.7, S * 0.64), fill=color)
    d.rounded_rectangle((S * 0.4, S * 0.62, S * 0.6, S * 0.8), radius=S * 0.04, fill="#d9d9de")
    return img.resize((size, size), Image.LANCZOS)


def label(parent, text="", size=10, color=MUTED, weight="normal", bg=None, **kw) -> tk.Label:
    return tk.Label(parent, text=text, font=font(size, weight), fg=color,
                    bg=bg or parent.cget("bg"), bd=0, **kw)


def fit_text(text: str, fnt: tuple, width: int) -> str:
    f = tkfont.Font(font=fnt)
    if f.measure(text) <= width:
        return text
    while text and f.measure(text + "…") > width:
        text = text[:-1]
    return text + "…"


class RoundButton(tk.Canvas):
    def __init__(self, parent, text="", command=None, width=120, height=36, radius=None,
                 fill=SURFACE2, fg=FG, hover=None, icon=None, icon_size=11, size=10,
                 weight="semibold", dot=None, outline=None, anchor="center", subtitle=None, bg=None):
        self._bg = bg or parent.cget("bg")
        self.w, self.h = px(width), px(height)
        super().__init__(parent, width=self.w, height=self.h, bg=self._bg, highlightthickness=0,
                         bd=0, cursor="hand2")
        self.r = px(radius) if radius is not None else self.h // 2
        self.text, self.command, self.fill, self.fg, self.hover = text, command, fill, fg, hover
        self.icon, self.icon_size, self.size, self.weight = icon, icon_size, size, weight
        self.dot, self.outline, self.anchor, self.subtitle = dot, outline, anchor, subtitle
        self._hover = self._pressed = False
        self.enabled = True
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self._draw()

    def set(self, **kw) -> None:
        for k, v in kw.items():
            setattr(self, k, v)
        self._draw()

    def _set_hover(self, v: bool) -> None:
        self._hover = v
        if not v:
            self._pressed = False
        self._draw()

    def _press(self, _e) -> None:
        if self.enabled:
            self._pressed = True
            self._draw()

    def _release(self, e) -> None:
        was = self._pressed
        self._pressed = False
        self._draw()
        if was and self.enabled and 0 <= e.x < self.w and 0 <= e.y < self.h and self.command:
            self.command()

    def _draw(self) -> None:
        self.delete("all")
        fill = self.fill
        if not self.enabled:
            fill = mix(self.fill, self._bg, 0.5)
        elif self._pressed:
            fill = mix(self.fill, "#000000", 0.15)
        elif self._hover:
            fill = self.hover or mix(self.fill, "#ffffff", 0.08)
        self.create_image(0, 0, image=rrect(self.w, self.h, self.r, fill, self._bg, self.outline,
                                            max(1, px(1.5)) if self.outline else 1), anchor="nw")
        fg = self.fg if self.enabled else mix(self.fg, fill, 0.5)
        pad = px(14) if self.anchor == "w" else px(8)
        gap = px(7)
        tf = font(self.size, self.weight)
        ifn = icon_font(self.icon_size)
        icon_w = tkfont.Font(font=ifn).measure(ICONS.get(self.icon, "")) if self.icon else 0
        dot_d = px(10) if self.dot else 0
        lead = (icon_w or dot_d) + (gap if (icon_w or dot_d) and self.text else 0)
        avail = self.w - 2 * pad - lead
        text = fit_text(self.text, tf, avail) if self.text else ""
        tw = tkfont.Font(font=tf).measure(text)
        x = pad if self.anchor == "w" else (self.w - lead - tw) // 2
        cy = self.h // 2
        if self.subtitle:
            cy_t, cy_s = self.h // 2 - px(8), self.h // 2 + px(9)
        else:
            cy_t = cy
        if self.dot:
            self.create_image(x, cy, image=circle(dot_d, self.dot, None, ring=mix(self.dot, "#000000", 0.3),
                                                  ring_w=1), anchor="w")
            x += dot_d + gap
        elif self.icon:
            self.create_text(x, cy, text=ICONS[self.icon], font=ifn, fill=fg, anchor="w")
            x += icon_w + (gap if text else 0)
        if text:
            self.create_text(x, cy_t, text=text, font=tf, fill=fg, anchor="w")
        if self.subtitle:
            sub = fit_text(self.subtitle, font(8.5), avail)
            self.create_text(x, cy_s, text=sub, font=font(8.5), fill=mix(fg, fill, 0.4), anchor="w")


class IconButton(RoundButton):
    def __init__(self, parent, icon, command=None, d=32, fill=None, fg=MUTED, icon_size=11, bg=None, **kw):
        bg = bg or parent.cget("bg")
        super().__init__(parent, "", command, d, d, d / 2, fill or bg, fg, icon=icon,
                         icon_size=icon_size, bg=bg, hover=SURFACE3 if fill is None else None, **kw)


class Toggle(tk.Canvas):
    W, H = 40, 22

    def __init__(self, parent, value=False, command=None, bg=None):
        self._bg = bg or parent.cget("bg")
        self.w, self.h = px(self.W), px(self.H)
        super().__init__(parent, width=self.w, height=self.h, bg=self._bg, highlightthickness=0, bd=0,
                         cursor="hand2")
        self.value, self.command = bool(value), command
        self.bind("<Button-1>", self._click)
        self._draw()

    def _img(self, on: bool):
        key = ("tg", self.w, self.h, on, self._bg)
        im = _cache.get(key)
        if im is None:
            W, H = self.w * SS, self.h * SS
            img = Image.new("RGB", (W, H), self._bg)
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((0, 0, W - 1, H - 1), radius=H // 2, fill=ACCENT if on else SURFACE3)
            m = 3 * SS * T.scale
            kd = H - 2 * m
            x0 = W - m - kd if on else m
            d.ellipse((x0, m, x0 + kd, m + kd), fill=ON_ACCENT if on else "#c9cad0")
            im = _cache[key] = ImageTk.PhotoImage(img.resize((self.w, self.h), Image.LANCZOS))
        return im

    def _draw(self) -> None:
        self.delete("all")
        self.create_image(0, 0, image=self._img(self.value), anchor="nw")

    def set(self, v: bool) -> None:
        self.value = bool(v)
        self._draw()

    def _click(self, _e) -> None:
        self.value = not self.value
        self._draw()
        if self.command:
            self.command(self.value)


class Slider(tk.Canvas):
    def __init__(self, parent, width=300, lo=0.0, hi=100.0, value=50.0, step=1.0, command=None,
                 release=None, stops=None, track_h=10, bg=None):
        self._bg = bg or parent.cget("bg")
        self.w, self.h = px(width), px(28)
        super().__init__(parent, width=self.w, height=self.h, bg=self._bg, highlightthickness=0, bd=0,
                         cursor="hand2")
        self.lo, self.hi, self.step = float(lo), float(hi), float(step)
        self.value = float(value)
        self.command, self.release = command, release
        self.kd = px(20)
        self.th = px(track_h)
        self._track = None
        self._stops = stops or [SURFACE3, ACCENT]
        self._track_id = self.create_image(self.kd // 2 - px(2), self.h // 2, anchor="w")
        self._knob_id = self.create_image(0, self.h // 2, image=circle(self.kd, "#ffffff", None, shadow=True))
        self.set_stops(self._stops)
        self.bind("<Button-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._up)
        self.bind("<MouseWheel>", self._wheel)

    def set_stops(self, stops: list[str]) -> None:
        self._stops = stops
        tw = self.w - self.kd + px(4)
        self._track = gradient_bar(tw, self.th, stops, self._bg)
        self.itemconfigure(self._track_id, image=self._track)
        self._place()

    def set_range(self, lo: float, hi: float) -> None:
        self.lo, self.hi = float(lo), float(hi)
        self.value = max(self.lo, min(self.hi, self.value))
        self._place()

    def set(self, v: float) -> None:
        self.value = max(self.lo, min(self.hi, float(v)))
        self._place()

    def get(self) -> float:
        return self.value

    def _place(self) -> None:
        span = (self.hi - self.lo) or 1
        x = self.kd / 2 + (self.value - self.lo) / span * (self.w - self.kd)
        self.coords(self._knob_id, x, self.h // 2)

    def _x_to_v(self, x: float) -> float:
        f = (x - self.kd / 2) / max(1, self.w - self.kd)
        v = self.lo + max(0.0, min(1.0, f)) * (self.hi - self.lo)
        return round(v / self.step) * self.step if self.step else v

    def _drag(self, e) -> None:
        v = max(self.lo, min(self.hi, self._x_to_v(e.x)))
        if v != self.value:
            self.value = v
            self._place()
            if self.command:
                self.command(v)

    def _up(self, _e) -> None:
        if self.release:
            self.release(self.value)

    def _wheel(self, e):
        d = (self.hi - self.lo) / 50 if self.step < (self.hi - self.lo) / 50 else self.step
        d = round(d / self.step) * self.step if self.step else d
        v = max(self.lo, min(self.hi, self.value + (d if e.delta > 0 else -d)))
        if v != self.value:
            self.value = v
            self._place()
            if self.command:
                self.command(v)
            if self.release:
                self.release(v)
        return "break"


class Segmented(tk.Canvas):
    def __init__(self, parent, options: list[tuple[str, str]], value: str, command=None, width=300,
                 height=34, bg=None, fill=SURFACE, sel=SURFACE3, sel_fg=FG, size=9.5):
        self._bg = bg or parent.cget("bg")
        self.w, self.h = px(width), px(height)
        super().__init__(parent, width=self.w, height=self.h, bg=self._bg, highlightthickness=0, bd=0,
                         cursor="hand2")
        self.options, self.value, self.command = options, value, command
        self.fill, self.sel, self.sel_fg, self.size = fill, sel, sel_fg, size
        self._hover = None
        self.bind("<Button-1>", self._click)
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._motion(None))
        self._draw()

    def _seg(self, x: int) -> int:
        return max(0, min(len(self.options) - 1, int(x / (self.w / len(self.options)))))

    def _motion(self, e) -> None:
        h = None if e is None else self._seg(e.x)
        if h != self._hover:
            self._hover = h
            self._draw()

    def _draw(self) -> None:
        self.delete("all")
        self.create_image(0, 0, image=rrect(self.w, self.h, self.h // 2, self.fill, self._bg), anchor="nw")
        n = len(self.options)
        sw = self.w / n
        m = px(3)
        for i, (key, text) in enumerate(self.options):
            x0 = int(i * sw)
            if key == self.value:
                self.create_image(x0 + m, m, anchor="nw",
                                  image=rrect(int(sw) - 2 * m, self.h - 2 * m, (self.h - 2 * m) // 2, self.sel,
                                              self.fill))
                color = self.sel_fg
            else:
                color = FG if i == self._hover else MUTED
            self.create_text(x0 + sw / 2, self.h / 2, text=text, fill=color,
                             font=font(self.size, "semibold" if key == self.value else "normal"))

    def set(self, value: str) -> None:
        self.value = value
        self._draw()

    def _click(self, e) -> None:
        key = self.options[self._seg(e.x)][0]
        if key != self.value:
            self.value = key
            self._draw()
            if self.command:
                self.command(key)


class Card(tk.Frame):
    def __init__(self, parent, pad=14, radius=16, fill=SURFACE, outline=None, bg=None):
        self._bg = bg or parent.cget("bg")
        super().__init__(parent, bg=self._bg, bd=0, highlightthickness=0)
        self.fill, self.outline = fill, outline
        self.r, self.pad = px(radius), px(pad)
        self._back = tk.Label(self, bd=0, highlightthickness=0, padx=0, pady=0, bg=self._bg)
        self._back.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=fill)
        self.body.pack(fill="both", expand=True, padx=self.pad, pady=self.pad)
        self._size = (0, 0)
        self._img = None
        self.bind("<Configure>", lambda e: self._resized(e.width, e.height))

    def _resized(self, w: int, h: int) -> None:
        if (w, h) != self._size and w > 4 and h > 4:
            self._size = (w, h)
            self._img = ImageTk.PhotoImage(_rr(w, h, self.r, self.fill, self._bg, self.outline))
            self._back.configure(image=self._img)


class ScrollArea(tk.Frame):
    def __init__(self, parent, bg=BG):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda e: self._update())
        self.canvas.bind("<Configure>", lambda e: (self.canvas.itemconfigure(self._win, width=e.width),
                                                   self._update()))
        self.bind_all("<MouseWheel>", self._wheel, add="+")

    def _update(self) -> None:
        h = max(self.body.winfo_reqheight(), self.canvas.winfo_height())
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), h))

    def _wheel(self, e) -> None:
        try:
            w = self.winfo_containing(e.x_root, e.y_root)
        except (KeyError, tk.TclError):
            return
        while w is not None and w is not self:
            w = getattr(w, "master", None)
        if w is self and self.body.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def to_top(self) -> None:
        self.canvas.yview_moveto(0)


class ColorWheel(tk.Canvas):
    _base: dict = {}

    def __init__(self, parent, d=220, hue=0.0, sat=100.0, command=None, release=None, bg=None):
        self._bg = bg or parent.cget("bg")
        self.d = px(d)
        super().__init__(parent, width=self.d, height=self.d, bg=self._bg, highlightthickness=0, bd=0,
                         cursor="crosshair")
        self.hue, self.sat = hue, sat
        self.command, self.release = command, release
        self._img = self._wheel_image()
        self.create_image(0, 0, image=self._img, anchor="nw")
        r = px(8)
        self._m1 = self.create_oval(0, 0, 2 * r, 2 * r, outline="#000000", width=px(3))
        self._m2 = self.create_oval(0, 0, 2 * r, 2 * r, outline="#ffffff", width=max(2, px(2)))
        self._place()
        self.bind("<Button-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", lambda e: self.release and self.release(self.hue, self.sat))

    def _wheel_image(self):
        key = (self.d, self._bg)
        if key in ColorWheel._base:
            return ColorWheel._base[key]
        n = 256
        c = (n - 1) / 2
        data = []
        for y in range(n):
            for x in range(n):
                dx, dy = x - c, c - y
                rr = math.hypot(dx, dy) / c
                hue = (math.degrees(math.atan2(dy, dx)) % 360) / 360
                r, g, b = colorsys.hsv_to_rgb(hue, min(1.0, rr), 1.0)
                data.append((int(r * 255), int(g * 255), int(b * 255)))
        img = Image.new("RGB", (n, n))
        img.putdata(data)
        D = self.d * SS
        img = img.resize((D, D), Image.BICUBIC)
        mask = Image.new("L", (D, D), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, D - 1, D - 1), fill=255)
        base = Image.new("RGB", (D, D), self._bg)
        base.paste(img, (0, 0), mask)
        ph = ImageTk.PhotoImage(base.resize((self.d, self.d), Image.LANCZOS))
        ColorWheel._base[key] = ph
        return ph

    def _place(self) -> None:
        c = self.d / 2
        rr = (self.sat / 100) * (c - px(2))
        a = math.radians(self.hue)
        x, y = c + rr * math.cos(a), c - rr * math.sin(a)
        r = px(8)
        for m in (self._m1, self._m2):
            self.coords(m, x - r, y - r, x + r, y + r)

    def set(self, hue: float, sat: float) -> None:
        self.hue, self.sat = hue % 360, max(0.0, min(100.0, sat))
        self._place()

    def _drag(self, e) -> None:
        c = self.d / 2
        dx, dy = e.x - c, c - e.y
        self.hue = math.degrees(math.atan2(dy, dx)) % 360
        self.sat = min(100.0, math.hypot(dx, dy) / (c - px(2)) * 100)
        self._place()
        if self.command:
            self.command(self.hue, self.sat)


def entry(parent, var: tk.StringVar, size=11, width=20, bg=None) -> tk.Entry:
    return tk.Entry(parent, textvariable=var, font=font(size), width=width, bg=SURFACE2, fg=FG,
                    insertbackground=FG, relief="flat", bd=px(6), highlightthickness=1,
                    highlightbackground=SURFACE2, highlightcolor=ACCENT, selectbackground=ACCENT,
                    selectforeground=ON_ACCENT, disabledbackground=SURFACE2)


def menu(parent) -> tk.Menu:
    return tk.Menu(parent, tearoff=0, bg=SURFACE2, fg=FG, activebackground=SURFACE3,
                   activeforeground=FG, bd=0, relief="flat", font=font(10))
