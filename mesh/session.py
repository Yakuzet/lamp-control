import asyncio
from typing import Callable

from .config import MeshConfig, Node
from .models import Light
from .network import MeshStack
from .proxy import PROXY_SERVICE, ProxyConnection
from .scan import is_our_proxy, scan_until


class Session:
    def __init__(self, cfg: MeshConfig, node: Node, conn: ProxyConnection, stack: MeshStack):
        self.cfg, self.node, self.conn, self.stack = cfg, node, conn, stack
        self.light = Light(stack, node)

    async def close(self) -> None:
        await self.conn.close()


async def open_session(cfg: MeshConfig, node: Node, verbose: bool = False,
                       scan_s: float = 30, attempts: int = 3,
                       log: Callable[[str], None] = print, read_ranges: bool = True) -> Session:
    unicasts = [n.unicast for n in cfg.nodes]
    mac = node.mac.upper()

    def match(f) -> bool:
        if is_our_proxy(f, cfg, unicasts):
            return True
        return (f.mac == mac and f.proxy_network_id is None and f.proxy_identity is None
                and PROXY_SERVICE in f.adv.service_uuids)

    last_err: Exception | None = None
    for attempt in range(1, attempts + 1):
        log(f"   Searching for the bulb (attempt {attempt}/{attempts})...")
        f = await scan_until(match, scan_s)
        if f is None:
            last_err = TimeoutError("The bulb's proxy advertisement was not found (another app or device may be connected).")
            continue
        conn = ProxyConnection("proxy")
        try:
            await conn.connect(f.device)
        except Exception as err:
            last_err = err
            log(f"   Could not connect: {err}")
            await asyncio.sleep(1)
            continue
        stack = MeshStack(cfg, conn, verbose, logger=log)
        await stack.set_filter_reject_list()
        log(f"   Connected: {f.mac}")
        sess = Session(cfg, node, conn, stack)
        if node.configured and read_ranges:
            for err in await sess.light.read_ranges():
                log(f"   {err}")
        return sess
    raise ConnectionError(f"Could not connect to the bulb: {last_err}")
