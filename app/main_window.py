import tkinter as tk
from datetime import datetime

from . import ui_kit as ui
from .colorutil import hs_to_hex, kelvin_to_hex
from .scheduler import next_run
from .store import days_summary, mode_color, mode_summary
from .ui_kit import (ACCENT, BG, ERR, FAINT, FG, MUTED, OK, ON_ACCENT, SURFACE, SURFACE2, SURFACE3, WARN,
                     Card, ColorWheel, RoundButton, ScrollArea, Segmented, Slider, Toggle,
                     label, px)

ICONS = dict(ui.ICONS, pinned="")
CW = 372
IW = CW - 32

WHITE_PRESETS = [("Candle", 2000), ("Warm", 2700), ("Neutral", 4000), ("Daylight", 5500), ("Cool", 6500)]
COLOR_PRESETS = [(0, 100), (24, 100), (45, 100), (120, 100), (175, 100), (215, 100), (265, 100), (310, 90)]
STATUS_COLORS = {"connected": OK, "idle": OK, "connecting": WARN, "disconnected": ERR, "nonode": FAINT, "pairing": ACCENT}
PAGES = [("white", "White"), ("color", "Color"), ("modes", "Modes"), ("sched", "Schedule"), ("settings", "Settings")]


def kelvin_stops(lo: int, hi: int, n: int = 8) -> list[str]:
    return [kelvin_to_hex(lo + (hi - lo) * i / (n - 1)) for i in range(n)]


