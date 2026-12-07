import asyncio
from typing import Protocol

from .config import MeshConfig
from .models import ONOFF, STATUS, add_appkey, bind_model, get_composition, model_name
from .provision import ProvisioningError, provision
from .proxy import ProxyConnection
from .scan import Finding, scan_until
from .session import Session, open_session

STEPS = 5
RESET_TIMINGS = [(3, 3), (5, 5), (1.5, 1.5)]


class SetupUI(Protocol):
    def step(self, n: int, title: str) -> None: ...
    def info(self, text: str) -> None: ...
    def order(self, text: str) -> None: ...
    async def countdown(self, seconds: float) -> None: ...
    async def confirm(self, question: str, yes: str = "Yes", no: str = "No") -> bool: ...
    async def choose(self, question: str, options: list[str]) -> int | None: ...


class SetupError(Exception):
    pass


async def configure(sess: Session, ui: SetupUI) -> None:
    cfg, node, stack = sess.cfg, sess.node, sess.stack
    ui.info("Reading the bulb's features...")
    await get_composition(stack, node)
    ui.info(f"Manufacturer 0x{node.cid:04x}, product 0x{node.pid:04x}, {len(node.elements)} element(s).")
    cfg.save()

    ui.info("Adding the application key...")
    st = await add_appkey(stack, cfg, node)
    if st not in (0, 6):
        raise SetupError(f"Could not add the AppKey: {STATUS.get(st, st)}")

    ui.info("Binding the light models to the key...")
    for el in node.elements:
        for m in el.models:
            if m in (0x0000, 0x0001):
                continue
            try:
                st = await bind_model(stack, cfg, node, el, m)
                mark = "ok" if st == 0 else STATUS.get(st, st)
            except TimeoutError:
                mark = "no response"
            ui.info(f"  {model_name(m)}: {mark}")
    node.configured = True
    cfg.save()
    for err in await sess.light.read_ranges():
        ui.info(err)


async def find_unprovisioned(cfg: MeshConfig, mac: str, seconds: float, ui: SetupUI) -> Finding | None:
    told = {"old": False, "pbadv": False}
    others: dict[str, Finding] = {}

    def on_any(f: Finding) -> None:
        if f.mac == mac:
            if any(nid != cfg.network_id for nid in f.secure_beacons) and not told["old"]:
                told["old"] = True
                ui.info("The bulb still seems to belong to an old network.")
            if f.unprov_beacon and not told["pbadv"]:
                told["pbadv"] = True
                ui.info("The bulb has been reset, waiting for its pairing broadcast...")
        if f.unprovisioned_uuid and f.mac != mac:
            others[f.mac] = f

    f = await scan_until(lambda x: x.mac == mac and x.unprovisioned_uuid is not None, seconds, on_any)
    if f:
        return f
    if others:
        lst = sorted(others.values(), key=lambda o: -(o.adv.rssi or -999))
        names = [f"{o.adv.local_name or 'Unnamed device'}  ({o.mac}, signal {o.adv.rssi} dBm)" for o in lst]
        i = await ui.choose("Found other device(s) in pairing mode. Which one is your bulb?", names)
        if i is not None:
            return lst[i]
    return None


async def reset_bulb(ui: SetupUI, on_s: float, off_s: float) -> None:
    ui.info(f"We will cut power to the bulb 5 times (wall switch or plug). Each time it stays "
            f"{off_s:g} s off and {on_s:g} s on. The bulb must be ON before we start.")
    if not await ui.confirm("The bulb is on and you are at the switch. Are you ready?", "I'm ready", "Cancel"):
        raise SetupError("Cancelled by the user.")
    for i in range(1, 6):
        ui.order(f"[{i}/5]  TURN OFF NOW")
        await ui.countdown(off_s)
        ui.order(f"[{i}/5]  TURN ON NOW")
        await ui.countdown(on_s)
    ui.order("LEAVE IT ON")
    ui.info("If the bulb blinks, the reset worked.")


