import logging
import os
import sys
from logging.handlers import RotatingFileHandler

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def parse_command(args: list[str]) -> str:
    if "--on" in args:
        return "on"
    if "--off" in args:
        return "off"
    if "--mode" in args:
        i = args.index("--mode")
        if i + 1 < len(args):
            return f"mode:{args[i + 1]}"
    if "--widget" in args:
        return "widget"
    if "--background" in args:
        return "noop"
    return "show"


def setup_logging() -> None:
    h = RotatingFileHandler(os.path.join(HERE, "lamp_control.log"), maxBytes=256_000, backupCount=1, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    root = logging.getLogger()
    root.addHandler(h)
    root.setLevel(logging.INFO)
    if sys.stderr is None:
        sys.stderr = h.stream
    if sys.stdout is None:
        sys.stdout = h.stream


def main() -> None:
    args = sys.argv[1:]
    cmd = parse_command(args)
    from app.system import dpi_aware, send_to_running, serve_instance
    if send_to_running(cmd):
        return
    setup_logging()
    dpi_aware()

    import tkinter as tk

    from app.controller import LampController
    from app.application import App
    from app.store import Store

    store = Store(os.path.join(HERE, "lamp_control_data.json"))
    ctl = LampController(os.path.join(HERE, "mesh_config.json"), store.settings)
    root = tk.Tk()
    root.withdraw()
    app = App(root, store, ctl, start_hidden=cmd != "show")
    serve_instance(lambda msg: app.call_soon(lambda: app.handle_command(msg)))
    ctl.start()
    if cmd not in ("show", "noop"):
        app.handle_command(cmd)
    logging.getLogger("lamp_control").info("Lamp Control started")
    root.mainloop()
    try:
        root.destroy()
    except tk.TclError:
        pass


if __name__ == "__main__":
    main()
