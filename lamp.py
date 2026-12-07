import argparse
import asyncio
import os
import sys

from mesh.config import MeshConfig
from mesh.models import CTL, HSL, LIGHTNESS, ONOFF, model_name, node_reset
from mesh.session import Session, open_session
from mesh.setup import STEPS, SetupError, configure, pair

HERE = os.path.dirname(os.path.abspath(__file__))
COLORS = {"red": 0, "orange": 30, "yellow": 55, "green": 120, "cyan": 180,
          "turquoise": 175, "blue": 240, "purple": 275, "pink": 320}


def bell() -> None:
    print("\a", end="", flush=True)


def title(text: str) -> None:
    print("\n" + "=" * 64 + f"\n  {text}\n" + "=" * 64)


def order(text: str) -> None:
    bell()
    print(f"\n   >>>>>>  {text}  <<<<<<", flush=True)


async def ask(prompt: str) -> str:
    return (await asyncio.to_thread(input, f"   {prompt} ")).strip().lower()


async def yes(prompt: str) -> bool:
    while True:
        a = await ask(f"{prompt} (y/n):")
        if a in ("y", "yes"):
            return True
        if a in ("n", "no"):
            return False


async def countdown(seconds: float) -> None:
    whole = int(seconds)
    for s in range(whole, 0, -1):
        print(f"      {s}...", end="\r", flush=True)
        await asyncio.sleep(1)
    if seconds - whole > 0:
        await asyncio.sleep(seconds - whole)
    print(" " * 20, end="\r")

class ConsoleUI:
    def step(self, n: int, text: str) -> None:
        title(f"STEP {n}/{STEPS} - {text}")

    def info(self, text: str) -> None:
        print(f"   {text}")

    def order(self, text: str) -> None:
        order(text)

    async def countdown(self, seconds: float) -> None:
        await countdown(seconds)

    async def confirm(self, question: str, yes_txt: str = "Yes", no_txt: str = "No") -> bool:
        return await yes(f"{question} [{yes_txt}/{no_txt}]")

    async def choose(self, question: str, options: list[str]) -> int | None:
        print(f"   {question}")
        for i, o in enumerate(options, 1):
            print(f"     {i}) {o}")
        a = await ask("Enter a number (Enter for none):")
        return int(a) - 1 if a.isdigit() and 1 <= int(a) <= len(options) else None


async def wizard(cfg: MeshConfig, mac: str, verbose: bool) -> Session:
    try:
        return await pair(cfg, mac, ConsoleUI(), verbose)
    except SetupError as err:
        print(f"\n   {err}\n   To try again: python lamp.py setup")
        raise SystemExit(1) from err


def parse_color(args: list[str], default_light: float = 50.0) -> tuple[float, float, float] | None:
    if not args:
        return None
    a0 = args[0].lower()
    light = float(args[-1]) if (a0 in COLORS or a0.startswith("#")) and len(args) > 1 else default_light
    if a0 in COLORS:
        return COLORS[a0], 100.0, light
    if a0.startswith("#") and len(a0) == 7:
        import colorsys
        r, g, b = (int(a0[i:i + 2], 16) / 255 for i in (1, 3, 5))
        h, l_, s = colorsys.rgb_to_hls(r, g, b)
        return h * 360, s * 100, l_ * 100
    h = float(args[0])
    s = float(args[1]) if len(args) > 1 else 100.0
    l_ = float(args[2]) if len(args) > 2 else default_light
    return h, s, l_


