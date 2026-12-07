import json
import os
import tempfile
from dataclasses import dataclass, field

from .crypto import k2, k3, k4

SEQ_RESERVE = 64


@dataclass
class Element:
    index: int
    address: int
    models: list[int] = field(default_factory=list)
    vendor_models: list[int] = field(default_factory=list)


@dataclass
class Node:
    name: str
    mac: str
    uuid: str
    unicast: int
    device_key: bytes
    num_elements: int
    elements: list[Element] = field(default_factory=list)
    cid: int = 0
    pid: int = 0
    vid: int = 0
    configured: bool = False

    def owns(self, addr: int) -> bool:
        return self.unicast <= addr < self.unicast + self.num_elements

    def element_with(self, model_id: int) -> Element | None:
        for el in self.elements:
            if model_id in el.models:
                return el
        return None

    def to_json(self) -> dict:
        return {
            "name": self.name, "mac": self.mac, "uuid": self.uuid,
            "unicast": self.unicast, "deviceKey": self.device_key.hex(),
            "numElements": self.num_elements, "cid": self.cid, "pid": self.pid, "vid": self.vid,
            "configured": self.configured,
            "elements": [{"index": e.index, "address": e.address,
                          "models": [f"{m:04x}" for m in e.models],
                          "vendorModels": [f"{m:08x}" for m in e.vendor_models]}
                         for e in self.elements],
        }

    @classmethod
    def from_json(cls, d: dict) -> "Node":
        return cls(
            name=d["name"], mac=d["mac"], uuid=d.get("uuid", ""), unicast=d["unicast"],
            device_key=bytes.fromhex(d["deviceKey"]), num_elements=d["numElements"],
            cid=d.get("cid", 0), pid=d.get("pid", 0), vid=d.get("vid", 0),
            configured=d.get("configured", False),
            elements=[Element(e["index"], e["address"],
                              [int(m, 16) for m in e.get("models", [])],
                              [int(m, 16) for m in e.get("vendorModels", [])])
                      for e in d.get("elements", [])],
        )


class MeshConfig:
    def __init__(self, path: str):
        self.path = path
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
        else:
            d = {
                "netKey": os.urandom(16).hex(), "netKeyIndex": 0,
                "appKey": os.urandom(16).hex(), "appKeyIndex": 0,
                "ivIndex": 0, "seq": 0,
                "provisionerAddress": 0x0001, "nextAddress": 0x0002,
                "targetMac": "",
                "nodes": [],
            }
        self.net_key = bytes.fromhex(d["netKey"])
        self.net_key_index = d["netKeyIndex"]
        self.app_key = bytes.fromhex(d["appKey"])
        self.app_key_index = d["appKeyIndex"]
        self.iv_index = d["ivIndex"]
        self._seq_saved = d["seq"]
        self._seq = d["seq"]
        self.address = d["provisionerAddress"]
        self.next_address = d["nextAddress"]
        self.target_mac = d.get("targetMac", "")
        self.nodes = [Node.from_json(n) for n in d.get("nodes", [])]

        self.nid, self.enc_key, self.privacy_key = k2(self.net_key)
        self.network_id = k3(self.net_key)
        self.aid = k4(self.app_key)
        if not os.path.exists(path):
            self.save()

    def next_seq(self) -> int:
        s = self._seq
        self._seq += 1
        if self._seq > 0xFFFFFF:
            raise RuntimeError("SEQ exhausted (IV Update required) - should never happen in practice.")
        if self._seq >= self._seq_saved:
            self._seq_saved = self._seq + SEQ_RESERVE
            self.save()
        return s

    def node_for(self, addr: int) -> Node | None:
        for n in self.nodes:
            if n.owns(addr):
                return n
        return None

    def allocate_address(self, count: int) -> int:
        addr = self.next_address
        self.next_address += count
        return addr

    def remove_node(self, node: Node) -> None:
        self.nodes = [n for n in self.nodes if n is not node]
        self.save()

    def save(self) -> None:
        d = {
            "_warning": "This file contains your mesh network keys. Do not share it.",
            "netKey": self.net_key.hex(), "netKeyIndex": self.net_key_index,
            "appKey": self.app_key.hex(), "appKeyIndex": self.app_key_index,
            "ivIndex": self.iv_index, "seq": self._seq_saved,
            "provisionerAddress": self.address, "nextAddress": self.next_address,
            "targetMac": self.target_mac,
            "nodes": [n.to_json() for n in self.nodes],
        }
        folder = os.path.dirname(os.path.abspath(self.path))
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2)
        os.replace(tmp, self.path)
