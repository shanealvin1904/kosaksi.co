"""kosaksi.co: show any game on your Discord profile with poster art and a timer.

Run:  python app.py   (then the control panel opens; the built app opens in its own window)
"""
import base64
import binascii
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

# Packaged apps carry their own list of trusted certificates (certifi), so https works on every computer,
# not only ones that happen to have Python's certificates installed.
try:
    import certifi
    if not os.environ.get("SSL_CERT_FILE") and os.path.exists(certifi.where()):
        os.environ["SSL_CERT_FILE"] = certifi.where()
except ImportError:
    pass

import dna
import edition
import finder
import glow
import games_db
import game_icons
import journal
import moments
import social
import stats
import appwindow
import tray
import updater
if edition.EDITION:
    updater.CHANNEL = edition.EDITION["channel"]
    if edition.EDITION.get("repo"):
        try:
            from _bundled import UPDATE_TOKEN as _UPDATE_TOKEN   # the edition's read-only key, added by its build
        except Exception:
            _UPDATE_TOKEN = ""
        updater.use_repo(edition.EDITION["repo"], _UPDATE_TOKEN)
from discord_auth import AuthError, DiscordAuth
from discord_ipc import DiscordIPC, DiscordIPCError

FROZEN = getattr(sys, "frozen", False)          # True inside the .exe / .app build
HERE = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))
RES = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))   # bundled web files


def _data_dir():
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    d = os.path.join(base, "kosaksi.co")
    os.makedirs(d, exist_ok=True)
    return d


CONFIG_PATH = os.path.join(_data_dir(), "config.json")
games_db.PROBLEM_LOG = os.path.join(_data_dir(), "problems.log")     # upload and GIF problems, to trace them
_OLD_CONFIG = os.path.join(HERE, "config.json")   # earlier versions kept it next to the app
if not os.path.exists(CONFIG_PATH) and os.path.exists(_OLD_CONFIG):
    try:
        import shutil
        shutil.copy(_OLD_CONFIG, CONFIG_PATH)
    except OSError:
        pass
PORT = 7878
IS_WINDOWS = sys.platform == "win32"

# kosaksi.co's own Discord Application ID, used for "Log in with Discord" and as the default.
# Create it once at https://discord.com/developers/applications (name it "kosaksi.co") and paste the ID here.
KOSAKSI_APP_ID = "1582012219107975180"
COMPAT_RETRY = 600   # seconds the classic card is used after Discord rejects the newer fields, before trying again
APP_VERSION = "1.11.0"   # a newer kosaksi.co replaces an older one that is still running
SLEEP_GAP = 90                 # seconds with no tick = the computer slept
CLOSE_ACTIONS = ("background", "quit")   # what closing the window does (asked the first time)
STILL_PLAYING_HOURS = 4        # hand-started sessions ask "Still playing?" and stop after this
STILL_PLAYING_WARN = 15 * 60   # start asking this long before

DEFAULT_CONFIG = {
    "client_id": "",          # Discord Application ID
    "rawg_key": "",           # optional, unlocks RAWG's 500k-game database
    "sgdb_key": "",           # optional, unlocks SteamGridDB community posters
    "auto_detect": True,      # start/stop automatically when a saved game's .exe runs
    "library": [],            # saved games
    "account": None,          # Discord account confirmed at login: id, username, global_name, avatar
    "auth": None,             # Discord login tokens (access/refresh); never sent to the page
}

# Built-in posters ship in assets/posters. Discord needs a public link, so the bundled file is uploaded to ImgBB
# once and the link remembered. (Never a GitHub link: Discord could show the card as "GitHub".)
POSTER_DIR = os.path.join(RES, "assets", "posters")


def builtin_posters(genres="", name=""):
    """The theme designs, best match for this game first (matched on its store genres and title)."""
    try:
        with open(os.path.join(POSTER_DIR, "catalog.json"), encoding="utf-8") as f:
            cat = json.load(f)
    except (OSError, ValueError):
        return []
    words = {w.strip().lower() for w in re.split(r"[,/]", genres or "") if w.strip()}
    title = (name or "").lower()
    for i, p in enumerate(cat):
        hits = [g for g in p.get("genres", []) if g.lower() in words or (len(g) > 3 and g.lower() in title)]
        p["match"] = hits
        p["_order"] = (-len(hits), i)
    cat.sort(key=lambda p: p.pop("_order"))
    return cat


# ---------------------------------------------------------------- game art, fetched for the poster maker
# Browsers won't let a page read pixels from other sites' images, so the panel asks kosaksi.co to fetch
# them. Only public https images; addresses on this computer or the home network are refused.
_IMG_CACHE = {}
_IMG_MAX = 8 * 1024 * 1024


def _public_host(host):
    import ipaddress
    import socket
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return bool(infos)


def fetch_image(url):
    import urllib.request
    if url in _IMG_CACHE:
        return _IMG_CACHE[url]
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname or not _public_host(p.hostname):
        raise ValueError("Only public https images can be used.")

    class Safe(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            q = urlparse(newurl)
            if q.scheme != "https" or not q.hostname or not _public_host(q.hostname):
                raise ValueError("Image redirected somewhere unsafe.")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = urllib.request.build_opener(Safe)
    with opener.open(urllib.request.Request(url, headers=games_db.UA), timeout=12) as r:
        data = r.read(_IMG_MAX + 1)
    t = games_db.image_type(data)
    if len(data) > _IMG_MAX or not t:
        raise ValueError("That isn't an image kosaksi.co can use.")
    if len(_IMG_CACHE) > 60:
        _IMG_CACHE.pop(next(iter(_IMG_CACHE)))
    _IMG_CACHE[url] = (data, t[1])
    return data, t[1]


REDIRECT_URI = "http://127.0.0.1:%d/auth/callback"   # must be registered in the Discord app's OAuth2 settings


# ---------------------------------------------------------------- config
def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


_SAVE_LOCK = threading.Lock()


def save_config(cfg):
    with _SAVE_LOCK:                  # the app and the Friends sync both save; one at a time
        _save_config(cfg)


def _save_config(cfg):
    tmp = CONFIG_PATH + ".tmp"
    # the file holds the Discord login, so only this user may read it
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, CONFIG_PATH)
    if not IS_WINDOWS:
        try:
            os.chmod(CONFIG_PATH, 0o600)
        except OSError:
            pass


# ---------------------------------------------------------------- processes
# ---------------------------------------------------------------- linking an .exe
ALIASES = {  # common short exe names -> real game titles
    "gta5": "Grand Theft Auto V", "gtav": "Grand Theft Auto V", "gta6": "Grand Theft Auto VI",
    "gtavi": "Grand Theft Auto VI", "gta_sa": "Grand Theft Auto: San Andreas", "gtaiv": "Grand Theft Auto IV",
    "rdr2": "Red Dead Redemption 2", "r5apex": "Apex Legends", "valorant": "Valorant",
    "cs2": "Counter-Strike 2", "csgo": "Counter-Strike: Global Offensive", "fortniteclient-win64-shipping": "Fortnite",
    "eldenring": "Elden Ring", "cyberpunk2077": "Cyberpunk 2077", "witcher3": "The Witcher 3: Wild Hunt",
    "rocketleague": "Rocket League", "overwatch": "Overwatch 2", "dota2": "Dota 2", "tslgame": "PUBG: Battlegrounds",
    "minecraft": "Minecraft", "javaw": "Minecraft", "fc25": "EA Sports FC 25", "fc26": "EA Sports FC 26",
    "bf2042": "Battlefield 2042", "re4": "Resident Evil 4", "forzahorizon5": "Forza Horizon 5",
    "rainbowsix": "Tom Clancy's Rainbow Six Siege", "leagueclient": "League of Legends",
    "league of legends": "League of Legends", "genshinimpact": "Genshin Impact", "bg3": "Baldur's Gate 3",
}
_JUNK = {"win64", "win32", "x64", "x86", "shipping", "launcher", "game", "client", "dx11", "dx12", "vulkan", "steam", "epic", "retail"}
_BAD_PRODUCT = ("unreal engine", "unity", "launcher", "microsoft", "bootstrapper", "setup", "java", "electron")


def _clean_filename(stem):
    key = stem.lower()
    if key in ALIASES:
        return ALIASES[key]
    t = re.sub(r"([a-z])([A-Z])", r"\1 \2", stem)
    t = re.sub(r"[_\-.]+", " ", t)
    words = [w for w in t.split() if w.lower() not in _JUNK]
    return " ".join(words) or stem


def exe_version_strings(path):
    """Read ProductName / FileDescription from a Windows .exe (what Task Manager shows)."""
    out = {}
    if sys.platform != "win32":
        return out
    try:
        import ctypes
        from ctypes import wintypes
        ver = ctypes.windll.version
        size = ver.GetFileVersionInfoSizeW(path, None)
        if not size:
            return out
        buf = ctypes.create_string_buffer(size)
        ver.GetFileVersionInfoW(path, 0, size, buf)
        ptr, ln = ctypes.c_void_p(), wintypes.UINT()
        langs = []
        if ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(ln)) and ln.value >= 4:
            arr = (ctypes.c_ushort * 2).from_address(ptr.value)
            langs.append("%04x%04x" % (arr[0], arr[1]))
        langs += ["040904b0", "040904e4", "000004b0"]
        for key in ("ProductName", "FileDescription"):
            for lg in langs:
                if ver.VerQueryValueW(buf, "\\StringFileInfo\\%s\\%s" % (lg, key), ctypes.byref(ptr), ctypes.byref(ln)) and ln.value:
                    v = ctypes.wstring_at(ptr.value, ln.value).strip("\x00 ").strip()
                    if v:
                        out[key] = v
                        break
    except Exception:
        pass
    return out


IS_WIN, IS_MAC = sys.platform == "win32", sys.platform == "darwin"


