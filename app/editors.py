import copy
import tkinter as tk
from datetime import datetime

from . import ui_kit as ui
from .colorutil import hs_to_hex, kelvin_to_hex
from .effects import EFFECTS, BY_KEY, Param
from .main_window import CW, IW, kelvin_stops
from .scheduler import next_run, parse_time
from .store import COLOR, DAY_NAMES, EFFECT, WHITE, effect_params, make_mode, make_schedule, mode_color
from .system import style_window
from .ui_kit import (ACCENT, BG, ERR, FG, MUTED, ON_ACCENT, SURFACE, SURFACE2, SURFACE3, Card,
                     ColorWheel, RoundButton, ScrollArea, Segmented, Slider, Toggle, label, px)


class Dialog:
    def __init__(self, app, title: str, height: int | None = None, scroll: bool = False):
        self.app = app
        self.win = tk.Toplevel(app.root, bg=BG)
        self.win.withdraw()
        self.win.title(title)
        self.win.resizable(False, False)
        self.win.iconphoto(False, app.icon_photo)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        if app.main.win.winfo_viewable():
            self.win.transient(app.main.win)
        self.footer = tk.Frame(self.win, bg=BG)
        self.footer.pack(side="bottom", fill="x", padx=px(14), pady=(px(6), px(14)))
        if scroll:
            self.scroll = ScrollArea(self.win, BG)
            self.scroll.pack(fill="both", expand=True, padx=px(14), pady=(px(14), 0))
            self.body = self.scroll.body
        else:
            self.body = tk.Frame(self.win, bg=BG)
            self.body.pack(fill="both", expand=True, padx=px(14), pady=(px(14), 0))
        self._height = height

    def show(self) -> None:
        w = self.win
        w.update_idletasks()
        ww = px(CW + 28)
        hh = px(self._height) if self._height else w.winfo_reqheight()
        m = self.app.main.win
        if m.winfo_viewable():
            x = m.winfo_rootx() + (m.winfo_width() - ww) // 2
            y = m.winfo_rooty() + px(30)
        else:
            x = (w.winfo_screenwidth() - ww) // 2
            y = max(0, (w.winfo_screenheight() - hh) // 3)
        w.geometry(f"{ww}x{hh}+{max(0, x)}+{max(0, y)}")
        w.deiconify()
        style_window(w, caption=BG)
        w.lift()
        w.focus_force()
        self._prev_grab = w.grab_current()
        try:
            w.grab_set()
        except tk.TclError:
            pass

    def close(self) -> None:
        try:
            self.win.grab_release()
        except tk.TclError:
            pass
        self.win.destroy()
        prev = getattr(self, "_prev_grab", None)
        if prev is not None and prev is not self.win:
            try:
                if prev.winfo_exists():
                    prev.grab_set()
                    prev.focus_force()
            except tk.TclError:
                pass

    def section(self, title: str | None = None) -> tk.Frame:
        c = Card(self.body)
        c.pack(fill="x", pady=(0, px(10)))
        if title:
            label(c.body, title, 10.5, FG, "semibold").pack(anchor="w", pady=(0, px(6)))
        return c.body


def ask(app, title: str, text: str, yes: str = "Yes", no: str | None = "Cancel", danger: bool = False) -> bool:
    d = Dialog(app, title)
    label(d.body, title, 13, FG, "semibold").pack(anchor="w")
    label(d.body, text, 10, MUTED, wraplength=px(CW), justify="left").pack(anchor="w", pady=(px(6), px(8)))
    res = [False]

    def done(v):
        res[0] = v
        d.close()
    RoundButton(d.footer, yes, lambda: done(True), 130, 38, fill=ERR if danger else ACCENT,
                fg="#ffffff" if danger else ON_ACCENT).pack(side="right")
    if no:
        RoundButton(d.footer, no, lambda: done(False), 110, 38, fill=SURFACE2).pack(side="right", padx=(0, px(8)))
    d.show()
    d.win.wait_window()
    return res[0]


class ColorPicker(Dialog):
    def __init__(self, app, hue: float, sat: float, on_pick):
        super().__init__(app, "Pick color")
        self.on_pick = on_pick
        b = self.section()
        self.wheel = ColorWheel(b, 220, hue, sat, command=lambda h, s: self._sync())
        self.wheel.pack(pady=(px(4), px(10)))
        self.sw = tk.Canvas(b, width=px(IW), height=px(26), bg=SURFACE, highlightthickness=0, bd=0)
        self.sw.pack()
        self._sync()
        RoundButton(self.footer, "Select", self._ok, 110, 38, fill=ACCENT, fg=ON_ACCENT).pack(side="right")
        RoundButton(self.footer, "Cancel", self.close, 100, 38, fill=SURFACE2).pack(side="right", padx=(0, px(8)))
        self.show()

    def _sync(self) -> None:
        self.sw.delete("all")
        self.sw.create_image(0, 0, anchor="nw", image=ui.rrect(px(IW), px(26), px(13),
                                                               hs_to_hex(self.wheel.hue, self.wheel.sat), SURFACE))

    def _ok(self) -> None:
        self.on_pick(round(self.wheel.hue, 1), round(self.wheel.sat, 1))
        self.close()


class ModeEditor(Dialog):
    def __init__(self, app, mode: dict | None = None, prefill: str | None = None):
        super().__init__(app, "Edit mode" if mode else "New mode", height=660, scroll=True)
        self.is_new = mode is None
        if mode is not None:
            self.m = copy.deepcopy(mode)
        else:
            st = app.store.settings
            if prefill == "color":
                c = st["color"]
                self.m = make_mode(name="New color mode", kind=COLOR, hue=c["hue"], sat=c["sat"], bri=c["bri"])
            else:
                w = st["white"]
                self.m = make_mode(name="New mode", kind=WHITE, temp=w["temp"], bri=w["bri"])
        self.m["params"] = effect_params(self.m) if self.m["kind"] == EFFECT else self.m.get("params", {})

        top = self.section()
        label(top, "Name", 9, MUTED).pack(anchor="w")
        self.name = tk.StringVar(value=self.m["name"])
        e = ui.entry(top, self.name, 12)
        e.pack(fill="x", pady=(px(2), px(10)))
        if self.is_new:
            e.select_range(0, "end")
            self.win.after(150, e.focus_set)
        self.kind = Segmented(top, [(WHITE, "White"), (COLOR, "Color"), (EFFECT, "Effect")], self.m["kind"],
                              self._kind_changed, width=IW, bg=SURFACE, fill=SURFACE2, sel=SURFACE3)
        self.kind.pack()
        self.kind_box = tk.Frame(self.body, bg=BG)
        self.kind_box.pack(fill="x")
        wid = self.section()
        f = tk.Frame(wid, bg=SURFACE)
        f.pack(fill="x")
        Toggle(f, self.m.get("widget", True), lambda v: self.m.__setitem__("widget", v)).pack(side="right")
        label(f, "Show in widget", 10.5, FG).pack(side="left")

        if not self.is_new:
            RoundButton(self.footer, "", self._delete, 38, 38, fill=SURFACE2, fg=ERR, icon="delete").pack(side="left")
        RoundButton(self.footer, "Save", self._save, 110, 38, fill=ACCENT, fg=ON_ACCENT).pack(side="right")
        RoundButton(self.footer, "Try", self._try, 90, 38, fill=SURFACE2, icon="play",
                    size=9.5).pack(side="right", padx=(0, px(8)))
        RoundButton(self.footer, "Cancel", self.close, 80, 38, fill=BG, fg=MUTED,
                    hover=SURFACE2).pack(side="right", padx=(0, px(4)))
        self._build_kind()
        self.show()

    def _kind_changed(self, kind: str) -> None:
        self.m["kind"] = kind
        if kind == EFFECT:
            self.m["params"] = effect_params(self.m)
        self._build_kind()

    def _build_kind(self) -> None:
        for w in self.kind_box.winfo_children():
            w.destroy()
        kind = self.m["kind"]
        if kind == WHITE:
            self._white_ui()
        elif kind == COLOR:
            self._color_ui()
        else:
            self._effect_ui()

    def _box(self, title: str | None = None) -> tk.Frame:
        c = Card(self.kind_box)
        c.pack(fill="x", pady=(0, px(10)))
        if title:
            label(c.body, title, 10.5, FG, "semibold").pack(anchor="w", pady=(0, px(6)))
        return c.body

    def _slider_row(self, parent, title: str, lo, hi, value, step, fmt, on_change, stops=None) -> Slider:
        row = tk.Frame(parent, bg=SURFACE)
        row.pack(fill="x", pady=(px(4), 0))
        label(row, title, 10, FG).pack(side="left")
        val = label(row, fmt(value), 10, MUTED)
        val.pack(side="right")

        def ch(v):
            val.configure(text=fmt(v))
            on_change(v)
        s = Slider(parent, IW, lo, hi, value, step, command=ch, stops=stops or [SURFACE3, ACCENT])
        s.pack(pady=(px(2), px(4)))
        return s

    def _white_ui(self) -> None:
        b = self._box()
        lo, hi = self.app.temp_range
        self.m["temp"] = max(lo, min(hi, self.m.get("temp", 2700)))

        def on_temp(v):
            self.m["temp"] = int(v)
            bri_s.set_stops([ui.mix("#000000", kelvin_to_hex(v), 0.18), kelvin_to_hex(v)])
        self._slider_row(b, "Color temperature", lo, hi, self.m["temp"], 50, lambda v: f"{int(v)} K", on_temp,
                         kelvin_stops(lo, hi))
        col = kelvin_to_hex(self.m["temp"])
        bri_s = self._slider_row(b, "Brightness", 1, 100, self.m.get("bri", 80), 1, lambda v: f"{v:.0f}%",
                                 lambda v: self.m.__setitem__("bri", v), [ui.mix("#000000", col, 0.18), col])

    def _color_ui(self) -> None:
        b = self._box()

        def on_wheel(h, s):
            self.m["hue"], self.m["sat"] = round(h, 1), round(s, 1)
            sat_s.set(s)
            restyle()
        wheel = ColorWheel(b, 200, self.m.get("hue", 0), self.m.get("sat", 100), command=on_wheel)
        wheel.pack(pady=(px(2), px(8)))

        def restyle():
            col = hs_to_hex(self.m["hue"], self.m["sat"])
            bri_s.set_stops([ui.mix("#000000", col, 0.18), col])
            sat_s.set_stops(["#ffffff", hs_to_hex(self.m["hue"], 100)])

        def on_sat(v):
            self.m["sat"] = v
            wheel.set(self.m["hue"], v)
            restyle()
        bri_s = self._slider_row(b, "Brightness", 1, 100, self.m.get("bri", 80), 1, lambda v: f"{v:.0f}%",
                                 lambda v: self.m.__setitem__("bri", v))
        sat_s = self._slider_row(b, "Saturation", 0, 100, self.m.get("sat", 100), 1, lambda v: f"{v:.0f}%", on_sat)
        restyle()

    def _effect_ui(self) -> None:
        b = self._box("Effect")
        grid = tk.Frame(b, bg=SURFACE)
        grid.pack(fill="x")
        half = (IW - 8) / 2
        self._fx_btns = {}
        for i, eff in enumerate(EFFECTS):
            sel = eff.key == self.m.get("effect")
            btn = RoundButton(grid, eff.name, lambda k=eff.key: self._pick_effect(k), half, 34, radius=10,
                              fill=ACCENT if sel else SURFACE2, fg=ON_ACCENT if sel else FG, size=9.5)
            btn.grid(row=i // 2, column=i % 2, padx=(0 if i % 2 == 0 else px(8), 0), pady=(0, px(6)))
            self._fx_btns[eff.key] = btn
        eff = BY_KEY.get(self.m.get("effect")) or EFFECTS[0]
        self.m["effect"] = eff.key
        label(b, eff.description, 9, MUTED, wraplength=px(IW), justify="left").pack(anchor="w", pady=(px(4), 0))
        if eff.params:
            self.params_box = tk.Frame(self._box("Effect settings"), bg=SURFACE)
            self.params_box.pack(fill="x")
            self._build_params()

    def _pick_effect(self, key: str) -> None:
        if key == self.m.get("effect"):
            return
        self.m["effect"] = key
        self.m["params"] = effect_params({"effect": key, "params": {}})
        if self.name.get() in ("New mode", "New color mode", "") or self.name.get() in [e.name for e in EFFECTS]:
            self.name.set(BY_KEY[key].name)
        self._build_kind()

    def _build_params(self) -> None:
        box = self.params_box
        for w in box.winfo_children():
            w.destroy()
        eff = BY_KEY[self.m["effect"]]
        p = self.m["params"]
        for prm in eff.params:
            if prm.show_if and p.get(prm.show_if[0]) != prm.show_if[1]:
                continue
            self._param_widget(box, prm, p)

    def _param_widget(self, box, prm: Param, p: dict) -> None:
        if prm.kind in ("slider", "temp"):
            if prm.kind == "temp":
                lo, hi = self.app.temp_range
                p[prm.key] = max(lo, min(hi, p[prm.key]))
                stops, step = kelvin_stops(lo, hi), 50
            else:
                lo, hi, stops, step = prm.min, prm.max, None, prm.step
            dec = 0 if step >= 1 else (1 if step >= 0.1 else 2)

            def fmt(v, u=prm.unit, d=dec):
                return f"{v:.{d}f} {u}".strip() if u != "%" else f"{v:.0f}%"
            self._slider_row(box, prm.label, lo, hi, p[prm.key], step, fmt,
                             lambda v, k=prm.key, d=dec: p.__setitem__(k, round(v, d) if d else int(round(v))),
                             stops)
        elif prm.kind == "choice":
            label(box, prm.label, 10, FG).pack(anchor="w", pady=(px(4), px(3)))

            def ch(v, k=prm.key):
                p[k] = v
                self._build_params()
            Segmented(box, [(c, c) for c in prm.choices], p[prm.key], ch, width=IW, bg=SURFACE, fill=SURFACE2,
                      sel=SURFACE3, size=9).pack(pady=(0, px(6)))
        elif prm.kind == "check":
            f = tk.Frame(box, bg=SURFACE)
            f.pack(fill="x", pady=px(4))
            Toggle(f, p[prm.key], lambda v, k=prm.key: p.__setitem__(k, v)).pack(side="right")
            label(f, prm.label, 10, FG).pack(side="left")
        elif prm.kind == "color":
            f = tk.Frame(box, bg=SURFACE)
            f.pack(fill="x", pady=px(4))
            label(f, prm.label, 10, FG).pack(side="left")
            h, s = p[prm.key]

            def pick(k=prm.key):
                def done(h2, s2):
                    p[k] = (h2, s2)
                    self._build_params()
                ColorPicker(self.app, *p[k], done)
            RoundButton(f, "", pick, 64, 28, 14, fill=hs_to_hex(h, s),
                        hover=ui.mix(hs_to_hex(h, s), "#ffffff", 0.2)).pack(side="right")
        elif prm.kind == "colors":
            label(box, f"{prm.label}  (click: change, right-click: remove)", 10, FG).pack(anchor="w", pady=(px(4), px(4)))
            f = tk.Frame(box, bg=SURFACE)
            f.pack(fill="x", pady=(0, px(6)))
            cols = p[prm.key]
            for i, (h, s) in enumerate(cols):
                def edit(i=i, k=prm.key):
                    def done(h2, s2):
                        p[k][i] = (h2, s2)
                        self._build_params()
                    ColorPicker(self.app, *p[k][i], done)

                def remove(_e, i=i, k=prm.key):
                    if len(p[k]) > 1:
                        p[k].pop(i)
                        self._build_params()
                b = RoundButton(f, "", edit, 32, 32, 16, fill=hs_to_hex(h, s))
                b.bind("<Button-3>", remove)
                b.pack(side="left", padx=(0, px(6)))
            if len(cols) < 8:
                def add(k=prm.key):
                    def done(h2, s2):
                        p[k].append((h2, s2))
                        self._build_params()
                    ColorPicker(self.app, 60, 100, done)
                RoundButton(f, "", add, 32, 32, 16, fill=SURFACE2, icon="add").pack(side="left")

    def _collect(self) -> dict:
        m = copy.deepcopy(self.m)
        m["name"] = self.name.get().strip() or "Mode"
        return m

    def _try(self) -> None:
        self.app.preview_mode(self._collect())

    def _save(self) -> None:
        self.app.save_mode(self._collect())
        self.close()

    def _delete(self) -> None:
        if ask(self.app, "Delete mode?", f"Mode '{self.m['name']}' will be deleted.", "Delete", danger=True):
            self.app.delete_mode(self.m["id"])
            self.close()


class ScheduleEditor(Dialog):
    def __init__(self, app, sch: dict | None = None):
        super().__init__(app, "Edit schedule" if sch else "New schedule")
        self.is_new = sch is None
        self.s = copy.deepcopy(sch) if sch else make_schedule(time=datetime.now().strftime("%H:00"))

        b = self.section("Time")
        tf = tk.Frame(b, bg=SURFACE)
        tf.pack(pady=(0, px(4)))
        hh, mm = (parse_time(self.s["time"]) or (7, 30))
        self.hh, self.mm = tk.StringVar(value=f"{hh:02d}"), tk.StringVar(value=f"{mm:02d}")
        for i, (var, top) in enumerate(((self.hh, 23), (self.mm, 59))):
            if i:
                label(tf, ":", 28, FG, "semibold", bg=SURFACE).pack(side="left", padx=px(4))
            col = tk.Frame(tf, bg=SURFACE)
            col.pack(side="left")
            RoundButton(col, "", lambda v=var, t=top: self._step(v, t, 1), 64, 24, 12, fill=SURFACE2,
                        icon="up", icon_size=9).pack()
            e = tk.Entry(col, textvariable=var, width=2, justify="center", font=ui.font(30, "semibold"),
                         bg=SURFACE, fg=FG, insertbackground=FG, relief="flat", bd=0, highlightthickness=0,
                         selectbackground=ACCENT, selectforeground=ON_ACCENT)
            e.pack(pady=px(2))
            e.bind("<MouseWheel>", lambda ev, v=var, t=top: self._step(v, t, 1 if ev.delta > 0 else -1))
            e.bind("<FocusOut>", lambda ev, v=var, t=top: self._norm(v, t))
            RoundButton(col, "", lambda v=var, t=top: self._step(v, t, -1), 64, 24, 12, fill=SURFACE2,
                        icon="down", icon_size=9).pack()
        self.next_lbl = label(b, "", 9, MUTED)
        self.next_lbl.pack(pady=(px(4), 0))

        d = self.section("Days")
        row = tk.Frame(d, bg=SURFACE)
        row.pack(anchor="w")
        self.day_btns = []
        for i, name in enumerate(DAY_NAMES):
            btn = RoundButton(row, name, lambda i=i: self._toggle_day(i), 42, 42, 21, size=8.5)
            btn.pack(side="left", padx=(0 if i == 0 else px(5), 0))
            self.day_btns.append(btn)
        q = tk.Frame(d, bg=SURFACE)
        q.pack(anchor="w", pady=(px(8), 0))
        for i, (txt, days) in enumerate((("Every day", range(7)), ("Weekdays", range(5)), ("Weekends", (5, 6)))):
            RoundButton(q, txt, lambda ds=days: self._set_days(ds), 104, 28, fill=SURFACE2, size=8.5,
                        weight="normal").pack(side="left", padx=(0 if i == 0 else px(6), 0))

        a = self.section("What to do?")
        act = self.s["action"]
        kind = "mode" if act.startswith("mode:") else act
        self.act = Segmented(a, [("on", "Turn on"), ("off", "Turn off"), ("mode", "Apply mode")], kind,
                             lambda k: self._build_modes(), width=IW, bg=SURFACE, fill=SURFACE2, sel=SURFACE3)
        self.act.pack()
        self.mode_id = act[5:] if act.startswith("mode:") else None
        self.modes_box = tk.Frame(a, bg=SURFACE)
        self.modes_box.pack(fill="x")

        en = self.section()
        f = tk.Frame(en, bg=SURFACE)
        f.pack(fill="x")
        Toggle(f, self.s.get("enabled", True), lambda v: self.s.__setitem__("enabled", v)).pack(side="right")
        label(f, "Enabled", 10.5, FG).pack(side="left")

        self.err = label(self.footer, "", 9, ERR)
        if not self.is_new:
            RoundButton(self.footer, "", self._delete, 38, 38, fill=SURFACE2, fg=ERR, icon="delete").pack(side="left")
        RoundButton(self.footer, "Save", self._save, 110, 38, fill=ACCENT, fg=ON_ACCENT).pack(side="right")
        RoundButton(self.footer, "Cancel", self.close, 90, 38, fill=SURFACE2).pack(side="right", padx=(0, px(8)))
        self.err.pack(side="left", padx=px(8))
        for v in (self.hh, self.mm):
            v.trace_add("write", lambda *_: self._update_next())
        self._draw_days()
        self._build_modes()
        self._update_next()
        self.show()

    def _step(self, var: tk.StringVar, top: int, d: int) -> None:
        try:
            v = int(var.get())
        except ValueError:
            v = 0
        var.set(f"{(v + d) % (top + 1):02d}")

    def _norm(self, var: tk.StringVar, top: int) -> None:
        try:
            v = max(0, min(top, int(var.get())))
        except ValueError:
            v = 0
        var.set(f"{v:02d}")

    def _time(self) -> str | None:
        t = f"{self.hh.get().strip()}:{self.mm.get().strip()}"
        hm = parse_time(t)
        return f"{hm[0]:02d}:{hm[1]:02d}" if hm else None

    def _update_next(self) -> None:
        t = self._time()
        if not t:
            self.next_lbl.configure(text="Invalid time")
            return
        nr = next_run({"time": t, "days": self.s["days"]}, datetime.now())
        if nr is None:
            self.next_lbl.configure(text="No day selected")
            return
        dd = (nr.date() - datetime.now().date()).days
        when = "today" if dd == 0 else "tomorrow" if dd == 1 else f"{DAY_NAMES[nr.weekday()]} {nr:%d.%m}"
        self.next_lbl.configure(text=f"Next run: {when} {t}")

    def _toggle_day(self, i: int) -> None:
        days = set(self.s["days"])
        days ^= {i}
        self.s["days"] = sorted(days)
        self._draw_days()

    def _set_days(self, days) -> None:
        self.s["days"] = sorted(days)
        self._draw_days()

    def _draw_days(self) -> None:
        for i, b in enumerate(self.day_btns):
            on = i in self.s["days"]
            b.set(fill=ACCENT if on else SURFACE2, fg=ON_ACCENT if on else MUTED)
        self._update_next()

    def _build_modes(self) -> None:
        for w in self.modes_box.winfo_children():
            w.destroy()
        if self.act.value != "mode":
            return
        modes = self.app.store.modes
        if not modes:
            label(self.modes_box, "First create a mode in the Modes tab.", 9, MUTED).pack(anchor="w", pady=px(6))
            return
        if self.mode_id not in [m["id"] for m in modes]:
            self.mode_id = modes[0]["id"]
        grid = tk.Frame(self.modes_box, bg=SURFACE)
        grid.pack(fill="x", pady=(px(8), 0))
        half = (IW - 8) / 2
        for i, m in enumerate(modes):
            sel = m["id"] == self.mode_id
            RoundButton(grid, m["name"], lambda mid=m["id"]: self._pick_mode(mid), half, 34, 10,
                        fill=SURFACE3 if sel else SURFACE2, dot=mode_color(m), anchor="w", size=9.5,
                        outline=ACCENT if sel else None).grid(row=i // 2, column=i % 2,
                                                              padx=(0 if i % 2 == 0 else px(8), 0),
                                                              pady=(0, px(6)))

    def _pick_mode(self, mid: str) -> None:
        self.mode_id = mid
        self._build_modes()

    def _save(self) -> None:
        t = self._time()
        if not t:
            self.err.configure(text="Invalid time.")
            return
        if not self.s["days"]:
            self.err.configure(text="Pick at least one day.")
            return
        k = self.act.value
        if k == "mode":
            if not self.mode_id:
                self.err.configure(text="Pick a mode.")
                return
            self.s["action"] = f"mode:{self.mode_id}"
        else:
            self.s["action"] = k
        self.s["time"] = t
        self.app.save_schedule(self.s)
        self.close()

    def _delete(self) -> None:
        if ask(self.app, "Delete schedule?", f"The {self.s['time']} schedule will be deleted.", "Delete", danger=True):
            self.app.delete_schedule(self.s["id"])
            self.close()
