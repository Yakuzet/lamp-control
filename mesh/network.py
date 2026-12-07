import asyncio
import time
from dataclasses import dataclass
from typing import Callable

from cryptography.exceptions import InvalidTag

from .config import MeshConfig
from .crypto import ccm_decrypt, ccm_encrypt, e
from .proxy import TYPE_BEACON, TYPE_NETWORK, TYPE_PROXY_CONFIG, ProxyConnection

DEFAULT_TTL = 5


def b3(x: int) -> bytes:
    return (x & 0xFFFFFF).to_bytes(3, "big")


def b2(x: int) -> bytes:
    return (x & 0xFFFF).to_bytes(2, "big")


def xor(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


def split_opcode(payload: bytes) -> tuple[int, bytes]:
    b0 = payload[0]
    if b0 >> 7 == 0:
        return b0, payload[1:]
    if b0 >> 6 == 0b10:
        return int.from_bytes(payload[:2], "big"), payload[2:]
    return int.from_bytes(payload[:3], "big"), payload[3:]


def encode_opcode(op: int) -> bytes:
    if op < 0x80:
        return bytes([op])
    if op < 0x10000:
        return op.to_bytes(2, "big")
    return op.to_bytes(3, "big")


@dataclass
class AccessMessage:
    src: int
    dst: int
    opcode: int
    params: bytes
    devkey: bool


def network_nonce(ctl: int, ttl: int, seq: int, src: int, iv: int, proxy: bool = False) -> bytes:
    if proxy:
        return b"\x03\x00" + b3(seq) + b2(src) + b"\x00\x00" + iv.to_bytes(4, "big")
    return bytes([0x00, (ctl << 7) | ttl]) + b3(seq) + b2(src) + b"\x00\x00" + iv.to_bytes(4, "big")


def encrypt_network_pdu(nid: int, enc_key: bytes, privacy_key: bytes, iv: int,
                        ctl: int, ttl: int, seq: int, src: int, dst: int,
                        transport_pdu: bytes, proxy: bool = False) -> bytes:
    mic = 8 if ctl else 4
    nonce = network_nonce(ctl, ttl, seq, src, iv, proxy)
    enc = ccm_encrypt(enc_key, nonce, b2(dst) + transport_pdu, mic)
    pecb = e(privacy_key, bytes(5) + iv.to_bytes(4, "big") + enc[:7])
    header = bytes([(ctl << 7) | ttl]) + b3(seq) + b2(src)
    return bytes([((iv & 1) << 7) | nid]) + xor(header, pecb[:6]) + enc


def decrypt_network_pdu(nid: int, enc_key: bytes, privacy_key: bytes, iv_index: int,
                        pdu: bytes, proxy: bool = False) -> dict | None:
    if len(pdu) < 14 or (pdu[0] & 0x7F) != nid:
        return None
    ivi = pdu[0] >> 7
    iv = iv_index if (iv_index & 1) == ivi else iv_index - 1
    pecb = e(privacy_key, bytes(5) + iv.to_bytes(4, "big") + pdu[7:14])
    h = xor(pdu[1:7], pecb[:6])
    ctl, ttl = h[0] >> 7, h[0] & 0x7F
    seq, src = int.from_bytes(h[1:4], "big"), int.from_bytes(h[4:6], "big")
    mic = 8 if ctl else 4
    try:
        plain = ccm_decrypt(enc_key, network_nonce(ctl, ttl, seq, src, iv, proxy), pdu[7:], mic)
    except InvalidTag:
        return None
    return {"ctl": ctl, "ttl": ttl, "seq": seq, "src": src,
            "dst": int.from_bytes(plain[:2], "big"), "transport": plain[2:], "iv": iv}


class MeshStack:
    def __init__(self, cfg: MeshConfig, conn: ProxyConnection, verbose: bool = False,
                 logger: Callable[[str], None] = print):
        self.cfg = cfg
        self.logger = logger
        self.conn = conn
        self.verbose = verbose
        conn.handler = self._on_proxy_pdu
        self._waiters: list[tuple[Callable[[AccessMessage], bool], asyncio.Future]] = []
        self._rx_segments: dict[tuple[int, int], dict] = {}
        self._rx_done: dict[tuple[int, int], tuple[float, int, int]] = {}
        self._tx_acks: dict[int, asyncio.Queue] = {}
        self._filter_status = asyncio.Event()
        self.on_message: Callable[[AccessMessage], None] | None = None
        self._loop = asyncio.get_running_loop()

    def log(self, *a):
        if self.verbose:
            self.logger("   [mesh] " + " ".join(str(x) for x in a))

    async def _send_net(self, ctl: int, ttl: int, seq: int, dst: int, tpdu: bytes) -> None:
        c = self.cfg
        pdu = encrypt_network_pdu(c.nid, c.enc_key, c.privacy_key, c.iv_index,
                                  ctl, ttl, seq, c.address, dst, tpdu)
        await self.conn.send(TYPE_NETWORK, pdu)

    async def set_filter_reject_list(self) -> None:
        c = self.cfg
        self._filter_status.clear()
        pdu = encrypt_network_pdu(c.nid, c.enc_key, c.privacy_key, c.iv_index,
                                  1, 0, c.next_seq(), c.address, 0x0000, b"\x00\x01", proxy=True)
        await self.conn.send(TYPE_PROXY_CONFIG, pdu)
        try:
            await asyncio.wait_for(self._filter_status.wait(), 3)
        except asyncio.TimeoutError:
            self.log("No proxy filter response (harmless)")

    async def send_access(self, dst: int, payload: bytes, devkey: bytes | None = None,
                          ttl: int = DEFAULT_TTL) -> None:
        c = self.cfg
        if devkey is not None:
            akf, aid, key, ntype = 0, 0, devkey, 0x02
        else:
            akf, aid, key, ntype = 1, c.aid, c.app_key, 0x01
        seq0 = c.next_seq()
        nonce = bytes([ntype, 0x00]) + b3(seq0) + b2(c.address) + b2(dst) + c.iv_index.to_bytes(4, "big")
        upper = ccm_encrypt(key, nonce, payload, 4)

        if len(upper) <= 15:
            await self._send_net(0, ttl, seq0, dst, bytes([(akf << 6) | aid]) + upper)
            return

        segs = [upper[i:i + 12] for i in range(0, len(upper), 12)]
        seg_n = len(segs) - 1
        seq_zero = seq0 & 0x1FFF
        q: asyncio.Queue = asyncio.Queue()
        self._tx_acks[seq_zero] = q
        try:
            pending = set(range(len(segs)))
            first = True
            for attempt in range(4):
                for seg_o in sorted(pending):
                    seq = seq0 if (first and seg_o == 0) else c.next_seq()
                    hdr = bytes([0x80 | (akf << 6) | aid]) + ((seq_zero << 10) | (seg_o << 5) | seg_n).to_bytes(3, "big")
                    await self._send_net(0, ttl, seq, dst, hdr + segs[seg_o])
                    await asyncio.sleep(0.02)
                first = False
                if dst >= 0x8000:
                    return
                try:
                    block = await asyncio.wait_for(q.get(), 1.5 + attempt)
                except asyncio.TimeoutError:
                    self.log(f"no segment ack, retrying ({attempt + 1})")
                    continue
                if block == 0:
                    raise RuntimeError("The destination rejected the segmented message (busy).")
                pending = {i for i in range(len(segs)) if not (block >> i) & 1}
                if not pending:
                    return
            raise TimeoutError("The segmented message was not acknowledged.")
        finally:
            self._tx_acks.pop(seq_zero, None)

    async def request(self, dst: int, opcode: int, params: bytes, expect: int,
                      devkey: bytes | None = None, timeout: float = 3.0, retries: int = 3,
                      match: Callable[[AccessMessage], bool] | None = None) -> AccessMessage:
        payload = encode_opcode(opcode) + params
        last_err: Exception | None = None
        for _ in range(retries):
            fut = self._loop.create_future()

            def pred(m: AccessMessage, _dst=dst) -> bool:
                if m.opcode != expect:
                    return False
                if match is not None:
                    return match(m)
                return m.src == _dst
            self._waiters.append((pred, fut))
            try:
                await self.send_access(dst, payload, devkey)
                return await asyncio.wait_for(fut, timeout)
            except (asyncio.TimeoutError, TimeoutError) as err:
                last_err = err
                self.log(f"no response to 0x{opcode:04x}, retrying")
            finally:
                self._waiters = [(p, f) for p, f in self._waiters if f is not fut]
            if not self.conn.is_connected:
                raise ConnectionError("The connection to the bulb was lost.")
        raise TimeoutError(f"The bulb did not respond (opcode 0x{opcode:04x}).") from last_err

    def _on_proxy_pdu(self, mtype: int, body: bytes) -> None:
        c = self.cfg
        if mtype == TYPE_NETWORK:
            net = decrypt_network_pdu(c.nid, c.enc_key, c.privacy_key, c.iv_index, body)
            if net:
                self._on_network(net)
        elif mtype == TYPE_PROXY_CONFIG:
            net = decrypt_network_pdu(c.nid, c.enc_key, c.privacy_key, c.iv_index, body, proxy=True)
            if net and net["transport"][:1] == b"\x03":
                self.log(f"Proxy filter status: {net['transport'].hex()}")
                self._filter_status.set()
        elif mtype == TYPE_BEACON:
            self.log(f"beacon: {body.hex()}")

    def _on_network(self, net: dict) -> None:
        t = net["transport"]
        if not t:
            return
        seg = t[0] >> 7
        if net["ctl"]:
            opcode = t[0] & 0x7F
            if not seg and opcode == 0x00 and len(t) >= 7:
                seq_zero = (int.from_bytes(t[1:3], "big") >> 2) & 0x1FFF
                block = int.from_bytes(t[3:7], "big")
                q = self._tx_acks.get(seq_zero)
                if q:
                    q.put_nowait(block)
            return
        if net["dst"] != self.cfg.address and net["dst"] < 0x8000:
            return
        akf, aid = (t[0] >> 6) & 1, t[0] & 0x3F
        if not seg:
            self._on_upper(net["src"], net["dst"], net["seq"], 0, akf, aid, t[1:], net["iv"])
            return
        h = int.from_bytes(t[1:4], "big")
        szmic, seq_zero, seg_o, seg_n = h >> 23, (h >> 10) & 0x1FFF, (h >> 5) & 0x1F, h & 0x1F
        key = (net["src"], seq_zero)
        done = self._rx_done.get(key)
        if done and time.monotonic() - done[0] < 10:
            self._loop.create_task(self._send_ack(net["src"], seq_zero, done[1]))
            return
        st = self._rx_segments.setdefault(key, {"segs": {}, "n": seg_n})
        st["segs"][seg_o] = t[4:]
        if len(st["segs"]) < seg_n + 1:
            return
        del self._rx_segments[key]
        block = (1 << (seg_n + 1)) - 1
        self._rx_done[key] = (time.monotonic(), block, net["dst"])
        if net["dst"] < 0x8000:
            self._loop.create_task(self._send_ack(net["src"], seq_zero, block))
        seq = net["seq"]
        seq_auth = (seq & ~0x1FFF) | seq_zero
        if seq_zero > (seq & 0x1FFF):
            seq_auth -= 0x2000
        upper = b"".join(st["segs"][i] for i in range(seg_n + 1))
        self._on_upper(net["src"], net["dst"], seq_auth, szmic, akf, aid, upper, net["iv"])

    async def _send_ack(self, dst: int, seq_zero: int, block: int) -> None:
        tpdu = b"\x00" + (seq_zero << 2).to_bytes(2, "big") + block.to_bytes(4, "big")
        try:
            await self._send_net(1, DEFAULT_TTL, self.cfg.next_seq(), dst, tpdu)
        except Exception as err:
            self.log(f"could not send ack: {err}")

    def _on_upper(self, src: int, dst: int, seq: int, szmic: int, akf: int, aid: int,
                  upper: bytes, iv: int) -> None:
        c = self.cfg
        if akf:
            if aid != c.aid:
                return
            key, ntype = c.app_key, 0x01
        else:
            node = c.node_for(src)
            if node is None:
                return
            key, ntype = node.device_key, 0x02
        mic = 8 if szmic else 4
        nonce = bytes([ntype, szmic << 7]) + b3(seq) + b2(src) + b2(dst) + iv.to_bytes(4, "big")
        try:
            payload = ccm_decrypt(key, nonce, upper, mic)
        except InvalidTag:
            self.log(f"TransMIC error (src=0x{src:04x})")
            return
        if not payload:
            return
        opcode, params = split_opcode(payload)
        msg = AccessMessage(src, dst, opcode, params, devkey=not akf)
        self.log(f"<< 0x{src:04x} opcode=0x{opcode:x} {params.hex()}")
        for pred, fut in list(self._waiters):
            if not fut.done() and pred(msg):
                fut.set_result(msg)
        if self.on_message:
            self.on_message(msg)
