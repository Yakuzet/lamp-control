import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from mesh.config import MeshConfig, Node
from mesh.models import Light, add_appkey, bind_model, get_composition
from mesh.network import MeshStack, encode_opcode


class FakeConn:
    def __init__(self, drop_first_segment: bool = False):
        self.handler = None
        self.peer: "FakeConn | None" = None
        self.is_connected = True
        self.drop_first = drop_first_segment
        self.sent = 0

    async def send(self, mtype, payload):
        self.sent += 1
        if self.drop_first and self.sent in (1, 4):
            return
        asyncio.get_running_loop().call_soon(self.peer.handler, mtype, payload)


COMPOSITION = bytes.fromhex(
    "00" "6001" "0100" "0200" "0a00" "0300"
    "0000" "07" "01" "0000" "0200" "0010" "0013" "0313" "0713" "0213" "11002233"
    "0000" "02" "00" "0610" "0010"
)


async def main():
    tmp = tempfile.mkdtemp()
    pa, pb = os.path.join(tmp, "a.json"), os.path.join(tmp, "b.json")
    cfg_a = MeshConfig(pa)
    d = json.load(open(pa))
    d["provisionerAddress"] = 0x0002
    json.dump(d, open(pb, "w"))
    cfg_b = MeshConfig(pb)

    devkey = os.urandom(16)
    node_on_a = Node("lamp", "AA", "", 0x0002, devkey, 2)
    cfg_a.nodes.append(node_on_a)
    cfg_b.nodes.append(Node("prov", "BB", "", 0x0001, devkey, 1))

    ca, cb = FakeConn(drop_first_segment=True), FakeConn()
    ca.peer, cb.peer = cb, ca
    sa, sb = MeshStack(cfg_a, ca), MeshStack(cfg_b, cb)

    got = []

    def responder(msg):
        got.append(msg)
        if msg.opcode == 0x8008:
            out = encode_opcode(0x02) + COMPOSITION
        elif msg.opcode == 0x00:
            assert msg.params[3:] == cfg_a.app_key, "AppKey was transmitted incorrectly"
            out = encode_opcode(0x8003) + b"\x00" + msg.params[:3]
        elif msg.opcode == 0x803D:
            out = encode_opcode(0x803E) + b"\x00" + msg.params
        elif msg.opcode == 0x8202:
            assert not msg.devkey
            out = encode_opcode(0x8204) + bytes([msg.params[0]])
        else:
            return
        dk = devkey if msg.devkey else None
        asyncio.get_running_loop().create_task(sb.send_access(msg.src, out, dk))

    sb.on_message = responder

    await get_composition(sa, node_on_a)
    assert node_on_a.cid == 0x0160 and len(node_on_a.elements) == 2
    assert node_on_a.elements[0].models == [0x0000, 0x0002, 0x1000, 0x1300, 0x1303, 0x1307, 0x1302]
    assert node_on_a.elements[0].vendor_models == [0x00113322]
    assert node_on_a.elements[1].address == 0x0003 and node_on_a.elements[1].models == [0x1006, 0x1000]
    print("OK composition (segmented response, reassembly + ack)")

    assert await add_appkey(sa, cfg_a, node_on_a) == 0
    print("OK appkey add (segmented send, first packet lost + retransmission)")

    el = node_on_a.elements[1]
    assert await bind_model(sa, cfg_a, node_on_a, el, 0x1006) == 0
    print("OK model bind")

    lt = Light(sa, node_on_a)
    assert await lt.onoff(True) is True
    assert await lt.onoff(False) is False
    print("OK onoff (AppKey)")


asyncio.run(main())
