import tkinter as tk

from . import ui_kit as ui
from .store import mode_color
from .system import style_window, virtual_screen, work_area
from .ui_kit import (ACCENT, ERR, FAINT, MUTED, OK, ON_ACCENT, SURFACE, SURFACE2, SURFACE3, WARN,
                     IconButton, RoundButton, label, px)

W = 240
PAD = 10
STATUS = {"connected": OK, "idle": OK, "connecting": WARN, "disconnected": ERR, "nonode": FAINT, "pairing": ACCENT}


class DesktopWidget:
    def __init__(self, app, root: tk.Tk):
        self.app = app
        self.win = tk.Toplevel(root, bg=SURFACE)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", bool(app.store.settings["widget_top"]))
        self.frame = tk.Frame(self.win, bg=SURFACE)
        self.frame.pack(padx=px(PAD), pady=(px(6), px(PAD)))
        self._drag = None
        self._styled = False
        self.win.bind("<Button-3>", self._menu)
        self.build()

    def build(self) -> None:
        for w in self.frame.winfo_children():
            w.destroy()
        inner = W - 2 * PAD
        bar = tk.Frame(self.frame, bg=SURFACE, cursor="fleur")
        bar.pack(fill="x", pady=(0, px(6)))
        self.light_dot = tk.Canvas(bar, width=px(10), height=px(10), bg=SURFACE, highlightthickness=0, bd=0)
        self.light_dot.pack(side="left", padx=(px(2), px(6)))
        title = label(bar, "Lamp Control", 9.5, MUTED, "semibold", cursor="fleur")
        title.pack(side="left")
        IconButton(bar, "more", self._menu_btn, d=24, icon_size=9, fg=FAINT).pack(side="right")
        self.st_dot = tk.Canvas(bar, width=px(7), height=px(7), bg=SURFACE, highlightthickness=0, bd=0)
        self.st_dot.pack(side="right", padx=px(6))
        for w in (bar, title, self.light_dot):
            w.bind("<ButtonPress-1>", self._start_drag)
            w.bind("<B1-Motion>", self._do_drag)
            w.bind("<ButtonRelease-1>", self._end_drag)

        row = tk.Frame(self.frame, bg=SURFACE)
        row.pack(fill="x")
        half = (inner - 8) / 2
        RoundButton(row, "Off", lambda: self.app.power(False), half, 56, 16, fill=SURFACE2, icon="power",
                    icon_size=12, size=11).pack(side="left")
        RoundButton(row, "On", lambda: self.app.power(True), half, 56, 16, fill=ACCENT, fg=ON_ACCENT,
                    icon="bulb", icon_size=12, size=11).pack(side="right")

        modes = self.app.store.widget_modes()
        self.mode_btns = {}
        if modes:
            grid = tk.Frame(self.frame, bg=SURFACE)
            grid.pack(fill="x", pady=(px(8), 0))
            for i, m in enumerate(modes):
                b = RoundButton(grid, m["name"], lambda mid=m["id"]: self.app.apply_mode(mid), half, 40, 12,
                                fill=SURFACE2, dot=mode_color(m), anchor="w", size=9.5)
                b.grid(row=i // 2, column=i % 2, padx=(0 if i % 2 == 0 else px(8), 0), pady=(0, px(8)))
                self.mode_btns[m["id"]] = b
        else:
            hint = label(self.frame, "Add modes with the pin icon in the Modes tab", 8.5, FAINT,
                         wraplength=px(inner), justify="center", cursor="hand2")
            hint.pack(pady=(px(8), 0))
            hint.bind("<Button-1>", lambda e: self.app.show_main("modes"))
        self.refresh()
        if self.win.winfo_ismapped():
            self.win.update_idletasks()
            self._clamp()

    def refresh(self) -> None:
        a = self.app
        self.st_dot.delete("all")
        self.st_dot.create_image(px(3.5), px(3.5), image=ui.circle(px(7), STATUS.get(a.status[0], FAINT)))
        self.light_dot.delete("all")
        col = a.light_color() if a.on else SURFACE3
        self.light_dot.create_image(px(5), px(5), image=ui.circle(px(10), col))
        for mid, b in self.mode_btns.items():
            act = a.active_mode == mid
            b.set(outline=ACCENT if act else None)

    def show(self) -> None:
        self.win.update_idletasks()
        self._place()
        self.win.deiconify()
        if not self._styled:
            style_window(self.win, rounded=True, border=SURFACE3)
            self._styled = True
        self.win.lift()

    def hide(self) -> None:
        self.win.withdraw()

    def visible(self) -> bool:
        return bool(self.win.winfo_ismapped())

    def set_topmost(self, v: bool) -> None:
        self.win.attributes("-topmost", bool(v))

    def _place(self) -> None:
        pos = self.app.store.settings.get("widget_pos")
        if pos:
            self.win.geometry(f"+{int(pos[0])}+{int(pos[1])}")
            self.win.update_idletasks()
            self._clamp()
        else:
            self.reset_position()

    def reset_position(self) -> None:
        self.win.update_idletasks()
        l, t, r, b = work_area(self.win)
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        self.win.geometry(f"+{r - w - px(20)}+{b - h - px(20)}")
        self.app.store.settings["widget_pos"] = None

    def _clamp(self) -> None:
        l, t, r, b = virtual_screen(self.win)
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        x = max(l, min(self.win.winfo_x(), r - w))
        y = max(t, min(self.win.winfo_y(), b - h))
        if (x, y) != (self.win.winfo_x(), self.win.winfo_y()):
            self.win.geometry(f"+{x}+{y}")

    def _start_drag(self, e) -> None:
        self._drag = (e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y())

    def _do_drag(self, e) -> None:
        if self._drag:
            self.win.geometry(f"+{e.x_root - self._drag[0]}+{e.y_root - self._drag[1]}")

    def _end_drag(self, _e) -> None:
        if self._drag:
            self._drag = None
            self.app.store.settings["widget_pos"] = [self.win.winfo_x(), self.win.winfo_y()]
            self.app.save_soon()

    def _menu_btn(self) -> None:
        x = self.win.winfo_rootx() + self.win.winfo_width() - px(20)
        y = self.win.winfo_rooty() + px(28)
        self._popup(x, y)

    def _menu(self, e) -> None:
        self._popup(e.x_root, e.y_root)

    def _popup(self, x: int, y: int) -> None:
        a = self.app
        mn = ui.menu(self.win)
        mn.add_command(label="Open Lamp Control window", command=a.show_main)
        top = tk.BooleanVar(value=a.store.settings["widget_top"])
        mn.add_checkbutton(label="Always on top", variable=top, command=lambda: a.set_widget_top(top.get()))
        mn.add_command(label="Reset position", command=a.reset_widget_pos)
        mn.add_command(label="Hide widget", command=lambda: a.set_widget_visible(False))
        mn.add_separator()
        mn.add_command(label="Quit app", command=a.quit)
        self._menu_var = top
        mn.tk_popup(x, y)
