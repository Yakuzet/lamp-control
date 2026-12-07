import asyncio
from typing import Callable

from bleak import BleakClient
from bleak.backends.device import BLEDevice


def u16(x: int) -> str:
    return f"0000{x:04x}-0000-1000-8000-00805f9b34fb"


PROV_SERVICE = u16(0x1827)
PROXY_SERVICE = u16(0x1828)
PROV_IN, PROV_OUT = u16(0x2ADB), u16(0x2ADC)
PROXY_IN, PROXY_OUT = u16(0x2ADD), u16(0x2ADE)

TYPE_NETWORK, TYPE_BEACON, TYPE_PROXY_CONFIG, TYPE_PROVISIONING = 0, 1, 2, 3


class ProxyConnection:
    def __init__(self, kind: str):
        assert kind in ("prov", "proxy")
        self.kind = kind
        self.client: BleakClient | None = None
        self.handler: Callable[[int, bytes], None] | None = None
        self.disconnected = asyncio.Event()
        self._rx_type: int | None = None
        self._rx_buf = b""
        self._in_char = None
        self._tx_lock = asyncio.Lock()

    async def connect(self, device: BLEDevice | str, timeout: float = 20.0) -> None:
        self.client = BleakClient(
            device, timeout=timeout,
            disconnected_callback=lambda _c: self.disconnected.set(),
            winrt={"use_cached_services": False},
        )
        await self.client.connect()
        in_uuid, out_uuid = (PROV_IN, PROV_OUT) if self.kind == "prov" else (PROXY_IN, PROXY_OUT)
        self._in_char = self.client.services.get_characteristic(in_uuid)
        if self._in_char is None:
            await self.client.disconnect()
            raise RuntimeError(f"The expected characteristic was not found on the bulb ({in_uuid}).")
        await self.client.start_notify(out_uuid, self._on_notify)

    async def close(self) -> None:
        if self.client and self.client.is_connected:
            try:
                await self.client.disconnect()
            except Exception:
                pass

    @property
    def is_connected(self) -> bool:
        return bool(self.client and self.client.is_connected)

    def _on_notify(self, _char, data: bytearray) -> None:
        data = bytes(data)
        if not data:
            return
        sar, mtype, body = data[0] >> 6, data[0] & 0x3F, data[1:]
        if sar == 0:
            self._deliver(mtype, body)
        elif sar == 1:
            self._rx_type, self._rx_buf = mtype, body
        elif self._rx_type == mtype:
            self._rx_buf += body
            if sar == 3:
                self._deliver(mtype, self._rx_buf)
                self._rx_type, self._rx_buf = None, b""

    def _deliver(self, mtype: int, body: bytes) -> None:
        if self.handler:
            try:
                self.handler(mtype, body)
            except Exception as e:
                print(f"  [warning] could not process an incoming packet: {e}")

    async def send(self, mtype: int, payload: bytes) -> None:
        if self._in_char is None or not self.is_connected:
            raise ConnectionError("The connection to the bulb was lost.")
        mtu = getattr(self._in_char, "max_write_without_response_size", 20) or 20
        mtu = max(mtu, 20)
        if len(payload) + 1 <= mtu:
            frames = [bytes([mtype]) + payload]
        else:
            n = mtu - 1
            parts = [payload[i:i + n] for i in range(0, len(payload), n)]
            frames = []
            for i, p in enumerate(parts):
                sar = 1 if i == 0 else (3 if i == len(parts) - 1 else 2)
                frames.append(bytes([(sar << 6) | mtype]) + p)
        async with self._tx_lock:
            for f in frames:
                await self.client.write_gatt_char(self._in_char, f, response=False)
