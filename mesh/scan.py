import asyncio
from dataclasses import dataclass, field
from typing import Callable

from bleak import BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from .config import MeshConfig
from .crypto import node_identity_hash
from .proxy import PROV_SERVICE, PROXY_SERVICE


@dataclass
class Finding:
    device: BLEDevice
    adv: AdvertisementData
    unprovisioned_uuid: str | None = None
    proxy_network_id: bytes | None = None
    proxy_identity: tuple[bytes, bytes] | None = None
    secure_beacons: list[bytes] = field(default_factory=list)
    unprov_beacon: bool = False

    @property
    def mac(self) -> str:
        return self.device.address.upper()


def classify(dev: BLEDevice, adv: AdvertisementData) -> Finding:
    f = Finding(dev, adv)
    sd = adv.service_data.get(PROV_SERVICE)
    if sd and len(sd) >= 16:
        f.unprovisioned_uuid = sd[:16].hex()
    sd = adv.service_data.get(PROXY_SERVICE)
    if sd:
        if sd[0] == 0x00 and len(sd) >= 9:
            f.proxy_network_id = sd[1:9]
        elif sd[0] == 0x01 and len(sd) >= 17:
            f.proxy_identity = (sd[1:9], sd[9:17])
    try:
        raw = adv.platform_data[1]
        for ev in (raw.adv, raw.scan):
            if ev is None:
                continue
            for s in ev.advertisement.data_sections:
                d = bytes(s.data)
                if s.data_type == 0x2B and d[:1] == b"\x01" and len(d) >= 10:
                    f.secure_beacons.append(d[2:10])
                elif s.data_type == 0x2B and d[:1] == b"\x00":
                    f.unprov_beacon = True
    except Exception:
        pass
    return f


def is_our_proxy(f: Finding, cfg: MeshConfig, unicasts: list[int]) -> bool:
    if f.proxy_network_id is not None and f.proxy_network_id == cfg.network_id:
        return True
    if f.proxy_identity is not None:
        h, rnd = f.proxy_identity
        return any(node_identity_hash(cfg.net_key, rnd, u) == h for u in unicasts)
    return False


async def scan_until(pred: Callable[[Finding], bool], timeout: float,
                     on_any: Callable[[Finding], None] | None = None) -> Finding | None:
    found: list[Finding] = []
    ev = asyncio.Event()

    def cb(dev, adv):
        f = classify(dev, adv)
        if on_any:
            on_any(f)
        if not ev.is_set() and pred(f):
            found.append(f)
            ev.set()

    async with BleakScanner(cb, scanning_mode="active"):
        try:
            await asyncio.wait_for(ev.wait(), timeout)
        except asyncio.TimeoutError:
            pass
    return found[0] if found else None
