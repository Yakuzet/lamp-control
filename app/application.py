import logging
import queue
import tkinter as tk
from datetime import datetime

from PIL import ImageTk

from . import system
from . import ui_kit as ui
from .colorutil import hs_to_hex, kelvin_to_hex
from .controller import LampController
from .scheduler import due
from .store import COLOR, EFFECT, WHITE, Store, effect_params, mode_color

log = logging.getLogger("lamp_control")

POLL_MS = 80
TICK_MS = 10_000


class App:
    def __init__(self, root: tk.Tk, store: Store, ctl: LampController, start_hidden: bool = False):
        self.root, self.store, self.ctl = root, store, ctl
        ui.init(root)
        self.icon_photo = ImageTk.PhotoImage(ui.app_icon(64))
        root.iconphoto(True, self.icon_photo)
        root.report_callback_exception = self._tk_error

        self.status = ("connecting", "Starting...")
        self.on = True
        self.active_mode: str | None = None
        self.kind = store.settings.get("kind", WHITE)
        self.temp_range = tuple(ctl.temp_range)
        self.pair_dialog = None
        self._calls: "queue.Queue" = queue.Queue()
        self._save_job = None
        self._refresh_job = None
        self._last_tick = datetime.now()

        from .main_window import MainWindow
        from .tray import Tray
        from .widget import DesktopWidget
        self.main = MainWindow(self, root)
        self.widget = DesktopWidget(self, root)
        self.tray = Tray(self)
        self.tray.start()
        if store.settings.get("widget"):
            self.widget.show()
        if not start_hidden or not self.tray.available:
            self.show_main()
        root.after(POLL_MS, self._poll)
        root.after(TICK_MS, self._tick)

    def call_soon(self, fn) -> None:
        self._calls.put(fn)

    def _tk_error(self, exc, val, tb) -> None:
        log.error("UI error", exc_info=(exc, val, tb))

    def save_soon(self) -> None:
        if self._save_job:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(800, self._save)

    def _save(self) -> None:
        self._save_job = None
        try:
            self.store.save()
        except OSError as err:
            log.error("Could not save settings: %s", err)

    def refresh_soon(self) -> None:
        if not self._refresh_job:
            self._refresh_job = self.root.after(30, self._refresh)

    def _refresh(self) -> None:
        self._refresh_job = None
        self.main.refresh_header()
        self.widget.refresh()

    def _poll(self) -> None:
        try:
            while True:
                fn = self._calls.get_nowait()
                try:
                    fn()
                except Exception:
                    log.exception("Command error")
        except queue.Empty:
            pass
        try:
            while True:
                kind, data = self.ctl.events.get_nowait()
                handler = getattr(self, f"_on_{kind}", None)
                if handler:
                    handler(data)
        except queue.Empty:
            pass
        visible = self.main.win.winfo_ismapped() or self.widget.visible() or self.pair_dialog
        self.root.after(POLL_MS if visible else 250, self._poll)

    def _on_log(self, text) -> None:
        log.info(text)

    def _on_status(self, data) -> None:
        self.status = tuple(data)
        self.tray.set_title(f"Lamp Control - {data[1]}")
        self.refresh_soon()

    def _on_state(self, st: dict) -> None:
        s = self.store.settings
        self.on = bool(st.get("on", True))
        if self.on:
            if st.get("bri", 0) >= 1:
                s["white"]["bri"] = s["color"]["bri"] = round(st["bri"])
            s["white"]["temp"] = int(st.get("temp", s["white"]["temp"]))
            s["color"]["hue"] = round(st.get("hue", s["color"]["hue"]), 1)
            s["color"]["sat"] = round(st.get("sat", s["color"]["sat"]), 1)
        tr = tuple(st.get("temp_range", self.temp_range))
        if tr != self.temp_range:
            self.temp_range = tr
            self.main.set_temp_range(*tr)
        self.main.refresh_state()
        self.refresh_soon()

    def _on_effect_started(self, key) -> None:
        self.refresh_soon()

    def _on_effect_stopped(self, key) -> None:
        if self.active_mode and self.ctl.effect_key is None:
            m = self.store.mode(self.active_mode)
            if m and m["kind"] == EFFECT and m.get("effect") == key:
                self.active_mode = None
        self.refresh_soon()

    def _on_effect_status(self, text) -> None:
        log.info("Effect: %s", text)

    def _on_export(self, ev: dict) -> None:
        from .editors import ask
        if ev.get("ok"):
            ask(self, "Phone file ready",
                f"Saved: {ev['path']}\n\n"
                "1. Send the file to your phone (USB cable, Nearby Share / Quick Share or Bluetooth).\n"
                "2. On the phone, open the Lamp Control app, tap 'Import from file' and pick the file.\n\n"
                "The file contains the bulb keys: do not share it by email or message. After importing, "
                "delete it from both the computer and the phone.", "OK", no=None)
        else:
            ask(self, "Could not create file", ev.get("text", ""), "OK", no=None)

    def _on_pair(self, ev: dict) -> None:
        if self.pair_dialog is not None:
            self.pair_dialog.handle(ev)
        if ev.get("done"):
            self.refresh_soon()

    def power(self, on: bool) -> None:
        self.ctl.set_power(on)
        self.on = on
        if not on:
            self.active_mode = None
        self.refresh_soon()

    def set_white(self, bri: float, kelvin: float) -> None:
        self.ctl.set_white(bri, kelvin)
        self.store.settings["white"] = {"bri": round(bri), "temp": int(kelvin)}
        self._lit(WHITE)

    def set_color(self, hue: float, sat: float, bri: float) -> None:
        self.ctl.set_color(hue, sat, bri)
        self.store.settings["color"] = {"hue": round(hue, 1), "sat": round(sat, 1), "bri": round(bri)}
        self._lit(COLOR)

    def _lit(self, kind: str, mode_id: str | None = None) -> None:
        self.on = True
        self.kind = kind
        self.store.settings["kind"] = kind
        self.active_mode = mode_id
        self.save_soon()
        self.refresh_soon()

    def _apply(self, m: dict) -> None:
        s = self.store.settings
        if m["kind"] == WHITE:
            self.ctl.set_white(m["bri"], m["temp"])
            s["white"] = {"bri": round(m["bri"]), "temp": int(m["temp"])}
        elif m["kind"] == COLOR:
            self.ctl.set_color(m["hue"], m["sat"], m["bri"])
            s["color"] = {"hue": m["hue"], "sat": m["sat"], "bri": round(m["bri"])}
        else:
            self.ctl.start_effect(m["effect"], effect_params(m))
        self.main.refresh_state()

    def apply_mode(self, mode_id: str) -> None:
        m = self.store.mode(mode_id)
        if m is None:
            return
        self._apply(m)
        self._lit(m["kind"] if m["kind"] != EFFECT else self.kind, mode_id)
        log.info("Mode applied: %s", m["name"])

    def preview_mode(self, m: dict) -> None:
        self._apply(m)
        self._lit(m["kind"] if m["kind"] != EFFECT else self.kind, None)

    def light_color(self) -> str:
        if self.active_mode:
            m = self.store.mode(self.active_mode)
            if m:
                return mode_color(m)
        s = self.store.settings
        if self.kind == COLOR:
            return hs_to_hex(s["color"]["hue"], s["color"]["sat"])
        return kelvin_to_hex(s["white"]["temp"])

    def light_bri(self) -> float:
        s = self.store.settings
        return s["color"]["bri"] if self.kind == COLOR else s["white"]["bri"]

    def open_mode_editor(self, mode: dict | None = None, prefill: str | None = None) -> None:
        from .editors import ModeEditor
        self.show_main()
        ModeEditor(self, mode, prefill)

    def save_mode(self, m: dict) -> None:
        self.store.upsert_mode(m)
        self.modes_changed()

    def delete_mode(self, mode_id: str) -> None:
        from .editors import ask
        m = self.store.mode(mode_id)
        if m is None:
            return
        if not ask(self, "Delete mode?", f"Mode '{m['name']}' will be deleted.", "Delete", danger=True):
            return
        self.store.delete_mode(mode_id)
        if self.active_mode == mode_id:
            self.active_mode = None
        self.modes_changed()
        self.main.refresh_schedules()

    def move_mode(self, mode_id: str, delta: int) -> None:
        self.store.move_mode(mode_id, delta)
        self.modes_changed()

    def modes_changed(self) -> None:
        self.main.refresh_modes()
        self.widget.build()
        self.tray.refresh()

    def open_schedule_editor(self, sch: dict | None = None) -> None:
        from .editors import ScheduleEditor
        self.show_main()
        ScheduleEditor(self, sch)

    def save_schedule(self, s: dict) -> None:
        self.store.upsert_schedule(s)
        self.main.refresh_schedules()

    def delete_schedule(self, sch_id: str) -> None:
        self.store.delete_schedule(sch_id)
        self.main.refresh_schedules()

    def _tick(self) -> None:
        now = datetime.now()
        try:
            for s in due(self.store.schedules, self._last_tick, now):
                self.run_action(s["action"], f"schedule {s['time']}")
        finally:
            self._last_tick = now
            self.root.after(TICK_MS, self._tick)

    def run_action(self, action: str, why: str = "") -> None:
        log.info("Action (%s): %s", why, action)
        if action == "on":
            self.power(True)
        elif action == "off":
            self.power(False)
        elif action.startswith("mode:"):
            self.apply_mode(action[5:])

    def open_pairing(self) -> None:
        from .pair_dialog import PairDialog
        self.show_main()
        if self.pair_dialog is not None and self.pair_dialog.win.winfo_exists():
            self.pair_dialog.win.lift()
            return
        self.pair_dialog = PairDialog(self)

    def export_phone(self) -> None:
        import os
        from tkinter import filedialog
        if self.ctl.node is None:
            from .editors import ask
            ask(self, "Pair first", "To export to the phone, first pair the bulb with this computer.", "OK", no=None)
            return
        downloads = os.path.join(os.path.expanduser("~"), "Downloads")
        path = filedialog.asksaveasfilename(
            parent=self.main.win, title="Save phone file", initialfile="lamp-control-phone.lamp",
            initialdir=downloads if os.path.isdir(downloads) else None, defaultextension=".lamp",
            filetypes=[("Lamp Control phone file", "*.lamp")])
        if not path:
            return
        modes = [{k: m[k] for k in ("name", "kind", "temp", "hue", "sat", "bri", "widget")}
                 for m in self.store.modes if m["kind"] in (WHITE, COLOR)]
        self.ctl.export_phone(path, {"modes": modes, "transition": self.store.settings.get("transition", 0.4)})

    def forget_bulb(self) -> None:
        from .editors import ask
        if self.ctl.node is None:
            return
        if ask(self, "Remove bulb?", "The bulb is removed from this computer and reset to factory settings. "
               "You will need to pair it again to use it.", "Remove", danger=True):
            self.ctl.forget_bulb()

    def show_main(self, page: str | None = None) -> None:
        self.main.show()
        if page:
            self.main.set_page(page)

    def close_main(self) -> None:
        if self.store.settings.get("close_to_tray") and self.tray.available:
            self.main.hide()
            self.save_soon()
            if not self.store.settings.get("tray_hint_shown"):
                self.store.settings["tray_hint_shown"] = True
                self.tray.notify("Lamp Control keeps running in the background. Click the icon to open it.")
        else:
            self.quit()

    def set_widget_visible(self, v: bool) -> None:
        self.store.settings["widget"] = bool(v)
        self.widget.show() if v else self.widget.hide()
        self.main.refresh_settings()
        self.tray.refresh()
        self.save_soon()

    def toggle_widget(self) -> None:
        self.set_widget_visible(not self.store.settings.get("widget"))

    def set_widget_top(self, v: bool) -> None:
        self.store.settings["widget_top"] = bool(v)
        self.widget.set_topmost(v)
        self.main.refresh_settings()
        self.save_soon()

    def reset_widget_pos(self) -> None:
        self.widget.reset_position()
        self.save_soon()

    def autostart_enabled(self) -> bool:
        return system.autostart_enabled()

    def set_autostart(self, v: bool) -> None:
        try:
            system.set_autostart(v)
        except OSError as err:
            log.error("Could not set start with Windows: %s", err)
        self.main.refresh_settings()

    def set_close_to_tray(self, v: bool) -> None:
        self.store.settings["close_to_tray"] = bool(v)
        self.save_soon()

    def handle_command(self, msg: str) -> None:
        msg = msg.strip()
        if msg == "show":
            self.show_main()
        elif msg in ("on", "off"):
            self.power(msg == "on")
        elif msg.startswith("mode:"):
            name = msg[5:].strip().lower()
            m = next((m for m in self.store.modes if m["name"].lower() == name or m["id"] == name), None)
            if m:
                self.apply_mode(m["id"])
        elif msg == "widget":
            self.toggle_widget()

    def quit(self) -> None:
        if self.main.win.winfo_ismapped():
            self.store.settings["geometry"] = self.main.win.geometry()
        self._save()
        self.tray.stop()
        self.ctl.shutdown()
        self.root.quit()
