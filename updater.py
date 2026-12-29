"""Updates for kosaksi.co.

You publish a new version as a GitHub release (tag v1.2.0, with the .exe and .dmg files attached and your notes as
the release text). Every copy of kosaksi.co checks for it a minute after starting and then every 6 hours, and
installs it by itself (as soon as no game is showing on Discord), then shows "What's new". People who turn
automatic installs off get "Update available" with your notes and a one-click install instead:

- Mac: downloads the .dmg for this Mac (Apple Silicon or Intel), checks it, swaps the app in place and reopens it
- Windows: downloads the new .exe, swaps it in when this one has closed, and reopens it
- run from the source code: offers the download page instead (git pull updates the code)
"""
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

UPDATE_REPO = "shanealvin1904/kosaksi.co"
# can be pointed elsewhere for testing, or for a fork
RELEASES_API = os.environ.get("KOSAKSI_UPDATE_API") or "https://api.github.com/repos/%s/releases?per_page=15" % UPDATE_REPO
RELEASES_PAGE = "https://github.com/%s/releases" % UPDATE_REPO
# GitHub limits anonymous API calls per internet address (people behind one shared address can run out), so
# when the API says no, kosaksi.co reads the public release page and the notes in CHANGELOG.md instead.
LATEST_PAGE = os.environ.get("KOSAKSI_LATEST_PAGE") or "https://github.com/%s/releases/latest" % UPDATE_REPO
RAW_FILE = "https://raw.githubusercontent.com/%s/%%s/CHANGELOG.md" % UPDATE_REPO
ASSET_NAMES = ["kosaksi.co.exe", "kosaksi.co-mac-apple-silicon.dmg", "kosaksi.co-mac-intel.dmg"]
UA = {"User-Agent": "kosaksi.co-updater (https://github.com/%s)" % UPDATE_REPO, "Accept": "application/vnd.github+json"}
CHECK_EVERY = 6 * 3600
MAX_DOWNLOAD = 400 * 1024 * 1024


class UpdateError(Exception):
    pass


# ---- "Coming soon" list -------------------------------------------------------------------------------
# The list lives in web/roadmap.json. The app shows the newest copy from GitHub (so it can change without a
# release) and falls back to the copy it was built with when offline.
ROADMAP_URL = os.environ.get("KOSAKSI_ROADMAP_URL") or \
    "https://raw.githubusercontent.com/%s/main/web/roadmap.json" % UPDATE_REPO
ROADMAP_TTL = 6 * 3600
_roadmap_cache = {"at": 0.0, "data": None}
_roadmap_lock = threading.Lock()


def clean_roadmap(data):
    """Keep only short plain-text fields; anything odd gives None."""
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None

    def s(v, n):
        return v.strip()[:n] if isinstance(v, str) else ""
    items = []
    for it in data["items"][:100]:
        if len(items) == 12:
            break
        if isinstance(it, dict) and s(it.get("title"), 80):
            art = s(it.get("art"), 20)
            items.append({"icon": s(it.get("icon"), 8), "title": s(it.get("title"), 80),
                          "text": s(it.get("text"), 400), "art": art if re.fullmatch(r"[a-z-]*", art) else "",
                          "status": s(it.get("status"), 20), "wide": it.get("wide") is True})
    if not items:
        return None
    out = {"title": s(data.get("title"), 60) or "Coming soon", "note": s(data.get("note"), 200), "items": items}
    nxt = clean_next(data.get("next"))
    if nxt:
        out["next"] = nxt
    return out


def clean_next(n):
    """The next update's launch: {"at": ISO time, "title": ..., "items": [...]} -> with "ts" in seconds."""
    if not isinstance(n, dict) or not isinstance(n.get("at"), str):
        return None
    try:
        from datetime import datetime
        when = datetime.fromisoformat(n["at"].strip().replace("Z", "+00:00"))
        if when.tzinfo is None:
            return None
        ts = int(when.timestamp())
    except ValueError:
        return None
    items = [i.strip()[:60] for i in (n.get("items") or [])[:8] if isinstance(i, str) and i.strip()]
    title = n.get("title").strip()[:60] if isinstance(n.get("title"), str) else ""
    return {"ts": ts, "title": title or "Next update", "items": items}


