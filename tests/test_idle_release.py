import asyncio
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import app.controller as controller
from mesh.config import MeshConfig, Node


class FakeLight:
    def __init__(self, log):
        self.log = log
        self.light_range, self.hue_range, self.sat_range, self.temp_range = (1, 50), (0, 360), (0, 100), (1000, 12000)
        self.native_units = True

    def describe_ranges(self): return "fake"
    def has(self, m): return True
    def clamp_temp(self, k): return int(k)
    async def get_onoff(self): return True
    async def get_ctl(self): return 40.0, 3000
    async def get_hsl(self): return 10.0, 100.0, 40.0
    async def onoff_fast(self, on, t=0): self.log.append(("onoff", on))
    async def ctl_fast(self, b, k, t=0): self.log.append(("ctl", b, k))


class FakeConn:
    def __init__(self):
        self.disconnected = asyncio.Event()


class FakeSession:
    def __init__(self, log):
        self.conn = FakeConn()
        self.light = FakeLight(log)
        self.closed = False

    async def close(self):
        self.closed = True


def main():
    d = tempfile.mkdtemp()
    cfg_path = os.path.join(d, "mesh_config.json")
    cfg = MeshConfig(cfg_path)
    cfg.nodes.append(Node("LEDVANCE", "AA:BB:CC:DD:EE:01", "", 2, bytes(16), 4, configured=True))
    cfg.save()

    sent, opened = [], []
    busy = {"phone": False}
    reads = []

    async def fake_open(cfg, node, verbose=False, scan_s=30, attempts=3, log=print, read_ranges=True):
        await asyncio.sleep(0.05)
        if busy["phone"]:
            raise TimeoutError("no proxy advertisement")
        opened.append(read_ranges)
        return FakeSession(sent)

    controller.open_session = fake_open
    ctl = controller.LampController(cfg_path, {"idle_release": 0.4, "transition": 0})
    orig_read = ctl._read_state

    async def counted_read():
        reads.append(1)
        await orig_read()
    ctl._read_state = counted_read
    ctl.start()

    def statuses():
        out = []
        while not ctl.events.empty():
            k, v = ctl.events.get()
            if k == "status":
                out.append(v[0])
        return out

    def wait_for(pred, timeout=5.0):
        t = time.time()
        while time.time() - t < timeout:
            if pred():
                return True
            time.sleep(0.02)
        return False

    assert wait_for(lambda: len(opened) == 1)
    assert opened[0] is True, "ranges must be read on the first connection"
    seen = []
    assert wait_for(lambda: (seen.extend(statuses()) or "idle" in seen)), seen
    assert "connected" in seen and reads == [1], (seen, reads)
    assert ctl.sess is None, "connection must be released when idle"
    time.sleep(0.6)
    assert len(opened) == 1, "must not reconnect without a command"
    print("OK idle release")

    ctl.set_power(False)
    assert wait_for(lambda: ("onoff", False) in sent)
    assert opened == [True, False], opened
    assert reads == [1], "state must not be read while a command is pending (would revert the UI)"
    seen = []
    assert wait_for(lambda: (seen.extend(statuses()) or "idle" in seen)), seen
    print("OK reconnect on command")

    busy["phone"] = True
    ctl.set_white(50, 3000)
    time.sleep(0.5)
    assert ("ctl", 50, 3000) not in sent
    busy["phone"] = False
    ctl.reconnect()
    assert wait_for(lambda: ("ctl", 50, 3000) in sent, 8), sent
    print("OK command waits while the phone is connected")

    ctl.settings["idle_release"] = 0
    ctl.set_power(True)
    assert wait_for(lambda: ("onoff", True) in sent)
    time.sleep(1.0)
    assert ctl.sess is not None, "connection must be kept when idle_release=0"
    print("OK keep-connection setting")
    ctl.shutdown()


if __name__ == "__main__":
    main()
