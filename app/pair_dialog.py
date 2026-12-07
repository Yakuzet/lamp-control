import tkinter as tk

from .editors import Dialog
from .main_window import CW, IW
from .ui_kit import (ACCENT, BG, ERR, FG, MUTED, OK, ON_ACCENT, SURFACE, SURFACE2, SURFACE3, Card,
                     RoundButton, label, px)
from . import ui_kit as ui


class PairDialog(Dialog):
    def __init__(self, app):
        super().__init__(app, "Pair bulb", height=560)
        self.running = False
        self._intro()
        self.show()

    def _clear(self) -> None:
        for f in (self.body, self.footer):
            for w in f.winfo_children():
                w.destroy()

    def _intro(self) -> None:
        self._clear()
        label(self.body, "Pair bulb", 15, FG, "semibold").pack(anchor="w")
        label(self.body, "We will connect the bulb to this PC. It takes 1-2 minutes; I will tell you "
                         "every step in large letters on screen, with a sound alert.", 10, MUTED,
              wraplength=px(CW), justify="left").pack(anchor="w", pady=(px(6), px(12)))
        c = Card(self.body)
        c.pack(fill="x")
        steps = ["Turn off Bluetooth on your phone.",
                 "Leave the bulb on at the wall switch; stay near the switch.",
                 "If needed, I will ask you to turn the bulb off and on 5 times (factory reset)."]
        for i, s in enumerate(steps, 1):
            row = tk.Frame(c.body, bg=SURFACE)
            row.pack(fill="x", pady=px(4))
            cv = tk.Canvas(row, width=px(24), height=px(24), bg=SURFACE, highlightthickness=0, bd=0)
            cv.create_image(0, 0, anchor="nw", image=ui.circle(px(24), SURFACE3))
            cv.create_text(px(12), px(12), text=str(i), fill=FG, font=ui.font(9, "semibold"))
            cv.pack(side="left", anchor="n")
            label(row, s, 10, FG, wraplength=px(IW - 40), justify="left").pack(side="left", padx=(px(10), 0))
        if self.app.ctl.node is not None:
            w = Card(self.body, fill=SURFACE, outline=ACCENT)
            w.pack(fill="x", pady=(px(10), 0))
            label(w.body, "Current pairing will be deleted", 10.5, ACCENT, "semibold").pack(anchor="w")
            label(w.body, "If the bulb is connected now, it resets itself; if not, you will be asked to "
                          "cut its power and turn it back on. Your modes and schedules are kept.", 9, MUTED, wraplength=px(IW),
                  justify="left").pack(anchor="w")
        RoundButton(self.footer, "Start", self._start, 120, 40, fill=ACCENT, fg=ON_ACCENT,
                    icon="play").pack(side="right")
        RoundButton(self.footer, "Cancel", self.close, 100, 40, fill=SURFACE2).pack(side="right", padx=(0, px(8)))

    def _start(self) -> None:
        self._clear()
        self.running = True
        self.step_lbl = label(self.body, "Starting...", 10, MUTED)
        self.step_lbl.pack(anchor="w")
        self.title_lbl = label(self.body, "Preparing", 15, FG, "semibold")
        self.title_lbl.pack(anchor="w", pady=(0, px(8)))
        self.bar = tk.Canvas(self.body, width=px(CW), height=px(6), bg=BG, highlightthickness=0, bd=0)
        self.bar.pack(pady=(0, px(12)))
        self._draw_bar(0, 5)

        self.order_card = Card(self.body, fill=ACCENT, radius=16)
        self.order_lbl = label(self.order_card.body, "", 20, ON_ACCENT, "semibold", bg=ACCENT)
        self.order_lbl.pack(side="left")
        self.count_lbl = label(self.order_card.body, "", 26, ON_ACCENT, "semibold", bg=ACCENT)
        self.count_lbl.pack(side="right")

        self.log_box = tk.Frame(self.body, bg=BG)
        self.log_box.pack(fill="x")
        self.lines: list[tk.Label] = []

        self.ask_box = tk.Frame(self.body, bg=BG)
        self.ask_box.pack(fill="x", side="bottom", pady=(px(8), 0))
        RoundButton(self.footer, "Cancel pairing", self._cancel, 190, 38, fill=SURFACE2,
                    fg=MUTED, size=9.5).pack(side="right")
        self.app.ctl.start_pairing()

    def _draw_bar(self, n: int, total: int) -> None:
        self.bar.delete("all")
        w = px(CW)
        gap = px(5)
        seg = (w - gap * (total - 1)) / total
        for i in range(total):
            x0 = int(i * (seg + gap))
            col = ACCENT if i < n else SURFACE2
            self.bar.create_image(x0, 0, anchor="nw", image=ui.rrect(int(seg), px(6), px(3), col, BG))

    def _log(self, text: str) -> None:
        for lb in self.lines:
            lb.configure(fg=MUTED, font=ui.font(9.5))
        lb = label(self.log_box, text, 10, FG, wraplength=px(CW), justify="left")
        lb.pack(anchor="w", pady=(px(3), 0))
        self.lines.append(lb)
        while len(self.lines) > 7:
            self.lines.pop(0).destroy()

    def handle(self, ev: dict) -> None:
        if not self.running or not self.win.winfo_exists():
            return
        if "step" in ev:
            self.step_lbl.configure(text=f"Step {ev['step']}/{ev['total']}")
            self.title_lbl.configure(text=ev["title"])
            self._draw_bar(ev["step"], ev["total"])
            self.order_card.pack_forget()
        if "info" in ev:
            self._log(ev["info"])
        if "order" in ev:
            self.order_lbl.configure(text=ev["order"])
            self.count_lbl.configure(text="")
            if not self.order_card.winfo_ismapped():
                self.order_card.pack(fill="x", pady=(0, px(10)), after=self.bar)
            self.win.bell()
            self.win.lift()
        if "count" in ev:
            self.count_lbl.configure(text="" if ev["count"] is None else str(ev["count"]))
        if "ask" in ev:
            self._ask(ev["ask"], ev["buttons"])
        if ev.get("done"):
            self._done(ev["ok"], ev["text"])

    def _ask(self, question: str, buttons: list[str]) -> None:
        for w in self.ask_box.winfo_children():
            w.destroy()
        c = Card(self.ask_box, fill=SURFACE)
        c.pack(fill="x")
        label(c.body, question, 11, FG, "semibold", wraplength=px(IW), justify="left").pack(anchor="w",
                                                                                         pady=(0, px(8)))
        self.win.bell()

        def answer(i):
            for w in self.ask_box.winfo_children():
                w.destroy()
            self.app.ctl.pair_answer(i)
        if len(buttons) == 2 and all(len(b) < 14 for b in buttons):
            row = tk.Frame(c.body, bg=SURFACE)
            row.pack(fill="x")
            half = (IW - 8) / 2
            RoundButton(row, buttons[0], lambda: answer(0), half, 38, fill=ACCENT, fg=ON_ACCENT).pack(side="left")
            RoundButton(row, buttons[1], lambda: answer(1), half, 38, fill=SURFACE2).pack(side="right")
        else:
            for i, b in enumerate(buttons):
                RoundButton(c.body, b, lambda i=i: answer(i), IW, 36, 10, fill=SURFACE2, anchor="w",
                            size=9, weight="normal").pack(pady=(0, px(6)))

    def _done(self, ok: bool, text: str) -> None:
        self.running = False
        for f in (self.ask_box, self.footer):
            for w in f.winfo_children():
                w.destroy()
        self.order_card.pack_forget()
        self.title_lbl.configure(text="Ready!" if ok else "Pairing failed",
                                 fg=OK if ok else ERR)
        self._log(text)
        if ok:
            self._draw_bar(5, 5)
            RoundButton(self.footer, "Finish", self.close, 120, 40, fill=ACCENT, fg=ON_ACCENT).pack(side="right")
        else:
            RoundButton(self.footer, "Try again", self._intro, 130, 40, fill=ACCENT,
                        fg=ON_ACCENT).pack(side="right")
            RoundButton(self.footer, "Close", self.close, 100, 40, fill=SURFACE2).pack(side="right",
                                                                                     padx=(0, px(8)))

    def _cancel(self) -> None:
        self.app.ctl.cancel_pairing()

    def close(self) -> None:
        if self.running:
            self.app.ctl.cancel_pairing()
            self.running = False
        self.app.pair_dialog = None
        super().close()
