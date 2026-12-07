import asyncio
import json
import os
import queue
import tempfile
import threading
from typing import Awaitable, Callable

from mesh.config import MeshConfig
from mesh.models import CTL, CTL_TEMP, FULL, HSL, LIGHTNESS, ONOFF, Light, node_reset
from mesh.session import Session, open_session
from mesh.setup import STEPS, SetupError, pair

from .effects import BY_KEY

SEND_GAP = 0.07


class _Fx:
    def __init__(self, ctl: "LampController"):
        self.c = ctl

    @property
    def temp_range(self) -> tuple[int, int]:
        return self.c.temp_range

    @property
    def brightness(self) -> float:
        return self.c.state["bri"]

    async def _do(self, fn: Callable[[Light], Awaitable[None]]) -> None:
        while True:
            if not self.c._connected.is_set():
                self.c._demand.set()
                await self.c._connected.wait()
            self.c._touch()
            light = self.c.light
            try:
                await fn(light)
                return
            except (ConnectionError, OSError, AttributeError) as err:
                self.c.log(f"Effect: connection problem ({err}), waiting...")
                await asyncio.sleep(0.5)

    async def white(self, bri, kelvin, t=0):
        await self._do(lambda lt: lt.ctl_fast(bri, kelvin, t))

    async def color(self, hue, sat, bri, t=0):
        await self._do(lambda lt: lt.hsl_fast(hue, sat, self.c.hsl_lightness(bri), t))

    async def dim(self, bri, t=0):
        await self._do(lambda lt: lt.lightness_fast(bri, t))

    async def power(self, on, t=0):
        await self._do(lambda lt: lt.onoff_fast(on, t))

    async def sleep(self, seconds):
        await asyncio.sleep(max(0.0, seconds))

    def status(self, text):
        self.c.emit("effect_status", text)


class _PairUI:
    def __init__(self, ctl: "LampController"):
        self.c = ctl

    def _emit(self, **kw) -> None:
        self.c.emit("pair", kw)

    def step(self, n: int, title: str) -> None:
        self._emit(step=n, total=STEPS, title=title)

    def info(self, text: str) -> None:
        self.c.log(text)
        self._emit(info=text)

    def order(self, text: str) -> None:
        self._emit(order=text)

    async def countdown(self, seconds: float) -> None:
        whole = int(seconds)
        for left in range(whole, 0, -1):
            self._emit(count=left)
            await asyncio.sleep(1)
        if seconds - whole > 0:
            await asyncio.sleep(seconds - whole)
        self._emit(count=None)

    async def _ask(self, question: str, buttons: list[str]) -> int:
        fut = self.c.loop.create_future()
        self.c._pair_future = fut
        self._emit(ask=question, buttons=buttons)
        try:
            return await fut
        finally:
            self.c._pair_future = None

    async def confirm(self, question: str, yes: str = "Yes", no: str = "No") -> bool:
        return await self._ask(question, [yes, no]) == 0

    async def choose(self, question: str, options: list[str]) -> int | None:
        i = await self._ask(question, options + ["None of these"])
        return i if i < len(options) else None