def mac_app_info(path):
    """For a macOS .app bundle: the real program name (what runs) and the display name."""
    import plistlib
    info = {}
    try:
        with open(os.path.join(path, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
    except (OSError, ValueError, plistlib.InvalidFileException):
        pass
    stem = os.path.splitext(os.path.basename(path.rstrip("/")))[0]
    return {"exec": info.get("CFBundleExecutable") or stem,
            "name": info.get("CFBundleDisplayName") or info.get("CFBundleName") or stem}


def idle_seconds():
    """Seconds since the last keyboard or mouse input on this computer, or None if it can't be told.
    (A game controller doesn't count, which is why only games started by hand pause when you're away.)"""
    try:
        import ctypes
        if IS_WIN:
            class LASTINPUTINFO(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
            li = LASTINPUTINFO()
            li.cbSize = ctypes.sizeof(li)
            if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
                return None
            return ((ctypes.windll.kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000.0
        if IS_MAC:
            cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
            f = cg.CGEventSourceSecondsSinceLastEventType
            f.restype, f.argtypes = ctypes.c_double, [ctypes.c_int32, ctypes.c_uint32]
            return float(f(1, 0xFFFFFFFF))       # combined session state, any input event
    except Exception:
        return None
    return None


AWAY_CHOICES = (0, 5, 10, 15, 30, 60)    # minutes; 0 = never pause


def party_of(g):
    """[in the party, party size] for the card, or None. A size of 2 to 99; you count as one."""
    try:
        size, cap = int(g.get("party_size") or 0), int(g.get("party_max") or 0)
    except (TypeError, ValueError):
        return None
    if cap < 2:
        return None
    cap = min(cap, 99)
    return [max(1, min(size or 1, cap)), cap]


def save_share_image(year, png_b64):
    """Save the Year in review card (a PNG made in the app) to the Downloads folder; returns where it went.
    The file name is made here from the year alone: nothing the page sends ends up in a path."""
    try:
        year = int(year)
    except (TypeError, ValueError):
        raise ValueError("That picture couldn't be saved.")
    if not 2000 <= year <= 2100:
        raise ValueError("That picture couldn't be saved.")
    name = "kosaksi.co %d in games" % year
    try:
        data = base64.b64decode(png_b64.split(",", 1)[-1], validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("That picture couldn't be saved.")
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) > 15 * 1024 * 1024:
        raise ValueError("That picture couldn't be saved.")
    folder = os.path.join(os.path.expanduser("~"), "Downloads")
    if not os.path.isdir(folder):
        folder = os.path.expanduser("~")
    base, n = os.path.join(folder, name), 1
    path = base + ".png"
    while os.path.exists(path):
        n += 1
        path = "%s (%d).png" % (base, n)
    with open(path, "wb") as f:
        f.write(data)
    return path


def _tidy(name):
    for mark in ("(TM)", "™", "®"):
        name = name.replace(mark, " ")
    return " ".join(name.split())


def link_target(path):
    """Return (process name to watch for, best guess of the game's title)."""
    path = path.rstrip("/\\")
    if path.lower().endswith(".app"):                       # macOS game
        info = mac_app_info(path)
        name = info["name"]
        title = ALIASES.get(name.lower()) or ALIASES.get(info["exec"].lower()) or _clean_filename(name)
        return info["exec"], _tidy(title)
    exe = os.path.basename(path)                             # Windows .exe (also Mac/Linux binaries)
    stem = os.path.splitext(exe)[0]
    if stem.lower() in ALIASES:
        return exe, ALIASES[stem.lower()]
    meta = exe_version_strings(path)
    for key in ("ProductName", "FileDescription"):
        v = meta.get(key, "")
        if v and len(v) > 2 and not any(b in v.lower() for b in _BAD_PRODUCT):
            return exe, _tidy(v)
    cleaned = _clean_filename(stem)       # generic names like "Game.exe" -> use the folder name
    if cleaned.lower() in ("", "game", "start", "play") or len(cleaned) < 3:
        cleaned = _clean_filename(os.path.basename(os.path.dirname(path)))
    return exe, cleaned


def guess_game(path):
    return link_target(path)[1]


_dialog_lock = threading.Lock()


def pick_exe_dialog():
    """Native 'Open file' window so the user can choose the game (.exe on Windows, .app on Mac)."""
    with _dialog_lock:
        if IS_MAC:
            # AppleScript dialogs give up after 2 minutes unless told otherwise; allow an hour
            script = ('with timeout of 3600 seconds\n'
                      'POSIX path of (choose file with prompt "Choose your game (the .app you open to play)" '
                      'default location (path to applications folder))\n'
                      'end timeout')
            res = subprocess.run(["osascript", "-e", 'tell application "System Events" to activate',
                                  "-e", script], capture_output=True, text=True)
            return res.stdout.strip().rstrip("/") if res.returncode == 0 else ""
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askopenfilename(parent=root, title="Choose your game's .exe",
                                          filetypes=[("Games / programs", "*.exe"), ("All files", "*.*")])
        root.destroy()
        return os.path.normpath(path) if path else ""


# ---------------------------------------------------------------- start at login (Windows + macOS)
# Windows: the standard per-user "Run" entry in the registry, like any installed app. (Older versions put a .vbs
# script in the Startup folder; antivirus tools treat a script there that starts an .exe as suspicious, so it is
# removed and replaced.)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "kosaksi.co"


def _winreg():
    import winreg
    return winreg


def startup_file():
    if IS_WIN:      # the old Startup-folder script, only ever looked up to remove it
        appdata = os.environ.get("APPDATA", "")
        return os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup", "kosaksi.co.vbs") if appdata else ""
    if IS_MAC:
        return os.path.expanduser("~/Library/LaunchAgents/co.kosaksi.liveactivity.plist")
    return ""


def startup_command():
    if FROZEN:
        return '"%s" --background' % sys.executable
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return '"%s" "%s" --background' % (pyw if os.path.exists(pyw) else sys.executable, os.path.join(HERE, "app.py"))


def startup_enabled():
    if IS_WIN:
        try:
            reg = _winreg()
            with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY) as k:
                return bool(reg.QueryValueEx(k, RUN_NAME)[0])
        except OSError:
            return False
    f = startup_file()
    return bool(f and os.path.exists(f))


def set_startup(enabled):
    f = startup_file()
    if IS_WIN:
        if f and os.path.exists(f):
            os.remove(f)                          # the old script: gone either way
        reg = _winreg()
        with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as k:
            if enabled:
                reg.SetValueEx(k, RUN_NAME, 0, reg.REG_SZ, startup_command())
            else:
                try:
                    reg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
        return
    if not f:
        raise OSError("Start at login works on Windows and macOS.")
    script = os.path.join(HERE, "app.py")
    launch = [sys.executable, "--background"] if FROZEN else [sys.executable, script, "--background"]
    if enabled:
        import plistlib
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "wb") as fh:
            plistlib.dump({"Label": "co.kosaksi.liveactivity", "RunAtLoad": True,
                           "ProgramArguments": launch,
                           "WorkingDirectory": HERE}, fh)
    elif os.path.exists(f):
        os.remove(f)


def parse_tasklist(out):
    """Program names from Windows `tasklist /fo csv /nh` output."""
    names = set()
    for line in out.splitlines():
        if line.startswith('"'):
            names.add(line.split('","')[0].strip('"').strip().lower())
    return names


def parse_ps(out):
    """Program names from macOS/Linux `ps -A -o comm=` output (full paths on macOS)."""
    return {os.path.basename(l.strip()).lower() for l in out.splitlines() if l.strip()}


def _win_processes():
    """Program names straight from Windows (no tasklist window, much lighter). None if it can't."""
    import ctypes
    from ctypes import wintypes
    psapi, k32 = ctypes.WinDLL("psapi"), ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    size = 2048
    while True:
        pids = (wintypes.DWORD * size)()
        got = wintypes.DWORD()
        if not psapi.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(got)):
            return None
        if got.value < ctypes.sizeof(pids):
            break
        size *= 2
    names = set()
    buf = ctypes.create_unicode_buffer(1024)
    for pid in pids[:got.value // ctypes.sizeof(wintypes.DWORD)]:
        h = k32.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            continue
        try:
            n = wintypes.DWORD(len(buf))
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                names.add(os.path.basename(buf.value).lower())
        finally:
            k32.CloseHandle(h)
    return names or None


def rotation_of(g):
    """The posters a game rotates through on Discord, if rotation is on and there are at least two."""
    rot = [u for u in (g.get("rotation") or []) if isinstance(u, str) and u.startswith("https://")]
    return rot if g.get("rotate") in ("session", "hour") and len(rot) >= 2 else []


def running_processes():
    try:
        if sys.platform == "win32":
            try:
                fast = _win_processes()
                if fast:
                    return fast
            except Exception:
                pass
            out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                                 creationflags=0x08000000).stdout
            return parse_tasklist(out)
        out = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True, text=True).stdout
        return parse_ps(out)
    except OSError:
        return set()


_app_names = {}


def discord_app_name(app_id):
    """Public name of a Discord Application (the bold title on the profile card)."""
    app_id = str(app_id).strip()
    if not app_id.isdigit():
        return None
    if app_id not in _app_names:
        try:
            data = games_db._get_json("https://discord.com/api/v10/applications/%s/rpc" % app_id, timeout=6)
            _app_names[app_id] = data.get("name")
        except Exception:
            return None
    return _app_names[app_id]


def _clip(text, n=128):
    text = (text or "").strip()
    if not text:
        return None
    if len(text) < 2:
        text += " "
    return text[:n]


NEWER_FIELDS = ("name", "status_display_type", "instance", "details_url", "state_url")
NEWER_ASSETS = ("large_url", "small_url")


def _classic(activity):
    """The card without the fields an older Discord may refuse (the game's name, clickable links)."""
    slim = {k: v for k, v in activity.items() if k not in NEWER_FIELDS}
    if "assets" in slim:
        slim["assets"] = {k: v for k, v in slim["assets"].items() if k not in NEWER_ASSETS}
    return slim


# ---------------------------------------------------------------- presence
class PresenceManager:
    """Owns the Discord connection, the current game, the timer and the slideshow."""

    def __init__(self):
        self.cfg = load_config()
        self.ipc = None
        self.game = None          # dict with game + options
        self.started_at = None
        self.frame_index = 0
        self.last_error = ""
        self.started_by_auto = False
        self.manual_since = None      # when a hand-started session was last confirmed
        self.compat_until = 0         # while set, send the classic card: this Discord rejected the newer fields
        self.hidden = False           # "Hide from Discord": the session goes on, the card is off your profile
        self.away_paused = False      # paused because you've been away from the computer for a while
        self.moment = None            # a milestone showing on the card for a few minutes: {id, text, until, ...}
        self.moment_log = []          # the latest milestones, newest last, for the panel to celebrate
        self._players = {}            # Steam app id -> (when asked, players right now or None)
        self._players_busy = set()
        self.social = social.Client(self.cfg, lambda: save_config(self.cfg))
        self.icons = game_icons.GameIcons(os.path.join(os.path.dirname(CONFIG_PATH), "discord_games.json"))
        self._bad_apps = set()        # game apps Discord wouldn't let us use: kosaksi.co's own app instead
        self._now_sent = 0            # when Friends was last told what you're playing
        self._auth = None
        self.auth_error = ""
        self.last_push = 0
        self.dismissed_exe = None     # game the user pressed Stop on; don't re-show until it closes
        self.exe_seen = False         # a hand-started game's program was seen running (so its closing ends it)
        self.running_exes = []
        self.lock = threading.RLock()
        self.journal = journal.Journal(os.path.join(os.path.dirname(CONFIG_PATH), "journal.json"))
        self.updates = updater.Updater(APP_VERSION, FROZEN, self.cfg.setdefault("updates", {}))
        threading.Thread(target=self._loop, daemon=True).start()

    # -- discord
    def _client(self, client_id):
        if self.ipc is None or self.ipc.client_id != client_id:
            if self.ipc:
                self.ipc.clear_activity()
                self.ipc.close()
            self.ipc = DiscordIPC(client_id)
        if not self.ipc.connected:
            self.ipc.connect()
        return self.ipc

    def default_client_id(self):
        return (self.cfg.get("client_id") or KOSAKSI_APP_ID or "").strip()

    def game_icon(self, g):
        """The game's own Discord app (so its logo shows beside your name), if Discord knows the game."""
        if not g or self.cfg.get("game_icons") is False:
            return None
        own = str(g.get("client_id") or "").strip()
        if own and own != self.default_client_id():
            return None                             # a Discord app picked for this game by hand wins
        found = self.icons.find(g)
        return found if found and found["id"] not in self._bad_apps else None

    def client_for(self, g):
        icon = self.game_icon(g)
        return icon["id"] if icon else (str(g.get("client_id") or "").strip() or self.default_client_id())

    def _send_card(self, g):
        """Send the card through the game's own Discord app; if Discord refuses that app, use kosaksi.co's."""
        cid = self.client_for(g)
        try:
            self._send(cid, self.build_activity(g))
        except DiscordIPCError as e:
            icon = self.game_icon(g)
            if not icon or icon["id"] != cid or "Discord desktop app is open" in str(e):
                raise
            self._bad_apps.add(cid)
            if self.ipc and self.ipc.client_id == cid:
                self.ipc.close()
                self.ipc = None
            self._send(self.client_for(g), self.build_activity(g))

    def _send(self, client_id, activity):
        """Send the card to Discord.
        - If the connection dropped (Discord was restarted), reconnect and try once more.
        - If Discord refuses one of the newer optional fields, send the classic card instead."""
        if self.hidden or self.away_paused:
            if self.ipc and self.ipc.connected:
                self.ipc.clear_activity()
            return
        activity = self._compat(activity)
        for attempt in (1, 2):
            ipc = self._client(client_id)           # raises a friendly error if Discord isn't open
            try:
                ipc.set_activity(activity)
                return
            except DiscordIPCError:
                if not ipc.connected:
                    if attempt == 1:
                        continue
                    raise
                slim = _classic(activity)
                if slim == activity:
                    raise
                ipc.set_activity(slim)
                # remember it for a while, then try the full card again: one hiccup must not strip the game's
                # name from the card for the rest of the session
                self.compat_until = time.time() + COMPAT_RETRY
                return

    @property
    def compat_mode(self):
        return time.time() < self.compat_until

    def _compat(self, activity):
        if self.compat_mode:
            return _classic(activity)
        return activity

    # -- login (Discord OAuth2)
    @property
    def logged_in(self):
        return bool(self.cfg.get("account") and (self.cfg.get("auth") or {}).get("access_token"))

    def auth(self):
        cid = self.default_client_id()
        if not cid:
            raise AuthError("kosaksi.co's Discord Application ID is missing.")
        if self._auth is None or self._auth.client_id != cid:
            self._auth = DiscordAuth(cid, REDIRECT_URI % PORT)
        return self._auth

    def begin_login(self):
        self.auth_error = ""
        return self.auth().begin()

    def finish_login(self, code, state):
        try:
            tokens, user = self.auth().finish(code, state)
        except AuthError as e:
            self.auth_error = str(e)
            raise
        with self.lock:
            self.cfg["auth"] = tokens
            self.cfg["account"] = user
            if not self.cfg.get("client_id"):
                self.cfg["client_id"] = self.default_client_id()
            save_config(self.cfg)
            self.auth_error = ""
        return user

    def refresh_login(self, force=False):
        """Keep the login fresh: renew a day before it expires. If Discord says no, log out."""
        tok = self.cfg.get("auth") or {}
        if not tok.get("refresh_token") or (not force and tok.get("expires_at", 0) - time.time() > 86400):
            return
        try:
            new = self.auth().refresh(tok["refresh_token"])
            user = self.auth().me(new["access_token"])
        except AuthError as e:
            if "Couldn't reach Discord" in str(e):
                return                         # offline: try again later
            self.auth_error = "Your Discord login ended. Please log in again."
            self.logout(revoke=False)
            return
        with self.lock:
            self.cfg["auth"], self.cfg["account"] = new, user
            save_config(self.cfg)

    def logout(self, revoke=True):
        tok = (self.cfg.get("auth") or {}).get("access_token")
        with self.lock:
            self.stop()
            self.cfg["account"] = None
            self.cfg["auth"] = None
            save_config(self.cfg)
        if self.social.joined:                # someone else may log in next: end the Friends session too
            threading.Thread(target=self.social._quietly, args=(self.social.leave,), daemon=True).start()
        if revoke and tok:
            threading.Thread(target=lambda: self.auth().revoke(tok), daemon=True).start()

    def builtin_link(self, pid):
        """A public https link for a built-in poster that Discord can show."""
        known = {p["id"]: p["id"] for p in builtin_posters() if re.fullmatch(r"[a-z0-9_-]+", str(p.get("id", "")))}
        if pid not in known:
            raise KeyError("Unknown poster.")
        pid = known[pid]                          # the catalog's own name, never the request's, opens the file
        cache = self.cfg.setdefault("poster_links", {})
        if cache.get(pid) and not games_db.discord_cant_show(cache[pid]):
            return cache[pid]
        with open(os.path.join(POSTER_DIR, pid + ".png"), "rb") as f:
            url = games_db.upload_image(f.read())
        cache[pid] = url
        save_config(self.cfg)
        return url

    def set_rotation(self, uid, urls=None, rotate=None):
        """Posters to take turns on Discord, and how often: "off", "session" or "hour"."""
        with self.lock:
            game = next((g for g in self.cfg.get("library", []) if g.get("uid") == uid), None)
            if not game:
                raise KeyError("That game isn't in your library.")
            if urls is not None:
                clean = []
                for u in urls:
                    u = str(u or "").strip()
                    if u.startswith("https://") and u not in clean:
                        clean.append(u[:600])
                game["rotation"] = clean[:12]
            if rotate is not None:
                game["rotate"] = rotate if rotate in ("off", "session", "hour") else "off"
            if rotation_of(game):
                game["style"] = "poster"
            save_config(self.cfg)
            if self.game and self.game.get("uid") == uid:
                for k in ("rotation", "rotate", "style"):
                    if k in game:
                        self.game[k] = game[k]
                self._push()
            return self.cfg["library"]

    def move_off_catbox(self):
        """Discord can't load images from catbox.moe (they show as a "?"). Copy any such picture, uploads and
        glowing posters alike, to ImgBB once and use the new link. Safe to run again: moved links are remembered."""
        with self.lock:
            moved = self.cfg.setdefault("moved_links", {})
            todo = set()
            for g in self.cfg.get("library", []):
                for u in [g.get("custom_image"), g.get("small_image")] + list((g.get("glow_cache") or {}).values()) + list(g.get("rotation") or []):
                    if u and games_db.discord_cant_show(u) and u not in moved:
                        todo.add(u)
            for u in (self.cfg.get("poster_links") or {}).values():
                if u and games_db.discord_cant_show(u) and u not in moved:
                    todo.add(u)
        new = {}
        for u in sorted(todo):
            try:
                new[u] = games_db.rehost(u)
            except ValueError as e:
                print("Couldn't move", u, "-", e)
        with self.lock:
            moved = self.cfg.setdefault("moved_links", {})
            moved.update(new)
            if not moved:
                return 0
            fix = lambda u: moved.get(u, u)
            changed = 0
            for g in self.cfg.get("library", []) + ([self.game] if self.game else []):
                for k in ("custom_image", "small_image"):
                    if g.get(k) in moved:
                        g[k] = fix(g[k]); changed += 1
                if g.get("glow_cache"):
                    g["glow_cache"] = {st: fix(u) for st, u in g["glow_cache"].items()}
                if g.get("rotation"):
                    g["rotation"] = [fix(u) for u in g["rotation"]]
            links = self.cfg.get("poster_links") or {}
            for pid in list(links):
                links[pid] = fix(links[pid])
            save_config(self.cfg)
            if self.game and new:
                self._push()                      # the Discord card shows the picture straight away
            return len(new)

    def _as_gif(self, url):
        """A SteamGridDB moving poster in WebP or APNG becomes a GIF on ImgBB, so Discord plays it. Done once per
        poster; if anything fails the original link is kept (Discord then shows it still)."""
        if not games_db.needs_gif(url):
            return url
        done = self.cfg.setdefault("gif_links", {})
        if done.get(url):
            return done[url]
        try:
            gif = glow.to_gif(fetch_image(url)[0])
        except Exception as e:
            games_db.log_problem("Moving poster %s: couldn't convert (%s)" % (url, e))
            return url                            # Discord then shows it still
        if not gif:
            return url                            # a still picture: nothing to convert
        # an upload problem is said out loud (set_poster shows it) rather than quietly saving a still poster
        done[url] = games_db.upload_image(gif)
        if len(done) > 200:
            done.pop(next(iter(done)))
        return done[url]

    def set_poster(self, uid, url):
        """Your preferred poster for a game (Letterboxd-style). An empty url resets it to the default."""
        url = self._as_gif(url)                   # slow part (download, convert, upload): outside the lock
        with self.lock:
            lib = self.cfg.get("library", [])
            game = next((g for g in lib if g.get("uid") == uid), None)
            if not game:
                raise KeyError("That game isn't in your library.")
            if url and games_db.discord_cant_show(url):
                moved = self.cfg.setdefault("moved_links", {})
                try:
                    moved[url] = moved.get(url) or games_db.rehost(url)
                    url = moved[url]
                except ValueError:
                    pass                              # keep the link; the background mover tries again later
            if game.get("glow_style") and url not in (game.get("glow_cache") or {}).values():
                for k in ("glow_source", "glow_style"):
                    game.pop(k, None)
            game["custom_image"] = url
            game["style"] = "poster"
            save_config(self.cfg)
            if self.game and self.game.get("uid") == uid:
                for k in ("glow_source", "glow_style"):
                    if k in game:
                        self.game[k] = game[k]
                    else:
                        self.game.pop(k, None)
                self.game["custom_image"] = url
                self.game["style"] = "poster"
                self.frame_index = 0
                self._push()                      # the Discord card changes straight away
            return lib

    def set_glow(self, uid, style):
        """An animated glowing frame round the game's poster ("off" puts the plain poster back)."""
        with self.lock:
            game = next((g for g in self.cfg.get("library", []) if g.get("uid") == uid), None)
            if not game:
                raise KeyError("That game isn't in your library.")
            source = game.get("glow_source") or game.get("custom_image") or game.get("poster") or ""
        if style == "off":
            back = game.get("glow_source", game.get("custom_image", ""))
            if back == game.get("poster"):
                back = ""
            for k in ("glow_source", "glow_style"):
                game.pop(k, None)
            return self.set_poster(uid, back)
        if style not in glow.STYLES:
            raise ValueError("Unknown glow style.")
        if not source:
            raise ValueError("This game has no poster to make glow yet. Pick one with Change poster first.")
        cache = game.setdefault("glow_cache", {})
        key = "%s|%s" % (style, source)
        url = cache.get(key)
        if not url:
            gif = glow.make(fetch_image(source)[0], style)       # slow part: outside the lock
            url = games_db.upload_image(gif)
            cache.clear()
            cache[key] = url
        with self.lock:
            game["glow_source"], game["glow_style"] = source, style
        return self.set_poster(uid, url)

    def set_backdrop(self, uid, url):
        """Your preferred backdrop: the wide banner on the game's page in kosaksi.co (Discord has no backdrop slot)."""
        with self.lock:
            lib = self.cfg.get("library", [])
            game = next((g for g in lib if g.get("uid") == uid), None)
            if not game:
                raise KeyError("That game isn't in your library.")
            game["backdrop"] = url
            save_config(self.cfg)
            if self.game and self.game.get("uid") == uid:
                self.game["backdrop"] = url
            return lib

    def _frames(self, g, now=None):
        style = g.get("style", "poster")
        poster = g.get("custom_image") or g.get("poster") or g.get("artwork")
        rot = rotation_of(g)
        if style == "poster" and rot:
            now = time.time() if now is None else now
            i = int(now // 3600) if g.get("rotate") == "hour" else int(g.get("rot_i") or 0)
            return [rot[i % len(rot)]]
        if style == "artwork":
            return [g.get("artwork") or poster]
        if style == "slideshow":
            return [poster] + [s for s in g.get("screenshots", []) if s]
        return [poster]

    def dna_badge(self, now=None):
        """{"image", "text"} for the Character DNA badge, if it's switched on and your DNA has formed."""
        if not self.cfg.get("dna_badge"):
            return None
        now = time.time() if now is None else now
        cached = getattr(self, "_dna_cache", None)
        if not cached or now - cached[0] > 600:
            d = dna.character_dna(self.journal.sessions(now))
            cached = self._dna_cache = (now, d)
        d = cached[1]
        if not d.get("ready"):
            return None
        c = d["character"]
        link = (self.cfg.get("emblem_links") or {}).get(c["id"])
        if not link:
            # first time: put it on ImgBB in the background; the badge appears once it's there. Never hand Discord
            # a GitHub link meanwhile: after a long session (when Character DNA unlocks) that showed up as "GitHub".
            self._host_emblem(c["id"])
            return None
        return {"image": link, "text": "Character DNA: %s · %d%%" % (c["name"], d["match"])}

    # -- your main: a video game character you play as, for every game or one per game
    def main_of(self, g=None):
        """The character id you main in this game (its own pick first, then your main for everything), or None."""
        for cid in ((g or {}).get("main"), self.cfg.get("main")):
            if cid in dna.BY_ID:
                return cid
        return None

    def main_badge(self, g):
        cid = self.main_of(g)
        if not cid or self.cfg.get("main_badge") is False:
            return None
        link = (self.cfg.get("emblem_links") or {}).get(cid)
        if not link:
            self._host_emblem(cid)                 # appears on the card once it's hosted
            return None
        c = dna.BY_ID[cid]
        return {"image": link, "text": "Main: %s · %s" % (c["name"], c["game"])}

    def set_main(self, cid, uid=None, badge=None):
        """Pick your main for every game (uid None) or for one game; empty clears it."""
        cid = cid if cid in dna.BY_ID else ""
        with self.lock:
            if badge is not None:
                self.cfg["main_badge"] = bool(badge)
            if uid:
                for g in self.cfg.get("library", []):
                    if g.get("uid") == uid:
                        g["main"] = cid
                if self.game and self.game.get("uid") == uid:
                    self.game["main"] = cid
            else:
                self.cfg["main"] = cid
            save_config(self.cfg)
            if self.game:
                self._push()
                self.tell_friends(self.game)
        self.social.later(self.social.send_profile, {"stats": self.friends_totals()})
        return dna.card(cid)

    def _host_emblem(self, cid):
        """Upload a character's emblem (packed inside the app) to ImgBB once, so Discord can always show it."""
        busy = self.__dict__.setdefault("_emblem_busy", set())
        if cid in busy or not re.fullmatch(r"[a-z0-9_-]+", cid or ""):
            return
        busy.add(cid)

        def work():
            try:
                with open(os.path.join(RES, "assets", "emblems", cid + ".png"), "rb") as f:
                    url = games_db.upload_image(f.read())
                with self.lock:
                    self.cfg.setdefault("emblem_links", {})[cid] = url
                    save_config(self.cfg)
                    if self.game:
                        self._push()                     # the badge appears straight away
            except (OSError, ValueError) as e:
                print("Couldn't host the", cid, "emblem:", e)
            finally:
                busy.discard(cid)
        threading.Thread(target=work, daemon=True).start()

    def build_activity(self, g):
        frames = [f for f in self._frames(g) if f]
        image = frames[self.frame_index % len(frames)] if frames else None
        act = {
            "type": 0,                       # "Playing"
            "name": _clip(g.get("name")),    # newer Discord clients may honour this; the app name is the fallback
            "status_display_type": 0,        # title = the game (the Discord Application's name)
            "state": _clip(g.get("status")), # optional extra line; empty = clean card like the screenshot
            "instance": False,
        }
        party = party_of(g)
        if party:                            # "Ranked (2 of 4)": Discord shows the party size after the extra line
            act["party"] = {"id": "kosaksi-" + str(g.get("uid") or g.get("name") or "game")[:100], "size": party}
            act["state"] = act["state"] or "Playing with friends"
        if g.get("timer", "elapsed") != "off":
            ts = {"start": int(self.started_at)}
            if g.get("timer") == "session" and g.get("session_minutes"):
                ts = {"start": int(self.started_at),
                      "end": int(self.started_at + 60 * float(g["session_minutes"]))}
            act["timestamps"] = ts
        assets = {}
        if image:
            assets["large_image"] = image
            assets["large_text"] = _clip(g.get("large_text") or g.get("name"))
        badge = self.main_badge(g) or self.dna_badge()
        if g.get("small_image"):
            assets["small_image"] = g["small_image"]
            assets["small_text"] = _clip(g.get("small_text") or "PC")
        elif badge:                      # your main (or Character DNA) in the corner of the poster
            assets["small_image"], assets["small_text"] = badge["image"], _clip(badge["text"])
        details = self.card_line(g)
        if details:
            act["details"] = _clip(details)
        link = moments.link_of(g)
        if link:                         # clicking the poster or the lines under the name opens this
            if "large_image" in assets:
                assets["large_url"] = link
            for line in ("details", "state"):
                if act.get(line):
                    act[line + "_url"] = link
        if assets:
            act["assets"] = assets
        buttons = []
        for b in g.get("buttons", [])[:2]:
            if b.get("label") and str(b.get("url", "")).startswith(("http://", "https://")):
                buttons.append({"label": b["label"][:32], "url": b["url"][:512]})
        if buttons:
            act["buttons"] = buttons
        return {k: v for k, v in act.items() if v is not None}

    # -- what makes the card feel alive: a milestone for a few minutes, otherwise the live player count
    def moments_mode(self):
        m = self.cfg.get("moments_mode")
        return m if m in moments.MODES else "card"

    def card_line(self, g, now=None):
        """The line just under the game's name: a fresh milestone, or how many others are playing, or nothing."""
        now = time.time() if now is None else now
        mo = self.moment
        if mo and now < mo["until"] and self.moments_mode() == "card" and mo.get("uid") == g.get("uid"):
            return mo["text"]
        if g.get("players"):
            sid = moments._steam_id(g)
            seen = self._players.get(sid) if sid else None
            return moments.player_line(g["players"], seen[1] if seen else None)
        return None

    def players_now(self, sid, now=None, wait=False):
        """Players on Steam right now for this game, asked again every few minutes (in the background unless wait)."""
        now = time.time() if now is None else now
        try:
            sid = int(sid)
        except (TypeError, ValueError):
            return None
        if sid <= 0:
            return None
        seen = self._players.get(sid)
        if (not seen or now - seen[0] >= moments.PLAYERS_EVERY) and sid not in self._players_busy:
            self._players_busy.add(sid)
            if seen is None:                       # remember we asked, so a slow answer isn't asked for twice
                self._players[sid] = (now, None)

            def work():
                try:
                    n = games_db.steam_players(sid)
                    with self.lock:
                        old = (self._players.get(sid) or (0, None))[1]
                        self._players[sid] = (now, n if n is not None else old)
                        g = self.game
                        if g and g.get("players") and moments._steam_id(g) == sid and n != old:
                            self._push()           # the new number shows straight away
                finally:
                    self._players_busy.discard(sid)
            if wait:
                work()
            else:
                threading.Thread(target=work, daemon=True).start()
        seen = self._players.get(sid)
        return seen[1] if seen else None

    def check_moments(self, now=None):
        """Look for a milestone the game you're playing just reached; celebrate it in the app and on the card."""
        now = time.time() if now is None else now
        if self.moments_mode() == "off":
            return None
        with self.lock:
            g = self.game
            if not g:
                return None
            sessions = self.journal.sessions(now)
            seen = set(self.cfg.get("moments_seen") or [])
            if not self.cfg.get("moments_ready"):
                # first run with moments: everything reached before now was reached without them
                seen |= moments.already_reached(sessions, now)
                seen |= {m["id"] for m in moments.detect(sessions, g, now)}
                self.cfg["moments_ready"] = True
                self.cfg["moments_seen"] = sorted(seen)[-2000:]
                save_config(self.cfg)
                return None
            fresh = [m for m in moments.detect(sessions, g, now) if m["id"] not in seen]
            if not fresh:
                return None
            self.cfg["moments_seen"] = (list(self.cfg.get("moments_seen") or []) + [m["id"] for m in fresh])[-2000:]
            save_config(self.cfg)
            try:
                minutes = int(self.cfg.get("moment_minutes") or 5)
            except (TypeError, ValueError):
                minutes = 5
            minutes = minutes if minutes in moments.MOMENT_MINUTES else 5
            for m in fresh:
                m["game"], m["uid"], m["poster"] = g.get("name"), g.get("uid"), g.get("custom_image") or g.get("poster")
            self.moment_log = (self.moment_log + fresh)[-12:]
            best = fresh[-1]                      # the biggest one reached just now goes on the card
            self.moment = dict(best, until=now + 60 * minutes)
            if self.moments_mode() == "card":
                self._push()
            return fresh

    # -- Diary and Friends
    def diary(self):
        return social.diary(self.journal.sessions(), self.cfg.get("library") or [], self.cfg.get("diary") or {})

    def save_entry(self, d):
        """Rate, heart or review a game in your diary; shared with friends if you've joined."""
        e = social.clean_entry(d)
        with self.lock:
            entries = self.cfg.setdefault("diary", {})
            entries[e["uid"]] = dict(e, updated=int(time.time()))
            save_config(self.cfg)
        row = next((x for x in self.diary() if x["uid"] == e["uid"]), dict(e, hours=0))
        self.social.later(self.social.send_entry, row)
        return row

    def set_top4(self, uids):
        uids = [str(u)[:120] for u in (uids or []) if u][:4]
        with self.lock:
            self.cfg["top4"] = uids
            save_config(self.cfg)
        self.social.later(self.social.send_profile, {"top4": self.top4()})
        return self.top4()

    def top4(self):
        rows = {x["uid"]: x for x in self.diary()}
        return [{"uid": u, "name": rows[u]["name"], "poster": rows[u]["poster"]} for u in self.cfg.get("top4") or []
                if u in rows]

    def friends_totals(self):
        rows = self.diary()
        d = dna.character_dna(self.journal.sessions())
        return {"hours": round(sum(x["hours"] for x in rows)), "games": sum(1 for x in rows if x["sessions"]),
                "dna": d["character"]["name"] if d.get("ready") else "", "main": self.cfg.get("main") or ""}

    def join_friends(self):
        tok = (self.cfg.get("auth") or {}).get("access_token")
        if not tok:
            raise social.SocialError("Log in with Discord first.", 401)
        me = self.social.join(tok)
        try:
            me = self.social.send_profile({"top4": self.top4(), "stats": self.friends_totals()})
        except social.SocialError:
            pass
        shared = [x for x in self.diary() if social.worth_sharing(x)]
        with self.social.lock:
            self.social.state["pending"] = [x["uid"] for x in shared]
        self.social.later(self.sync_friends, social.SYNC_AT_JOIN)
        if self.game:
            self.tell_friends(self.game)
        return me

    def sync_friends(self, most=20):
        """Send diary entries that couldn't be sent before, and keep your totals up to date."""
        pending = list(self.social.state.get("pending") or [])[:most]
        rows = {x["uid"]: x for x in self.diary()}
        for uid in pending:
            if uid in rows:
                self.social.send_entry(rows[uid])
            else:
                self.social._pending(uid, False)
        if time.time() - (self.social.state.get("totals_at") or 0) > 6 * 3600:
            self.social.send_profile({"stats": self.friends_totals(), "top4": self.top4()})
            with self.social.lock:
                self.social.state["totals_at"] = int(time.time())
                save_config(self.cfg)

    def start(self, game, auto=False):
        with self.lock:
            # Steam box art doesn't exist for every game; fall back to the header image.
            if game.get("source") == "Steam" and game.get("poster") and not game.get("custom_image"):
                if not games_db.url_exists(game["poster"]):
                    for alt in (game.get("header"), game.get("capsule"), game.get("artwork")):
                        if alt and games_db.url_exists(alt):
                            game["poster"] = alt
                            break
            same_game = self.game and self.game.get("uid") == game.get("uid")
            if not same_game and game.get("rotate") == "session" and rotation_of(game):
                lib_entry = next((g for g in self.cfg.get("library", []) if g.get("uid") == game.get("uid")), None)
                n = int((lib_entry or game).get("rot_i") or 0) + 1
                game["rot_i"] = n
                if lib_entry is not None:
                    lib_entry["rot_i"] = n
                    save_config(self.cfg)
            self.game = game
            self.journal.begin(game)          # counts as play time even if Discord isn't open
            if not same_game:
                self.tell_friends(game)       # friends see it even if Discord isn't open
            if not (same_game and game.get("keep_timer", True)) or not self.started_at:
                self.started_at = time.time()
            self.frame_index = 0
            if not same_game:
                self.exe_seen = False
            self.started_by_auto = auto
            self.manual_since = None if auto else time.time()
            if not auto:
                self.dismissed_exe = None
            try:
                self._send_card(game)
                self.last_error = ""
                self.last_push = time.time()
            except DiscordIPCError as e:
                self.last_error = str(e)
                raise

    def stop(self, user=False):
        with self.lock:
            if user and self.game and self.game.get("exe") and \
                    self.game["exe"].strip().lower() in self.running_exes:
                self.dismissed_exe = self.game["exe"].strip().lower()
            self.game = None
            self.started_at = None
            self.started_by_auto = False
            self.moment = None
            self.hidden = False               # "Hide from Discord" is for this session: the next game shows again
            self.away_paused = False
            self.exe_seen = False
            self.journal.end()
            self.tell_friends(None)
            if self.ipc:
                self.ipc.clear_activity()

    def tell_friends(self, game):
        """Friends see what you're playing now (never while it's hidden from Discord)."""
        if not self.social.joined:
            return
        self._now_sent = time.time()
        self.social.later(self.social.now_playing, dict(game, main=self.main_of(game) or "") if game and not self.hidden else None)

    def set_hidden(self, hidden):
        """Hide the card from Discord (or show it again) without ending the session or its timer."""
        with self.lock:
            was = self.hidden
            self.hidden = bool(hidden)
            if self.game and was != self.hidden:
                self.tell_friends(self.game)
            if self.hidden:
                if self.ipc and self.ipc.connected:
                    self.ipc.clear_activity()
            elif self.game:
                self._push()

    def set_live(self, status=None, party_size=None, party_max=None):
        """Change the extra line and party size of what's live now (and of its saved game), straight away."""
        with self.lock:
            if not self.game:
                raise KeyError("Nothing is live right now.")
            changes = {}
            if status is not None:
                changes["status"] = str(status).strip()[:64]
            if party_max is not None:
                changes["party_max"] = max(0, min(99, int(party_max or 0)))
            if party_size is not None:
                changes["party_size"] = max(0, min(99, int(party_size or 0)))
            self.game.update(changes)
            for g in self.cfg.get("library", []):
                if g.get("uid") == self.game.get("uid"):
                    g.update(changes)
                    save_config(self.cfg)
                    break
            self._push()
            return self.game

    def check_away(self, idle):
        """Pause a hand-started card after the chosen minutes without keyboard or mouse; resume when you're back."""
        minutes = int(self.cfg.get("away_minutes") or 0)
        with self.lock:
            if self.away_paused and (not self.game or idle is None or idle < 15):
                self.away_paused = False
                if self.game:
                    self._push()
            elif not self.away_paused and minutes and idle is not None and self.game \
                    and not self.started_by_auto and idle >= minutes * 60:
                self.away_paused = True
                if self.ipc and self.ipc.connected:
                    self.ipc.clear_activity()

    def _push(self):
        try:
            self._send_card(self.game)
            self.last_error = ""
            self.last_push = time.time()
        except DiscordIPCError as e:
            self.last_error = str(e)

    # -- background: slideshow, reconnect, auto-detect
    def _loop(self):
        last_frame = last_detect = last_retry = last_hello = last_moment = 0
        last_social = time.time()
        last_icons = 0
        last_refresh = -10 ** 9
        last_tick = time.time()
        while True:
            time.sleep(1)
            now = time.time()
            if now - last_tick > SLEEP_GAP:                 # the computer was asleep
                self.journal.gap(last_tick, now)
            last_tick = now
            self.journal.checkpoint(now)
            self.check_still_playing(now)
            if int(now) % 5 == 0 and (self.cfg.get("away_minutes") or self.away_paused):
                self.check_away(idle_seconds())
            with self.lock:
                g = self.game
                if g and g.get("rotate") == "hour" and rotation_of(g) and g.get("style", "poster") == "poster":
                    hour = int(now // 3600)
                    if getattr(self, "_rot_hour", None) not in (None, hour):
                        self._push()
                    self._rot_hour = hour
            if self.game and now - last_moment >= 30:
                last_moment = now
                self.check_moments(now)
            with self.lock:
                g = self.game
                if g and g.get("players") and moments._steam_id(g):
                    self.players_now(moments._steam_id(g), now)
                if self.moment and now >= self.moment["until"]:
                    self.moment = None
                    if g:
                        self._push()               # back to the usual card once the moment has had its minutes
            with self.lock:
                g = self.game
                if g and g.get("style") == "slideshow":
                    interval = max(20, int(g.get("slide_seconds") or 30))  # Discord rate-limits updates
                    if now - last_frame >= interval:
                        last_frame = now
                        self.frame_index += 1
                        self._push()
                if g and self.last_error and now - last_retry > 15:
                    last_retry = now
                    self._push()
                elif g and now - getattr(self, "last_push", 0) > 30:
                    # keep-alive: re-sends the card so it comes back if Discord was restarted
                    self._push()
                elif not g and self.logged_in and not (self.ipc and self.ipc.connected) \
                        and now - last_hello > 20 and self.default_client_id():
                    last_hello = now      # quietly reconnect so the panel knows which account is signed in
                    try:
                        self._client(self.default_client_id())
                    except DiscordIPCError:
                        pass
            if self.social.joined and social.base_url():
                if self.game and not self.hidden and now - self._now_sent > social.NOW_EVERY:
                    self.tell_friends(self.game)
                if now - last_social > 300:
                    last_social = now
                    self.social.later(self.sync_friends)
            if now - last_icons > 6 * 3600 and self.cfg.get("game_icons") is not False:
                last_icons = now
                self.icons.refresh_soon()                  # fetched again only once a week
            if self.logged_in and now - last_refresh > 3600:
                last_refresh = now
                self.refresh_login()
            # every 5 s when nothing's running; every 15 s while a detected game runs (only to see it close)
            every = 14 if self.game else 4
            detect = self.cfg.get("auto_detect") and self.logged_in
            watch = bool(self._watched_exe())
            if (detect or watch) and now - last_detect > every:
                last_detect = now
                procs = running_processes()
                if watch:
                    self.watch_hand_started(procs)
                if detect:
                    self._auto_detect(procs)

    # -- "Still playing?": a session started by hand (phone and console games) stops by itself after a while
    def manual_limit(self):
        return max(0.5, float(self.cfg.get("still_playing_hours") or STILL_PLAYING_HOURS)) * 3600

    def check_still_playing(self, now=None):
        now = time.time() if now is None else now
        with self.lock:
            if not self.game or self.started_by_auto or not self.manual_since:
                return
            if now - self.manual_since >= self.manual_limit():
                self.stop()

    def _still_playing_in(self):
        """Seconds until a hand-started session stops by itself, once it's time to ask; else None."""
        if not self.game or self.started_by_auto or not self.manual_since:
            return None
        left = self.manual_limit() - (time.time() - self.manual_since)
        return int(max(0, left)) if left <= STILL_PLAYING_WARN else None

    def still_playing(self):
        """The player answered "Still playing": give them another full stretch."""
        with self.lock:
            if self.game and not self.started_by_auto:
                self.manual_since = time.time()

    def _watched_exe(self):
        """The program of a game started by hand (Go live), if it has one: when it closes, the session ends."""
        g = self.game
        if not g or self.started_by_auto:
            return ""
        return str(g.get("exe") or "").strip().lower()

    def watch_hand_started(self, procs):
        """A game started by hand whose program we saw running stops when that program closes, instead of
        staying on your profile until "Still playing?" (phone and console games have no program: unchanged)."""
        with self.lock:
            exe = self._watched_exe()
            if not exe or not procs:                   # no list at all means it couldn't be read: change nothing
                return
            if exe in procs:
                self.exe_seen = True
            elif self.exe_seen:
                self.stop()

    def _auto_detect(self, procs=None):
        if not self.logged_in:
            return                                     # nothing shows until someone logs in
        lib = [g for g in self.cfg.get("library", []) if g.get("exe") and not g.get("never_auto")]
        if not lib:
            return
        procs = running_processes() if procs is None else procs
        self.running_exes = sorted({g["exe"].strip().lower() for g in lib if g["exe"].strip().lower() in procs})
        if self.dismissed_exe and self.dismissed_exe not in procs:
            self.dismissed_exe = None                      # that game closed; next launch shows again
        running = next((g for g in lib if g["exe"].strip().lower() in procs
                        and g["exe"].strip().lower() != self.dismissed_exe), None)
        with self.lock:
            if running and (not self.game or self.game.get("uid") != running.get("uid")):
                if self.game and not self.started_by_auto:
                    return  # don't override something the user started by hand
                try:
                    self.start(dict(running), auto=True)
                except DiscordIPCError:
                    pass
            elif not running and self.game and self.started_by_auto:
                self.stop()

    def state(self):
        with self.lock:
            return {
                "config": {k: self.cfg.get(k) for k in ("client_id", "rawg_key", "sgdb_key", "auto_detect", "dna_badge",
                                                         "close_action")},
                "dna_badge": self.dna_badge(),
                "game_icons": self.cfg.get("game_icons") is not False,
                "game_icon": self.game_icon(self.game) if self.game else None,
                "main": dna.card(self.cfg.get("main")), "main_badge": self.cfg.get("main_badge") is not False,
                "main_now": dna.card(self.main_of(self.game)) if self.game else None,
                "community_posters": bool(games_db.sgdb_key_for(self.cfg.get("sgdb_key", ""))),
                "gif_search": bool(games_db.BUILT_IN_KLIPY_KEY),
                "edition": edition.state(self.cfg),
                "account": self.cfg.get("account") if self.logged_in else None,
                "auth_error": self.auth_error,
                "account_mismatch": bool(self.logged_in and self.ipc and self.ipc.user
                                         and self.ipc.user.get("id") != self.cfg["account"].get("id")),
                "has_default_app": bool(KOSAKSI_APP_ID),
                "library": self.cfg.get("library", []),
                "current": self.game,
                "started_at": self.started_at,
                "hidden": self.hidden, "away_paused": self.away_paused,
                "moments": self.moment_log[-6:], "moments_mode": self.moments_mode(),
                "moment_minutes": int(self.cfg.get("moment_minutes") or 5),
                "players": (self._players.get(moments._steam_id(self.game)) or (0, None))[1] if self.game else None,
                "away_minutes": int(self.cfg.get("away_minutes") or 0),
                "still_playing_in": self._still_playing_in(),
                "auto": self.started_by_auto,
                "connected": bool(self.ipc and self.ipc.connected),
                "user": self.ipc.user if self.ipc else None,
                "error": self.last_error,
                "activity": self.build_activity(self.game) if self.game else None,
                "running_exes": self.running_exes,
                "startup": startup_enabled(),
                "platform": "windows" if IS_WIN else "mac" if IS_MAC else "linux",
                "version": APP_VERSION,
                "update": (self.updates.latest or {}).get("version") if self.updates.state in ("available", "error")
                          and self.updates.latest else None,
            }


manager = None


def _auth_page(ok, message):
    import html
    color = "#3ba55d" if ok else "#f04747"
    title = "You're in!" if ok else "Login didn't work"
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>kosaksi.co</title><style>"
            "body{margin:0;height:100vh;display:grid;place-items:center;background:#07070b;color:#ecebf3;font-family:system-ui,sans-serif}"
            ".b{text-align:center;max-width:440px;padding:30px}.i{width:76px;height:76px;border-radius:22px;margin:0 auto 22px;"
            "display:grid;place-items:center;font-size:36px;background:linear-gradient(135deg,#ff4fa3,#ffb347)}"
            "h1{margin:0 0 10px;font-size:28px}p{color:#9a99b0;line-height:1.5}b{color:%s}</style></head><body><div class='b'>"
            "<div class='i'>%s</div><h1>%s</h1><p>%s</p></div>%s</body></html>") % (
        color, "🎮" if ok else "!", title, html.escape(message),
        "<script>setTimeout(()=>window.close(),2500)</script>" if ok else "")


# ---------------------------------------------------------------- web server
FONT_FILES = {"/fonts/space-grotesk-500.woff2": "space-grotesk-500.woff2",   # a fixed list: nothing else is served
              "/fonts/space-grotesk-700.woff2": "space-grotesk-700.woff2"}

# the panel's content policy: data only goes back to kosaksi.co itself; Google Fonts; game pictures over https;
# no plugins; nothing may frame it
CSP = ("connect-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com data:; img-src 'self' https: data: blob:; media-src 'self' https: blob: data:; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "kosaksi.co"          # don't advertise the Python version
    sys_version = ""

    def log_message(self, *a):
        pass

    def end_headers(self):
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        if self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")     # your login and library never sit in a cache
        super().end_headers()

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 14 * 1024 * 1024:          # an 8 MB image as base64, plus room
            self.rfile.read(n)
            return {}
        return json.loads(self.rfile.read(n) or b"{}")

    def _local_only(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            self._json({"error": "forbidden"}, 403)
            return False
        # a web page on another site must not be able to drive the panel (it holds your Discord login)
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost"):
            self._json({"error": "forbidden"}, 403)
            return False
        site = self.headers.get("Sec-Fetch-Site")
        if site and site not in ("same-origin", "none") and self.path.startswith("/api/"):
            self._json({"error": "forbidden"}, 403)
            return False
        return True

    # updates work without logging in, so a fix for a login problem can always reach you
    OPEN_PATHS = {"/", "/index.html", "/api/builtin", "/api/state", "/api/auth/start", "/auth/callback", "/api/quit",
                  "/api/logout", "/api/updates", "/api/updates/check", "/api/updates/install", "/api/updates/settings",
                  "/api/updates/seen", "/api/roadmap", "/api/show_window", "/api/edition", "/api/close_choice"}

    def _need_login(self, path):
        if path in self.OPEN_PATHS or path in FONT_FILES or path.startswith("/posters/") or manager.logged_in:
            return False
        self._json({"error": "Please log in with Discord first.", "login_required": True}, 401)
        return True

    def _html(self, body, code=200):
        body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._local_only():
            return
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if self._need_login(u.path):
            return
        if u.path == "/auth/callback":
            return self._callback(q)
        if u.path in FONT_FILES:                     # the logo's typeface, packed inside the app
            with open(os.path.join(RES, "web", "fonts", FONT_FILES[u.path]), "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "font/woff2")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=31536000")
            self.end_headers()
            self.wfile.write(body)
            return
        if u.path.startswith("/posters/"):
            name = os.path.basename(u.path)
            files = {p["id"] + ".png": p["id"] + ".png" for p in builtin_posters()
                     if re.fullmatch(r"[a-z0-9_-]+", str(p.get("id", "")))}
            if name not in files:
                return self._json({"error": "not found"}, 404)
            with open(os.path.join(POSTER_DIR, files[name]), "rb") as f:   # the catalog's own file name
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=86400")
            self.end_headers()
            self.wfile.write(body)
            return
        if u.path == "/api/builtin":
            posters = builtin_posters((q.get("genres") or [""])[0], (q.get("name") or [""])[0])
            return self._json({"posters": [dict(p, preview="/posters/%s.png" % p["id"]) for p in posters]})
        if u.path == "/api/img":
            try:
                data, ctype = fetch_image((q.get("u") or [""])[0])
            except Exception as e:
                return self._json({"error": str(e) if isinstance(e, ValueError) else "Couldn't load that image."}, 502)
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "max-age=3600")
            self.end_headers()
            self.wfile.write(data)
            return
        if u.path in ("/", "/index.html"):
            with open(os.path.join(RES, "web", "index.html"), "rb") as f:
                body = f.read()
            if edition.EDITION:                      # a special edition: its number, its own message and channel
                body = body.replace(b'<html lang="en" class="sg">', b'<html lang="en" class="sg ed">', 1)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/api/updates":
            self._json(updates_info(manager.updates.info()))
        elif u.path == "/api/players":
            try:
                sid = int((q.get("id") or ["0"])[0])
            except ValueError:
                sid = 0
            n = manager.players_now(sid, wait=True) if sid > 0 else None
            self._json({"count": n, "styles": {k: moments.player_line(k, n) for k in moments.PLAYER_STYLES}})
        elif u.path == "/api/stats":
            self._json(stats.playtime(manager.journal.sessions(), manager.cfg.get("library") or []))
        elif u.path == "/api/year":
            try:
                year = int((q.get("year") or [time.strftime("%Y")])[0])
            except ValueError:
                year = int(time.strftime("%Y"))
            review = stats.year_review(manager.journal.sessions(), manager.cfg.get("library") or [], year)
            if not review.get("empty"):
                d = dna.character_dna([s for s in manager.journal.sessions()
                                       if time.localtime(s["start"]).tm_year == year])
                review["dna"] = d.get("character") if d.get("ready") else None
            self._json(review)
        elif u.path == "/api/game_icon":
            one = lambda k: (q.get(k) or [""])[0][:300]
            self._json({"icon": manager.game_icon({"name": one("name"), "exe": one("exe"), "client_id": one("client_id")})})
        elif u.path == "/api/characters":
            game = (q.get("game") or [""])[0][:120]
            sug = dna.suggested(game)
            chars = [dna.card(c["id"]) for c in dna.CHARACTERS]
            self._json({"characters": sorted(chars, key=lambda c: (c["id"] not in sug, c["name"])), "suggested": sug,
                        "main": manager.cfg.get("main") or ""})
        elif u.path == "/api/diary":
            self._json({"entries": manager.diary(), "top4": manager.top4()})
        elif u.path == "/api/social":
            st = manager.social.state
            self._json({"available": bool(social.base_url()), "joined": manager.social.joined, "me": st.get("me"),
                        "pending": len(st.get("pending") or [])})
        elif u.path.startswith("/api/social/"):
            what = u.path[len("/api/social/"):]
            one = lambda k: (q.get(k) or [""])[0]
            routes = {"feed": lambda: "/v1/feed" + ("?before=%d" % int(one("before")) if one("before").isdigit() else ""),
                      "search": lambda: "/v1/search?" + urllib.parse.urlencode({"q": one("q")[:40]}),
                      "user": lambda: "/v1/users/" + urllib.parse.quote(one("id") or "x", safe="") if one("id") else "/v1/me",
                      "following": lambda: "/v1/me/following", "followers": lambda: "/v1/me/followers"}
            if what not in routes:
                return self._json({"error": "Not here."}, 404)
            try:
                self._json(manager.social.request("GET", routes[what]()))
            except social.SocialError as e:
                self._json({"error": str(e), "joined": manager.social.joined}, e.status or 502)
        elif u.path == "/api/dna":
            self._json(dna.character_dna(manager.journal.sessions()))
        elif u.path == "/api/roadmap":
            self._json(updater.roadmap(os.path.join(RES, "web", "roadmap.json")))
        elif u.path == "/api/state":
            self._json(manager.state())
        elif u.path == "/api/edition/picks":
            try:
                picked = json.loads((q.get("picked") or ["[]"])[0])
            except ValueError:
                picked = []
            self._json({"games": edition.picks(picked if isinstance(picked, list) else [])})
        elif u.path == "/api/search":
            term = (q.get("q") or [""])[0].strip()
            if not term:
                return self._json({"results": [], "errors": []})
            results, errors = games_db.search(term, manager.cfg.get("rawg_key", ""))
            self._json({"results": results, "errors": errors})
        elif u.path == "/api/catalog":
            try:
                start = int((q.get("start") or ["0"])[0])
            except ValueError:
                start = 0
            page = games_db.catalog((q.get("list") or ["live"])[0], start)
            self._json(dict(page, lists=games_db.catalog_lists()))
        elif u.path == "/api/steam_details":
            try:
                self._json(games_db.steam_details((q.get("id") or ["0"])[0]))
            except Exception as e:
                self._json({"error": str(e)}, 502)
        elif u.path == "/api/appname":
            self._json({"name": discord_app_name((q.get("id") or [""])[0])})
        elif u.path == "/api/link_exe":
            try:
                path = pick_exe_dialog()
            except Exception as e:
                return self._json({"error": "Couldn't open the file picker: %s" % e}, 500)
            if not path:
                return self._json({"cancelled": True})
            exe, name = link_target(path)
            results, errors = games_db.search(name, manager.cfg.get("rawg_key", ""))
            self._json({"path": path, "exe": exe, "guess": name,
                        "results": results, "errors": errors})
        elif u.path == "/api/pick_program":
            # the game's settings: choose its program from your folders (no game search, no list of running programs)
            try:
                path = pick_exe_dialog()
            except Exception as e:
                return self._json({"error": "Couldn't open the file picker: %s" % e}, 500)
            if not path:
                return self._json({"cancelled": True})
            exe, _ = link_target(path)
            self._json({"path": path, "exe": exe})
        elif u.path == "/api/finder/installed":
            try:
                self._json({"games": finder.installed(running_processes())})
            except Exception as e:
                self._json({"games": [], "error": "Couldn't look for games: %s" % e})
        elif u.path == "/api/finder/running":
            self._json({"programs": finder.running_list(running_processes())})
        elif u.path == "/api/finder/browse":
            path = (q.get("path") or [""])[0]
            if not path:
                return self._json({"roots": finder.roots()})
            try:
                self._json(finder.browse(path, running_processes()))
            except (OSError, ValueError) as e:
                self._json({"error": str(e)}, 400)
        elif u.path == "/api/processes":
            self._json({"processes": sorted(p for p in running_processes() if p.endswith(".exe") or sys.platform != "win32")})
        else:
            self._json({"error": "not found"}, 404)

    def _callback(self, q):
        """Discord sends the browser here after the user clicks Authorize (or Cancel)."""
        err = (q.get("error") or [""])[0]
        if err:
            manager.auth_error = "Login cancelled." if err == "access_denied" else "Discord said: %s" % err
            return self._html(_auth_page(False, manager.auth_error))
        try:
            user = manager.finish_login((q.get("code") or [""])[0], (q.get("state") or [""])[0])
        except AuthError as e:
            return self._html(_auth_page(False, str(e)))
        return self._html(_auth_page(True, "Logged in as %s. You can close this tab and go back to kosaksi.co."
                                     % (user.get("global_name") or user.get("username"))))

    def do_POST(self):
        if not self._local_only():
            return
        path = urlparse(self.path).path
        data = self._body()
        if self._need_login(path):
            return
        if path == "/api/show_window":
            return self._json({"ok": show_app_window()})
        if path == "/api/close_choice":
            # the answer to "keep running or quit?" asked when the window was first closed
            choice = data.get("choice")
            if choice not in CLOSE_ACTIONS:
                return self._json({"ok": False, "error": "Pick background or quit."}, 400)
            with manager.lock:
                manager.cfg["close_action"] = choice
                save_config(manager.cfg)
            self._json({"ok": True})
            if choice == "quit":
                threading.Thread(target=quit_from_window, daemon=True).start()
            elif APP_WINDOW is not None:
                APP_WINDOW.hide()
            return
        if path == "/api/edition":
            action = data.get("action")
            if action == "seen":
                with manager.lock:
                    manager.cfg["edition_welcome_seen"] = True
                    save_config(manager.cfg)
                return self._json({"ok": True})
            if action == "favs":
                if not manager.logged_in:
                    return self._json({"error": "Please log in with Discord first.", "login_required": True}, 401)
                try:
                    favs = edition.clean_favs(data.get("games"))
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
                with manager.lock:
                    manager.cfg["edition_favs"] = favs
                    save_config(manager.cfg)
                return self._json({"ok": True, "favs": favs})
            return self._json({"error": "unknown action"}, 400)
        if path == "/api/auth/start":
            try:
                url = manager.begin_login()
            except AuthError as e:
                return self._json({"ok": False, "error": str(e)}, 400)
            if not data.get("no_browser"):
                threading.Thread(target=lambda: webbrowser.open(url), daemon=True).start()
            return self._json({"ok": True, "url": url})
        if path == "/api/art":
            items, errors = games_db.art_for(data.get("game") or {}, manager.cfg.get("rawg_key", ""),
                                             manager.cfg.get("sgdb_key", ""))
            return self._json({"items": items, "errors": errors})
        if path == "/api/info":
            return self._json(games_db.game_info(data.get("game") or {}))
        if path == "/api/upload":
            try:
                raw = base64.b64decode((data.get("data") or "").split(",")[-1], validate=True)
                return self._json({"ok": True, "url": games_db.upload_image(raw)})
            except (ValueError, binascii.Error) as e:
                return self._json({"ok": False, "error": str(e) or "That file couldn't be read."}, 400)
        if path == "/api/builtin/use":
            try:
                return self._json({"ok": True, "url": manager.builtin_link(str(data.get("id") or ""))})
            except KeyError as e:
                return self._json({"ok": False, "error": e.args[0]}, 404)
            except (ValueError, OSError) as e:
                return self._json({"ok": False, "error": str(e)}, 502)
        if path == "/api/backdrop":
            url = str(data.get("url") or "").strip()
            if url and not url.startswith("https://"):
                return self._json({"ok": False, "error": "Backdrops must be https:// images."}, 400)
            try:
                return self._json({"ok": True, "library": manager.set_backdrop(data.get("uid"), url)})
            except KeyError as e:
                return self._json({"ok": False, "error": e.args[0]}, 404)
        if path == "/api/poster":
            url = str(data.get("url") or "").strip()
            if url and not url.startswith("https://"):
                return self._json({"ok": False, "error": "Discord can only show images from https:// links."}, 400)
            try:
                return self._json({"ok": True, "library": manager.set_poster(data.get("uid"), url)})
            except KeyError as e:
                return self._json({"ok": False, "error": e.args[0]}, 404)
            except ValueError as e:                     # the moving poster couldn't go up to ImgBB: say so
                return self._json({"ok": False, "error": str(e)}, 502)
        if path == "/api/rotation":
            try:
                return self._json({"ok": True, "library": manager.set_rotation(
                    data.get("uid"), data.get("urls"), data.get("rotate"))})
            except KeyError as e:
                return self._json({"ok": False, "error": e.args[0]}, 404)
        if path == "/api/config":
            for k in ("client_id", "rawg_key", "sgdb_key", "auto_detect", "dna_badge"):
                if k in data:
                    manager.cfg[k] = bool(data[k]) if k == "dna_badge" else data[k]
            if "close_action" in data:
                manager.cfg["close_action"] = data["close_action"] if data["close_action"] in CLOSE_ACTIONS else None
            if "away_minutes" in data:
                try:
                    m = int(data["away_minutes"])
                except (TypeError, ValueError):
                    m = 0
                manager.cfg["away_minutes"] = m if m in AWAY_CHOICES else 0
            if "game_icons" in data:
                manager.cfg["game_icons"] = bool(data["game_icons"])
                if manager.game:
                    with manager.lock:
                        manager._push()               # the card moves to (or back from) the game's own app now
                if manager.cfg["game_icons"]:
                    manager.icons.refresh_soon()
            if "moments_mode" in data:
                manager.cfg["moments_mode"] = data["moments_mode"] if data["moments_mode"] in moments.MODES else "card"
                if manager.cfg["moments_mode"] != "card" and manager.moment:
                    with manager.lock:
                        manager.moment = None
                        if manager.game:
                            manager._push()
            if "moment_minutes" in data:
                try:
                    m = int(data["moment_minutes"])
                except (TypeError, ValueError):
                    m = 5
                manager.cfg["moment_minutes"] = m if m in moments.MOMENT_MINUTES else 5
            save_config(manager.cfg)
            if "dna_badge" in data and manager.game:
                try:
                    with manager.lock:
                        manager._push()          # show or hide the badge straight away
                except Exception:
                    pass
            self._json({"ok": True})
        elif path == "/api/library":
            game = data.get("game") or {}
            lib = [g for g in manager.cfg.get("library", []) if g.get("uid") != game.get("uid")]
            if not data.get("remove"):
                lib.insert(0, game)
            manager.cfg["library"] = lib
            save_config(manager.cfg)
            self._json({"ok": True, "library": lib})
        elif path == "/api/start":
            try:
                manager.start(data.get("game") or {})
                self._json({"ok": True})
            except DiscordIPCError as e:
                self._json({"ok": False, "error": str(e)}, 400)
        elif path == "/api/diary":
            try:
                self._json({"ok": True, "entry": manager.save_entry(data)})
            except ValueError as e:
                self._json({"ok": False, "error": str(e)}, 400)
        elif path == "/api/main":
            self._json({"ok": True, "main": manager.set_main(str(data.get("id") or ""), data.get("uid") or None,
                                                             data.get("badge"))})
        elif path == "/api/diary/top4":
            self._json({"ok": True, "top4": manager.set_top4(data.get("uids"))})
        elif path.startswith("/api/social/"):
            what = path[len("/api/social/"):]
            try:
                if what == "join":
                    out = {"me": manager.join_friends()}
                elif what == "leave":
                    manager.social.leave(delete=bool(data.get("delete")))
                    out = {}
                elif what == "follow":
                    uid = str(data.get("id") or "")
                    if not uid.isdigit():
                        raise social.SocialError("Who's that?", 400)
                    out = manager.social.request("PUT" if data.get("on") else "DELETE", "/v1/follows/" + uid)
                elif what == "like":
                    lid = int(data.get("id"))
                    out = manager.social.request("PUT" if data.get("on") else "DELETE", "/v1/likes/%d" % lid)
                elif what == "profile":
                    out = {"me": manager.social.send_profile({"bio": str(data.get("bio") or "")[:160]})}
                else:
                    return self._json({"error": "Not here."}, 404)
                self._json(dict(out, ok=True))
            except (TypeError, ValueError):
                self._json({"ok": False, "error": "That didn't make sense."}, 400)
            except social.SocialError as e:
                self._json({"ok": False, "error": str(e), "joined": manager.social.joined}, e.status or 502)
        elif path == "/api/hide":
            manager.set_hidden(bool(data.get("hidden")))
            self._json({"ok": True, "hidden": manager.hidden})
        elif path == "/api/live":
            try:
                g = manager.set_live(data.get("status"), data.get("party_size"), data.get("party_max"))
                self._json({"ok": True, "current": g})
            except KeyError as e:
                self._json({"ok": False, "error": e.args[0]}, 409)
            except (TypeError, ValueError):
                self._json({"ok": False, "error": "That isn't a number."}, 400)
            except DiscordIPCError as e:
                self._json({"ok": False, "error": str(e)}, 400)
        elif path == "/api/save_image":
            try:
                where = save_share_image(data.get("year"), str(data.get("png") or ""))
                self._json({"ok": True, "path": where})
            except ValueError as e:
                self._json({"ok": False, "error": str(e)}, 400)
        elif path == "/api/startup":
            try:
                set_startup(bool(data.get("enabled")))
                self._json({"ok": True})
            except OSError as e:
                self._json({"ok": False, "error": str(e)}, 400)
        elif path == "/api/quit":
            self._json({"ok": True})
            threading.Thread(target=quit_app, daemon=True).start()
        elif path == "/api/updates/check":
            self._json(updates_info(manager.updates.check()))
        elif path == "/api/updates/install":
            try:
                manager.updates.install(quit_app)
                self._json({"ok": True})
            except updater.UpdateError as e:
                self._json({"ok": False, "error": str(e)}, 400)
        elif path == "/api/updates/settings":
            for k in ("auto_check", "auto_install"):
                if k in data:
                    manager.cfg.setdefault("updates", {})[k] = bool(data[k])
            save_config(manager.cfg)
            self._json(updates_info(manager.updates.info()))
        elif path == "/api/updates/seen":
            manager.cfg.setdefault("updates", {})["seen_version"] = APP_VERSION
            save_config(manager.cfg)
            self._json({"ok": True})
        elif path == "/api/logout":
            manager.logout()
            self._json({"ok": True})
        elif path == "/api/stop":
            manager.stop(user=True)
            self._json({"ok": True})
        elif path == "/api/link_path":
            target = str(data.get("path") or "")
            if not target or not os.path.exists(target):
                return self._json({"error": "That program isn't there any more."}, 400)
            exe, name = link_target(target)
            if data.get("name"):
                name = str(data["name"])[:120]
            results, errors = games_db.search(name, manager.cfg.get("rawg_key", ""))
            self._json({"path": target, "exe": exe, "guess": name, "results": results, "errors": errors})
        elif path == "/api/glow":
            try:
                if not data.get("uid"):
                    style = str(data.get("style") or "")
                    if style not in glow.STYLES:
                        raise ValueError("Unknown glow style.")
                    return self._json({"ok": True, "url": games_db.upload_image(glow.make(fetch_image(str(data.get("url") or ""))[0], style))})
                lib = manager.set_glow(str(data.get("uid") or ""), str(data.get("style") or "off"))
                self._json({"ok": True, "library": lib})
            except KeyError as e:
                self._json({"ok": False, "error": e.args[0]}, 404)
            except (ValueError, OSError) as e:
                self._json({"ok": False, "error": str(e)}, 400)
            except ImportError:
                self._json({"ok": False, "error": "Glow needs a newer kosaksi.co."}, 500)
            except Exception as e:                         # never drop the connection: say what went wrong
                self._json({"ok": False, "error": "Couldn't make the glowing poster (%s)." % e}, 500)
        elif path == "/api/still_playing":
            manager.still_playing()
            self._json({"ok": True})
        else:
            self._json({"error": "not found"}, 404)


def open_window(url):
    """Open the panel as its own app-style window (Edge/Chrome app mode), else a normal tab."""
    if sys.platform == "win32":
        pf = [os.environ.get(k, "") for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        cands = [os.path.join(p, r"Microsoft\Edge\Application\msedge.exe") for p in pf if p] + \
                [os.path.join(p, r"Google\Chrome\Application\chrome.exe") for p in pf if p]
        for exe in cands:
            if os.path.exists(exe):
                subprocess.Popen([exe, "--app=" + url, "--window-size=1440,900"])
                return
    if IS_MAC:
        for app in ("Google Chrome", "Microsoft Edge", "Brave Browser"):
            exe = "/Applications/%s.app/Contents/MacOS/%s" % (app, app)
            if os.path.exists(exe):
                subprocess.Popen([exe, "--app=" + url, "--window-size=1440,900"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
    webbrowser.open(url)


def _running_version(url):
    """The version of the kosaksi.co already running here ("" for versions before 1.1), or None if it isn't ours."""
    try:
        req = urllib.request.Request(url + "/api/state", headers={"Host": "127.0.0.1:%d" % PORT})
        with urllib.request.urlopen(req, timeout=3) as r:
            data = json.loads(r.read().decode("utf-8"))
        return str(data.get("version") or "") if isinstance(data, dict) and "config" in data else None
    except Exception:
        return None


def _bind_or_take_over(url, patience=12.0):
    """Start the panel's server. If an older kosaksi.co still holds the port (you installed an update while it was
    running, or it is just closing after updating itself), ask it to quit and take its place, so you always get the
    version you just opened. Never touches another program that happens to use the port."""
    try:
        return ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        pass
    asked = False
    deadline = time.time() + patience
    while time.time() < deadline:
        running = _running_version(url)
        if running == APP_VERSION:
            return None                    # this same version is running: just show it
        if running is not None and not asked:
            print("Replacing an older kosaksi.co (%s) with %s..." % (running or "before 1.1", APP_VERSION))
            try:
                req = urllib.request.Request(url + "/api/quit", data=b"{}", method="POST",
                                             headers={"Content-Type": "application/json",
                                                      "Host": "127.0.0.1:%d" % PORT})
                urllib.request.urlopen(req, timeout=3).read()
            except Exception:
                pass
            asked = True
        elif running is None and not asked and _port_answers_http_elsewhere(url):
            return None                    # something else entirely: leave it alone
        time.sleep(0.25)                   # an older copy may be shutting down (for example after an update)
        try:
            return ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        except OSError:
            continue
    return None


def _port_answers_http_elsewhere(url):
    """True if a program that isn't kosaksi.co answers on our port (so we must not wait for it or touch it)."""
    try:
        with urllib.request.urlopen(url + "/api/state", timeout=2) as r:
            data = json.loads(r.read().decode("utf-8", "replace") or "null")
        return not (isinstance(data, dict) and "config" in data)
    except urllib.error.HTTPError:
        return True
    except ValueError:
        return True
    except Exception:
        return False                       # no answer: probably kosaksi.co closing down; keep waiting

def watch_announced_update(every=6 * 3600):
    """Reads the 'Coming soon' list now and then; if a launch time is announced, the updater checks right after it."""
    while True:
        try:
            n = updater.roadmap(os.path.join(RES, "web", "roadmap.json")).get("next")
            if n and n.get("ts"):
                manager.updates.watch_launch(n["ts"])
        except Exception:
            pass
        time.sleep(every)


def quit_app():
    time.sleep(0.3)
    try:
        manager.stop()
    finally:
        os._exit(0)


def updates_info(info):
    """What the Updates page shows, plus "what's new" once after you update."""
    ups = manager.cfg.setdefault("updates", {})
    seen = ups.get("seen_version")
    if not seen:                                   # first run of a copy with updates: nothing to announce
        ups["seen_version"] = APP_VERSION
        save_config(manager.cfg)
        seen = APP_VERSION
    info = dict(info)
    if updater.parse_version(APP_VERSION) > updater.parse_version(seen):
        mine = next((h for h in info.get("history") or [] if h.get("version") == APP_VERSION), None)
        info["whats_new"] = {"version": APP_VERSION, "notes": (mine or {}).get("notes", ""),
                             "from": seen}
    return info


def selftest():
    """kosaksi.co --selftest: checks that this copy (packaged or not) can reach the internet properly."""
    import ssl
    print("kosaksi.co", APP_VERSION, "frozen" if FROZEN else "source", sys.platform)
    print("certificates:", os.environ.get("SSL_CERT_FILE") or ssl.get_default_verify_paths().cafile or "system")
    ok = True
    try:
        res, err = games_db.search("bgmi")
        print("search bgmi:", res[0]["name"] if res else "NOTHING", err or "")
        ok = ok and bool(res)
    except Exception as e:
        print("search failed:", e)
        ok = False
    try:
        rel = updater.releases()
        print("updates: %d releases found" % len(rel))
    except Exception as e:
        code = getattr(e, "code", None)
        print("updates:", "no releases published yet (GitHub says 404)" if code == 404 else "FAILED %s" % e)
        ok = ok and code == 404
    sample = [{"uid": "h", "name": "Halo Infinite", "genres": "First-person shooter", "start": 1765000000 + i * 86400,
               "secs": 7200} for i in range(5)]
    d = dna.character_dna(sample)
    print("character dna:", d.get("character", {}).get("name"), "%s%%" % d.get("match"))
    print("playtime stats:", stats.playtime(sample).get("total") == 5 * 7200 and "ok" or "WRONG")
    ok = ok and d.get("ready") and d["character"]["id"] == "chief"
    if FROZEN and sys.platform in ("win32", "darwin"):
        has_tray = tray.available()
        print("tray icon:", "ok" if has_tray else "MISSING")
        ok = ok and has_tray
        if has_tray:
            try:
                tray.build(RES, lambda: None, lambda: None, lambda: "test")
                print("tray icon builds: ok")
            except Exception as e:                 # build machines may have no screen: report only
                print("tray icon builds: not here (%s)" % e)
    try:
        with open(os.path.join(RES, "assets", "icon.png"), "rb") as f:
            g = glow.make(f.read(), "neon", size=96, frames=3)
        print("glowing posters:", "ok" if g[:6] in (b"GIF89a", b"GIF87a") else "WRONG")
    except Exception as e:
        print("glowing posters: FAILED", e)
        ok = False
    procs = running_processes()
    me = os.path.basename(sys.executable).lower()
    print("game detection: %d programs seen, this one %s" % (len(procs), "found" if me in procs else "NOT FOUND"))
    ok = ok and me in procs
    if sys.platform == "win32":
        fast = _win_processes()
        print("game detection (fast Windows way):", "%d programs" % len(fast) if fast else "FAILED")
        ok = ok and bool(fast) and me in fast
    if games_db.BUILT_IN_SGDB_KEY:
        try:
            got = games_db.sgdb_art("Grand Theft Auto V", 271590, games_db.BUILT_IN_SGDB_KEY)
            n = len([i for i in got if i["kind"] == "community"])
            print("community posters (built-in SteamGridDB key): %d for GTA V" % n)
            ok = ok and n > 0
        except Exception as e:
            print("community posters FAILED:", e)
            ok = False
    else:
        print("community posters: no built-in key in this build")
    if sys.platform in ("win32", "darwin") and FROZEN:
        try:
            engine = appwindow.check()
            opened = appwindow.smoke()
            print("app window (%s):" % engine, "opens" if opened else "DID NOT OPEN")
            ok = ok and opened
        except Exception as e:
            print("app window: FAILED", e)
            ok = False
    else:
        print("app window:", "library found" if appwindow.available() else "not installed (opens in the browser)")
    print("SELFTEST", "OK" if ok else "FAILED")
    return 0 if ok else 1


def main():
    global manager
    if "--version" in sys.argv:
        print(APP_VERSION)
        return
    if "--selftest" in sys.argv:
        return selftest()
    url = "http://127.0.0.1:%d" % PORT
    server = _bind_or_take_over(url)
    if server is None:
        # this same version is already running in the background: bring its window back
        if "--background" not in sys.argv and not ask_running_copy_to_show(url):
            open_window(url)
        return
    manager = PresenceManager()
    # updates install by themselves, but never while a game is showing on someone's Discord profile
    threading.Thread(target=manager.updates.loop, args=(quit_app, lambda: manager.game is not None), daemon=True).start()
    threading.Thread(target=watch_announced_update, daemon=True).start()
    threading.Thread(target=manager.move_off_catbox, daemon=True).start()
    print("kosaksi.co is running at %s  (close this window to quit)" % url)
    try:
        if not run_as_app(server, url):
            if "--no-browser" not in sys.argv and "--background" not in sys.argv:
                threading.Timer(0.8, lambda: open_window(url)).start()
            serve_with_tray(server, url)
    except KeyboardInterrupt:
        pass
    finally:
        manager.stop()


APP_WINDOW = None       # kosaksi.co's own window, when this computer can show one


def show_app_window(url=None):
    """Bring kosaksi.co's window back (tray Open, opening the app again). Falls back to a browser window."""
    if APP_WINDOW is not None and APP_WINDOW.show():
        return True
    open_window(url or "http://127.0.0.1:%d" % PORT)
    return False


def ask_running_copy_to_show(url):
    try:
        req = urllib.request.Request(url + "/api/show_window", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3) as r:
            return bool(json.loads(r.read() or b"{}").get("ok"))
    except Exception:
        return False


def quit_from_window():
    if APP_WINDOW is not None:
        APP_WINDOW.quitting = True
    quit_app()


def run_as_app(server, url):
    """The built app opens in its own native window, with the tray / menu-bar icon beside it.
    Returns False (nothing started) when this computer can't show the window, so main() carries on the old way."""
    global APP_WINDOW
    wanted = (FROZEN or "--window" in sys.argv) and "--no-window" not in sys.argv \
        and sys.platform in ("win32", "darwin") and appwindow.available()
    if not wanted:
        return False
    APP_WINDOW = appwindow.AppWindow(url, os.path.join(_data_dir(), "window"),
                                     close_choice=lambda: manager.cfg.get("close_action"), on_quit=quit_from_window)
    hidden = "--background" in sys.argv or "--no-browser" in sys.argv     # started with the computer: tray only
    threading.Thread(target=server.serve_forever, daemon=True).start()
    tray.TOGGLE_HIDDEN = lambda: manager.set_hidden(not manager.hidden)
    tray.IS_HIDDEN = lambda: manager.hidden
    use_tray = "--no-tray" not in sys.argv and tray.available()
    args = (RES, lambda: show_app_window(url), quit_from_window, tray_status)
    if use_tray and sys.platform == "win32":
        threading.Thread(target=tray.run, args=args, daemon=True).start()

    def started():
        if use_tray and sys.platform == "darwin":
            tray.run_beside_window(*args)          # the menu-bar icon shares the window's main thread
    if APP_WINDOW.run(started, hidden=hidden):
        return True
    APP_WINDOW = None
    return False

def tray_status():
    g = manager.game if manager else None
    if g and manager.hidden:
        return "Hidden from Discord: %s" % (g.get("name") or "a game")[:40]
    if g and manager.away_paused:
        return "Paused while you're away: %s" % (g.get("name") or "a game")[:40]
    if g:
        return "On your profile: %s" % (g.get("name") or "a game")[:40]
    return "Ready. Waiting for a game"


def serve_with_tray(server, url):
    """Runs the panel's server, with the tray / menu-bar icon when the computer can show one."""
    tray.TOGGLE_HIDDEN = lambda: manager.set_hidden(not manager.hidden)
    tray.IS_HIDDEN = lambda: manager.hidden
    wanted = FROZEN and "--no-tray" not in sys.argv and sys.platform in ("win32", "darwin") and tray.available()
    if not wanted:
        return server.serve_forever()
    args = (RES, lambda: open_window(url), quit_app, tray_status)
    if sys.platform == "darwin":
        # a Mac menu-bar icon has to own the main thread, so the server moves to a helper thread
        threading.Thread(target=server.serve_forever, daemon=True).start()
        if not tray.run(*args):
            while True:                            # no icon: carry on exactly as before
                time.sleep(3600)
        return
    threading.Thread(target=tray.run, args=args, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    sys.exit(main() or 0)
