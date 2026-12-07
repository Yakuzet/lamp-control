import random

from .config import Element, MeshConfig, Node
from .network import AccessMessage, MeshStack, encode_opcode

MODEL_NAMES = {
    0x0000: "Configuration Server", 0x0001: "Configuration Client", 0x0002: "Health Server",
    0x1000: "Generic OnOff Server", 0x1002: "Generic Level Server",
    0x1004: "Generic Default Transition Time Server", 0x1006: "Generic Power OnOff Server",
    0x1007: "Generic Power OnOff Setup Server", 0x1300: "Light Lightness Server",
    0x1301: "Light Lightness Setup Server", 0x1303: "Light CTL Server",
    0x1304: "Light CTL Setup Server", 0x1306: "Light CTL Temperature Server",
    0x1307: "Light HSL Server", 0x1308: "Light HSL Setup Server",
    0x130A: "Light HSL Hue Server", 0x130B: "Light HSL Saturation Server",
    0x1203: "Scene Server", 0x1204: "Scene Setup Server",
    0x120F: "Light LC Server", 0x1310: "Light LC Setup Server",
}
ONOFF, LIGHTNESS, CTL, CTL_TEMP, HSL = 0x1000, 0x1300, 0x1303, 0x1306, 0x1307

STATUS = {0: "Success", 1: "Invalid address", 2: "Invalid model", 3: "Invalid AppKey index",
          4: "Invalid NetKey index", 5: "Insufficient resources", 6: "Key index already stored",
          7: "Invalid publish parameters", 8: "Not a subscribe model", 9: "Storage failure",
          0xA: "Feature not supported"}


def model_name(m: int) -> str:
    return MODEL_NAMES.get(m, f"0x{m:04x}")


async def get_composition(stack: MeshStack, node: Node) -> None:
    msg = await stack.request(node.unicast, 0x8008, b"\x00", expect=0x02,
                              devkey=node.device_key, timeout=6)
    p = msg.params
    node.cid = int.from_bytes(p[1:3], "little")
    node.pid = int.from_bytes(p[3:5], "little")
    node.vid = int.from_bytes(p[5:7], "little")
    i, idx = 11, 0
    node.elements = []
    while i + 4 <= len(p):
        ns, nv = p[i + 2], p[i + 3]
        i += 4
        sig = [int.from_bytes(p[i + 2 * k:i + 2 * k + 2], "little") for k in range(ns)]
        i += 2 * ns
        ven = []
        for k in range(nv):
            cid = int.from_bytes(p[i + 4 * k:i + 4 * k + 2], "little")
            mid = int.from_bytes(p[i + 4 * k + 2:i + 4 * k + 4], "little")
            ven.append((cid << 16) | mid)
        i += 4 * nv
        node.elements.append(Element(idx, node.unicast + idx, sig, ven))
        idx += 1
    if idx:
        node.num_elements = idx


async def add_appkey(stack: MeshStack, cfg: MeshConfig, node: Node) -> int:
    idx = (cfg.net_key_index & 0xFFF) | ((cfg.app_key_index & 0xFFF) << 12)
    msg = await stack.request(node.unicast, 0x00, idx.to_bytes(3, "little") + cfg.app_key,
                              expect=0x8003, devkey=node.device_key, timeout=6)
    return msg.params[0]


async def bind_model(stack: MeshStack, cfg: MeshConfig, node: Node, el: Element, model: int) -> int:
    params = el.address.to_bytes(2, "little") + cfg.app_key_index.to_bytes(2, "little") \
        + model.to_bytes(2, "little")
    msg = await stack.request(
        node.unicast, 0x803D, params, expect=0x803E, devkey=node.device_key,
        match=lambda m: m.src == node.unicast and m.params[1:3] == el.address.to_bytes(2, "little")
        and m.params[5:7] == model.to_bytes(2, "little"))
    return msg.params[0]


async def node_reset(stack: MeshStack, node: Node) -> None:
    await stack.request(node.unicast, 0x8049, b"", expect=0x804A, devkey=node.device_key)


def encode_transition(seconds: float | None) -> int:
    if not seconds or seconds < 0.05:
        return 0
    for res, unit in ((0, 0.1), (1, 1.0), (2, 10.0), (3, 600.0)):
        steps = round(seconds / unit)
        if steps <= 62:
            return (res << 6) | max(1, steps)
    return (3 << 6) | 62


