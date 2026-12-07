from . import ui_kit as ui

try:
    import pystray
except ImportError:
    pystray = None


class Tray:
    def __init__(self, app):
        self.app = app
        self.icon = None
        if pystray is None:
            return
        q = app.call_soon

        def act(fn):
            return lambda icon, item: q(fn)

        def modes():
            items = [pystray.MenuItem(m["name"], act(lambda mid=m["id"]: app.apply_mode(mid)))
                     for m in app.store.modes]
            return tuple(items) or (pystray.MenuItem("(no modes)", None, enabled=False),)

        menu = pystray.Menu(
            pystray.MenuItem("Open Lamp Control window", act(app.show_main), default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Turn on", act(lambda: app.power(True))),
            pystray.MenuItem("Turn off", act(lambda: app.power(False))),
            pystray.MenuItem("Modes", pystray.Menu(modes)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Widget", act(app.toggle_widget),
                             checked=lambda item: bool(app.store.settings.get("widget"))),
            pystray.MenuItem("Quit", act(app.quit)),
        )
        self.icon = pystray.Icon("LampControl", ui.app_icon(64), "Lamp Control", menu)

    @property
    def available(self) -> bool:
        return self.icon is not None

    def start(self) -> None:
        if self.icon:
            self.icon.run_detached()

    def set_title(self, text: str) -> None:
        if self.icon:
            try:
                self.icon.title = text[:120]
            except Exception:
                pass

    def refresh(self) -> None:
        if self.icon:
            try:
                self.icon.update_menu()
            except Exception:
                pass

    def notify(self, text: str) -> None:
        if self.icon:
            try:
                self.icon.notify(text, "Lamp Control")
            except Exception:
                pass

    def stop(self) -> None:
        if self.icon:
            try:
                self.icon.stop()
            except Exception:
                pass