async def run_command(sess: Session, cmd: str, args: list[str]) -> bool:
    lt = sess.light
    if cmd == "on":
        await lt.onoff(True)
        print("   Turned on.")
    elif cmd == "off":
        await lt.onoff(False)
        print("   Turned off.")
    elif cmd in ("brightness", "b", "bri"):
        v = await lt.set_lightness(float(args[0]))
        print(f"   Brightness: {v:.0f}%")
    elif cmd in ("temperature", "temp", "t", "ct"):
        if not lt.has(CTL):
            print("   This bulb has no color temperature (Light CTL) model.")
        else:
            k = await lt.set_temperature(int(args[0]))
            print(f"   Color temperature: {k} K")
    elif cmd in ("color", "c"):
        if not lt.has(HSL):
            print("   This bulb has no color (Light HSL) model.")
        else:
            c = parse_color(args, 100.0 if lt.native_units else 50.0)
            if c is None:
                print("   Example: color red | color #ff8800 | color 240 100 50")
            else:
                h, s, l_ = await lt.set_hsl(*c)
                print(f"   Color: hue={h:.0f}°, saturation={s:.0f}%, lightness={l_:.0f}%")
    elif cmd == "status":
        if lt.has(ONOFF):
            print(f"   On: {'yes' if await lt.get_onoff() else 'no'}")
        if lt.has(LIGHTNESS):
            print(f"   Brightness: {await lt.get_lightness():.0f}%")
        print(f"   Bulb value ranges: {lt.describe_ranges()}")
    elif cmd == "models":
        for el in sess.node.elements:
            print(f"   Element {el.index} (0x{el.address:04x}): "
                  + ", ".join(model_name(m) for m in el.models))
    elif cmd == "unprovision":
        if await yes("The bulb will be removed from your network and factory reset. Are you sure?"):
            await node_reset(sess.stack, sess.node)
            sess.cfg.remove_node(sess.node)
            print("   The bulb was reset and removed from the configuration.")
            return False
    elif cmd in ("exit", "quit", "q"):
        return False
    else:
        print("""   Commands:
     on | off
     brightness <0-100>
     temp <Kelvin, e.g. 2700>
     color <name | #RRGGBB | hue saturation [lightness]>   (names: """ + ", ".join(COLORS) + """)
     status | models | unprovision | exit""")
    return True


async def menu(sess: Session, verbose: bool) -> None:
    title("Control menu  (type ? for help)")
    await run_command(sess, "?", [])
    while True:
        try:
            line = await ask("lamp>")
        except EOFError:
            break
        if not line:
            continue
        cmd, *args = line.replace("%", " ").split()
        try:
            if not await run_command(sess, cmd, args):
                break
        except (ValueError, IndexError):
            print("   Missing or invalid value.")
        except (ConnectionError, TimeoutError) as err:
            print(f"   {err}  Reconnecting...")
            await sess.close()
            new = await open_session(sess.cfg, sess.node, verbose)
            sess.conn, sess.stack, sess.light = new.conn, new.stack, new.light


async def main() -> None:
    ap = argparse.ArgumentParser(description="LEDVANCE Bluetooth Mesh bulb control")
    ap.add_argument("command", nargs="?", default="")
    ap.add_argument("args", nargs="*")
    ap.add_argument("--config", default=os.path.join(HERE, "mesh_config.json"))
    ap.add_argument("--mac", default=None)
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()

    cfg = MeshConfig(a.config)
    if a.mac:
        cfg.target_mac = a.mac.upper()
        cfg.save()
    mac = cfg.target_mac.upper()
    node = next((n for n in cfg.nodes if n.mac.upper() == mac), cfg.nodes[0] if cfg.nodes else None)

    if a.command == "setup" or node is None:
        if node is not None:
            print(f"   Note: the configuration already has a bulb (0x{node.unicast:04x}); "
                  "setting up again will delete the old entry.")
            if not await yes("Continue?"):
                return
            cfg.remove_node(node)
        sess = await wizard(cfg, mac, a.verbose)
    else:
        print(f"Bulb: {node.mac} (address 0x{node.unicast:04x})")
        sess = await open_session(cfg, node, a.verbose)
        if not node.configured:
            await configure(sess, ConsoleUI())

    try:
        if a.command and a.command != "setup":
            await run_command(sess, a.command.lower(), [x.strip("%") for x in a.args])
        else:
            await menu(sess, a.verbose)
    finally:
        await sess.close()


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nExited.")
