"""kosaksi.co's own app window: a real native window (Apple's web view on a Mac, Microsoft Edge WebView2 on
Windows), not a browser tab. No tabs, no address bar, its own Dock / taskbar icon.

Closing the window: the first time, kosaksi.co asks whether to keep running in the background (your games
still show, like Discord itself) or to quit, and remembers the answer (Settings can change it). In the background,
bring it back from the tray / menu-bar icon, the Dock, or by opening kosaksi.co again. Quit really quits.

Optional: if the window can't be made (missing library, no WebView2), app.py falls back to the old way.
"""
import os
import sys
import threading

TITLE = "kosaksi.co"
SIZE = (1320, 860)
MIN_SIZE = (1040, 680)
BACKGROUND = "#0b0a10"     # the panel's own background, so the window never flashes white while loading


def available():
    try:
        import webview  # noqa: F401
        return True
    except Exception:
        return False


class AppWindow:
    def __init__(self, url, storage_dir=None, close_choice=None, on_quit=None):
        self.url = url
        self.storage_dir = storage_dir
        self.close_choice = close_choice      # () -> "background", "quit" or None (not asked yet)
        self.on_quit = on_quit                # quits kosaksi.co for real (stops the card first)
        self.window = None
        self.quitting = False
        self.shown = threading.Event()        # set once the window exists and has loaded

    # ---- what the rest of the app calls (safe from any thread) ----
    def show(self):
        w = self.window
        if not w:
            return False
        try:
            w.show()
            w.restore()
            if sys.platform == "darwin":
                self._bring_to_front()
            return True
        except Exception as e:
            print("couldn't show the window:", e, file=sys.stderr)
            return False

    def hide(self):
        w = self.window
        if not w:
            return False
        try:
            w.hide()
            return True
        except Exception:
            return False

    def quit(self):
        """Close for real (used by Quit)."""
        self.quitting = True
        w = self.window
        if w:
            try:
                w.destroy()
            except Exception:
                pass

    # ---- inside ----
    def _closing(self):
        if self.quitting:
            return True
        try:
            choice = self.close_choice() if self.close_choice else "background"
        except Exception:
            choice = "background"
        if choice == "quit" and self.on_quit:
            self.quitting = True
            self.hide()
            threading.Thread(target=self.on_quit, daemon=True).start()     # stops the card, then exits
            return False
        if choice is None:
            # not asked yet: the page asks (keep running or quit). If it can't, hide as before.
            threading.Thread(target=self._ask, daemon=True).start()
            return False
        # the close button hides the window; kosaksi.co keeps running so your game stays on Discord
        try:
            self.window.hide()
        except Exception:
            return True
        return False

    def _ask(self):
        try:
            if self.window.evaluate_js("window.kosaksiAskClose ? kosaksiAskClose() : false") is True:
                return
        except Exception:
            pass
        self.hide()

    def _bring_to_front(self):
        try:
            import AppKit
            from PyObjCTools import AppHelper
            AppHelper.callAfter(lambda: AppKit.NSApp().activateIgnoringOtherApps_(True))
        except Exception:
            pass

    def _mac_dock_and_quit(self):
        """Mac: clicking the Dock icon brings the hidden window back; Cmd+Q and Quit from the Dock really quit."""
        try:
            import objc
            from webview.platforms import cocoa
            delegate = cocoa.BrowserView.AppDelegate
            me = self

            def reopen(self_, app, has_visible):
                me.show()
                return True

            original = delegate.applicationShouldTerminate_

            def terminate(self_, app):
                me.quitting = True
                return original(self_, app)

            objc.classAddMethods(delegate, [
                objc.selector(reopen, selector=b"applicationShouldHandleReopen:hasVisibleWindows:", signature=b"Z@:@Z"),
                objc.selector(terminate, selector=b"applicationShouldTerminate:", signature=b"Q@:@"),
            ])
        except Exception as e:
            print("Dock reopen unavailable:", e, file=sys.stderr)

    def run(self, on_started=None, hidden=False):
        """Makes the window and runs it on this (main) thread until kosaksi.co quits. False if it couldn't."""
        try:
            import webview
            try:
                webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True     # links and Discord login: your browser
                webview.settings["ALLOW_DOWNLOADS"] = True
            except Exception:
                pass
            self.window = webview.create_window(
                TITLE, self.url.rstrip("/") + "/?app=1", width=SIZE[0], height=SIZE[1], min_size=MIN_SIZE,
                background_color=BACKGROUND, text_select=False, confirm_close=False, zoomable=False,
                hidden=hidden)
            self.window.events.closing += self._closing
            self.window.events.loaded += lambda *a: self.shown.set()
            if sys.platform == "darwin":
                self._mac_dock_and_quit()
            kw = {"private_mode": False}                    # keep the panel's own settings between launches
            if self.storage_dir:
                os.makedirs(self.storage_dir, exist_ok=True)
                kw["storage_path"] = self.storage_dir
            if sys.platform == "win32":
                kw["gui"] = "edgechromium"
            webview.start(on_started, **kw)
            return True
        except Exception as e:
            print("app window unavailable:", e, file=sys.stderr)
            self.window = None
            return False


def check():
    """For --selftest: the window library and this computer's web view are inside the app."""
    import webview  # noqa: F401
    if sys.platform == "darwin":
        from webview.platforms import cocoa  # noqa: F401
        import WebKit  # noqa: F401
        return "Apple WebKit"
    if sys.platform == "win32":
        from webview.platforms import edgechromium  # noqa: F401
        return "Edge WebView2"
    return "library only"


def smoke(timeout=25):
    """For --selftest: really opens a hidden window, waits for it to load a page, closes it. True if it did."""
    import webview
    done = threading.Event()
    w = webview.create_window(TITLE, html="<!doctype html><title>ok</title><p>kosaksi.co</p>", hidden=True,
                              background_color=BACKGROUND)

    def loaded(*a):
        done.set()
        w.destroy()
    w.events.loaded += loaded

    def watchdog():
        if not done.wait(timeout):
            try:
                w.destroy()
            except Exception:
                pass
    kw = {"gui": "edgechromium"} if sys.platform == "win32" else {}
    webview.start(lambda: threading.Thread(target=watchdog, daemon=True).start(), **kw)
    return done.is_set()