def roadmap(bundled_path, fetch=None, now=None):
    """The 'Coming soon' list: online copy (cached 6 h), else the bundled one, else an empty list."""
    now = time.time() if now is None else now
    with _roadmap_lock:
        if _roadmap_cache["data"] and now - _roadmap_cache["at"] < ROADMAP_TTL:
            return _roadmap_cache["data"]
    data = None
    try:
        if fetch is None:
            req = urllib.request.Request(ROADMAP_URL, headers={"User-Agent": UA["User-Agent"]})
            with urllib.request.urlopen(req, timeout=8) as r:
                raw = r.read(64 * 1024)
        else:
            raw = fetch(ROADMAP_URL)
        data = clean_roadmap(json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw))
    except Exception:
        data = None
    if data:
        with _roadmap_lock:
            _roadmap_cache.update(at=now, data=dict(data, source="online"))
            return _roadmap_cache["data"]
    try:
        with open(bundled_path, encoding="utf-8") as f:
            local = clean_roadmap(json.load(f))
        if local:
            return dict(local, source="built-in")
    except Exception:
        pass
    return {"title": "Coming soon", "note": "", "items": [], "source": "none"}


def parse_version(v):
    """'v1.2.10' -> (1, 2, 10). Anything unreadable sorts lowest."""
    m = re.match(r"^\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(v or ""))
    return tuple(int(x or 0) for x in m.groups()) if m else (0, 0, 0)


TOKEN = ""                       # a special edition's read-only key for its private repository (see use_repo)


def use_repo(repo, token=""):
    """Read releases from another repository (a special edition's private one), with its read-only key."""
    global UPDATE_REPO, RELEASES_API, RELEASES_PAGE, RAW_FILE, TOKEN, RELEASES_FEED, LATEST_PAGE
    UPDATE_REPO = repo
    RELEASES_API = "https://api.github.com/repos/%s/releases?per_page=15" % repo
    RELEASES_PAGE = "https://github.com/%s/releases" % repo
    RAW_FILE = "https://raw.githubusercontent.com/%s/%%s/CHANGELOG.md" % repo
    # the fallbacks for when GitHub's API says no must read this repository too, not the ordinary app's
    RELEASES_FEED = os.environ.get("KOSAKSI_RELEASES_FEED") or "https://github.com/%s/releases.atom" % repo
    LATEST_PAGE = os.environ.get("KOSAKSI_LATEST_PAGE") or "https://github.com/%s/releases/latest" % repo
    TOKEN = token or ""


def _headers(url, extra=None):
    h = dict(UA, **(extra or {}))
    if TOKEN and (urllib.parse.urlsplit(url).hostname or "").lower() == "api.github.com":
        h["Authorization"] = "Bearer " + TOKEN       # only ever to GitHub's API, never to a download server
    return h


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Follow GitHub's redirect to its download servers only, and drop the key on the way."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        host = (urllib.parse.urlsplit(newurl).hostname or "").lower()
        if not newurl.startswith("https://") or host not in UPDATE_HOSTS:
            raise UpdateError("The update tried to come from somewhere else, so it wasn't downloaded.")
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            for k in [k for k in new.headers if k.lower() == "authorization"]:
                del new.headers[k]
            new.unredirected_hdrs.pop("Authorization", None)
        return new


# A special edition (edition.py) has its own channel: it only takes releases tagged "<channel>-v1.2.3", and the
# ordinary app, which reads plain "v1.2.3" tags only, never takes those.
CHANNEL = ""


def release_version(tag):
    """The version of a release on this copy's channel, or (0, 0, 0) for a release that isn't for it."""
    t = str(tag or "").strip()
    if CHANNEL:
        if not t.lower().startswith(CHANNEL + "-v"):
            return (0, 0, 0)
        t = t[len(CHANNEL) + 1:]
    return parse_version(t)


def _get_json(url, timeout=15):
    req = urllib.request.Request(url, headers=_headers(url))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def this_platform():
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        arm = platform.machine().lower() in ("arm64", "aarch64")
        if not arm:     # an Intel build running on Apple Silicon under Rosetta still wants the Apple Silicon app
            try:
                arm = subprocess.run(["sysctl", "-n", "sysctl.proc_translated"], capture_output=True,
                                     text=True, timeout=3).stdout.strip() == "1"
            except Exception:
                pass
        return "mac-arm" if arm else "mac-intel"
    return "linux"


def pick_asset(release, plat=None):
    """The file in a release that installs on this computer, or None."""
    plat = plat or this_platform()
    assets = [a for a in release.get("assets") or [] if a.get("browser_download_url")]

    def name(a):
        return (a.get("name") or "").lower()
    if plat == "windows":
        exes = [a for a in assets if name(a).endswith(".exe") and "setup" not in name(a)]   # the app, not the installer
        return next((a for a in exes if name(a) == "kosaksi.co.exe"),
                    next((a for a in exes if "win" in name(a)), exes[0] if exes else None))
    if plat.startswith("mac"):
        dmgs = [a for a in assets if name(a).endswith(".dmg")]
        want = ("apple-silicon", "arm64", "applesilicon") if plat == "mac-arm" else ("intel", "x86_64", "x64")
        other = ("intel", "x86_64", "x64") if plat == "mac-arm" else ("apple-silicon", "arm64", "applesilicon")
        exact = next((a for a in dmgs if any(w in name(a) for w in want)), None)
        neutral = next((a for a in dmgs if not any(w in name(a) for w in other)), None)
        return exact or neutral
    return None


def _latest_without_api():
    """The newest release from the public pages (no API limit): its tag from where releases/latest leads,
    its notes from CHANGELOG.md at that tag, and the installer files by their fixed names."""
    req = urllib.request.Request(LATEST_PAGE, headers={"User-Agent": UA["User-Agent"]}, method="HEAD")
    with urllib.request.urlopen(req, timeout=15) as r:
        final = r.geturl()
    m = re.search(r"/releases/tag/([^/?#]+)", final or "")
    if not m:
        return []                                  # nothing published yet
    tag = urllib.request.unquote(m.group(1))
    notes = ""
    try:
        req = urllib.request.Request(RAW_FILE % urllib.request.quote(tag), headers={"User-Agent": UA["User-Agent"]})
        with urllib.request.urlopen(req, timeout=15) as r:
            text = r.read(500000).decode("utf-8", "replace")
        v = re.escape(tag.lstrip("vV"))
        mm = re.search(r"^##\s*\[?v?%s\]?[^\n]*\n(.*?)(?=^##\s|\Z)" % v, text, re.M | re.S)
        notes = mm.group(1).strip() if mm else ""
    except Exception:
        pass
    base = "https://github.com/%s/releases/download/%s/" % (UPDATE_REPO, urllib.request.quote(tag))
    sums = _checksums(base + "SHA256SUMS.txt")       # without them the updater refuses the download
    return [{"tag_name": tag, "name": "kosaksi.co " + tag, "body": notes, "draft": False, "prerelease": False,
             "published_at": "", "html_url": final,
             "assets": [{"name": n, "browser_download_url": base + n, "size": 0,
                         "digest": ("sha256:" + sums[n]) if n in sums else ""} for n in ASSET_NAMES]}]


RELEASES_FEED = os.environ.get("KOSAKSI_RELEASES_FEED") or "https://github.com/%s/releases.atom" % UPDATE_REPO


def _get_text(url, limit=500000):
    req = urllib.request.Request(url, headers={"User-Agent": UA["User-Agent"]})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read(limit).decode("utf-8", "replace")


def _channel_without_api():
    """A special edition's newest release from GitHub's public releases feed (no API limit; it lists
    pre-releases too): the newest tag on this copy's channel, and its installer files by their fixed names."""
    tags = re.findall(r"/releases/tag/([^\"'<>/?#\s]+)", _get_text(RELEASES_FEED))
    tags = [urllib.request.unquote(t) for t in dict.fromkeys(tags) if release_version(urllib.request.unquote(t)) > (0, 0, 0)]
    if not tags:
        return []                                  # nothing published on this channel yet
    tag = max(tags, key=release_version)
    base = "https://github.com/%s/releases/download/%s/" % (UPDATE_REPO, urllib.request.quote(tag))
    sums = _checksums(base + "SHA256SUMS.txt")       # without them the updater refuses the download
    return [{"tag_name": tag, "name": "kosaksi.co " + tag, "body": "", "draft": False, "prerelease": True,
             "published_at": "", "html_url": "https://github.com/%s/releases/tag/%s" % (UPDATE_REPO, urllib.request.quote(tag)),
             "assets": [{"name": n, "browser_download_url": base + n, "size": 0,
                         "digest": ("sha256:" + sums[n]) if n in sums else ""} for n in ASSET_NAMES]}]


def _checksums(url):
    """{file name: sha256} from a release's SHA256SUMS.txt ("<hash>  <name>" lines); {} if it can't be read."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA["User-Agent"]})
        with urllib.request.urlopen(req, timeout=15) as r:
            text = r.read(20000).decode("utf-8", "replace")
    except Exception:
        return {}
    out = {}
    for line in text.splitlines():
        m = re.fullmatch(r"\s*([0-9a-fA-F]{64})\s+\*?(\S+)\s*", line)
        if m:
            out[m.group(2)] = m.group(1).lower()
    return out


def releases():
    """Published releases, newest version first (drafts and pre-releases are skipped)."""
    global TOKEN
    try:
        data = _get_json(RELEASES_API)
    except urllib.error.HTTPError as e:
        if e.code == 401 and TOKEN:
            # the edition's key has expired or was replaced: without it, updates still work while its
            # repository is public, instead of failing on every check until a new copy is installed by hand
            TOKEN = ""
            return releases()
        if e.code not in (403, 429):
            raise
        data = _channel_without_api() if CHANNEL else _latest_without_api()
    if isinstance(data, dict):
        data = [data]
    # an edition's releases are pre-releases, so the ordinary app's "latest" never points at one
    out = [r for r in data if isinstance(r, dict) and not r.get("draft") and (CHANNEL or not r.get("prerelease"))
           and release_version(r.get("tag_name")) > (0, 0, 0)]
    out.sort(key=lambda r: release_version(r.get("tag_name")), reverse=True)
    return out


def _asset_url(asset):
    """A private repository's files are fetched through GitHub's API (with the key); public ones directly."""
    api = str(asset.get("url") or "")
    if TOKEN and api.startswith("https://api.github.com/repos/%s/releases/assets/" % UPDATE_REPO):
        return api
    return asset.get("browser_download_url")


def summary(release, current, plat=None):
    asset = pick_asset(release, plat)
    return {
        "version": "%d.%d.%d" % release_version(release.get("tag_name")),
        "name": release.get("name") or release.get("tag_name") or "",
        "notes": (release.get("body") or "").strip()[:20000],
        "date": (release.get("published_at") or "")[:10],
        "url": release.get("html_url") or RELEASES_PAGE,
        "newer": release_version(release.get("tag_name")) > parse_version(current),
        "asset": {"name": asset.get("name"), "size": asset.get("size") or 0,
                  "url": _asset_url(asset), "digest": asset.get("digest") or ""} if asset else None,
    }


def can_self_install(frozen, plat=None):
    plat = plat or this_platform()
    return bool(frozen) and plat in ("windows", "mac-arm", "mac-intel")


# ---------------------------------------------------------------- download
# updates come only from GitHub (the release page link redirects to its download servers)
UPDATE_HOSTS = {"github.com", "api.github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}

def download(asset, folder, progress=None):
    """Download a release file and check it. Returns its path."""
    url = asset.get("url") or ""
    if not url.startswith("https://"):
        raise UpdateError("The update link isn't secure (https).")
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host not in UPDATE_HOSTS:
        raise UpdateError("The update isn't from kosaksi.co's GitHub releases.")
    want_digest = (asset.get("digest") or "").lower()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", want_digest):
        raise UpdateError("The update has no checksum to check it against, so it wasn't installed.")
    size = int(asset.get("size") or 0)
    if size > MAX_DOWNLOAD:
        raise UpdateError("The update file is too big.")
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", asset.get("name") or "update.bin")
    path = os.path.join(folder, name)
    digest = hashlib.sha256()
    got = 0
    req = urllib.request.Request(url, headers=_headers(url, {"Accept": "application/octet-stream"}))
    # with a key: our own redirect rules, so the key never reaches the download server
    get = urllib.request.build_opener(_SafeRedirect).open if TOKEN else urllib.request.urlopen
    with get(req, timeout=60) as r, open(path, "wb") as f:
        total = size or int(r.headers.get("Content-Length") or 0)
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            got += len(chunk)
            if got > MAX_DOWNLOAD:
                raise UpdateError("The update file is too big.")
            digest.update(chunk)
            f.write(chunk)
            if progress:
                progress(got, total)
    if size and got != size:
        raise UpdateError("The download was cut off (%d of %d bytes). Try again." % (got, size))
    if want_digest[7:] != digest.hexdigest():
        raise UpdateError("The downloaded file doesn't match the release (checksum). Try again.")
    return path


# ---------------------------------------------------------------- install
def current_mac_bundle(executable=None):
    """/Applications/kosaksi.co.app for a running .app, else None."""
    exe = os.path.realpath(executable or sys.executable)
    m = re.match(r"^(.*?\.app)/Contents/MacOS/[^/]+$", exe)
    return m.group(1) if m else None


def _run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=kw.pop("timeout", 180), **kw)
    if r.returncode != 0:
        raise UpdateError("%s failed: %s" % (os.path.basename(cmd[0]), (r.stderr or r.stdout).strip()[:300]))
    return r.stdout


def install_mac(dmg, bundle, relaunch=True):
    """Swap the app inside the .dmg in for the running one, keeping the old copy until the new one is in place."""
    if not bundle or not bundle.endswith(".app"):
        raise UpdateError("Couldn't find the installed kosaksi.co.app.")
    parent = os.path.dirname(bundle)
    if not os.access(parent, os.W_OK):
        raise UpdateError("No permission to replace %s. Open the downloaded .dmg and drag kosaksi.co to Applications." % bundle)
    mount = tempfile.mkdtemp(prefix="kosaksi-dmg-")
    _run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", mount, dmg])
    try:
        apps = [n for n in os.listdir(mount) if n.endswith(".app")]
        if not apps:
            raise UpdateError("The update doesn't contain the app.")
        fresh = os.path.join(parent, ".kosaksi-update.app")
        old = os.path.join(parent, ".kosaksi-old.app")
        for p in (fresh, old):
            shutil.rmtree(p, ignore_errors=True)
        _run(["ditto", os.path.join(mount, apps[0]), fresh])
    finally:
        subprocess.run(["hdiutil", "detach", mount, "-quiet", "-force"], capture_output=True, timeout=60)
        shutil.rmtree(mount, ignore_errors=True)
    subprocess.run(["xattr", "-dr", "com.apple.quarantine", fresh], capture_output=True, timeout=60)
    os.rename(bundle, old)
    try:
        os.rename(fresh, bundle)
    except OSError:
        os.rename(old, bundle)                 # put the working app back
        raise
    shutil.rmtree(old, ignore_errors=True)
    if relaunch:
        # open the new app a moment after this one has quit (a helper that outlives this process); the new app
        # also waits for this one to let go, and asks it to quit if it is still running
        subprocess.Popen(["/bin/sh", "-c", 'sleep 3; open -n "$0"', bundle], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return bundle


def windows_swap_script(new_exe, target, pid):
    """A small .bat that waits for this kosaksi.co to close, puts the new .exe in its place and starts it."""
    return "\r\n".join([
        "@echo off",
        "setlocal",
        ":wait",
        'tasklist /FI "PID eq %d" 2>NUL | find "%d" >NUL && (timeout /t 1 /nobreak >NUL & goto wait)' % (pid, pid),
        "set tries=0",
        ":swap",
        'move /Y "%s" "%s" >NUL 2>&1 && goto done' % (new_exe, target),
        "set /a tries+=1",
        "if %tries% GEQ 30 goto fail",
        "timeout /t 1 /nobreak >NUL",
        "goto swap",
        ":done",
        'start "" "%s"' % target,
        ":fail",
        '(goto) 2>nul & del "%~f0"',
        "",
    ])


def install_windows(new_exe, target, pid=None):
    target = os.path.abspath(target)
    staged = target + ".new"
    shutil.copyfile(new_exe, staged)
    bat = os.path.join(tempfile.gettempdir(), "kosaksi-update-%d.bat" % int(time.time()))
    with open(bat, "w", encoding="utf-8") as f:
        f.write(windows_swap_script(staged, target, pid or os.getpid()))
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) \
        | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(["cmd", "/c", bat], creationflags=flags, close_fds=True)
    return target


# ---------------------------------------------------------------- the update manager used by the app
class Updater:
    def __init__(self, current, frozen, settings=None):
        self.current = current
        self.frozen = frozen
        self.settings = settings if settings is not None else {}
        self.lock = threading.Lock()
        self.state = "idle"            # idle | checking | available | uptodate | downloading | installing | ready | error
        self.error = ""
        self.latest = None
        self.history = []
        self.checked_at = 0
        self.waiting = False           # an automatic install is waiting for the game to close
        self.progress = 0.0
        self.downloaded = ""
        self.auto_tried = ""           # the version an automatic install was tried for (not retried until the next check)

    def info(self):
        with self.lock:
            return {
                "current": self.current, "state": self.state, "error": self.error, "latest": self.latest,
                "history": self.history, "checked_at": self.checked_at, "progress": round(self.progress, 3),
                "auto_check": self.settings.get("auto_check", True), "can_install": can_self_install(self.frozen),
                "auto_install": self.settings.get("auto_install", True), "waiting_for_game": self.waiting,
                "platform": this_platform(), "releases_page": RELEASES_PAGE, "downloaded": bool(self.downloaded),
            }

    def check(self):
        with self.lock:
            if self.state in ("downloading", "installing"):
                return self.info_unlocked()
            self.state, self.error = "checking", ""
        try:
            rel = releases()
            hist = [summary(r, self.current) for r in rel[:10]]
            newest = hist[0] if hist else None
            with self.lock:
                self.history = hist
                if not (self.latest and newest and self.latest.get("version") == newest.get("version")):
                    self.auto_tried = ""
                self.latest = newest if newest and newest["newer"] else None
                self.state = "available" if self.latest else "uptodate"
                self.checked_at = int(time.time())
        except Exception as e:
            with self.lock:
                self.state = "error"
                self.error = "Couldn't check for updates (%s)." % (getattr(e, "reason", None) or e)
                self.checked_at = int(time.time())
        return self.info()

    def info_unlocked(self):
        return {"current": self.current, "state": self.state}

    def install(self, quit_app, bundle=None, exe=None):
        """Download and install the newest release, then hand over to it. quit_app() ends this copy."""
        with self.lock:
            latest = self.latest
            if not latest:
                raise UpdateError("There's no update to install.")
            if not can_self_install(self.frozen):
                raise UpdateError("This copy runs from the source code: download the update from the releases page.")
            if not latest.get("asset"):
                raise UpdateError("This update has no download for your computer yet. Try again later.")
            if self.state in ("downloading", "installing"):
                raise UpdateError("The update is already being installed.")
            self.state, self.error, self.progress = "downloading", "", 0.0
        threading.Thread(target=self._install, args=(latest, quit_app, bundle, exe), daemon=True).start()

    def _install(self, latest, quit_app, bundle, exe):
        folder = tempfile.mkdtemp(prefix="kosaksi-update-")

        def progress(got, total):
            with self.lock:
                self.progress = (got / total) if total else 0.0
        try:
            path = download(latest["asset"], folder, progress)
            with self.lock:
                self.state, self.progress, self.downloaded = "installing", 1.0, path
            plat = this_platform()
            if plat.startswith("mac"):
                install_mac(path, bundle or current_mac_bundle())
            else:
                install_windows(path, exe or sys.executable)
            with self.lock:
                self.state = "ready"
            time.sleep(1.5)                     # let the panel show "Restarting..."
            quit_app()
        except Exception as e:
            with self.lock:
                self.state = "error"
                self.error = str(e) if isinstance(e, UpdateError) else "The update didn't install (%s)." % e

    def maybe_auto_install(self, quit_app, busy=None):
        """Install a waiting update by itself, if allowed, possible, and no game is showing on Discord right now."""
        with self.lock:
            latest = self.latest
            ready = (latest and latest.get("asset") and self.state == "available"
                     and self.settings.get("auto_install", True) and can_self_install(self.frozen)
                     and self.auto_tried != latest.get("version"))
        if not ready:
            self.waiting = False
            return False
        if busy and busy():
            self.waiting = True             # try again when the game closes
            return False
        self.waiting = False
        with self.lock:
            self.auto_tried = latest.get("version")
        try:
            self.install(quit_app)
            return True
        except UpdateError:
            return False

    def watch_launch(self, ts):
        """A new version is announced for time ts: check a few minutes after it (spread out, so not everyone at
        once), then every 10 minutes for two hours, whatever the usual 6-hour schedule says."""
        import random
        self.launch = {"ts": ts, "first": ts + random.randint(30, 300)}

    def launch_due(self, now, last_check):
        L = getattr(self, "launch", None)
        if not L or now < L["first"] or now > L["ts"] + 2 * 3600:
            return False
        if self.state in ("available", "downloading", "installing", "ready"):
            return False                               # already found it
        return now - last_check >= 600 or last_check < L["first"]

    def loop(self, quit_app=None, busy=None, stop=None, first_delay=60, tick=60):
        """Check a minute after starting, then every 6 hours (unless turned off), and install by itself when allowed."""
        time.sleep(first_delay)
        last_check = 0
        while not (stop and stop.is_set()):
            now = time.time()
            due = now - last_check >= CHECK_EVERY or self.launch_due(now, last_check)
            if self.settings.get("auto_check", True) and due:
                self.check()
                last_check = time.time()
            if quit_app:
                self.maybe_auto_install(quit_app, busy)
            for _ in range(max(1, tick // 5)):
                if stop and stop.is_set():
                    return
                time.sleep(min(5, tick))