async def pair(cfg: MeshConfig, mac: str, ui: SetupUI, verbose: bool = False, log=print) -> Session:
    ui.step(1, "Preparation")
    ui.info("Turn off your phone's Bluetooth: if the LEDVANCE app is connected to the bulb, the computer "
            "cannot connect. Keep the computer within a few meters of the bulb.")
    ui.order("TURN OFF PHONE BLUETOOTH")
    if not await ui.confirm("Are you ready?", "I'm ready", "Cancel"):
        raise SetupError("Cancelled by the user.")

    ui.step(2, "Pairing mode")
    ui.info("Checking whether the bulb is already in pairing mode (10 s)...")
    f = await find_unprovisioned(cfg, mac, 10, ui)
    attempt = 0
    while f is None:
        if attempt >= len(RESET_TIMINGS):
            raise SetupError("The bulb did not enter pairing mode. If you are using a smart plug or a "
                             "dimmer switch, try again with a regular switch.")
        on_s, off_s = RESET_TIMINGS[attempt]
        attempt += 1
        if attempt > 1:
            ui.info(f"That did not work, retrying with different timing ({attempt}/{len(RESET_TIMINGS)}).")
        await reset_bulb(ui, on_s, off_s)
        ui.info("Looking for the pairing broadcast (30 s)...")
        f = await find_unprovisioned(cfg, mac, 30, ui)
        if f is None and await ui.confirm("Did the bulb blink at the end?"):
            ui.info("Waiting a little longer (30 s)...")
            f = await find_unprovisioned(cfg, mac, 30, ui)
    ui.info(f"The bulb is in pairing mode: {f.mac}")

    ui.step(3, "Adding to network")
    ui.info("Do not touch the bulb. It may blink for a few seconds.")
    node = None
    for i in range(1, 4):
        conn = ProxyConnection("prov")
        try:
            await conn.connect(f.device)
            node = await provision(conn, cfg, f.mac, f.unprovisioned_uuid or "", log=log)
            break
        except ProvisioningError as err:
            raise SetupError(f"Pairing error: {err}") from err
        except Exception as err:
            ui.info(f"Connection error (attempt {i}/3): {err}")
            await asyncio.sleep(2)
            f2 = await scan_until(lambda x: x.mac == f.mac and x.unprovisioned_uuid is not None, 15)
            if f2:
                f = f2
        finally:
            await conn.close()
    if node is None:
        raise SetupError("Could not connect to the bulb for pairing.")
    cfg.target_mac = node.mac.upper()
    cfg.save()
    ui.info(f"Added to the network. Bulb address 0x{node.unicast:04x}.")

    ui.step(4, "Configuration")
    ui.info("The bulb may be restarting, waiting a few seconds...")
    await asyncio.sleep(3)
    try:
        sess = await open_session(cfg, node, verbose, scan_s=20, log=log)
    except ConnectionError:
        ui.info("The bulb does not seem to have switched to network mode; let's turn it off and on once.")
        ui.order("TURN THE BULB OFF NOW")
        await ui.countdown(3)
        ui.order("TURN THE BULB ON NOW")
        await ui.countdown(3)
        sess = await open_session(cfg, node, verbose, scan_s=30, log=log)
    await configure(sess, ui)

    ui.step(5, "Test")
    await test_bulb(sess, ui)
    return sess


async def test_bulb(sess: Session, ui: SetupUI) -> bool:
    lt = sess.light
    if not lt.has(ONOFF):
        ui.info("The bulb has no on/off model; test skipped.")
        return True
    ui.info("I will now turn the bulb off and on. Watch the bulb.")
    await lt.onoff(False)
    off_ok = await ui.confirm("Did the bulb turn OFF?")
    await lt.onoff(True)
    on_ok = await ui.confirm("Did the bulb turn ON?")
    if off_ok and on_ok:
        ui.info("Great! The bulb is ready.")
    else:
        ui.info("The commands were sent and the bulb responded; if the light did not change, try reconnecting.")
    return off_ok and on_ok
