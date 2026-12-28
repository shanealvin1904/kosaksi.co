"""The game's own logo next to your name on Discord.

Discord shows, beside your name in the member list and in chats, the icon of the Discord app that sent your
activity. kosaksi.co's cards come from its own Discord app, so Discord showed kosaksi.co's icon (or a "?" when
that app has none) whatever game you played. Discord publishes a public list of the games it knows, each with its
own Discord app and icon (applications/detectable, no key needed). If the game you're playing is in that list,
kosaksi.co sends the card through that game's own app, so its logo shows beside your name. Games that aren't in
the list keep using kosaksi.co's app. This is not an official Discord feature; it can be switched off in Settings.

The list is large, so only what's needed (names, aliases, program names, icons) is kept on this computer and it's
fetched again once a week.
"""
import json
import os
import re
import threading
import time

import games_db

DETECTABLE_URL = "https://discord.com/api/v10/applications/detectable"
REFRESH = 7 * 86400
# program names too common to say which game it is
GENERIC_EXES = {"launcher.exe", "game.exe", "start.exe", "setup.exe", "client.exe", "main.exe", "app.exe", "play.exe",
                "run.exe", "unitycrashhandler64.exe", "crashreporter.exe", "java.exe", "javaw.exe", "python.exe",
                "steam.exe", "epicgameslauncher.exe", "unrealcefsubprocess.exe", "launcher", "game", "start", "main"}


def norm(name):
    """'Grand Theft Auto V™' -> 'grand theft auto v'."""
    name = re.sub(r"[™®©]", "", str(name or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", name).strip()


INDEX_VERSION = 2   # lists saved by 1.11.0 matched a program by its file name alone: fetched again


def norm_path(path):
    """'C:\\Games\\Hades\\x64\\Hades.exe' -> 'c:/games/hades/x64/hades.exe' (Discord's '>' = 'exactly this name' dropped)."""
    return str(path or "").strip().lstrip(">").replace("\\", "/").rstrip("/").lower()


def exe_key(path):
    """'C:/Games/Hades/x64/Hades.exe' -> 'hades.exe'; 'Hades.app' -> 'hades.app'."""
    return norm_path(path).split("/")[-1]


def build_index(apps):
    """From Discord's list: {"apps": {id: [name, icon]}, "names": {name: id}, "exes": {program: id},
    "paths": {program: [[folder/program, id], ...]}, "v": INDEX_VERSION}.
    Discord names many programs with their folder ('dragon ball the breakers/start_game.exe'): those only match a
    game whose path ends with that folder and program, so another game's 'start_game.exe' doesn't get its logo.
    A name or program shared by two different games is dropped, so it never picks the wrong one."""
    out = {"apps": {}, "names": {}, "exes": {}, "paths": {}, "v": INDEX_VERSION}
    taken = {"names": set(), "exes": set(), "suffixes": set()}
    suffix = {}

    def put(kind, key, aid):
        if not key or key in taken[kind]:
            return
        have = out[kind].get(key)
        if have and have != aid:
            del out[kind][key]
            taken[kind].add(key)
        else:
            out[kind][key] = aid

    for a in apps if isinstance(apps, list) else []:
        if not isinstance(a, dict):
            continue
        aid, icon, name = str(a.get("id") or ""), a.get("icon"), a.get("name")
        if not re.fullmatch(r"\d{5,25}", aid) or not isinstance(icon, str) or not re.fullmatch(r"(a_)?[0-9a-f]{32}", icon) \
                or not isinstance(name, str) or not name.strip():
            continue
        out["apps"][aid] = [name.strip()[:120], icon]
        for n in [name] + [x for x in (a.get("aliases") or []) if isinstance(x, str)]:
            put("names", norm(n), aid)
        for e in a.get("executables") or []:
            if not isinstance(e, dict) or e.get("is_launcher") or not isinstance(e.get("name"), str):
                continue
            full = norm_path(e["name"])
            key = full.split("/")[-1]
            if not key or key in GENERIC_EXES:
                continue
            if "/" not in full:
                put("exes", key, aid)
            elif full not in taken["suffixes"]:
                if suffix.get(full, aid) != aid:
                    del suffix[full]
                    taken["suffixes"].add(full)
                else:
                    suffix[full] = aid
    for full, aid in suffix.items():
        out["paths"].setdefault(full.split("/")[-1], []).append([full, aid])
    return out


def icon_url(aid, icon, size=64):
    return "https://cdn.discordapp.com/app-icons/%s/%s.png?size=%d" % (aid, icon, size)


class GameIcons:
    def __init__(self, path):
        self.path = path
        self.index = None
        self.at = 0
        self.lock = threading.Lock()
        self.busy = False
        self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d.get("index"), dict) and isinstance(d["index"].get("apps"), dict) \
                    and d["index"].get("v") == INDEX_VERSION:
                self.index, self.at = d["index"], float(d.get("at") or 0)
        except (OSError, ValueError, AttributeError):
            pass

    def refresh(self, now=None, fetch=None):
        """Fetch Discord's list again (at most once a week). Returns True when there's a fresh list."""
        now = time.time() if now is None else now
        with self.lock:
            if self.busy or (self.index and now - self.at < REFRESH):
                return False
            self.busy = True
        try:
            apps = (fetch or (lambda: games_db._get_json(DETECTABLE_URL, timeout=30)))()
            index = build_index(apps)
            if not index["apps"]:
                return False
            with self.lock:
                self.index, self.at = index, now
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"at": now, "index": index}, f, separators=(",", ":"))
            os.replace(tmp, self.path)
            return True
        except Exception as e:                      # offline, Discord busy: keep the list we have
            print("Couldn't fetch Discord's game list:", e)
            return False
        finally:
            with self.lock:
                self.busy = False

    def refresh_soon(self):
        threading.Thread(target=self.refresh, daemon=True).start()

    def find(self, game):
        """{"id", "name", "icon"} for this game's own Discord app, or None."""
        idx = self.index
        if not idx or not game:
            return None
        aid = None
        for p in (game.get("path"), game.get("exe")):
            full = norm_path(p)
            key = full.split("/")[-1]
            if not key or key in GENERIC_EXES:
                continue
            # the longest folder/program Discord lists that this game's path ends with
            fits = [(len(s), a) for s, a in (idx.get("paths") or {}).get(key, []) if full == s or full.endswith("/" + s)]
            aid = max(fits)[1] if fits else None
            aid = aid or idx["exes"].get(key) or (idx["exes"].get(key + ".exe") if "." not in key else None)
            if aid:
                break
        if not aid:
            aid = idx["names"].get(norm(game.get("name")))
        app = idx["apps"].get(aid) if aid else None
        return {"id": aid, "name": app[0], "icon": icon_url(aid, app[1])} if app else None
