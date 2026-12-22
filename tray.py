"""The kosaksi.co icon in the Windows system tray / Mac menu bar: shows what's on your profile, Open, Quit.

Optional: if the icon can't be shown (missing library, no desktop), kosaksi.co runs exactly as before.
On a Mac the icon must run on the main thread, so app.main() hands the main thread to run() there.
"""
import os
import sys


# Set by the app: TOGGLE_HIDDEN() hides or shows the card on Discord, IS_HIDDEN() says which it is now.
TOGGLE_HIDDEN = None
IS_HIDDEN = None


def available():
    try:
        import pystray  # noqa: F401
        from PIL import Image  # noqa: F401
        return True
    except Exception:
        return False


def _image(res_dir):
    from PIL import Image
    for name in ("tray.png", "icon.png"):
        path = os.path.join(res_dir, "assets", name)
        if os.path.exists(path):
            img = Image.open(path).convert("RGBA")
            return img.resize((64, 64))
    img = Image.new("RGBA", (64, 64), (255, 79, 163, 255))
    return img


def build(res_dir, open_window, quit_app, status):
    """The icon object (not running yet). status() -> one line about what's on your profile."""
    import pystray
    menu = pystray.Menu(
        pystray.MenuItem("Open kosaksi.co", lambda icon, item: open_window(), default=True),
        pystray.MenuItem(lambda item: status(), None, enabled=False),
        pystray.MenuItem("Hide from Discord", lambda icon, item: TOGGLE_HIDDEN and TOGGLE_HIDDEN(),
                         checked=lambda item: bool(IS_HIDDEN and IS_HIDDEN()), visible=lambda item: TOGGLE_HIDDEN is not None),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit kosaksi.co", lambda icon, item: (icon.stop(), quit_app())),
    )
    return pystray.Icon("kosaksi.co", _image(res_dir), "kosaksi.co", menu)


def run(res_dir, open_window, quit_app, status):
    """Shows the icon and blocks until it's closed. False if it couldn't be shown at all."""
    try:
        icon = build(res_dir, open_window, quit_app, status)
    except Exception as e:
        print("tray icon unavailable:", e, file=sys.stderr)
        return False
    try:
        icon.run()
        return True
    except Exception as e:
        print("tray icon stopped:", e, file=sys.stderr)
        return False


def run_beside_window(res_dir, open_window, quit_app, status):
    """Mac, with kosaksi.co's own window: the window owns the main thread, so the menu-bar icon is made there too
    and joins the window's loop."""
    try:
        from PyObjCTools import AppHelper
    except Exception as e:
        print("tray icon unavailable:", e, file=sys.stderr)
        return False

    def make():
        try:
            build(res_dir, open_window, quit_app, status).run_detached()
        except Exception as e:
            print("tray icon unavailable:", e, file=sys.stderr)
    AppHelper.callAfter(make)
    return True