class MainWindow:
    def __init__(self, app, root: tk.Tk):
        self.app = app
        s = app.store.settings
        self.win = win = tk.Toplevel(root, bg=BG)
        win.title("Lamp Control")
        win.withdraw()
        win.resizable(False, True)
        w, h = px(CW + 28), px(660)
        win.minsize(w, px(460))
        win.maxsize(w, 4000)
        if s.get("geometry"):
            try:
                win.geometry(s["geometry"])
            except tk.TclError:
                win.geometry(f"{w}x{h}")
        else:
            win.geometry(f"{w}x{h}")
        win.protocol("WM_DELETE_WINDOW", app.close_main)
        win.iconphoto(False, app.icon_photo)

        self._header()
        self.banner = Card(win, pad=14, fill=SURFACE, outline=ACCENT)
        label(self.banner.body, "No bulb paired yet", 11, FG, "semibold").pack(anchor="w")
        label(self.banner.body, "You only need to pair the bulb with this PC once; I will walk you through it.",
              9, MUTED, wraplength=px(IW), justify="left").pack(anchor="w", pady=(px(2), px(10)))
        RoundButton(self.banner.body, "Pair bulb", app.open_pairing, IW, 38, fill=ACCENT,
                    fg=ON_ACCENT, icon="link").pack(anchor="w")

        self.nav = Segmented(win, PAGES, s.get("page", "white"), self.set_page, width=CW, height=36)
        self.nav.pack(pady=(px(4), px(8)))
        self.pages_frame = tk.Frame(win, bg=BG)
        self.pages_frame.pack(fill="both", expand=True, padx=px(14))
        self.pages: dict[str, ScrollArea] = {}
        for key, _ in PAGES:
            self.pages[key] = ScrollArea(self.pages_frame, BG)
        self._page_white(self.pages["white"].body)
        self._page_color(self.pages["color"].body)
        self._page_settings(self.pages["settings"].body)
        self.refresh_modes()
        self.refresh_schedules()
        self.set_page(self.nav.value)
        self.refresh_header()

    def _header(self) -> None:
        hd = tk.Frame(self.win, bg=BG)
        hd.pack(fill="x", padx=px(14), pady=(px(14), px(8)))
        self.glow = tk.Canvas(hd, width=px(58), height=px(58), bg=BG, highlightthickness=0, bd=0)
        self.glow.pack(side="left")
        self._glow_img = None
        self._glow_id = self.glow.create_image(0, 0, anchor="nw")
        mid = tk.Frame(hd, bg=BG)
        mid.pack(side="left", fill="x", expand=True, padx=(px(10), 0))
        label(mid, "Lamp Control", 16, FG, "semibold").pack(anchor="w")
        st = tk.Frame(mid, bg=BG)
        st.pack(anchor="w")
        self.st_dot = tk.Canvas(st, width=px(8), height=px(8), bg=BG, highlightthickness=0, bd=0)
        self.st_dot.pack(side="left", padx=(0, px(6)))
        self.st_lbl = label(st, "", 9, MUTED)
        self.st_lbl.pack(side="left")
        self.power_btn = RoundButton(hd, "", lambda: self.app.power(not self.app.on), 50, 50, 25,
                                     fill=SURFACE2, fg=FG, icon="power", icon_size=16)
        self.power_btn.pack(side="right")

    def refresh_header(self) -> None:
        a = self.app
        kind, text = a.status
        color = a.light_color()
        strength = (max(0.15, a.light_bri() / 100) if a.on else 0.0)
        self._glow_img = ui.glow(px(58), color if a.on else "#3a3c44", BG, strength)
        self.glow.itemconfigure(self._glow_id, image=self._glow_img)
        self.st_dot.delete("all")
        self.st_dot.create_image(px(4), px(4), image=ui.circle(px(8), STATUS_COLORS.get(kind, FAINT)))
        self.st_lbl.configure(text=text)
        on = a.on
        self.power_btn.set(fill=ACCENT if on else SURFACE2, fg=ON_ACCENT if on else FG)
        if kind == "nonode" and not a.ctl.pairing:
            if not self.banner.winfo_ismapped():
                self.banner.pack(fill="x", padx=px(14), pady=(0, px(8)), before=self.nav)
        elif self.banner.winfo_ismapped():
            self.banner.pack_forget()
        if hasattr(self, "set_bulb_lbl"):
            node = a.ctl.node
            self.set_bulb_lbl.configure(text=f"LEDVANCE · {node.mac}" if node else "Not paired")
            names = {"connected": "Connected", "idle": "Ready (link idle, phone can connect)",
                     "connecting": "Connecting...", "disconnected": "Not connected",
                     "nonode": "Pairing required", "pairing": "Pairing..."}
            self.set_status_lbl.configure(text=names.get(kind, text) if kind != "disconnected" else text)

    def set_page(self, key: str) -> None:
        for k, p in self.pages.items():
            if k == key:
                p.pack(fill="both", expand=True)
                p.to_top()
            else:
                p.pack_forget()
        self.nav.set(key)
        self.app.store.settings["page"] = key
        self.app.save_soon()

    def _title_row(self, parent, title: str) -> tk.Label:
        row = tk.Frame(parent, bg=SURFACE)
        row.pack(fill="x")
        label(row, title, 10.5, FG, "semibold").pack(side="left")
        val = label(row, "", 10.5, MUTED)
        val.pack(side="right")
        return val

    def _chips(self, parent, items, command, width) -> list[RoundButton]:
        row = tk.Frame(parent, bg=SURFACE)
        row.pack(fill="x", pady=(px(8), 0))
        out = []
        for i, (text, value) in enumerate(items):
            b = RoundButton(row, text, lambda v=value: command(v), width, 28, fill=SURFACE2, size=8.5,
                            weight="normal")
            b.pack(side="left", padx=(0 if i == 0 else px(5), 0))
            out.append(b)
        return out

    def _setting_row(self, parent, title: str, sub: str | None, value: bool, command) -> Toggle:
        f = tk.Frame(parent, bg=SURFACE)
        f.pack(fill="x", pady=px(6))
        tg = Toggle(f, value, command)
        tg.pack(side="right", padx=(px(8), 0))
        t = tk.Frame(f, bg=SURFACE)
        t.pack(side="left", fill="x", expand=True)
        label(t, title, 10.5, FG).pack(anchor="w")
        if sub:
            label(t, sub, 8.5, MUTED, wraplength=px(IW - 60), justify="left").pack(anchor="w")
        return tg

    def _page_white(self, p) -> None:
        a = self.app
        lo, hi = a.temp_range
        c = Card(p)
        c.pack(fill="x", pady=(0, px(10)))
        self.w_temp_val = self._title_row(c.body, "Color temperature")
        self.w_temp = Slider(c.body, IW, lo, hi, a.store.settings["white"]["temp"], 50,
                             command=self._white_drag, release=lambda v: a.save_soon(),
                             stops=kelvin_stops(lo, hi))
        self.w_temp.pack(pady=(px(6), 0))
        self.w_chips_row = c.body
        self._white_chips = []
        self._build_white_chips()

        c2 = Card(p)
        c2.pack(fill="x", pady=(0, px(10)))
        self.w_bri_val = self._title_row(c2.body, "Brightness")
        self.w_bri = Slider(c2.body, IW, 1, 100, a.store.settings["white"]["bri"], 1,
                            command=self._white_drag, release=lambda v: a.save_soon())
        self.w_bri.pack(pady=(px(6), 0))
        self._chips(c2.body, [(f"{v}%", v) for v in (10, 25, 50, 75, 100)],
                    lambda v: (self.w_bri.set(v), self._white_drag()), 64)

        RoundButton(p, "Save this setting as a mode", lambda: a.open_mode_editor(prefill="white"), CW, 40,
                    fill=SURFACE, fg=MUTED, icon="add", size=9.5, weight="normal").pack(pady=(px(2), px(10)))
        self._update_white_ui()

    def _build_white_chips(self) -> None:
        for b in self._white_chips:
            b.master.destroy()
            break
        lo, hi = self.app.temp_range
        items = [(n, k) for n, k in WHITE_PRESETS if lo <= k <= hi]
        self._white_chips = self._chips(self.w_chips_row, items,
                                        lambda k: (self.w_temp.set(k), self._white_drag()), 64)

    def set_temp_range(self, lo: int, hi: int) -> None:
        self.w_temp.set_range(lo, hi)
        self.w_temp.set_stops(kelvin_stops(lo, hi))
        self._build_white_chips()

    def _white_drag(self, _v=None) -> None:
        bri, k = self.w_bri.get(), int(self.w_temp.get())
        self.app.set_white(bri, k)
        self._update_white_ui()

    def _update_white_ui(self) -> None:
        k, bri = int(self.w_temp.get()), self.w_bri.get()
        self.w_temp_val.configure(text=f"{k} K")
        self.w_bri_val.configure(text=f"{bri:.0f}%")
        col = kelvin_to_hex(k)
        self.w_bri.set_stops([ui.mix("#000000", col, 0.18), col])

    def _page_color(self, p) -> None:
        a = self.app
        cs = a.store.settings["color"]
        c = Card(p)
        c.pack(fill="x", pady=(0, px(10)))
        self.wheel = ColorWheel(c.body, 236, cs["hue"], cs["sat"], command=self._wheel_drag,
                                release=lambda h, s: a.save_soon())
        self.wheel.pack(pady=(px(4), px(12)))
        row = tk.Frame(c.body, bg=SURFACE)
        row.pack()
        for i, (h, s) in enumerate(COLOR_PRESETS):
            col = hs_to_hex(h, s)
            RoundButton(row, "", lambda h=h, s=s: self._color_preset(h, s), 30, 30, 15, fill=col,
                        hover=ui.mix(col, "#ffffff", 0.25)).pack(side="left", padx=(0 if i == 0 else px(9), 0))

        c2 = Card(p)
        c2.pack(fill="x", pady=(0, px(10)))
        self.c_bri_val = self._title_row(c2.body, "Brightness")
        self.c_bri = Slider(c2.body, IW, 1, 100, cs["bri"], 1, command=self._color_drag,
                            release=lambda v: a.save_soon())
        self.c_bri.pack(pady=(px(6), px(8)))
        self.c_sat_val = self._title_row(c2.body, "Saturation")
        self.c_sat = Slider(c2.body, IW, 0, 100, cs["sat"], 1, command=self._color_drag,
                            release=lambda v: a.save_soon())
        self.c_sat.pack(pady=(px(6), 0))
        RoundButton(p, "Save this color as a mode", lambda: a.open_mode_editor(prefill="color"), CW, 40,
                    fill=SURFACE, fg=MUTED, icon="add", size=9.5, weight="normal").pack(pady=(px(2), px(10)))
        self._update_color_ui()

    def _wheel_drag(self, h: float, s: float) -> None:
        self.c_sat.set(s)
        self._color_drag()

    def _color_preset(self, h: float, s: float) -> None:
        self.wheel.set(h, s)
        self.c_sat.set(s)
        self._color_drag()

    def _color_drag(self, _v=None) -> None:
        self.wheel.set(self.wheel.hue, self.c_sat.get())
        self.app.set_color(self.wheel.hue, self.c_sat.get(), self.c_bri.get())
        self._update_color_ui()

    def _update_color_ui(self) -> None:
        h, s, b = self.wheel.hue, self.c_sat.get(), self.c_bri.get()
        col = hs_to_hex(h, s)
        self.c_bri_val.configure(text=f"{b:.0f}%")
        self.c_sat_val.configure(text=f"{s:.0f}%")
        self.c_bri.set_stops([ui.mix("#000000", col, 0.18), col])
        self.c_sat.set_stops(["#ffffff", hs_to_hex(h, 100)])

    def refresh_state(self) -> None:
        st = self.app.store.settings
        self.w_temp.set(st["white"]["temp"])
        self.w_bri.set(st["white"]["bri"])
        self._update_white_ui()
        self.wheel.set(st["color"]["hue"], st["color"]["sat"])
        self.c_sat.set(st["color"]["sat"])
        self.c_bri.set(st["color"]["bri"])
        self._update_color_ui()

    def refresh_modes(self) -> None:
        p = self.pages["modes"].body
        for w in p.winfo_children():
            w.destroy()
        label(p, "Click a mode to apply it to the bulb. The pin icon adds the mode to the widget; "
                 "right-click to reorder or delete it.", 9, MUTED, wraplength=px(CW),
              justify="left").pack(anchor="w", pady=(0, px(8)))
        for m in self.app.store.modes:
            ModeRow(p, self.app, m).pack(pady=(0, px(8)))
        RoundButton(p, "New mode", lambda: self.app.open_mode_editor(), CW, 44, fill=SURFACE, fg=FG,
                    icon="add").pack(pady=(px(2), px(12)))

    def refresh_schedules(self) -> None:
        p = self.pages["sched"].body
        for w in p.winfo_children():
            w.destroy()
        label(p, "At the times you set, the bulb turns on, turns off or switches to a mode by itself.",
              9, MUTED, wraplength=px(CW), justify="left").pack(anchor="w", pady=(0, px(8)))
        if not self.app.store.schedules:
            c = Card(p)
            c.pack(fill="x", pady=(0, px(8)))
            label(c.body, "No schedules yet.", 10.5, FG).pack(anchor="w")
            label(c.body, "Example: 'Reading' mode at 07:00 on weekdays, turn off at 00:30 every day.", 9, MUTED,
                  wraplength=px(IW), justify="left").pack(anchor="w")
        for s in self.app.store.schedules:
            ScheduleRow(p, self.app, s).pack(pady=(0, px(8)))
        RoundButton(p, "New schedule", lambda: self.app.open_schedule_editor(), CW, 44, fill=SURFACE,
                    fg=FG, icon="add").pack(pady=(px(2), px(8)))
        label(p, "Schedules run while the app is running in the background (system tray icon). "
                 "They do not run while the PC is off or asleep.", 8.5, FAINT, wraplength=px(CW),
              justify="left").pack(anchor="w", pady=(0, px(12)))

    def _page_settings(self, p) -> None:
        a = self.app
        s = a.store.settings
        c = Card(p)
        c.pack(fill="x", pady=(0, px(10)))
        label(c.body, "Bulb", 11, FG, "semibold").pack(anchor="w")
        self.set_bulb_lbl = label(c.body, "", 9.5, MUTED)
        self.set_bulb_lbl.pack(anchor="w")
        self.set_status_lbl = label(c.body, "", 9, FAINT, wraplength=px(IW), justify="left")
        self.set_status_lbl.pack(anchor="w", pady=(0, px(10)))
        row = tk.Frame(c.body, bg=SURFACE)
        row.pack(fill="x")
        half = (IW - 8) / 2
        RoundButton(row, "Reconnect", a.ctl.reconnect, half, 36, fill=SURFACE2, icon="sync",
                    size=9.5).pack(side="left")
        RoundButton(row, "Pair", a.open_pairing, half, 36, fill=SURFACE2, icon="link",
                    size=9.5).pack(side="right")
        RoundButton(c.body, "Remove bulb", a.forget_bulb, IW, 32, fill=SURFACE, fg=ERR, size=9,
                    weight="normal").pack(pady=(px(6), 0))

        ph = Card(p)
        ph.pack(fill="x", pady=(0, px(10)))
        label(ph.body, "Phone", 11, FG, "semibold").pack(anchor="w")
        label(ph.body, "The Android app uses this pairing; no need to pair again on the phone. "
                       "The bulb can only connect to one device at a time, so the PC releases "
                       "the link when idle.", 9, MUTED, wraplength=px(IW), justify="left").pack(anchor="w")
        RoundButton(ph.body, "Create file for phone", a.export_phone, IW, 36, fill=SURFACE2, icon="link",
                    size=9.5).pack(pady=(px(10), px(4)))
        label(ph.body, "Release link when idle", 10, FG).pack(anchor="w", pady=(px(8), px(4)))
        opts = [("30 s", "30"), ("1 min", "60"), ("5 min", "300"), ("Never", "0")]
        cur = str(int(s.get("idle_release", 60)))
        Segmented(ph.body, opts, cur if cur in dict((v, k) for k, v in opts) else "60",
                  lambda v: (s.__setitem__("idle_release", int(v)), a.save_soon()), width=IW, bg=SURFACE,
                  fill=SURFACE2, sel=SURFACE3, size=9).pack()
        label(ph.body, "After release, the first command takes 2-3 s longer. With 'Never', the phone "
                       "cannot reach the bulb while the PC is connected.", 8.5, FAINT, wraplength=px(IW), justify="left").pack(anchor="w", pady=(px(6), 0))

        c2 = Card(p)
        c2.pack(fill="x", pady=(0, px(10)))
        label(c2.body, "Widget", 11, FG, "semibold").pack(anchor="w")
        self.tg_widget = self._setting_row(c2.body, "Desktop widget", "Small window for On / Off and your modes.",
                                           s["widget"], a.set_widget_visible)
        self.tg_top = self._setting_row(c2.body, "Always on top", None, s["widget_top"], a.set_widget_top)
        RoundButton(c2.body, "Reset widget position", a.reset_widget_pos, IW, 32, fill=SURFACE2, size=9,
                    weight="normal").pack(pady=(px(4), 0))

        c3 = Card(p)
        c3.pack(fill="x", pady=(0, px(10)))
        label(c3.body, "App", 11, FG, "semibold").pack(anchor="w")
        self.tg_auto = self._setting_row(c3.body, "Start with Windows",
                                         "Starts in the background without opening a window.", a.autostart_enabled(),
                                         a.set_autostart)
        self.tg_tray = self._setting_row(c3.body, "Keep running when closed",
                                         "When you close the window, the app stays in the system tray; the widget and "
                                         "schedules keep working.", s["close_to_tray"], a.set_close_to_tray)
        tr_val = self._title_row(c3.body, "Transition time")
        tr_val.master.pack_configure(pady=(px(8), 0))

        def on_tr(v):
            s["transition"] = round(v, 1)
            tr_val.configure(text="instant" if v < 0.05 else f"{v:.1f} s")
        tr = Slider(c3.body, IW, 0, 2, s["transition"], 0.1, command=on_tr, release=lambda v: a.save_soon(),
                    stops=[SURFACE3, ACCENT])
        tr.pack(pady=(px(4), 0))
        on_tr(s["transition"])

        RoundButton(p, "Quit the app completely", a.quit, CW, 40, fill=SURFACE, fg=MUTED, icon="power",
                    size=9.5, weight="normal").pack(pady=(px(2), px(12)))

    def refresh_settings(self) -> None:
        s = self.app.store.settings
        self.tg_widget.set(s["widget"])
        self.tg_top.set(s["widget_top"])
        self.tg_tray.set(s["close_to_tray"])
        self.tg_auto.set(self.app.autostart_enabled())

    def show(self) -> None:
        self.win.deiconify()
        ui_style_once(self.win)
        self.win.lift()
        self.win.focus_force()

    def hide(self) -> None:
        self.app.store.settings["geometry"] = self.win.geometry()
        self.win.withdraw()


