import ctypes
import os
import socket
import sys
import threading
from typing import Callable

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 47815
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "LampControl"
IS_WIN = sys.platform == "win32"


def send_to_running(message: str) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.6) as s:
            s.sendall(message.encode("utf-8"))
        return True
    except OSError:
        return False


def serve_instance(on_message: Callable[[str], None]) -> socket.socket | None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if IS_WIN and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        srv.bind(("127.0.0.1", PORT))
    except OSError:
        srv.close()
        return None
    srv.listen(4)

    def loop():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            with c:
                c.settimeout(1)
                try:
                    data = c.recv(512).decode("utf-8", "replace").strip()
                except OSError:
                    continue
            if data:
                on_message(data)

    threading.Thread(target=loop, name="instance", daemon=True).start()
    return srv


def autostart_command() -> str:
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(w):
        exe = w
    return f'"{exe}" "{os.path.join(HERE, "lamp_control.pyw")}" --background'


def autostart_enabled() -> bool:
    if not IS_WIN:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
        return True
    except OSError:
        return False


def set_autostart(on: bool) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass


def dpi_aware() -> None:
    if not IS_WIN:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LampControl.Desktop")
    except Exception:
        pass


def _hwnd(win) -> int:
    win.update_idletasks()
    return ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()


def style_window(win, caption: str | None = None, rounded: bool = True, border: str | None = None) -> None:
    if not IS_WIN:
        return
    try:
        hwnd = _hwnd(win)
        dwm = ctypes.windll.dwmapi

        def attr(code: int, value: int) -> None:
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(hwnd, code, ctypes.byref(v), ctypes.sizeof(v))
        attr(20, 1)
        def colorref(c: str) -> int:
            c = c.lstrip("#")
            return int(c[4:6] + c[2:4] + c[0:2], 16)
        if caption:
            attr(35, colorref(caption))
        if border:
            attr(34, colorref(border))
        if rounded:
            attr(33, 2)
    except Exception:
        pass


def work_area(win) -> tuple[int, int, int, int]:
    if IS_WIN:
        try:
            class RECT(ctypes.Structure):
                _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
            r = RECT()
            ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)
            return r.l, r.t, r.r, r.b
        except Exception:
            pass
    return 0, 0, win.winfo_screenwidth(), win.winfo_screenheight()


def virtual_screen(win) -> tuple[int, int, int, int]:
    if IS_WIN:
        try:
            gm = ctypes.windll.user32.GetSystemMetrics
            x, y, w, h = gm(76), gm(77), gm(78), gm(79)
            if w and h:
                return x, y, x + w, y + h
        except Exception:
            pass
    return 0, 0, win.winfo_screenwidth(), win.winfo_screenheight()