def _status_value(params: bytes, offset: int, size: int) -> int:
    half = len(params) // 2
    if len(params) % 2 == 1 and half >= offset + size:
        return int.from_bytes(params[half + offset:half + offset + size], "little")
    return int.from_bytes(params[offset:offset + size], "little")


FULL = 0xFFFF


def _u16le(b: bytes) -> int:
    return int.from_bytes(b, "little")


class Light:
    def __init__(self, stack: MeshStack, node: Node):
        self.stack = stack
        self.node = node
        self._tid = random.randint(0, 255)
        self.temp_range = (2700, 6500)
        self.light_range = (1, FULL)
        self.hue_range = (0, FULL)
        self.sat_range = (0, FULL)

    def tid(self) -> int:
        self._tid = (self._tid + 1) & 0xFF
        return self._tid

    def _el(self, model: int) -> Element:
        el = self.node.element_with(model)
        if el is None:
            raise RuntimeError(f"The bulb has no {model_name(model)}.")
        return el

    def has(self, model: int) -> bool:
        return self.node.element_with(model) is not None

    def clamp_temp(self, kelvin: float) -> int:
        lo, hi = self.temp_range
        return int(max(lo, min(hi, kelvin)))

    @property
    def native_units(self) -> bool:
        return self.light_range[1] < FULL or self.hue_range[1] < FULL

    def l_raw(self, pct: float) -> int:
        pct = max(0.0, min(100.0, pct))
        if pct <= 0:
            return 0
        lo, hi = self.light_range
        return max(lo, min(hi, round(pct / 100 * hi)))

    def l_pct(self, raw: int) -> float:
        return max(0.0, min(100.0, raw / self.light_range[1] * 100))

    def h_raw(self, deg: float) -> int:
        lo, hi = self.hue_range
        if hi >= FULL:
            return min(FULL, round((deg % 360) / 360 * 0x10000)) if deg < 360 else FULL
        v = hi if deg >= 360 else round((deg % 360) / 360 * hi)
        return max(lo, min(hi, v))

    def h_deg(self, raw: int) -> float:
        hi = self.hue_range[1]
        return (raw / 0x10000 * 360) if hi >= FULL else (raw / hi * 360) % 360

    def s_raw(self, pct: float) -> int:
        lo, hi = self.sat_range
        return max(lo, min(hi, round(max(0.0, min(100.0, pct)) / 100 * hi)))

    def s_pct(self, raw: int) -> float:
        return max(0.0, min(100.0, raw / self.sat_range[1] * 100))

    async def get_temp_range(self) -> tuple[int, int]:
        m = await self._req(CTL, 0x8262, b"", 0x8263)
        p = m.params
        lo, hi = _u16le(p[1:3]), _u16le(p[3:5])
        if p[0] == 0 and 800 <= lo < hi <= 20000:
            self.temp_range = (lo, hi)
        return self.temp_range

    async def get_light_range(self) -> tuple[int, int]:
        m = await self._req(LIGHTNESS, 0x8257, b"", 0x8258)
        p = m.params
        lo, hi = _u16le(p[1:3]), _u16le(p[3:5])
        if p[0] == 0 and 0 < hi and lo <= hi:
            self.light_range = (max(1, lo), hi)
        return self.light_range

    async def get_hsl_range(self) -> tuple[tuple[int, int], tuple[int, int]]:
        m = await self._req(HSL, 0x827D, b"", 0x827E)
        p = m.params
        hlo, hhi, slo, shi = (_u16le(p[i:i + 2]) for i in (1, 3, 5, 7))
        if p[0] == 0 and hlo < hhi:
            self.hue_range = (hlo, hhi)
        if p[0] == 0 and slo < shi:
            self.sat_range = (slo, shi)
        return self.hue_range, self.sat_range

    async def read_ranges(self) -> list[str]:
        errors = []
        for model, fn in ((CTL, self.get_temp_range), (LIGHTNESS, self.get_light_range),
                          (HSL, self.get_hsl_range)):
            if not self.has(model):
                continue
            try:
                await fn()
            except Exception as err:
                errors.append(f"Could not read the {model_name(model)} range: {err}")
        return errors

    def describe_ranges(self) -> str:
        return (f"brightness {self.light_range[0]}-{self.light_range[1]}, "
                f"hue {self.hue_range[0]}-{self.hue_range[1]}, "
                f"saturation {self.sat_range[0]}-{self.sat_range[1]}, "
                f"temperature {self.temp_range[0]}-{self.temp_range[1]} K")

    async def _req(self, model: int, op: int, params: bytes, expect: int) -> AccessMessage:
        el = self._el(model)
        return await self.stack.request(el.address, op, params, expect=expect)

    async def _send(self, model: int, op: int, params: bytes) -> None:
        el = self._el(model)
        await self.stack.send_access(el.address, encode_opcode(op) + params)

    def _tt(self, transition: float | None, delay: float = 0.0) -> bytes:
        if transition is None:
            return b""
        return bytes([encode_transition(transition), min(255, int(delay / 0.005))])

    def _l(self, pct: float) -> bytes:
        return self.l_raw(pct).to_bytes(2, "little")

    async def onoff(self, on: bool, transition: float | None = None) -> bool:
        m = await self._req(ONOFF, 0x8202, bytes([1 if on else 0, self.tid()]) + self._tt(transition), 0x8204)
        return bool(_status_value(m.params, 0, 1))

    async def get_onoff(self) -> bool:
        m = await self._req(ONOFF, 0x8201, b"", 0x8204)
        return bool(m.params[0])

    async def set_lightness(self, percent: float, transition: float | None = None) -> float:
        m = await self._req(LIGHTNESS, 0x824C, self._l(percent) + bytes([self.tid()])
                            + self._tt(transition), 0x824E)
        return self.l_pct(_status_value(m.params, 0, 2))

    async def get_lightness(self) -> float:
        m = await self._req(LIGHTNESS, 0x824B, b"", 0x824E)
        return self.l_pct(_u16le(m.params[0:2]))

    async def get_ctl(self) -> tuple[float, int]:
        m = await self._req(CTL, 0x825D, b"", 0x8260)
        p = m.params
        return self.l_pct(_u16le(p[0:2])), _u16le(p[2:4])

    async def get_hsl(self) -> tuple[float, float, float]:
        m = await self._req(HSL, 0x826D, b"", 0x8278)
        p = m.params
        l_, h, s = (_u16le(p[i:i + 2]) for i in (0, 2, 4))
        return self.h_deg(h), self.s_pct(s), self.l_pct(l_)

    async def set_temperature(self, kelvin: int, transition: float | None = None) -> int:
        k = self.clamp_temp(kelvin)
        if self.has(CTL_TEMP):
            m = await self._req(CTL_TEMP, 0x8264, k.to_bytes(2, "little") + b"\x00\x00"
                                + bytes([self.tid()]) + self._tt(transition), 0x8266)
            return _status_value(m.params, 0, 2)
        m = await self._req(LIGHTNESS, 0x824B, b"", 0x824E)
        light = m.params[0:2]
        m = await self._req(CTL, 0x825E, light + k.to_bytes(2, "little")
                            + b"\x00\x00" + bytes([self.tid()]) + self._tt(transition), 0x8260)
        return _status_value(m.params, 2, 2)

    async def set_hsl(self, hue_deg: float, sat_pct: float, light_pct: float,
                      transition: float | None = None) -> tuple[float, float, float]:
        m = await self._req(HSL, 0x8276, self._hsl_params(hue_deg, sat_pct, light_pct, transition), 0x8278)
        p = m.params
        return (self.h_deg(_u16le(p[2:4])), self.s_pct(_u16le(p[4:6])), self.l_pct(_u16le(p[0:2])))

    def _hsl_params(self, hue_deg: float, sat_pct: float, light_pct: float,
                    transition: float | None) -> bytes:
        return (self._l(light_pct) + self.h_raw(hue_deg).to_bytes(2, "little")
                + self.s_raw(sat_pct).to_bytes(2, "little") + bytes([self.tid()]) + self._tt(transition))

    async def onoff_fast(self, on: bool, transition: float | None = 0) -> None:
        await self._send(ONOFF, 0x8203, bytes([1 if on else 0, self.tid()]) + self._tt(transition))

    async def lightness_fast(self, percent: float, transition: float | None = 0) -> None:
        await self._send(LIGHTNESS, 0x824D, self._l(percent) + bytes([self.tid()]) + self._tt(transition))

    async def ctl_fast(self, light_pct: float, kelvin: float, transition: float | None = 0) -> None:
        k = self.clamp_temp(kelvin)
        await self._send(CTL, 0x825F, self._l(light_pct) + k.to_bytes(2, "little")
                         + b"\x00\x00" + bytes([self.tid()]) + self._tt(transition))

    async def hsl_fast(self, hue_deg: float, sat_pct: float, light_pct: float,
                       transition: float | None = 0) -> None:
        await self._send(HSL, 0x8277, self._hsl_params(hue_deg, sat_pct, light_pct, transition))