def ui_style_once(win) -> None:
    if getattr(win, "_styled", False):
        return
    from .system import style_window
    style_window(win, caption=BG)
    win._styled = True


class ModeRow(tk.Canvas):
    H = 60

    def __init__(self, parent, app, mode: dict):
        self.app, self.mode = app, mode
        self._bg = parent.cget("bg")
        self.w, self.h = px(CW), px(self.H)
        super().__init__(parent, width=self.w, height=self.h, bg=self._bg, highlightthickness=0, bd=0,
                         cursor="hand2")
        self._hover = False
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<Button-3>", self._menu)
        self._draw()

    def _set_hover(self, v: bool) -> None:
        self._hover = v
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        m = self.mode
        active = self.app.active_mode == m["id"]
        fill = ui.mix(SURFACE, "#ffffff", 0.04) if self._hover else SURFACE
        self.create_image(0, 0, anchor="nw", image=ui.rrect(self.w, self.h, px(14), fill, self._bg,
                                                            ACCENT if active else None, max(1, px(1.5))))
        col = mode_color(m)
        d = px(30)
        self.create_image(px(14), self.h // 2, anchor="w",
                          image=ui.circle(d, col, None, ring=ui.mix(col, "#000000", 0.35), ring_w=1))
        avail = self.w - px(14 + 30 + 12) - px(96)
        x = px(14 + 30 + 12)
        self.create_text(x, self.h // 2 - px(9), anchor="w", fill=FG, font=ui.font(11, "semibold"),
                         text=ui.fit_text(m["name"], ui.font(11, "semibold"), avail))
        self.create_text(x, self.h // 2 + px(10), anchor="w", fill=MUTED, font=ui.font(8.5),
                         text=ui.fit_text(mode_summary(m), ui.font(8.5), avail))
        pin = ICONS["pinned"] if m.get("widget") else ICONS["pin"]
        self.create_text(self.w - px(70), self.h // 2, text=pin, font=ui.icon_font(12),
                         fill=ACCENT if m.get("widget") else FAINT)
        self.create_text(self.w - px(32), self.h // 2, text=ICONS["edit"], font=ui.icon_font(12), fill=MUTED)

    def _click(self, e) -> None:
        if not (0 <= e.x < self.w and 0 <= e.y < self.h):
            return
        if e.x > self.w - px(50):
            self.app.open_mode_editor(self.mode)
        elif e.x > self.w - px(90):
            self.mode["widget"] = not self.mode.get("widget")
            self.app.store.upsert_mode(self.mode)
            self.app.modes_changed()
        else:
            self.app.apply_mode(self.mode["id"])

    def _menu(self, e) -> None:
        mn = ui.menu(self)
        mid = self.mode["id"]
        mn.add_command(label="Apply", command=lambda: self.app.apply_mode(mid))
        mn.add_command(label="Edit", command=lambda: self.app.open_mode_editor(self.mode))
        mn.add_separator()
        mn.add_command(label="Move up", command=lambda: self.app.move_mode(mid, -1))
        mn.add_command(label="Move down", command=lambda: self.app.move_mode(mid, 1))
        mn.add_separator()
        mn.add_command(label="Delete", command=lambda: self.app.delete_mode(mid))
        mn.tk_popup(e.x_root, e.y_root)


class ScheduleRow(tk.Canvas):
    H = 66

    def __init__(self, parent, app, sch: dict):
        self.app, self.sch = app, sch
        self._bg = parent.cget("bg")
        self.w, self.h = px(CW), px(self.H)
        super().__init__(parent, width=self.w, height=self.h, bg=self._bg, highlightthickness=0, bd=0,
                         cursor="hand2")
        self._hover = False
        self.toggle = Toggle(self, sch.get("enabled", True), self._toggled, bg=SURFACE)
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._click)
        self._draw()

    def _set_hover(self, v: bool) -> None:
        self._hover = v
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        s = self.sch
        en = s.get("enabled", True)
        self.create_image(0, 0, anchor="nw", image=ui.rrect(self.w, self.h, px(14), SURFACE, self._bg,
                                                            SURFACE3 if self._hover else None, max(1, px(1.5))))
        x = px(16)
        self.create_text(x, self.h // 2 - px(9), anchor="w", text=s["time"], font=ui.font(17, "semibold"),
                         fill=FG if en else FAINT)
        nr = next_run(s, datetime.now()) if en else None
        when = ""
        if nr:
            today = datetime.now().date()
            dd = (nr.date() - today).days
            when = "  ·  " + ("today" if dd == 0 else "tomorrow" if dd == 1 else nr.strftime("%d.%m"))
        sub = f"{days_summary(s.get('days', []))}  ·  {self.app.store.action_label(s['action'])}{when}"
        self.create_text(x, self.h // 2 + px(14), anchor="w", font=ui.font(8.5), fill=MUTED if en else FAINT,
                         text=ui.fit_text(sub, ui.font(8.5), self.w - px(90)))
        self.create_window(self.w - px(16), self.h // 2, window=self.toggle, anchor="e")

    def _toggled(self, v: bool) -> None:
        self.sch["enabled"] = v
        self.app.store.upsert_schedule(self.sch)
        self._draw()

    def _click(self, e) -> None:
        if 0 <= e.x < self.w - px(70) and 0 <= e.y < self.h:
            self.app.open_schedule_editor(self.sch)