class LampController:
    def __init__(self, cfg_path: str, settings: dict):
        self.settings = settings
        self.events: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self.cfg = MeshConfig(cfg_path)
        self.node = self._find_node()
        self.loop = asyncio.new_event_loop()
        self.sess: Session | None = None
        self.light: Light | None = None
        self.temp_range = (2700, 6500)
        self.state = {"on": True, "bri": 80.0, "temp": 2700, "hue": 0.0, "sat": 100.0}
        self._thread = threading.Thread(target=self._run, name="mesh", daemon=True)
        self._pending: dict[str, Callable[[Light], Awaitable[None]]] = {}
        self._effect_task: asyncio.Task | None = None
        self.effect_key: str | None = None
        self._conn_task: asyncio.Task | None = None
        self._pair_task: asyncio.Task | None = None
        self._pair_future: asyncio.Future | None = None
        self._ranges: tuple | None = None
        self._last_use = 0.0

    def start(self) -> None:
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self._connected = asyncio.Event()
        self._wake = asyncio.Event()
        self._reconnect = asyncio.Event()
        self._demand = asyncio.Event()
        self._demand.set()
        self.loop.create_task(self._sender())
        self._start_conn()
        self.loop.run_forever()

    def emit(self, kind: str, data: object = None) -> None:
        self.events.put((kind, data))

    def log(self, text: str) -> None:
        self.emit("log", text.strip())

    def _call(self, fn, *args) -> None:
        self.loop.call_soon_threadsafe(fn, *args)

    def hsl_lightness(self, bri: float) -> float:
        mode = self.settings.get("hsl_scale", "auto")
        if mode == "auto":
            mode = "full" if (self.light is None or self.light.native_units) else "standard"
        return bri * (1.0 if mode == "full" else 0.5)

    def _start_conn(self, sess: Session | None = None) -> None:
        self._conn_task = self.loop.create_task(self._conn_loop(sess))

    async def _stop_conn(self) -> None:
        t, self._conn_task = self._conn_task, None
        if t and not t.done():
            t.cancel()
            try:
                await t
            except BaseException:
                pass

    async def _conn_loop(self, first: Session | None = None) -> None:
        try:
            await self._conn_loop_body(first)
        finally:
            self._connected.clear()
            sess, self.sess, self.light = self.sess, None, None
            if sess is not None:
                try:
                    await sess.close()
                except Exception:
                    pass

    def _touch(self) -> None:
        self._last_use = self.loop.time()

    def _busy(self) -> bool:
        return bool(self._pending) or bool(self._effect_task and not self._effect_task.done())

    async def _idle_watch(self) -> None:
        while True:
            limit = float(self.settings.get("idle_release", 60) or 0)
            if self._busy():
                self._touch()
            if limit > 0:
                left = self._last_use + limit - self.loop.time()
                if left <= 0:
                    return
                await asyncio.sleep(min(left, 5.0))
            else:
                await asyncio.sleep(5.0)

    def _apply_ranges(self, light: Light) -> None:
        if self._ranges is None:
            if light.light_range != (1, FULL) or light.hue_range != (0, FULL) or light.temp_range != (2700, 6500):
                self._ranges = (light.light_range, light.hue_range, light.sat_range, light.temp_range)
        else:
            light.light_range, light.hue_range, light.sat_range, light.temp_range = self._ranges

    async def _conn_loop_body(self, first: Session | None) -> None:
        while True:
            if self.node is None:
                self.emit("status", ("nonode", "No bulb paired yet."))
                return
            if not self.node.configured:
                self.emit("status", ("nonode", "Bulb is paired but not configured. Pair it again."))
                return
            if first is not None:
                sess, first = first, None
            else:
                if not self._demand.is_set():
                    self.emit("status", ("idle", "Ready. Connects when you send a command."))
                    await self._demand.wait()
                self.emit("status", ("connecting", "Searching for bulb..."))
                try:
                    sess = await open_session(self.cfg, self.node, verbose=self.settings.get("verbose", False),
                                              scan_s=15, attempts=1, log=self.log,
                                              read_ranges=self._ranges is None)
                except Exception as err:
                    self.log(f"Could not connect: {err}")
                    if self._busy():
                        self.emit("status", ("disconnected", "Bulb not found; another device (phone) may be "
                                                             "connected. Retrying..."))
                        await self._wait_reconnect(3)
                    else:
                        self._demand.clear()
                    continue
            self._apply_ranges(sess.light)
            self.sess, self.light = sess, sess.light
            self.emit("status", ("connected", f"Connected: {self.node.mac}"))
            if not self._pending:
                await self._read_state()
            self._demand.clear()
            self._touch()
            self._connected.set()
            self._reconnect.clear()
            disc = asyncio.ensure_future(sess.conn.disconnected.wait())
            rec = asyncio.ensure_future(self._reconnect.wait())
            idle = asyncio.ensure_future(self._idle_watch())
            try:
                done, _ = await asyncio.wait({disc, rec, idle}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for f in (disc, rec, idle):
                    f.cancel()
            self._connected.clear()
            await sess.close()
            self.sess = self.light = None
            if idle in done:
                self.log("Idle: connection released (phone can connect).")
                continue
            if rec in done or self._busy():
                self._demand.set()
                self.emit("status", ("disconnected", "Disconnected, reconnecting..."))
            await asyncio.sleep(1)

    async def _wait_reconnect(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._reconnect.wait(), seconds)
        except asyncio.TimeoutError:
            pass
        self._reconnect.clear()

    async def _read_state(self) -> None:
        lt = self.light
        st: dict = {}
        self.log(f"Bulb value ranges: {lt.describe_ranges()}")
        st["temp_range"] = lt.temp_range
        steps = [("on", lt.get_onoff)]
        if lt.has(CTL):
            steps.append(("ctl", lt.get_ctl))
        if lt.has(HSL):
            steps.append(("hsl", lt.get_hsl))
        for key, fn in steps:
            try:
                st[key] = await fn()
            except Exception as err:
                self.log(f"Could not read state ({key}): {err}")
        if "temp_range" in st:
            self.temp_range = st["temp_range"]
        if "on" in st:
            self.state["on"] = st["on"]
        if "ctl" in st:
            bri, k = st["ctl"]
            self.state["bri"] = bri
            if k:
                self.state["temp"] = lt.clamp_temp(k)
        if "hsl" in st:
            self.state["hue"], self.state["sat"], _ = st["hsl"]
        self.log(f"Bulb state: {'on' if self.state['on'] else 'off'}, brightness {self.state['bri']:.0f}%, "
                 f"{self.state['temp']} K, temperature range {self.temp_range[0]}-{self.temp_range[1]} K")
        self.emit("state", dict(self.state, temp_range=self.temp_range))

    def reconnect(self) -> None:
        def go():
            if self._pair_task and not self._pair_task.done():
                return
            self._demand.set()
            if self._conn_task is None or self._conn_task.done():
                self._start_conn()
            elif self._connected.is_set():
                self._reconnect.set()
        self._call(go)

    @property
    def pairing(self) -> bool:
        return self._pair_task is not None and not self._pair_task.done()

    def start_pairing(self) -> None:
        def go():
            if self.pairing:
                return
            self._stop_effect_now()
            self._pending.clear()
            self._pair_task = self.loop.create_task(self._pair())
        self._call(go)

    def pair_answer(self, index: int) -> None:
        def go():
            fut = self._pair_future
            if fut is not None and not fut.done():
                fut.set_result(index)
        self._call(go)

    def cancel_pairing(self) -> None:
        def go():
            if self.pairing:
                self._pair_task.cancel()
        self._call(go)

    async def _pair(self) -> None:
        ui = _PairUI(self)
        self._ranges = None
        self._demand.set()
        self.emit("pair", {"started": True})
        sess = None
        try:
            old = self.node
            if old is not None and self.sess is not None and self._connected.is_set():
                ui.info("Removing bulb from its current pairing (no manual reset needed)...")
                try:
                    await node_reset(self.sess.stack, old)
                    ui.info("Bulb reset itself.")
                except Exception as err:
                    ui.info(f"Bulb did not respond ({err}); we will reset it manually if needed.")
            await self._stop_conn()
            self.emit("status", ("pairing", "Pairing..."))
            mac = (old.mac if old else self.cfg.target_mac).upper()
            if old is not None:
                self.cfg.remove_node(old)
                self.node = None
            sess = await pair(self.cfg, mac, ui, self.settings.get("verbose", False), log=self.log)
            self.node = sess.node
            self.emit("pair", {"done": True, "ok": True, "text": "Bulb paired and ready."})
        except asyncio.CancelledError:
            self.emit("pair", {"done": True, "ok": False, "text": "Pairing canceled."})
        except SetupError as err:
            self.emit("pair", {"done": True, "ok": False, "text": str(err)})
        except Exception as err:
            self.emit("pair", {"done": True, "ok": False, "text": f"Error: {err}"})
        finally:
            self._pair_future = None
            if self.node is None:
                self.node = self._find_node()
            self._start_conn(sess)

    def _find_node(self):
        mac = self.cfg.target_mac.upper()
        return next((n for n in self.cfg.nodes if n.mac.upper() == mac),
                    self.cfg.nodes[0] if self.cfg.nodes else None)

    def forget_bulb(self) -> None:
        async def go():
            node = self.node
            if node is None:
                return
            self._stop_effect_now()
            if self.sess is not None and self._connected.is_set():
                try:
                    await node_reset(self.sess.stack, node)
                    self.log("Bulb removed from the network and reset to factory settings.")
                except Exception as err:
                    self.log(f"Bulb did not respond ({err}); only the record was deleted.")
            await self._stop_conn()
            self.cfg.remove_node(node)
            self.node = None
            self._ranges = None
            self.emit("status", ("nonode", "No bulb paired yet."))
        self._call(lambda: self.loop.create_task(go()))

    def export_phone(self, path: str, extra: dict) -> None:
        def go():
            try:
                node = self.node
                if node is None or not node.configured:
                    raise RuntimeError("Pair the bulb first.")
                cfg = self.cfg

                def el(model: int) -> int:
                    e = node.element_with(model)
                    return e.address if e else 0
                addr = cfg.allocate_address(1)
                cfg.save()
                data = {
                    "type": "lamba-phone", "v": 1,
                    "_warning": "This file contains the bulb keys. Delete it after importing it on the phone.",
                    "netKey": cfg.net_key.hex(), "netKeyIndex": cfg.net_key_index,
                    "appKey": cfg.app_key.hex(), "appKeyIndex": cfg.app_key_index,
                    "ivIndex": cfg.iv_index, "address": addr,
                    "node": {"name": node.name, "mac": node.mac, "unicast": node.unicast,
                             "elements": {"onoff": el(ONOFF), "lightness": el(LIGHTNESS), "ctl": el(CTL),
                                          "ctlTemp": el(CTL_TEMP), "hsl": el(HSL)}},
                }
                if self._ranges:
                    lr, hr, sr, tr = self._ranges
                    data["ranges"] = {"lightness": list(lr), "hue": list(hr), "sat": list(sr), "temp": list(tr)}
                data.update(extra)
                folder = os.path.dirname(os.path.abspath(path))
                fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=1)
                os.replace(tmp, path)
                self.log(f"Phone file created (phone address 0x{addr:04x}).")
                self.emit("export", {"ok": True, "path": path, "address": addr})
            except Exception as err:
                self.emit("export", {"ok": False, "text": str(err)})
        self._call(go)

    def _queue(self, key: str, fn: Callable[[Light], Awaitable[None]]) -> None:
        self._pending.pop(key, None)
        self._pending[key] = fn
        self._demand.set()
        self._touch()
        self._wake.set()

    async def _sender(self) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()
            while self._pending:
                if not self._connected.is_set():
                    self._demand.set()
                    await self._connected.wait()
                key = next(iter(self._pending))
                fn = self._pending.pop(key)
                try:
                    await fn(self.light)
                    self._touch()
                except Exception as err:
                    self.log(f"Could not send command: {err}")
                await asyncio.sleep(SEND_GAP)

    def _tr(self) -> float:
        return float(self.settings.get("transition", 0.3))

    def set_power(self, on: bool) -> None:
        def go():
            self._stop_effect_now()
            self.state["on"] = on
            self._queue("power", lambda lt: lt.onoff_fast(on, self._tr()))
        self._call(go)

    def set_white(self, bri: float, kelvin: float) -> None:
        def go():
            self._stop_effect_now()
            self.state.update(on=True, bri=bri, temp=int(kelvin))
            self._queue("light", lambda lt: lt.ctl_fast(bri, kelvin, self._tr()))
        self._call(go)

    def set_color(self, hue: float, sat: float, bri: float) -> None:
        def go():
            self._stop_effect_now()
            self.state.update(on=True, bri=bri, hue=hue, sat=sat)
            light = self.hsl_lightness(bri)
            self._queue("light", lambda lt: lt.hsl_fast(hue, sat, light, self._tr()))
        self._call(go)

    def start_effect(self, key: str, params: dict) -> None:
        def go():
            self._stop_effect_now()
            self._pending.clear()
            eff = BY_KEY[key]
            self.effect_key = key
            self._effect_task = self.loop.create_task(self._run_effect(eff, params))
        self._call(go)

    def stop_effect(self) -> None:
        self._call(self._stop_effect_now)

    def _stop_effect_now(self) -> None:
        if self._effect_task and not self._effect_task.done():
            self._effect_task.cancel()
        self._effect_task = None
        if self.effect_key:
            self.emit("effect_stopped", self.effect_key)
        self.effect_key = None

    async def _run_effect(self, eff, params: dict) -> None:
        self.emit("effect_started", eff.key)
        self.log(f"Effect started: {eff.name}")
        try:
            await eff.run(_Fx(self), params)
            self.emit("effect_status", f"{eff.name} finished.")
        except asyncio.CancelledError:
            self.log(f"Effect stopped: {eff.name}")
            raise
        except Exception as err:
            self.log(f"Effect error ({eff.name}): {err}")
            self.emit("effect_status", f"Error: {err}")
        finally:
            if self.effect_key == eff.key and self._effect_task is asyncio.current_task():
                self.effect_key = None
                self._effect_task = None
                self.emit("effect_stopped", eff.key)

    def shutdown(self, timeout: float = 4.0) -> None:
        async def _close():
            self._stop_effect_now()
            if self.pairing:
                self._pair_task.cancel()
            await self._stop_conn()
            self.cfg.save()
        if self._thread.is_alive():
            try:
                asyncio.run_coroutine_threadsafe(_close(), self.loop).result(timeout)
            except Exception:
                pass
            self.loop.call_soon_threadsafe(self.loop.stop)
