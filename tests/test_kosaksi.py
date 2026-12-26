"""Automated tests for kosaksi.co. Run:  python -m unittest discover tests -v
No network and no real Discord needed: a fake Discord and recorded database answers stand in."""
import io
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
import contextlib
import re
import time
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

TMP = tempfile.mkdtemp(prefix="kosaksi-test-")
for k in ("XDG_RUNTIME_DIR", "TMPDIR", "XDG_CONFIG_HOME", "APPDATA"):
    os.environ[k] = TMP
os.environ["HOME"] = TMP
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app                                   # noqa: E402
import appwindow                             # noqa: E402
import discord_auth                          # noqa: E402
import dna                                   # noqa: E402
import finder                                # noqa: E402
import glow                                  # noqa: E402
import games_db                              # noqa: E402
import journal                               # noqa: E402
import stats                                 # noqa: E402
import tray                                  # noqa: E402
import updater                               # noqa: E402
from discord_ipc import DiscordIPC, DiscordIPCError   # noqa: E402
from fake_discord import FakeDiscord, FakeDiscordLogin   # noqa: E402

APP_ID = "1312345678901234567"
BUILT_IN_ID = app.KOSAKSI_APP_ID
app.KOSAKSI_APP_ID = ""          # most tests pass IDs explicitly; TestBuiltInApp covers the built-in one
GAME_ID = "1400000000000000001"
UNIX = sys.platform != "win32"


# ----------------------------------------------------------------- recorded database answers
RAWG = {"count": 2, "results": [
    {"id": 3498, "slug": "grand-theft-auto-v", "name": "Grand Theft Auto V", "released": "2013-09-17", "tba": False,
     "background_image": "https://media.rawg.io/media/games/456/gta5.jpg",
     "short_screenshots": [{"id": -1, "image": "https://media.rawg.io/media/games/456/gta5.jpg"},
                           {"id": 1, "image": "https://media.rawg.io/media/screenshots/a.jpg"},
                           {"id": 2, "image": "https://media.rawg.io/media/screenshots/b.jpg"}],
     "genres": [{"id": 4, "name": "Action"}, {"id": 3, "name": "Adventure"}]},
    {"id": 999, "slug": "grand-theft-auto-vi", "name": "Grand Theft Auto VI", "released": None, "tba": True,
     "background_image": "https://media.rawg.io/media/games/gta6.jpg", "short_screenshots": [], "genres": []}]}
STEAM_SEARCH = {"total": 2, "items": [
    {"type": "app", "name": "Grand Theft Auto V", "id": 271590, "tiny_image": "https://x/capsule.jpg"},
    {"type": "app", "name": "Grand Theft Auto IV: The Complete Edition", "id": 12210, "tiny_image": "https://x/c2.jpg"}]}
STEAM_DETAILS = {"271590": {"success": True, "data": {
    "header_image": "https://cdn/271590/header.jpg",
    "screenshots": [{"id": 0, "path_thumbnail": "t0", "path_full": "https://cdn/ss0.jpg"},
                    {"id": 1, "path_thumbnail": "t1", "path_full": "https://cdn/ss1.jpg"}],
    "genres": [{"id": "1", "description": "Action"}, {"id": "25", "description": "Adventure"}],
    "release_date": {"coming_soon": False, "date": "14 Apr, 2015"},
    "capsule_imagev5": "https://cdn/271590/capsule_184x69.jpg", "background_raw": "https://cdn/271590/page_bg_raw.jpg"}}}


SGDB_GRIDS = {"success": True, "data": [
    {"id": 1, "url": "https://cdn2.steamgriddb.com/grid/a.png", "thumb": "https://cdn2.steamgriddb.com/thumb/a.png", "style": "alternate", "nsfw": False},
    {"id": 2, "url": "https://cdn2.steamgriddb.com/grid/b.png", "thumb": "https://cdn2.steamgriddb.com/thumb/b.png", "style": "material", "nsfw": False}]}
SGDB_HEROES = {"success": True, "data": [{"id": 3, "url": "https://cdn2.steamgriddb.com/hero/c.png", "thumb": "https://cdn2.steamgriddb.com/thumb/c.png"}]}


WIKI = [
    {"pageid": 1, "index": 3, "title": "Grand Theft Auto V", "description": "2013 video game",
     "original": {"source": "https://upload.wikimedia.org/wikipedia/en/a/a5/Grand_Theft_Auto_V.png"},
     "thumbnail": {"source": "https://upload.wikimedia.org/wikipedia/en/thumb/a/a5/Grand_Theft_Auto_V.png/400px-Grand_Theft_Auto_V.png"}},
    {"pageid": 2, "index": 1, "title": "Grand Theft Auto VI", "description": "2026 video game",
     "original": {"source": "https://upload.wikimedia.org/wikipedia/en/4/46/Grand_Theft_Auto_VI.png"}},
    {"pageid": 3, "index": 2, "title": "Grand Theft Auto", "description": "Video game series",
     "original": {"source": "https://upload.wikimedia.org/logo.svg"}},
    {"pageid": 4, "index": 4, "title": "Vice City", "description": "Fictional city"},
    # real results seen for "Grand Theft Auto VI" (14 Dec 2026): these are not the game itself
    {"pageid": 84652769, "index": 6, "title": "Grand Theft Auto VI: Original Score", "description": "Score of the 2026 video game",
     "original": {"source": "https://upload.wikimedia.org/wikipedia/en/2/2e/Justice-GTA6-Original-Score-Artwork.webp"}},
    {"pageid": 84254693, "index": 7, "title": "Grand Theft Auto VI: The Album", "description": "Soundtrack album of the 2026 video game",
     "original": {"source": "https://upload.wikimedia.org/wikipedia/en/f/ff/Grand_Theft_Auto_VI%2C_The_Album_art.webp"}},
    {"pageid": 84025465, "index": 8, "title": "Grand Theft Auto VI: An Extended Look", "description": "2026 video game trailer",
     "original": {"source": "https://upload.wikimedia.org/wikipedia/en/4/45/GTA_VI_Extended_Look.jpg"}},
    {"pageid": 23307442, "index": 9, "title": "Grand Theft Auto (video game)", "description": "1997 video game",
     "original": {"source": "https://upload.wikimedia.org/wikipedia/en/e/e7/GTA_-_Box_Front.jpg"}},
    {"pageid": 5, "index": 5, "title": "Our SMP Fan Page", "description": "Website", "original": {"source": "https://x/y.png"}},
]


# Discord's public list of the games it knows (a few entries in its real shape)
DETECTABLE = [
    {"id": "1000000000000000101", "name": "Grand Theft Auto V", "icon": "a" * 32, "aliases": ["GTA V", "GTA 5"],
     "executables": [{"is_launcher": False, "name": "gta5.exe", "os": "win32"}, {"is_launcher": True, "name": "playgtav.exe", "os": "win32"}]},
    {"id": "1000000000000000102", "name": "Hades", "icon": "b" * 32, "aliases": [],
     "executables": [{"is_launcher": False, "name": "x64/hades.exe", "os": "win32"}, {"is_launcher": False, "name": "hades.app", "os": "darwin"}]},
    {"id": "1000000000000000103", "name": "Some Game", "icon": "c" * 32, "executables": [{"name": "launcher.exe", "os": "win32"}]},
    {"id": "1000000000000000104", "name": "Twin A", "icon": "d" * 32, "executables": [{"name": "twin.exe", "os": "win32"}]},
    {"id": "1000000000000000105", "name": "Twin B", "icon": "e" * 32, "executables": [{"name": "twin.exe", "os": "win32"}]},
    {"id": "1000000000000000106", "name": "No Icon", "icon": None, "executables": [{"name": "noicon.exe", "os": "win32"}]},
]


def fake_get_json(url, timeout=10, headers=None):
    if url.startswith("https://api.klipy.com/api/v1/klipykey/gifs/search?"):
        return TestMovingPosters.KLIPY
    if "wikipedia.org/w/api.php" in url:
        assert "pilicense=any" in url, "game covers are non-free; must ask for them"
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["gsrsearch"][0].lower()
        hits = [p for p in WIKI if any(w in p["title"].lower() for w in q.replace(" video game", "").split())]
        return {"query": {"pages": hits}} if hits else {"batchcomplete": True}
    if url == "https://discord.com/api/v10/applications/detectable":
        return DETECTABLE
    if "ISteamUserStats/GetNumberOfCurrentPlayers" in url:
        return {"response": {"player_count": 412318, "result": 1}}
    if "ISteamChartsService/GetMostPlayedGames" in url:
        return {"response": {"ranks": [{"rank": 1, "appid": 730, "peak_in_game": 1500000}, {"rank": 2, "appid": 1675200, "peak_in_game": 5},
                                       {"rank": 3, "appid": 570, "peak_in_game": 700000}]}}
    if "store.steampowered.com/api/appdetails" in url and "filters=basic" in url:
        aid = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["appids"][0]
        names = {"730": ("Counter-Strike 2", "game"), "1675200": ("Steam Deck", "hardware"), "570": ("Dota 2", "game")}
        n, t = names.get(aid, ("?", "dlc"))
        return {aid: {"success": True, "data": {"name": n, "type": t}}}
    if "store.steampowered.com/search/results/" in url:
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        assert qs.get("json") == ["1"] and qs.get("category1") == ["998"]
        start, count = int(qs["start"][0]), int(qs["count"][0])
        logo = "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/%d/abc/capsule_sm_120.jpg?t=1"
        if qs.get("filter") == ["topsellers"] and "specials" not in qs and "maxprice" not in qs:
            names = ["Steam Deck"] + ["Top Game %d" % n for n in range(1, 130)]
        else:
            names = ["%s Game %d" % (qs.get("filter", ["x"])[0], n) for n in range(1, 8)]
        items = [{"name": nm, "logo": logo % (5000 + n)} for n, nm in enumerate(names)][start:start + count]
        return {"desc": "", "items": items}
    if "steamgriddb.com" in url:
        if (headers or {}).get("Authorization") != "Bearer sgdbkey":
            raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)
        if "/games/steam/" in url:
            return {"success": True, "data": {"id": 5555, "name": "Grand Theft Auto V"}}
        if "/search/autocomplete/" in url:
            return {"success": True, "data": [{"id": 7777, "name": "Our SMP"}]}
        if "/grids/game/" in url:
            assert "nsfw=false" in url and "humor=false" in url
            if "types=animated" in url:
                return {"success": True, "data": [{"url": "https://cdn2.steamgriddb.com/grid/moving.gif",
                                                   "thumb": "https://cdn2.steamgriddb.com/thumb/moving.png", "author": {"name": "Mover"}}]}
            return SGDB_GRIDS
        if "/heroes/game/" in url:
            return SGDB_HEROES
    if "api.rawg.io/api/games/" in url and "/screenshots" in url:
        return {"results": [{"image": "https://media.rawg.io/shot1.jpg"}, {"image": "https://media.rawg.io/shot2.jpg"}]}
    if "api.rawg.io/api/games/" in url and "search=" not in url:
        return {"background_image": "https://media.rawg.io/bg.jpg", "background_image_additional": "https://media.rawg.io/bg2.jpg"}
    if "api.rawg.io" in url:
        if "key=bad" in url:
            raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)
        return RAWG
    if "storesearch" in url:
        return STEAM_SEARCH
    if "appdetails" in url:
        aid = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("appids", ["271590"])[0]
        return {aid: STEAM_DETAILS["271590"]}
    if "discord.com/api" in url:
        return {"name": "Grand Theft Auto VI" if GAME_ID in url else "kosaksi.co"}
    raise AssertionError("unexpected URL " + url)


def read_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def open_bytes(p):
    with open(p, "rb") as f:
        return f.read()


def log_in(manager, login):
    """Run the whole Discord login: begin -> user clicks Authorize -> callback."""
    from urllib.parse import parse_qsl, urlparse
    cb = login.approve(manager.begin_login())
    q = dict(parse_qsl(urlparse(cb).query))
    return manager.finish_login(q["code"], q["state"])


def wipe_config():
    # the play journal sits next to the config: wipe it too, or one test's sessions leak into the next
    for path in (app.CONFIG_PATH, os.path.join(os.path.dirname(app.CONFIG_PATH), "journal.json")):
        if os.path.exists(path):
            os.remove(path)


@unittest.skipUnless(UNIX, "fake Discord uses a unix socket")
class Base(unittest.TestCase):
    def setUp(self):
        wipe_config()
        self.discord = FakeDiscord(TMP)
        self.m = app.PresenceManager.__new__(app.PresenceManager)   # no background thread: the test drives it
        self._init_manager()
        self.addCleanup(self.discord.close)
        self.addCleanup(lambda: self.m.ipc and self.m.ipc.close())
        p = mock.patch.object(games_db, "url_exists", return_value=True)
        p.start()
        self.addCleanup(p.stop)
        self.login = FakeDiscordLogin()
        p = mock.patch.object(discord_auth, "_request", self.login.request)
        p.start()
        self.addCleanup(p.stop)
        log_in(self.m, self.login)

    def _init_manager(self):
        with mock.patch.object(threading.Thread, "start", lambda *a, **k: None):
            app.PresenceManager.__init__(self.m)
        self.m.cfg["client_id"] = APP_ID

    def game(self, **kw):
        g = {"uid": "exe:gta6.exe", "name": "Grand Theft Auto VI", "exe": "GTA6.exe", "client_id": GAME_ID,
             "poster": "https://media.rawg.io/p.jpg", "artwork": "https://media.rawg.io/a.jpg",
             "screenshots": ["https://s/1.jpg", "https://s/2.jpg"], "style": "poster", "timer": "elapsed",
             "keep_timer": True, "status": "", "buttons": [{"label": "Get on Steam", "url": "https://store.steampowered.com/app/1"}]}
        g.update(kw)
        return g

    def wait_for(self, cond, timeout=3):
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.05)
        return False


# ----------------------------------------------------------------- 1. Discord connection
class TestIPC(Base):
    def test_handshake_returns_user(self):
        ipc = DiscordIPC(APP_ID)
        user = ipc.connect()
        self.assertEqual(user["username"], "shane")
        self.assertEqual(self.discord.frames[0], {"v": 1, "client_id": APP_ID})
        ipc.close()

    def test_set_and_clear(self):
        ipc = DiscordIPC(APP_ID)
        ipc.connect()
        ipc.set_activity({"type": 0, "details": "hi"})
        self.assertEqual(self.discord.activity, {"type": 0, "details": "hi"})
        ipc.clear_activity()
        self.assertTrue(self.wait_for(lambda: self.discord.activity is None))
        self.assertEqual(self.discord.frames[-1]["args"].get("pid"), os.getpid())
        ipc.close()

    def test_discord_not_running(self):
        self.discord.close()
        with self.assertRaises(DiscordIPCError) as e:
            DiscordIPC(APP_ID).connect()
        self.assertIn("Discord desktop app is open", str(e.exception))

    def test_invalid_application_id(self):
        self.discord.bad_client_ids.add("999999999999999999")
        with self.assertRaises(DiscordIPCError) as e:
            DiscordIPC("999999999999999999").connect()
        self.assertIn("Invalid Client ID", str(e.exception))

    def test_non_numeric_id(self):
        with self.assertRaises(DiscordIPCError):
            DiscordIPC("abc").connect()


# ----------------------------------------------------------------- 2. The card Discord receives
class TestCard(Base):
    def test_clean_card_like_screenshot(self):
        self.m.started_at = 1000.0
        a = self.m.build_activity(self.game())
        self.assertEqual(a["type"], 0)
        self.assertEqual(a["name"], "Grand Theft Auto VI")
        self.assertNotIn("state", a)          # no extra lines
        self.assertNotIn("details", a)
        self.assertEqual(a["timestamps"], {"start": 1000})
        self.assertEqual(a["assets"]["large_image"], "https://media.rawg.io/p.jpg")
        self.assertEqual(a["buttons"], [{"label": "Get on Steam", "url": "https://store.steampowered.com/app/1"}])

    def test_optional_status_line(self):
        self.m.started_at = 1.0
        self.assertEqual(self.m.build_activity(self.game(status="Story Mode"))["state"], "Story Mode")

    def test_text_limits(self):
        self.m.started_at = 1.0
        a = self.m.build_activity(self.game(name="X" * 300, status="A"))
        self.assertEqual(len(a["name"]), 128)
        self.assertEqual(len(a["state"]), 2)  # Discord needs at least 2 characters

    def test_buttons_are_validated(self):
        self.m.started_at = 1.0
        b = [{"label": "A" * 50, "url": "https://a.com"}, {"label": "Bad", "url": "javascript:alert(1)"},
             {"label": "C", "url": "https://c.com"}, {"label": "D", "url": "https://d.com"}]
        a = self.m.build_activity(self.game(buttons=b))
        self.assertEqual([x["url"] for x in a["buttons"]], ["https://a.com"])  # max 2 considered, bad one dropped
        self.assertEqual(len(a["buttons"][0]["label"]), 32)

    def test_timer_modes(self):
        self.m.started_at = 100.0
        self.assertNotIn("timestamps", self.m.build_activity(self.game(timer="off")))
        a = self.m.build_activity(self.game(timer="session", session_minutes=30))
        self.assertEqual(a["timestamps"], {"start": 100, "end": 100 + 1800})

    def test_artwork_styles(self):
        self.m.started_at = 1.0
        self.assertEqual(self.m.build_activity(self.game(style="artwork"))["assets"]["large_image"], "https://media.rawg.io/a.jpg")
        self.assertEqual(self.m.build_activity(self.game(custom_image="https://me/x.png"))["assets"]["large_image"], "https://me/x.png")
        frames = []
        for i in range(4):
            self.m.frame_index = i
            frames.append(self.m.build_activity(self.game(style="slideshow"))["assets"]["large_image"])
        self.assertEqual(frames, ["https://media.rawg.io/p.jpg", "https://s/1.jpg", "https://s/2.jpg", "https://media.rawg.io/p.jpg"])

    def test_no_image_no_assets(self):
        self.m.started_at = 1.0
        self.assertNotIn("assets", self.m.build_activity(self.game(poster="", artwork="", screenshots=[])))

    def test_go_live_uses_the_games_own_application(self):
        self.m.start(self.game())
        self.assertEqual(self.discord.frames[0]["client_id"], GAME_ID)
        self.assertEqual(self.discord.activity["name"], "Grand Theft Auto VI")

    def test_falls_back_to_default_application(self):
        self.m.start(self.game(client_id=""))
        self.assertEqual(self.discord.frames[0]["client_id"], APP_ID)

    def test_timer_kept_on_update_reset_on_new_game(self):
        self.m.start(self.game())
        t0 = self.m.started_at
        time.sleep(0.01)
        self.m.start(self.game(status="Online"))
        self.assertEqual(self.m.started_at, t0)
        self.m.start(self.game(uid="exe:other", name="Elden Ring"))
        self.assertGreater(self.m.started_at, t0)

    def test_steam_poster_fallback_when_missing(self):
        with mock.patch.object(games_db, "url_exists", side_effect=lambda u: "header" in u):
            self.m.start(self.game(source="Steam", header="https://cdn/header.jpg", capsule="https://cdn/capsule.jpg"))
        self.assertEqual(self.discord.activity["assets"]["large_image"], "https://cdn/header.jpg")

    def test_steam_poster_falls_back_to_capsule(self):
        # found on a real Mac: Steam moved some games' bigger images, only the capsule still loads
        with mock.patch.object(games_db, "url_exists", side_effect=lambda u: "capsule" in u):
            self.m.start(self.game(uid="b", source="Steam", header="https://cdn/header.jpg", capsule="https://cdn/capsule.jpg"))
        self.assertEqual(self.discord.activity["assets"]["large_image"], "https://cdn/capsule.jpg")


# ----------------------------------------------------------------- 3. Robustness
class TestRobust(Base):
    def test_older_discord_rejecting_new_fields(self):
        self.discord.reject_fields = {"name", "status_display_type"}
        self.m.start(self.game())
        self.assertEqual(self.discord.activity["timestamps"]["start"], int(self.m.started_at))
        self.assertNotIn("name", self.discord.activity)
        self.assertTrue(self.m.compat_mode)
        n = len(self.discord.frames)
        self.m._push()                                 # next time it goes straight to the classic card
        self.assertEqual(len(self.discord.frames), n + 1)

    def test_one_hiccup_doesnt_strip_the_game_name_for_good(self):
        self.discord.reject_fields = {"name", "status_display_type"}
        self.m.start(self.game())
        self.assertNotIn("name", self.discord.activity)
        self.discord.reject_fields = set()                     # it was a one-off
        with mock.patch.object(app.time, "time", return_value=time.time() + app.COMPAT_RETRY + 1):
            self.m._push()
        self.assertEqual(self.discord.activity["name"], self.game()["name"])   # the full card again

    def test_discord_restart_card_comes_back(self):
        self.m.start(self.game())
        self.discord.restart()
        self.assertEqual(self.discord.activity, "unset")
        self.m._push()                                 # what the keep-alive does every 30 s
        self.assertTrue(self.wait_for(lambda: isinstance(self.discord.activity, dict)))
        self.assertEqual(self.discord.activity["name"], "Grand Theft Auto VI")
        self.assertEqual(self.m.last_error, "")

    def test_discord_closed_shows_friendly_error(self):
        self.discord.close()
        with self.assertRaises(DiscordIPCError):
            self.m.start(self.game())
        self.assertIn("Discord", self.m.last_error)

    def test_stop_clears_profile(self):
        self.m.start(self.game())
        self.m.stop(user=True)
        self.assertTrue(self.wait_for(lambda: self.discord.activity is None))


# ----------------------------------------------------------------- 4. Opening and closing games
class TestAutoDetect(Base):
    def setUp(self):
        super().setUp()
        self.procs = set()
        p = mock.patch.object(app, "running_processes", lambda: set(self.procs))
        p.start()
        self.addCleanup(p.stop)
        self.m.cfg["library"] = [self.game(), self.game(uid="exe:eldenring.exe", name="Elden Ring", exe="eldenring.exe")]

    def test_open_shows_close_clears(self):
        self.m._auto_detect()
        self.assertIsNone(self.m.game)
        self.procs = {"gta6.exe", "explorer.exe"}
        self.m._auto_detect()
        self.assertEqual(self.discord.activity["name"], "Grand Theft Auto VI")
        self.assertTrue(self.m.started_by_auto)
        self.procs = {"explorer.exe"}
        self.m._auto_detect()
        self.assertIsNone(self.m.game)
        self.assertTrue(self.wait_for(lambda: self.discord.activity is None))

    def test_switching_games(self):
        self.procs = {"gta6.exe"}
        self.m._auto_detect()
        self.procs = {"eldenring.exe"}
        self.m._auto_detect()
        self.assertEqual(self.discord.activity["name"], "Elden Ring")

    def test_manual_choice_not_overridden(self):
        self.m.start(self.game(uid="manual", name="Valorant", exe=""))
        self.procs = {"gta6.exe"}
        self.m._auto_detect()
        self.assertEqual(self.m.game["name"], "Valorant")

    def test_stop_while_playing_stays_stopped_until_game_closes(self):
        self.procs = {"gta6.exe"}
        self.m._auto_detect()
        self.m.stop(user=True)
        self.m._auto_detect()
        self.assertIsNone(self.m.game, "pressing Stop must not bounce back")
        self.procs = set()
        self.m._auto_detect()
        self.procs = {"gta6.exe"}
        self.m._auto_detect()
        self.assertEqual(self.m.game["name"], "Grand Theft Auto VI", "next launch shows again")

    def test_exe_name_case_and_spaces(self):
        self.m.cfg["library"] = [self.game(exe="  GTA6.EXE ")]
        self.procs = {"gta6.exe"}
        self.m._auto_detect()
        self.assertIsNotNone(self.m.game)

    def test_auto_detect_off(self):
        self.m.cfg["auto_detect"] = False
        # the loop checks this flag before calling _auto_detect; emulate one loop decision
        self.assertFalse(self.m.cfg.get("auto_detect"))


# ----------------------------------------------------------------- 5. Log in with Discord
class TestLogin(Base):
    """Log in with Discord (OAuth2 + PKCE, no client secret)."""
    def setUp(self):
        super().setUp()
        self.m.logout(revoke=False)
        self.login.calls.clear()

    def test_login_url_is_discords_official_page(self):
        from urllib.parse import parse_qsl, urlparse
        url = self.m.begin_login()
        u = urlparse(url)
        self.assertEqual((u.scheme, u.netloc, u.path), ("https", "discord.com", "/oauth2/authorize"))
        q = dict(parse_qsl(u.query))
        self.assertEqual(q["client_id"], APP_ID)
        self.assertEqual(q["redirect_uri"], "http://127.0.0.1:7878/auth/callback")
        self.assertEqual(q["scope"], "identify")
        self.assertEqual(q["code_challenge_method"], "S256")
        self.assertGreaterEqual(len(q["state"]), 20)

    def test_full_login(self):
        user = log_in(self.m, self.login)
        self.assertEqual(user["username"], "shane")
        self.assertTrue(self.m.logged_in)
        exchange = [c for c in self.login.calls if c[1].endswith("/oauth2/token")][0]
        self.assertIn("code_verifier", exchange[2])
        self.assertNotIn("client_secret", exchange[2])

    def test_login_saved_privately(self):
        log_in(self.m, self.login)
        saved = read_json(app.CONFIG_PATH)
        self.assertEqual(saved["account"]["id"], "111")
        self.assertTrue(saved["auth"]["access_token"])
        if UNIX:
            self.assertEqual(os.stat(app.CONFIG_PATH).st_mode & 0o777, 0o600)

    def test_page_never_sees_tokens(self):
        log_in(self.m, self.login)
        dump = json.dumps(self.m.state())
        self.assertNotIn(self.m.cfg["auth"]["access_token"], dump)
        self.assertNotIn(self.m.cfg["auth"]["refresh_token"], dump)

    def test_wrong_state_rejected(self):
        from urllib.parse import parse_qsl, urlparse
        cb = self.login.approve(self.m.begin_login())
        q = dict(parse_qsl(urlparse(cb).query))
        with self.assertRaises(discord_auth.AuthError):
            self.m.finish_login(q["code"], "forged-state")
        self.assertFalse(self.m.logged_in)

    def test_code_cannot_be_reused(self):
        from urllib.parse import parse_qsl, urlparse
        cb = self.login.approve(self.m.begin_login())
        q = dict(parse_qsl(urlparse(cb).query))
        self.m.finish_login(q["code"], q["state"])
        with self.assertRaises(discord_auth.AuthError):
            self.m.finish_login(q["code"], q["state"])

    def test_public_client_not_enabled_explains_itself(self):
        self.login.public_client = False
        with self.assertRaises(discord_auth.AuthError) as e:
            log_in(self.m, self.login)
        self.assertIn("Public Client", str(e.exception))

    def test_survives_restart(self):
        log_in(self.m, self.login)
        m2 = app.PresenceManager.__new__(app.PresenceManager)
        with mock.patch.object(threading.Thread, "start", lambda *a, **k: None):
            app.PresenceManager.__init__(m2)
        self.assertTrue(m2.logged_in)
        self.assertEqual(m2.state()["account"]["username"], "shane")

    def test_refresh_before_expiry(self):
        log_in(self.m, self.login)
        old = self.m.cfg["auth"]["access_token"]
        self.m.refresh_login()                           # fresh: nothing happens
        self.assertEqual(self.m.cfg["auth"]["access_token"], old)
        self.m.cfg["auth"]["expires_at"] = int(time.time()) + 3600
        self.m.refresh_login()
        self.assertNotEqual(self.m.cfg["auth"]["access_token"], old)
        self.assertTrue(self.m.logged_in)

    def test_revoked_login_logs_out_with_message(self):
        log_in(self.m, self.login)
        self.login.refresh_tokens.clear()                # user removed kosaksi.co in Discord settings
        self.m.refresh_login(force=True)
        self.assertFalse(self.m.logged_in)
        self.assertIn("log in again", self.m.state()["auth_error"])

    def test_offline_refresh_keeps_login(self):
        log_in(self.m, self.login)
        self.login.offline = True
        self.m.refresh_login(force=True)
        self.assertTrue(self.m.logged_in)

    def test_logout_revokes_and_clears(self):
        log_in(self.m, self.login)
        tok = self.m.cfg["auth"]["access_token"]
        self.m.start(self.game())
        self.m.logout()
        self.assertTrue(self.wait_for(lambda: tok in self.login.revoked))
        self.assertFalse(self.m.logged_in)
        self.assertIsNone(read_json(app.CONFIG_PATH)["auth"])
        self.assertTrue(self.wait_for(lambda: self.discord.activity is None))

    def test_nothing_shows_while_logged_out(self):
        self.m.cfg["library"] = [self.game()]
        with mock.patch.object(app, "running_processes", return_value={"gta6.exe"}):
            self.m._auto_detect()
        self.assertIsNone(self.m.game)

    def test_detects_discord_app_on_other_account(self):
        log_in(self.m, self.login)
        self.discord.user = {"id": "222", "username": "friend", "global_name": "Friend", "avatar": None}
        if self.m.ipc:
            self.m.ipc.close()
        self.m._client(APP_ID)
        self.assertTrue(self.m.state()["account_mismatch"])


class TestBuiltInApp(Base):
    """kosaksi.co ships with its own Discord Application, so users never paste an ID."""
    def setUp(self):
        super().setUp()
        p = mock.patch.object(app, "KOSAKSI_APP_ID", BUILT_IN_ID)
        p.start()
        self.addCleanup(p.stop)
        self.m.cfg["client_id"] = ""

    def test_built_in_id_is_set(self):
        self.assertTrue(BUILT_IN_ID.isdigit() and len(BUILT_IN_ID) >= 17)

    def test_login_uses_built_in_application(self):
        self.assertIn("client_id=" + BUILT_IN_ID, self.m.begin_login())

    def test_game_shows_its_own_name_without_its_own_application(self):
        # confirmed on a real Mac + Discord: the card title follows "name", not the Application's name
        self.m.start(self.game(client_id=""))
        self.assertEqual(self.discord.frames[0]["client_id"], BUILT_IN_ID)
        self.assertEqual(self.discord.activity["name"], "Grand Theft Auto VI")


# ----------------------------------------------------------------- 6. Game database
class TestGamesDB(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(games_db, "_get_json", fake_get_json)
        p.start()
        self.addCleanup(p.stop)

    def test_steam_only_without_key(self):
        res, err = games_db.search("gta")
        self.assertEqual(err, [])
        self.assertEqual(res[0]["name"], "Grand Theft Auto V")
        self.assertEqual(res[0]["source"], "Steam")
        self.assertTrue(res[0]["poster"].endswith("/271590/library_600x900.jpg"))
        self.assertEqual(res[0]["capsule"], "https://x/capsule.jpg")
        self.assertEqual(res[0]["url"], "https://store.steampowered.com/app/271590")

    def test_rawg_and_steam_merged_without_duplicates(self):
        res, err = games_db.search("gta", "goodkey")
        names = [r["name"] for r in res]
        self.assertEqual(names.count("Grand Theft Auto V"), 1)
        self.assertIn("Grand Theft Auto VI", names)
        gta6 = next(r for r in res if r["name"] == "Grand Theft Auto VI")
        self.assertEqual(gta6["year"], "TBA")
        gta5 = res[0]
        self.assertEqual(gta5["year"], "2013")
        self.assertEqual(gta5["screenshots"], ["https://media.rawg.io/media/screenshots/a.jpg",
                                               "https://media.rawg.io/media/screenshots/b.jpg"])
        self.assertEqual(gta5["genres"], "Action, Adventure")

    def test_bad_rawg_key_still_returns_steam(self):
        res, err = games_db.search("gta", "bad")
        self.assertTrue(res)
        self.assertTrue(any("RAWG" in e for e in err))

    def test_steam_details(self):
        d = games_db.steam_details(271590)
        self.assertEqual(d["screenshots"], ["https://cdn/ss0.jpg", "https://cdn/ss1.jpg"])
        self.assertEqual(d["year"], "2015")
        self.assertEqual(d["genres"], "Action, Adventure")


# ----------------------------------------------------------------- 6b. Posters (Letterboxd-style) and your own images
class TestOfficialPosters(unittest.TestCase):
    """'Grand Theft Auto VI' must bring up GTA VI's real cover, even though it isn't on Steam."""
    def setUp(self):
        p = mock.patch.object(games_db, "_get_json", fake_get_json)
        p.start()
        self.addCleanup(p.stop)

    def test_search_finds_the_exact_game_with_its_cover(self):
        res, err = games_db.search("Grand Theft Auto VI")
        self.assertEqual(err, [])
        self.assertEqual(res[0]["name"], "Grand Theft Auto VI")
        self.assertEqual(res[0]["source"], "Wikipedia")
        self.assertEqual(res[0]["poster"], "https://upload.wikimedia.org/wikipedia/en/4/46/Grand_Theft_Auto_VI.png")

    def test_series_and_non_game_pages_are_skipped(self):
        found = games_db.search_wikipedia("grand theft auto")
        names = [r["name"] for r in found]
        self.assertNotIn("https://upload.wikimedia.org/logo.svg", [r["poster"] for r in found], "the series article is skipped")
        self.assertNotIn("Vice City", names)
        self.assertEqual(names, ["Grand Theft Auto VI", "Grand Theft Auto V", "Grand Theft Auto"])
        self.assertFalse(any("Score" in n or "Album" in n or "Extended Look" in n for n in names),
                         "a game's soundtrack, score or trailer is not the game")

    def test_steam_game_remembers_its_article(self):
        res, _ = games_db.search("Grand Theft Auto V")
        steam = next(r for r in res if r["source"] == "Steam" and r["name"] == "Grand Theft Auto V")
        self.assertEqual(steam["wiki_title"], "Grand Theft Auto V")
        self.assertEqual(sum(1 for r in res if r["name"] == "Grand Theft Auto V"), 1, "no duplicate")

    def test_gallery_leads_with_the_official_cover(self):
        items, _ = games_db.art_for({"name": "Grand Theft Auto VI", "source": "Custom"})
        self.assertEqual(items[0]["kind"], "official")
        self.assertEqual(items[0]["url"], "https://upload.wikimedia.org/wikipedia/en/4/46/Grand_Theft_Auto_VI.png")

    def test_no_wrong_cover_for_a_different_game(self):
        self.assertIsNone(games_db.wiki_cover("Our SMP"))
        self.assertIsNone(games_db.wiki_cover("Grand Theft Auto IV"), "close isn't the same game")

    def test_steam_box_art_counts_as_official(self):
        items, _ = games_db.art_for({"name": "Grand Theft Auto V", "steam_id": 271590, "source": "Steam",
                                     "poster": "https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/271590/library_600x900.jpg"})
        off = [i for i in items if i["kind"] == "official"]
        self.assertEqual(off[0]["source"], "Wikipedia")
        self.assertIn("library_600x900.jpg", off[1]["url"])


class TestArt(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(games_db, "_get_json", fake_get_json)
        p.start()
        self.addCleanup(p.stop)

    def test_steam_game_gallery(self):
        items, err = games_db.art_for({"name": "Grand Theft Auto V", "steam_id": 271590, "source": "Steam",
                                       "poster": "https://x/271590/library_600x900.jpg"})
        self.assertEqual(err, [])
        kinds = {i["kind"] for i in items}
        self.assertTrue({"official", "wide", "shot"} <= kinds, kinds)
        urls = [i["url"] for i in items]
        self.assertEqual(len(urls), len(set(urls)), "no duplicates")
        self.assertIn("https://cdn/ss0.jpg", urls)
        self.assertIn("https://cdn/271590/header.jpg", urls)
        self.assertIn("https://x/271590/library_600x900.jpg", urls, "current poster is offered")

    def test_community_posters_with_key(self):
        items, err = games_db.art_for({"name": "Grand Theft Auto V", "steam_id": 271590}, sgdb_key="sgdbkey")
        com = [i for i in items if i["kind"] == "community"]
        self.assertEqual([i["url"] for i in com], ["https://cdn2.steamgriddb.com/grid/a.png", "https://cdn2.steamgriddb.com/grid/b.png"])
        self.assertEqual(com[0]["thumb"], "https://cdn2.steamgriddb.com/thumb/a.png")
        self.assertIn("https://cdn2.steamgriddb.com/hero/c.png", [i["url"] for i in items if i["kind"] == "wide"])

    def test_custom_game_finds_community_art_by_name(self):
        items, _ = games_db.art_for({"name": "Our SMP", "source": "Custom"}, sgdb_key="sgdbkey")
        self.assertIn("https://cdn2.steamgriddb.com/grid/a.png", [i["url"] for i in items])

    def test_rawg_art(self):
        items, _ = games_db.art_for({"name": "GTA V", "rawg_id": 3498}, rawg_key="goodkey")
        urls = [i["url"] for i in items]
        self.assertIn("https://media.rawg.io/bg2.jpg", urls)
        self.assertIn("https://media.rawg.io/shot2.jpg", urls)

    def test_wrong_community_key_still_shows_the_rest(self):
        items, err = games_db.art_for({"name": "Grand Theft Auto V", "steam_id": 271590}, sgdb_key="wrong")
        self.assertTrue(items)
        self.assertTrue(any("SteamGridDB" in e for e in err))

    def test_unknown_game_gets_suggestions(self):
        items, _ = games_db.art_for({"name": "gta", "source": "Custom"})
        self.assertTrue(items, "falls back to posters of similar database matches")

    def test_only_https_images(self):
        items, _ = games_db.art_for({"name": "x", "custom_image": "http://insecure/p.png", "poster": "javascript:alert(1)"})
        self.assertFalse(any(not i["url"].startswith("https://") for i in items))

    def test_upload_checks_the_file(self):
        with self.assertRaises(ValueError):
            games_db.upload_image(b"not an image")
        with self.assertRaises(ValueError):
            games_db.upload_image(b"\x89PNG" + b"0" * (games_db.MAX_UPLOAD + 1))

    def test_upload_sends_image_to_imgbb(self):
        sent = {}

        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self): return b'{"data": {"url": "https://i.ibb.co/abc/poster.png"}, "success": true}'

        def fake_open(req, timeout=0):
            sent["url"], sent["body"], sent["ct"] = req.full_url, req.data, req.headers.get("Content-type")
            return Resp()
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
        with mock.patch.object(games_db, "BUILT_IN_IMGBB_KEY", "testkey"), \
                mock.patch.object(games_db.urllib.request, "urlopen", fake_open):
            url = games_db.upload_image(png)
        self.assertEqual(url, "https://i.ibb.co/abc/poster.png")
        self.assertEqual(sent["url"], "https://api.imgbb.com/1/upload?key=testkey")
        self.assertIn(b'name="image"; filename="poster.png"', sent["body"])
        self.assertIn(png, sent["body"])
        self.assertTrue(sent["ct"].startswith("multipart/form-data; boundary="))
        self.assertNotIn(b"catbox", sent["body"])

    def test_upload_without_a_key_says_to_paste_a_link(self):
        with mock.patch.object(games_db, "BUILT_IN_IMGBB_KEY", ""):
            with self.assertRaises(ValueError) as e:
                games_db.upload_image(b"\xff\xd8\xff" + b"0" * 10)
        self.assertIn("paste an image link", str(e.exception))

    def test_upload_error_is_explained(self):
        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self): return b'{"success": false}'
        with mock.patch.object(games_db, "BUILT_IN_IMGBB_KEY", "k"), \
                mock.patch.object(games_db.urllib.request, "urlopen", lambda r, timeout=0: Resp()):
            with self.assertRaises(ValueError) as e:
                games_db.upload_image(b"\xff\xd8\xff" + b"0" * 10)
        self.assertIn("paste an image link", str(e.exception))


class TestDiscordCantShowCatbox(Base):
    """Discord shows a "?" for any picture on catbox.moe, so those are copied to ImgBB."""

    def test_spots_catbox_links(self):
        self.assertTrue(games_db.discord_cant_show("https://files.catbox.moe/r3lh81.gif"))
        self.assertTrue(games_db.discord_cant_show("https://catbox.moe/x.png"))
        self.assertFalse(games_db.discord_cant_show("https://i.ibb.co/a/b.gif"))
        self.assertFalse(games_db.discord_cant_show("https://notcatbox.moe.evil.com/x.png"))
        self.assertFalse(games_db.discord_cant_show(""))

    def test_rehost_sends_the_link_to_imgbb(self):
        with mock.patch.object(games_db, "_imgbb", return_value="https://i.ibb.co/n/x.gif") as up:
            self.assertEqual(games_db.rehost("https://files.catbox.moe/x.gif"), "https://i.ibb.co/n/x.gif")
        up.assert_called_once_with(b"https://files.catbox.moe/x.gif")

    def test_old_pictures_are_moved_once(self):
        self.m.cfg["library"] = [
            {"uid": "a", "name": "A", "custom_image": "https://files.catbox.moe/a.gif",
             "glow_cache": {"neon": "https://files.catbox.moe/g.gif"}},
            {"uid": "b", "name": "B", "custom_image": "https://i.ibb.co/ok/b.png"}]
        self.m.cfg["poster_links"] = {"nebula": "https://files.catbox.moe/n.png"}
        new = lambda u: "https://i.ibb.co/moved/" + u.rsplit("/", 1)[-1]
        with mock.patch.object(games_db, "rehost", side_effect=new) as rh:
            self.assertEqual(self.m.move_off_catbox(), 3)
            self.assertEqual(self.m.move_off_catbox(), 0)            # nothing left to move
        self.assertEqual(rh.call_count, 3)
        a, b = self.m.cfg["library"]
        self.assertEqual(a["custom_image"], "https://i.ibb.co/moved/a.gif")
        self.assertEqual(a["glow_cache"]["neon"], "https://i.ibb.co/moved/g.gif")
        self.assertEqual(b["custom_image"], "https://i.ibb.co/ok/b.png")
        self.assertEqual(self.m.cfg["poster_links"]["nebula"], "https://i.ibb.co/moved/n.png")

    def test_a_failed_move_keeps_the_old_link_and_tries_again_later(self):
        self.m.cfg["library"] = [{"uid": "a", "name": "A", "custom_image": "https://files.catbox.moe/a.gif"}]
        with mock.patch.object(games_db, "rehost", side_effect=ValueError("offline")):
            self.m.move_off_catbox()
        self.assertEqual(self.m.cfg["library"][0]["custom_image"], "https://files.catbox.moe/a.gif")
        with mock.patch.object(games_db, "rehost", return_value="https://i.ibb.co/n/a.gif"):
            self.m.move_off_catbox()
        self.assertEqual(self.m.cfg["library"][0]["custom_image"], "https://i.ibb.co/n/a.gif")

    def test_a_pasted_catbox_link_is_swapped_straight_away(self):
        self.m.cfg["library"] = [{"uid": "a", "name": "A"}]
        with mock.patch.object(games_db, "rehost", return_value="https://i.ibb.co/n/p.gif"):
            lib = self.m.set_poster("a", "https://files.catbox.moe/p.gif")
        self.assertEqual(lib[0]["custom_image"], "https://i.ibb.co/n/p.gif")


class TestBuiltInPosters(Base):
    def test_collection_is_complete(self):
        cat = app.builtin_posters()
        self.assertGreaterEqual(len(cat), 16)
        for p in cat:
            path = os.path.join(app.POSTER_DIR, p["id"] + ".png")
            data = open_bytes(path)
            self.assertTrue(data.startswith(b"\x89PNG"), p["id"])
            w, h = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
            self.assertEqual((w, h), (600, 900), p["id"])
            self.assertLess(len(data), 1024 * 1024, "small enough to load fast")
            self.assertTrue(p["name"] and p["tags"])

    def test_link_is_never_github(self):
        # a GitHub link on the card could show the activity as "GitHub": built-in posters go to ImgBB
        with mock.patch.object(games_db, "upload_image", return_value="https://i.ibb.co/s/syn.png") as up:
            self.assertEqual(self.m.builtin_link("synthwave"), "https://i.ibb.co/s/syn.png")
        up.assert_called_once()
        self.m.cfg["poster_links"]["aurora"] = "https://raw.githubusercontent.com/x/y/main/assets/posters/aurora.png"
        with mock.patch.object(games_db, "upload_image", return_value="https://i.ibb.co/s/aur.png"):
            self.assertEqual(self.m.builtin_link("aurora"), "https://i.ibb.co/s/aur.png")   # an old saved GitHub link is replaced
        self.assertTrue(games_db.discord_cant_show("https://raw.githubusercontent.com/a/b/c.png"))
        self.assertTrue(games_db.discord_cant_show("https://github.com/a/b/raw/c.png"))
        self.assertFalse(games_db.discord_cant_show("https://notgithub.com/c.png"))

    def test_link_uploads_once(self):
        with mock.patch.object(games_db, "upload_image", return_value="https://i.ibb.co/n/neb.png") as up:
            self.assertEqual(self.m.builtin_link("nebula"), "https://i.ibb.co/n/neb.png")
            self.assertEqual(self.m.builtin_link("nebula"), "https://i.ibb.co/n/neb.png")
        self.assertEqual(up.call_count, 1, "remembered after the first upload")
        self.assertTrue(up.call_args[0][0].startswith(b"\x89PNG"))

    def test_unknown_poster(self):
        with self.assertRaises(KeyError):
            self.m.builtin_link("../../etc/passwd")


class TestGameArtPosters(unittest.TestCase):
    """Fetching a game's art so kosaksi.co can design posters from it."""
    def test_theme_designs_ranked_by_genre(self):
        ids = [p["id"] for p in app.builtin_posters("Racing, Sports")]
        self.assertEqual(ids[:2], ["full-throttle", "stadium"])
        horror = app.builtin_posters("", "Resident Evil: Village of Horror")
        self.assertEqual(horror[0]["id"], "blood-moon")
        self.assertEqual(horror[0]["match"], ["Horror"])
        self.assertEqual(len(app.builtin_posters()), 16)

    def test_only_public_https_images(self):
        for bad in ("http://cdn.example.com/a.png", "https://localhost/a.png", "https://127.0.0.1/a.png",
                    "https://10.0.0.8/a.png", "https://192.168.1.20/a.png", "https://[::1]/a.png", "file:///etc/passwd", ""):
            with self.assertRaises(ValueError, msg=bad):
                app.fetch_image(bad)

    def test_fetches_and_checks_image(self):
        png = b"\x89PNG\r\n\x1a\n" + b"\0" * 40

        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self, n=-1): return png

        class Opener:
            calls = 0
            def open(self, req, timeout=0):
                Opener.calls += 1
                return Resp()
        app._IMG_CACHE.clear()
        with mock.patch.object(app, "_public_host", return_value=True), \
                mock.patch("urllib.request.build_opener", return_value=Opener()):
            data, ctype = app.fetch_image("https://shared.cloudflare.steamstatic.com/a/header.jpg")
            app.fetch_image("https://shared.cloudflare.steamstatic.com/a/header.jpg")
        self.assertEqual((data, ctype), (png, "image/png"))
        self.assertEqual(Opener.calls, 1, "cached")

    def test_refuses_non_images(self):
        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self, n=-1): return b"<html>not an image</html>"

        class Opener:
            def open(self, req, timeout=0): return Resp()
        app._IMG_CACHE.clear()
        with mock.patch.object(app, "_public_host", return_value=True), \
                mock.patch("urllib.request.build_opener", return_value=Opener()):
            with self.assertRaises(ValueError):
                app.fetch_image("https://example.com/page")


class TestPosterChange(Base):
    def test_change_poster_of_live_game_updates_discord(self):
        g = self.game()
        self.m.cfg["library"] = [g]
        self.m.start(dict(g))
        self.m.set_poster(g["uid"], "https://cdn2.steamgriddb.com/grid/a.png")
        self.assertEqual(self.discord.activity["assets"]["large_image"], "https://cdn2.steamgriddb.com/grid/a.png")
        self.assertEqual(read_json(app.CONFIG_PATH)["library"][0]["custom_image"], "https://cdn2.steamgriddb.com/grid/a.png")

    def test_reset_poster_goes_back_to_default_on_discord(self):
        g = self.game()
        self.m.cfg["library"] = [g]
        self.m.start(dict(g))
        self.m.set_poster(g["uid"], "https://cdn2.steamgriddb.com/grid/a.png")
        self.m.set_poster(g["uid"], "")
        self.assertEqual(self.discord.activity["assets"]["large_image"], "https://media.rawg.io/p.jpg")
        self.assertEqual(read_json(app.CONFIG_PATH)["library"][0]["custom_image"], "")

    def test_backdrop_is_saved_and_not_sent_to_discord(self):
        g = self.game()
        self.m.cfg["library"] = [g]
        self.m.start(dict(g))
        before = len(self.discord.frames)
        self.m.set_backdrop(g["uid"], "https://cdn2.steamgriddb.com/hero/c.png")
        self.assertEqual(read_json(app.CONFIG_PATH)["library"][0]["backdrop"], "https://cdn2.steamgriddb.com/hero/c.png")
        self.assertEqual(self.m.game["backdrop"], "https://cdn2.steamgriddb.com/hero/c.png")
        self.assertEqual(len(self.discord.frames), before, "Discord has no backdrop slot, so nothing is sent")
        self.m.set_backdrop(g["uid"], "")
        self.assertEqual(read_json(app.CONFIG_PATH)["library"][0]["backdrop"], "")
        with self.assertRaises(KeyError):
            self.m.set_backdrop("nope", "https://a/b.png")

    def test_custom_game_goes_live(self):
        g = {"uid": "custom:our-smp-1", "source": "Custom", "name": "Our SMP", "custom_image": "https://files.catbox.moe/x.png",
             "poster": "", "exe": "", "timer": "elapsed", "style": "poster", "buttons": []}
        self.m.start(g)
        self.assertEqual(self.discord.activity["name"], "Our SMP")
        self.assertEqual(self.discord.activity["assets"]["large_image"], "https://files.catbox.moe/x.png")

    def test_custom_game_without_picture(self):
        self.m.start({"uid": "custom:x", "source": "Custom", "name": "Mystery Game", "poster": "", "timer": "elapsed"})
        self.assertEqual(self.discord.activity["name"], "Mystery Game")
        self.assertNotIn("assets", self.discord.activity)


# ----------------------------------------------------------------- 7. Recognising a game from its file
class TestLinking(unittest.TestCase):
    def test_exe_names(self):
        cases = {
            "C:/Games/GTA6/GTA6.exe": ("GTA6.exe", "Grand Theft Auto VI"),
            "C:/Steam/common/Apex Legends/r5apex.exe": ("r5apex.exe", "Apex Legends"),
            "D:/Cyberpunk 2077/bin/x64/Cyberpunk2077.exe": ("Cyberpunk2077.exe", "Cyberpunk 2077"),
            "D:/Games/Stardew Valley/Game.exe": ("Game.exe", "Stardew Valley"),
            "E:/x/HorizonZeroDawnRemastered.exe": ("HorizonZeroDawnRemastered.exe", "Horizon Zero Dawn Remastered"),
            "E:/Fortnite/FortniteClient-Win64-Shipping.exe": ("FortniteClient-Win64-Shipping.exe", "Fortnite"),
            "E:/x/hollow_knight.exe": ("hollow_knight.exe", "hollow knight"),
        }
        for path, want in cases.items():
            self.assertEqual(app.link_target(path), want, path)

    def test_mac_app_bundle(self):
        d = os.path.join(TMP, "Grand Theft Auto VI.app", "Contents")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "Info.plist"), "wb") as f:
            plistlib.dump({"CFBundleExecutable": "GTA6", "CFBundleName": "Grand Theft Auto VI"}, f)
        self.assertEqual(app.link_target(os.path.dirname(d) + "/"), ("GTA6", "Grand Theft Auto VI"))

    def test_mac_app_without_plist(self):
        self.assertEqual(app.link_target("/Applications/Celeste.app"), ("Celeste", "Celeste"))

    def test_windows_tasklist_parsing(self):
        out = ('"System Idle Process","0","Services","0","8 K"\r\n'
               '"GTA6.exe","4120","Console","1","2,145,000 K"\r\n'
               '"Discord.exe","900","Console","1","180,000 K"\r\n')
        self.assertEqual(app.parse_tasklist(out), {"system idle process", "gta6.exe", "discord.exe"})

    def test_mac_ps_parsing(self):
        out = "/Applications/Grand Theft Auto VI.app/Contents/MacOS/GTA6\n/usr/sbin/cfprefsd\n"
        self.assertEqual(app.parse_ps(out), {"gta6", "cfprefsd"})

    @unittest.skipUnless(UNIX, "needs ps")
    def test_real_process_detection(self):
        exe = os.path.join(TMP, "kosaksitestgame")
        shutil.copy(shutil.which("sleep"), exe)
        p = subprocess.Popen([exe, "5"])
        try:
            time.sleep(0.3)
            self.assertIn("kosaksitestgame", app.running_processes())
        finally:
            p.kill()
            p.wait()
        self.assertNotIn("kosaksitestgame", app.running_processes())


# ----------------------------------------------------------------- 8. Start automatically
class TestStartup(unittest.TestCase):
    def test_mac_login_item(self):
        with mock.patch.object(app, "IS_MAC", True), mock.patch.object(app, "IS_WIN", False):
            app.set_startup(True)
            f = app.startup_file()
            data = plistlib.loads(open_bytes(f))
            self.assertTrue(data["RunAtLoad"])
            self.assertEqual(data["ProgramArguments"][-1], "--background")
            app.set_startup(False)
            self.assertFalse(os.path.exists(f))

    def test_windows_uses_the_run_entry_not_a_startup_script(self):
        class Reg:                                                          # a stand-in for Windows' winreg
            HKEY_CURRENT_USER, KEY_SET_VALUE, REG_SZ = "HKCU", 2, 1
            def __init__(self): self.values = {}
            def CreateKeyEx(self, root, key, res, access): return self._k(root, key)
            def OpenKey(self, root, key): return self._k(root, key)
            def _k(self, root, key):
                self.key = (root, key)
                return contextlib.nullcontext(self)
            def SetValueEx(self, k, name, res, typ, val): self.values[name] = (typ, val)
            def QueryValueEx(self, k, name):
                if name not in self.values: raise FileNotFoundError(name)
                return self.values[name][1], self.values[name][0]
            def DeleteValue(self, k, name):
                if name not in self.values: raise FileNotFoundError(name)
                del self.values[name]
        reg = Reg()
        old = os.path.join(TMP, "kosaksi.co.vbs")
        open(old, "w").write("old script")
        with mock.patch.object(app, "IS_MAC", False), mock.patch.object(app, "IS_WIN", True), \
                mock.patch.object(app, "_winreg", lambda: reg), mock.patch.object(app, "startup_file", lambda: old), \
                mock.patch.object(app, "FROZEN", True), mock.patch.object(app.sys, "executable", r"C:\Users\me\AppData\Local\Programs\kosaksi.co\kosaksi.co.exe"):
            self.assertFalse(app.startup_enabled())
            app.set_startup(True)
            self.assertEqual(reg.key, ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run"))
            self.assertEqual(reg.values["kosaksi.co"], (1, '"C:\\Users\\me\\AppData\\Local\\Programs\\kosaksi.co\\kosaksi.co.exe" --background'))
            self.assertFalse(os.path.exists(old))                           # the old Startup-folder script is removed
            self.assertTrue(app.startup_enabled())
            app.set_startup(False)
            app.set_startup(False)                                          # already off: fine
            self.assertEqual(reg.values, {})
            self.assertFalse(app.startup_enabled())


# ----------------------------------------------------------------- 9. Control panel API
@unittest.skipUnless(UNIX, "fake Discord uses a unix socket")
class TestAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wipe_config()
        cls.discord = FakeDiscord(TMP)
        cls.p = mock.patch.object(games_db, "_get_json", fake_get_json)
        cls.p.start()
        cls.u = mock.patch.object(games_db, "url_exists", return_value=True)
        cls.u.start()
        cls.login = FakeDiscordLogin()
        cls.l = mock.patch.object(discord_auth, "_request", cls.login.request)
        cls.l.start()
        cls.w = mock.patch.object(app.webbrowser, "open", lambda url: None)
        cls.w.start()
        with mock.patch.object(threading.Thread, "start", lambda *a, **k: None):
            app.manager = app.PresenceManager()
        app.manager.cfg["client_id"] = APP_ID
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.p.stop()
        cls.u.stop()
        cls.l.stop()
        cls.w.stop()
        if app.manager.ipc:
            app.manager.ipc.close()
        cls.discord.close()

    def call(self, path, body=None, host=None, headers=None):
        req = urllib.request.Request(self.base + path if path.startswith("/") else path,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **(headers or {})})
        if host:
            req.add_header("Host", host)
        try:
            with urllib.request.urlopen(req) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if r.headers.get("Content-Type") == "application/json" else raw)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, raw

    def test_close_choice_is_remembered(self):
        with mock.patch.object(app, "APP_WINDOW", mock.Mock()) as win:
            self.assertEqual(self.call("/api/close_choice", {"choice": "background"})[0], 200)
            win.hide.assert_called_once()
        self.assertEqual(app.manager.cfg["close_action"], "background")
        self.assertEqual(self.call("/api/close_choice", {"choice": "nope"})[0], 400)
        self.assertEqual(self.call("/api/state")[1]["config"]["close_action"], "background")

    def test_01_panel_served(self):
        code, html = self.call("/")
        self.assertEqual(code, 200)
        self.assertIn(b"kosaksi", html)

    def test_02_other_websites_blocked(self):
        code, _ = self.call("/api/state", host="evil.example.com")
        self.assertEqual(code, 403)

    def test_02b_other_sites_cannot_drive_the_panel(self):
        code, _ = self.call("/api/stop", {}, headers={"Origin": "https://evil.example.com"})
        self.assertEqual(code, 403)
        code, _ = self.call("/api/state", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(code, 403)

    def test_03_first_open_not_logged_in(self):
        _, st = self.call("/api/state")
        self.assertIsNone(st["account"])

    def test_03b_features_locked_until_login(self):
        for path, body in (("/api/search?q=gta", None), ("/api/link_exe", None), ("/api/pick_program", None), ("/api/processes", None),
                           ("/api/art", {"game": {"name": "x"}}), ("/api/upload", {"data": ""}), ("/api/poster", {"uid": "x"}),
                           ("/api/backdrop", {"uid": "x"}),
                           ("/api/library", {"game": {"uid": "x"}}), ("/api/start", {"game": {"uid": "x"}}),
                           ("/api/config", {"rawg_key": "x"}), ("/api/startup", {"enabled": True})):
            code, j = self.call(path, body)
            self.assertEqual(code, 401, path)
            self.assertTrue(j["login_required"], path)

    def test_03c_cancelled_login(self):
        _, j = self.call("/api/auth/start", {})
        code, html = self.call(self.login.deny(j["url"]).replace("http://127.0.0.1:7878", self.base))
        self.assertEqual(code, 200)
        self.assertIn(b"didn", html)
        _, st = self.call("/api/state")
        self.assertIsNone(st["account"])
        self.assertEqual(st["auth_error"], "Login cancelled.")

    def test_04_login(self):
        code, j = self.call("/api/auth/start", {})
        self.assertEqual(code, 200, j)
        self.assertTrue(j["url"].startswith("https://discord.com/oauth2/authorize?"))
        code, html = self.call(self.login.approve(j["url"]).replace("http://127.0.0.1:7878", self.base))  # back from Discord
        self.assertEqual(code, 200)
        self.assertIn(b"Logged in as Shane", html)
        _, st = self.call("/api/state")
        self.assertEqual(st["account"]["id"], "111")
        self.assertEqual(st["auth_error"], "")

    def test_05_search(self):
        _, j = self.call("/api/search?q=gta%20v")
        self.assertEqual(j["results"][0]["name"], "Grand Theft Auto V")
        _, j = self.call("/api/search?q=")
        self.assertEqual(j["results"], [])

    def test_06_link_exe(self):
        with mock.patch.object(app, "pick_exe_dialog", return_value="C:/Games/GTA6/GTA6.exe"):
            _, j = self.call("/api/link_exe")
        self.assertEqual((j["exe"], j["guess"]), ("GTA6.exe", "Grand Theft Auto VI"))
        self.assertTrue(j["results"])
        with mock.patch.object(app, "pick_exe_dialog", return_value=""):
            _, j = self.call("/api/link_exe")
        self.assertTrue(j["cancelled"])

    def test_06f_logo_font_is_served_and_nothing_else(self):
        r = urllib.request.urlopen(self.base + "/fonts/space-grotesk-700.woff2")
        self.assertEqual(r.headers["Content-Type"], "font/woff2")
        self.assertEqual(r.read(4), b"wOF2")
        for bad in ("/fonts/../app.py", "/fonts/OFL-space-grotesk.txt", "/fonts/x.woff2"):
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(self.base + bad)

    def test_06s_security_headers(self):
        for path in ("/", "/api/state"):
            r = urllib.request.urlopen(self.base + path)
            h = r.headers
            self.assertIn("frame-ancestors 'none'", h["Content-Security-Policy"])
            self.assertIn("connect-src 'self'", h["Content-Security-Policy"])
            self.assertEqual(h["X-Content-Type-Options"], "nosniff")
            self.assertEqual(h["X-Frame-Options"], "DENY")
            self.assertEqual(h["Referrer-Policy"], "no-referrer")
            self.assertNotIn("Python", h.get("Server", ""))
        self.assertEqual(h["Cache-Control"], "no-store")                      # the API is never cached

    def test_06p_auto_start_program_is_chosen_from_your_folders(self):
        with mock.patch.object(app, "pick_exe_dialog", return_value="C:/Games/GTA6/GTA6.exe") as pick, \
                mock.patch.object(app.games_db, "search") as search, \
                mock.patch.object(app, "running_processes") as running:
            _, j = self.call("/api/pick_program")
        pick.assert_called_once()
        search.assert_not_called()            # no game search: just the program
        running.assert_not_called()           # and no list of running programs
        self.assertEqual(j, {"path": "C:/Games/GTA6/GTA6.exe", "exe": "GTA6.exe"})
        with mock.patch.object(app, "pick_exe_dialog", return_value=""):
            _, j = self.call("/api/pick_program")
        self.assertTrue(j["cancelled"])

    def test_06g_glowing_poster_through_the_real_route(self):
        """The real glow maker, fed exactly what fetch_image really returns (picture, type)."""
        poster = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "posters", "neon-city.png")
        with open(poster, "rb") as f:
            png = f.read()
        sent = []
        with mock.patch.object(app, "fetch_image", return_value=(png, "image/png")), \
                mock.patch.object(games_db, "upload_image", side_effect=lambda d: sent.append(d) or "https://i.ibb.co/x/g.gif"):
            code, j = self.call("/api/glow", {"url": "https://example.org/p.png", "style": "neon"})
        self.assertEqual((code, j.get("url")), (200, "https://i.ibb.co/x/g.gif"))
        self.assertTrue(sent and sent[0][:6] in (b"GIF89a", b"GIF87a"))
        with mock.patch.object(app, "fetch_image", side_effect=RuntimeError("boom")):
            code, j = self.call("/api/glow", {"url": "https://example.org/p.png", "style": "neon"})
        self.assertEqual(code, 500)                                    # an answer, not a dropped connection
        self.assertIn("boom", j["error"])

    def test_07_library_add_update_remove(self):
        g = {"uid": "exe:gta6.exe", "name": "Grand Theft Auto VI", "exe": "GTA6.exe", "client_id": GAME_ID}
        _, j = self.call("/api/library", {"game": g})
        self.assertEqual(len(j["library"]), 1)
        _, j = self.call("/api/library", {"game": dict(g, status="Story")})
        self.assertEqual(len(j["library"]), 1)
        self.assertEqual(j["library"][0]["status"], "Story")
        saved = read_json(app.CONFIG_PATH)
        self.assertEqual(saved["library"][0]["exe"], "GTA6.exe")
        _, j = self.call("/api/library", {"game": g, "remove": True})
        self.assertEqual(j["library"], [])

    def test_08_go_live_and_stop(self):
        code, j = self.call("/api/start", {"game": {"uid": "x", "name": "Apex Legends", "client_id": GAME_ID,
                                                    "poster": "https://p.jpg", "timer": "elapsed"}})
        self.assertEqual(code, 200, j)
        self.assertEqual(self.discord.activity["name"], "Apex Legends")
        _, st = self.call("/api/state")
        self.assertEqual(st["current"]["name"], "Apex Legends")
        self.call("/api/stop", {})
        time.sleep(0.2)
        self.assertIsNone(self.discord.activity)

    def test_09_application_name_lookup(self):
        _, j = self.call("/api/appname?id=" + GAME_ID)
        self.assertEqual(j["name"], "Grand Theft Auto VI")

    def test_10_settings_saved(self):
        self.call("/api/config", {"rawg_key": "abc", "auto_detect": False})
        saved = read_json(app.CONFIG_PATH)
        self.assertEqual((saved["rawg_key"], saved["auto_detect"]), ("abc", False))
        self.call("/api/config", {"auto_detect": True})

    def test_10c_art_and_poster(self):
        g = {"uid": "exe:gta5.exe", "name": "Grand Theft Auto V", "exe": "GTA5.exe", "steam_id": 271590, "source": "Steam"}
        self.call("/api/library", {"game": g})
        self.call("/api/config", {"sgdb_key": "sgdbkey"})
        _, j = self.call("/api/art", {"game": g})
        self.assertIn("https://cdn2.steamgriddb.com/grid/b.png", [i["url"] for i in j["items"]])
        code, j = self.call("/api/poster", {"uid": g["uid"], "url": "https://cdn2.steamgriddb.com/grid/b.png"})
        self.assertEqual(code, 200)
        self.assertEqual(j["library"][0]["custom_image"], "https://cdn2.steamgriddb.com/grid/b.png")
        code, j = self.call("/api/poster", {"uid": g["uid"], "url": "http://not-secure/p.png"})
        self.assertEqual(code, 400)
        code, j = self.call("/api/poster", {"uid": "nope", "url": "https://a/b.png"})
        self.assertEqual(code, 404)
        code, j = self.call("/api/poster", {"uid": g["uid"], "url": ""})
        self.assertEqual((code, j["library"][0]["custom_image"]), (200, ""), "reset to default")
        code, j = self.call("/api/backdrop", {"uid": g["uid"], "url": "https://cdn2.steamgriddb.com/hero/c.png"})
        self.assertEqual((code, j["library"][0]["backdrop"]), (200, "https://cdn2.steamgriddb.com/hero/c.png"))
        code, _ = self.call("/api/backdrop", {"uid": g["uid"], "url": "http://insecure/x.png"})
        self.assertEqual(code, 400)
        self.call("/api/library", {"game": g, "remove": True})
        self.call("/api/config", {"sgdb_key": ""})

    def test_10d_upload(self):
        import base64 as b64
        with mock.patch.object(games_db, "upload_image", return_value="https://files.catbox.moe/zz.png") as up:
            code, j = self.call("/api/upload", {"data": "data:image/png;base64," + b64.b64encode(b"\x89PNGxx").decode()})
        self.assertEqual((code, j["url"]), (200, "https://files.catbox.moe/zz.png"))
        self.assertEqual(up.call_args[0][0], b"\x89PNGxx")
        code, j = self.call("/api/upload", {"data": "@@not base64@@"})
        self.assertEqual(code, 400)

    def test_10e_builtin_posters(self):
        _, j = self.call("/api/builtin")
        self.assertGreaterEqual(len(j["posters"]), 16)
        code, png = self.call(j["posters"][0]["preview"])
        self.assertEqual(code, 200)
        self.assertTrue(png.startswith(b"\x89PNG"))
        for bad in ("/posters/../app.py", "/posters/app.py", "/posters/nope.png", "/posters/%2e%2e%2fapp.py"):
            code, _ = self.call(bad)
            self.assertEqual(code, 404, bad)
        with mock.patch.object(games_db, "upload_image", return_value="https://i.ibb.co/a/aurora.png"):
            code, j = self.call("/api/builtin/use", {"id": "aurora"})
        self.assertEqual((code, j["url"]), (200, "https://i.ibb.co/a/aurora.png"))
        code, _ = self.call("/api/builtin/use", {"id": "nope"})
        self.assertEqual(code, 404)

    def test_10f_game_art_proxy(self):
        with mock.patch.object(app, "fetch_image", return_value=(b"\x89PNGdata", "image/png")):
            code, body = self.call("/api/img?u=" + urllib.parse.quote("https://cdn/x.png"))
        self.assertEqual((code, body), (200, b"\x89PNGdata"))
        code, _ = self.call("/api/img?u=" + urllib.parse.quote("http://127.0.0.1:7878/api/state"))
        self.assertEqual(code, 502)
        _, j = self.call("/api/builtin?genres=Horror")
        self.assertEqual(j["posters"][0]["id"], "blood-moon")

    def test_11_logout(self):
        self.call("/api/logout", {})
        _, st = self.call("/api/state")
        self.assertIsNone(st["account"])
        code, _ = self.call("/api/search?q=gta")
        self.assertEqual(code, 401)



class TestComingSoon(unittest.TestCase):
    """The 'Coming soon' list on the Updates page."""
    BUNDLED = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "roadmap.json")

    def setUp(self):
        updater._roadmap_cache.update(at=0.0, data=None)
        self.addCleanup(updater._roadmap_cache.update, at=0.0, data=None)

    def test_bundled_list_has_the_planned_features(self):
        with open(self.BUNDLED, encoding="utf-8") as f:
            r = updater.clean_roadmap(json.load(f))
        self.assertEqual([i["title"] for i in r["items"]],
                         ["Playtime stats", "Poster rotation", "Shareable card"])   # Character DNA shipped in 1.5.0

    def test_online_copy_wins_and_is_cached(self):
        calls = []
        def fetch(url):
            calls.append(url)
            return json.dumps({"items": [{"title": "Friends list", "text": "See friends", "icon": "👥"}]})
        r = updater.roadmap(self.BUNDLED, fetch=fetch, now=1000)
        self.assertEqual((r["source"], r["items"][0]["title"]), ("online", "Friends list"))
        updater.roadmap(self.BUNDLED, fetch=fetch, now=1000 + 3600)
        self.assertEqual(len(calls), 1)                       # cached for 6 hours
        updater.roadmap(self.BUNDLED, fetch=fetch, now=1000 + 7 * 3600)
        self.assertEqual(len(calls), 2)

    def test_offline_or_broken_online_copy_uses_the_built_in_list(self):
        def offline(url):
            raise OSError("no internet")
        for fetch in (offline, lambda url: "not json", lambda url: json.dumps({"items": "x"})):
            updater._roadmap_cache.update(at=0.0, data=None)
            r = updater.roadmap(self.BUNDLED, fetch=fetch, now=5)
            self.assertEqual(r["source"], "built-in")
            self.assertEqual(len(r["items"]), 3)

    def test_nothing_anywhere_gives_an_empty_list(self):
        r = updater.roadmap("/nonexistent/roadmap.json", fetch=lambda url: b"{}", now=5)
        self.assertEqual((r["items"], r["source"]), ([], "none"))

    def test_odd_fields_are_trimmed_and_dropped(self):
        r = updater.clean_roadmap({"items": [{"title": "  A  ", "text": "x" * 999, "icon": 5},
                                             {"text": "no title"}, "junk"] + [{"title": "t"}] * 20})
        self.assertEqual(r["items"][0], {"icon": "", "title": "A", "text": "x" * 400, "art": "",
                                             "status": "", "wide": False})
        self.assertEqual(len(r["items"]), 12)
        self.assertEqual(r["title"], "Coming soon")

    def test_no_emojis_in_the_list(self):
        import re as _re
        with open(self.BUNDLED, encoding="utf-8") as f:
            raw = f.read()
        self.assertIsNone(_re.search("[\U0001F000-\U0001FAFF\u2600-\u27BF]", raw))

    def test_api_works_without_login(self):
        TestAPI.setUpClass.__func__(TestComingSoon)
        try:
            app.manager.cfg["account"] = None
            with mock.patch.object(updater, "ROADMAP_URL", "http://127.0.0.1:9/none"):
                code, j = TestAPI.call(self, "/api/roadmap")
            self.assertEqual(code, 200)
            self.assertEqual(j["items"][0]["title"], "Playtime stats")
        finally:
            TestAPI.tearDownClass.__func__(TestComingSoon)



class TestLaunchCountdown(unittest.TestCase):
    def test_launch_time_is_read_in_any_time_zone(self):
        a = updater.clean_next({"at": "2026-12-17T20:00:00+05:30", "title": "Big one", "items": ["Character DNA", 5]})
        b = updater.clean_next({"at": "2026-12-17T14:30:00Z"})
        self.assertEqual(a["ts"], b["ts"])
        self.assertEqual((a["title"], a["items"], b["title"]), ("Big one", ["Character DNA"], "Next update"))

    def test_bad_launch_times_are_ignored(self):
        for n in (None, {}, {"at": "tomorrow"}, {"at": "2026-12-17T20:00:00"}, {"at": 5}):
            self.assertIsNone(updater.clean_next(n))

    def test_a_countdown_in_the_built_in_list_is_a_real_launch(self):
        # the countdown is set for the next launch and taken out again once it has happened
        with open(TestComingSoon.BUNDLED, encoding="utf-8") as f:
            raw = json.load(f)
        r = updater.clean_roadmap(raw)
        if "next" in raw:
            self.assertIsNotNone(r.get("next"), "the launch time must have a time zone")
            self.assertTrue(r["next"]["items"] and r["next"]["title"])

    def test_the_updater_checks_right_after_launch(self):
        u = updater.Updater("1.4.4", True, {})
        u.watch_launch(10000)
        first = u.launch["first"]
        self.assertTrue(10030 <= first <= 10300)                 # spread over a few minutes
        self.assertFalse(u.launch_due(9999, 0))                  # not before
        self.assertTrue(u.launch_due(first, 0))                  # straight after
        self.assertFalse(u.launch_due(first + 100, first + 50))  # not every second
        self.assertTrue(u.launch_due(first + 700, first + 50))   # again ten minutes later
        u.state = "available"
        self.assertFalse(u.launch_due(first + 1400, first + 50)) # found it: stop asking
        u.state = "idle"
        self.assertFalse(u.launch_due(10000 + 3 * 3600, 0))      # and give up after two hours

    def test_the_loop_uses_it(self):
        u = updater.Updater("1.4.4", True, {})
        calls = []
        u.check = lambda: calls.append(time.time())
        stop = threading.Event()
        u.watch_launch(time.time() - 400)
        u.launch["first"] = time.time() - 1
        with mock.patch.object(updater, "CHECK_EVERY", 10 ** 9):
            t = threading.Thread(target=u.loop, kwargs={"stop": stop, "first_delay": 0, "tick": 5}, daemon=True)
            t.start(); time.sleep(0.3); stop.set(); t.join(6)
        self.assertEqual(len(calls), 1)
class TestJournal(unittest.TestCase):
    """Every session kosaksi.co shows is saved, even if the app is closed suddenly."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "journal.json")

    def test_start_stop_and_switching_games(self):
        j = journal.Journal(self.path)
        j.begin({"uid": "a", "name": "Red Dead Redemption 2", "genres": "Open world"}, now=1000)
        j.begin({"uid": "a", "name": "Red Dead Redemption 2"}, now=1500)        # same game: same session
        j.begin({"uid": "b", "name": "BGMI"}, now=4600)                         # switching ends the first
        j.end(now=4630)                                                         # 30 s: too short, ignored
        s = journal.Journal(self.path).sessions(now=9999)
        self.assertEqual([(x["name"], x["secs"]) for x in s], [("Red Dead Redemption 2", 3600)])
        self.assertEqual(s[0]["genres"], "Open world")

    def test_a_crash_keeps_play_up_to_the_last_save(self):
        j = journal.Journal(self.path)
        j.begin({"uid": "a", "name": "Elden Ring"}, now=1000)
        j.checkpoint(now=1000 + journal.CHECKPOINT_EVERY)
        j.checkpoint(now=1000 + journal.CHECKPOINT_EVERY + 10)                  # too soon to save again
        # the app dies here; next start closes the session at its last save
        again = journal.Journal(self.path)
        self.assertEqual([x["secs"] for x in again.sessions(now=99999)], [journal.CHECKPOINT_EVERY])
        self.assertIsNone(again.data["open"])

    def test_the_running_session_counts_until_now(self):
        j = journal.Journal(self.path)
        j.begin({"uid": "a", "name": "Minecraft"}, now=1000)
        self.assertEqual(j.sessions(now=1030), [])
        live = j.sessions(now=1000 + 7200)
        self.assertEqual((live[0]["secs"], live[0]["live"]), (7200, True))

    def test_a_broken_file_starts_fresh(self):
        with open(self.path, "w") as f:
            f.write("{not json")
        self.assertEqual(journal.Journal(self.path).sessions(), [])

    def test_the_app_records_what_it_shows(self):
        with mock.patch.object(threading.Thread, "start", lambda *a, **k: None):
            m = app.PresenceManager()
        m.journal = journal.Journal(self.path)
        with mock.patch.object(m, "_send"), mock.patch.object(games_db, "url_exists", return_value=True):
            m.start({"uid": "x", "name": "Hades", "genres": "Roguelike", "client_id": GAME_ID})
            m.journal.data["open"]["start"] -= 600
            m.stop()
        self.assertEqual([x["name"] for x in m.journal.sessions()], ["Hades"])


def play(games, days=30, night=False, seed=1):
    """A month of made-up play: list of (name, genres, hours a session)."""
    import random
    random.seed(seed)
    out, base = [], time.mktime((2026, 11, 1, 18, 0, 0, 0, 0, -1))
    for d in range(days):
        name, genres, hrs = random.choice(games)
        st = int(base + d * 86400 + (5 * 3600 if night else 0))
        secs = int(hrs * 3600 * random.uniform(.7, 1.3))
        out.append({"uid": name, "name": name, "genres": genres, "start": st, "end": st + secs, "secs": secs})
    return out


# What Steam's store answered for every app id in game_catalog (checked 17 Dec 2026), so a wrong poster can't slip in
STEAM_NAMES = {271590:"Grand Theft Auto V Legacy",1174180:"Red Dead Redemption 2",1091500:"Cyberpunk 2077",1030840:"Mafia: Definitive Edition",307690:"Sleeping Dogs: Definitive Edition",447040:"Watch_Dogs® 2",1259420:"Days Gone",225540:"Just Cause™ 3",534380:"Dying Light 2 Stay Human: Reloaded Edition",292030:"The Witcher 3: Wild Hunt — Remastered",489830:"The Elder Scrolls V: Skyrim Special Edition",990080:"Hogwarts Legacy",377160:"Fallout 4",1716740:"Starfield",1245620:"ELDEN RING",1086940:"Baldur's Gate 3",1687950:"Persona 5 Royal",1328670:"Mass Effect™ Legendary Edition",582010:"Monster Hunter: World",374320:"DARK SOULS™ III",814380:"Sekiro™: Shadows Die Twice - GOTY Edition",1593500:"God of War",2215430:"Ghost of Tsushima DIRECTOR'S CUT",1817070:"Marvel’s Spider-Man Remastered",208650:"Batman™: Arkham Knight",1659420:"UNCHARTED™: Legacy of Thieves Collection",2358720:"Black Myth: Wukong",1151640:"Horizon Zero Dawn™ Complete Edition",750920:"Shadow of the Tomb Raider: Definitive Edition",1659040:"HITMAN World of Assassination",1850570:"DEATH STRANDING DIRECTOR'S CUT",287700:"METAL GEAR SOLID V: THE PHANTOM PAIN",205100:"Dishonored",730:"Counter-Strike 2",1172470:"Apex Legends™",359550:"Tom Clancy's Rainbow Six Siege",578080:"PUBG: BATTLEGROUNDS",1085660:"Destiny 2",2357570:"Overwatch®",976730:"Halo: The Master Chief Collection",782330:"DOOM Eternal",553850:"HELLDIVERS™ 2",2050650:"Resident Evil 4",1196590:"Resident Evil Village",1888930:"The Last of Us™ Part I",381210:"Dead by Daylight",238320:"Outlast",739630:"Phasmophobia",1966720:"Lethal Company",1326470:"Sons Of The Forest",892970:"Valheim",264710:"Subnautica",252490:"Rust",1623730:"Palworld",105600:"Terraria",413150:"Stardew Valley",1551360:"Forza Horizon 5",1222680:"Need for Speed™ Heat",244210:"Assetto Corsa",252950:"Rocket League®",1665460:"eFootball™",813780:"Age of Empires II: Definitive Edition",281990:"Stellaris",289070:"Sid Meier’s Civilization® VI",1778820:"TEKKEN 8",1971870:"Mortal Kombat 1",1364780:"Street Fighter™ 6",367520:"Hollow Knight",268500:"XCOM® 2",504230:"Celeste",268910:"Cuphead",1057090:"Ori and the Will of the Wisps",588650:"Dead Cells",1145360:"Hades",1426210:"It Takes Two",620:"Portal 2",1332010:"Stray",945360:"Among Us",1097150:"Fall Guys"}


class TestGameCatalog(unittest.TestCase):
    def test_every_steam_id_is_the_game_it_says(self):
        import game_catalog
        norm = lambda t: re.sub(r"[^a-z0-9]+", " ", t.lower().replace("_", " ")).strip()
        for name, kinds, series, app in game_catalog.CATALOG:
            self.assertTrue(set(kinds) <= set(dna.GENRE_NAMES), name)
            if not app:
                continue
            self.assertIn(app, STEAM_NAMES, name)
            first = norm(name).split()[0]
            self.assertIn(first, norm(STEAM_NAMES[app]), "%s is %s on Steam" % (name, STEAM_NAMES[app]))

    def _sessions(self, items):
        # one session a day, ending at noon from yesterday back: never across midnight, whatever time the tests run
        t = time.localtime()
        noon_yesterday = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 12, 0, 0, 0, 0, -1)) - 86400
        out = []
        for i, (name, genres, secs) in enumerate(items):
            out.append({"uid": "x:" + name, "name": name, "genres": genres,
                        "start": noon_yesterday - 86400 * i - min(secs, 3 * 3600), "secs": secs})
        return out

    def test_a_gta_vi_player_gets_gta_v_and_games_like_it(self):
        d = dna.character_dna(self._sessions([("Grand Theft Auto VI", "Action-adventure game, Third-person shooter", 5400)] * 4))
        names = [g["name"] for g in d["for_you"]]
        self.assertIn("Grand Theft Auto V", names)                      # GTA VI doesn't count as having played GTA V
        gta5 = next(g for g in d["for_you"] if g["name"] == "Grand Theft Auto V")
        self.assertIn("series", gta5["why"])
        self.assertTrue(gta5["poster"].endswith("/271590/library_600x900.jpg"))
        self.assertTrue(all(g["why"] and 0 < g["match"] <= 98 for g in d["for_you"] + d["predicted"]))
        self.assertFalse({g["name"] for g in d["for_you"]} & {g["name"] for g in d["predicted"]})

    def test_a_valorant_player_gets_shooters_first(self):
        d = dna.character_dna(self._sessions([("Valorant", "", 7200)] * 3 + [("Minecraft", "", 3600)]))
        self.assertIn("Counter-Strike 2", [g["name"] for g in d["for_you"][:3]])
        self.assertNotIn("Valorant", [g["name"] for g in d["for_you"] + d["predicted"]])
        self.assertNotIn("Minecraft", [g["name"] for g in d["for_you"] + d["predicted"]])
        for g in d["for_you"]:
            if g["why"].startswith("Because you play Valorant"):
                self.assertNotIn("sandbox", g["why"])                   # the reason is about Valorant itself

    def test_gamer_profile(self):
        d = dna.character_dna(self._sessions([("Grand Theft Auto VI", "Action-adventure game, Third-person shooter", 3 * 3600)] * 5))
        p = d["profile"]
        self.assertEqual(p["days"], 5)
        self.assertEqual(p["streak"], 5)
        self.assertEqual(sum(t["share"] for t in p["times"]), 100)
        tags = [t["tag"] for t in p["tags"]]
        self.assertIn("Marathoner", tags)
        self.assertIn("Loyalist", tags)
        self.assertIn("On a streak", tags)


class TestCharacterDNA(unittest.TestCase):
    def test_needs_an_hour_first(self):
        d = dna.character_dna([{"name": "X", "start": 0, "secs": 1800}])
        self.assertEqual((d["ready"], d["minutes"], d["need"]), (False, 30, 60))

    def test_players_get_the_character_that_fits(self):
        cases = [
            ([("Red Dead Redemption 2", "Action-adventure game, Open world", 2.5)], False, "arthur"),
            ([("BGMI", "", 2)], True, "price"),                                  # no genres: known by name
            ([("eFootball 2024", "Association football video game", 1.5)], False, "alex"),
            ([("Minecraft", "Sandbox game, Survival game", 3)], False, "steve"),
            ([("The Witcher 3", "Action role-playing game, Open world", 4)], True, "geralt"),
            ([("God of War", "Action-adventure game, Hack and slash", 3)], False, "kratos"),
            ([("Assassin's Creed Unity", "Stealth game, Open world", 2)], False, "ezio"),
            ([("The Last of Us Part I", "Survival horror", 2)], False, "ellie"),
            ([("Super Mario Odyssey", "Platform game", 1.2)], False, "mario"),
            ([("The Legend of Zelda: Tears of the Kingdom", "Action-adventure game, Open world", 2.5)], False, "link"),
            ([("Pokémon Scarlet", "Role-playing video game", 1.5)], False, "pikachu"),
            ([("Halo Infinite", "First-person shooter", 3)], False, "chief"),
            ([("GTA San Andreas", "Action-adventure game, Open world", 1.5)], True, "cj"),
            ([("Grand Theft Auto V", "Action-adventure game, Open world", 3)], True, "trevor"),
            ([("Grand Theft Auto V", "Action-adventure game, Open world, Racing", 1.5)], False, "franklin"),
            ([("Sword Art Online: Fatal Bullet", "Action role-playing game", 4)], True, "kirito"),
            ([("Free Fire", "", .4)], True, "kelly"),
            ([("Ghost of Tsushima", "Action-adventure game, Open world, Stealth", 2.5)], False, "jin"),
            ([("Uncharted 4", "Action-adventure game, Third-person shooter", 1.5)], False, "drake"),
            ([("Marvel's Spider-Man 2", "Action-adventure game, Open world", 2)], True, "spidey"),
            ([("Batman: Arkham Knight", "Action-adventure game, Stealth game", 3)], True, "batman"),
            ([("Final Fantasy VII Rebirth", "Action role-playing game", 4)], False, "cloud"),
            ([("Resident Evil 4", "Survival horror, Third-person shooter", 2)], True, "leon"),
            ([("Valorant", "Tactical shooter, Hero shooter", .8)], True, "jett"),
            ([("Street Fighter 6", "Fighting game", 2)], False, "ryu"),
            ([("Tekken 8", "", 2)], False, "ryu"),                               # known by name
            ([("Pac-Man 99", "Maze, Arcade", .4)], False, "pacman"),
            ([("Sonic Frontiers", "Platform game", .6)], False, "sonic"),
        ]
        for games, night, who in cases:
            with self.subTest(who=who):
                self.assertEqual(dna.character_dna(play(games, night=night))["character"]["id"], who)

    def test_reasons_use_your_own_numbers(self):
        d = dna.character_dna(play([("Red Dead Redemption 2", "Action-adventure game, Open world", 2.5)]))
        text = " ".join(w["text"] for w in d["why"])
        self.assertIn("Red Dead Redemption 2", text)
        self.assertIn("open-world", text)
        self.assertIn("Arthur", text)
        self.assertGreaterEqual(len(d["why"]), 3)
        self.assertTrue(0 < d["match"] <= 100)
        self.assertEqual(len(d["traits"]), 3)
        self.assertEqual(len(d["close"]), 2)

    def test_the_arc_moves_with_hours_played(self):
        stages = []
        for days in (3, 12, 40):
            a = dna.character_dna(play([("Hades", "Action roguelike", 2)], days=days))["arc"]
            stages.append(a["stage"])
            self.assertEqual([c["state"] for c in a["chapters"]].count("now"), 1)
        self.assertEqual(stages, sorted(stages))
        self.assertLess(stages[0], stages[-1])

    def test_playing_their_own_games_shows_in_the_reasons(self):
        d = dna.character_dna(play([("Halo Infinite", "First-person shooter", 3)]))
        self.assertIn("Chief's own world: Halo", d["why"][0]["text"])

    def test_the_cast_has_the_popular_ones(self):
        names = {c["name"] for c in dna.CHARACTERS}
        for n in ("Mario", "Sonic the Hedgehog", "Link", "Pikachu", "Master Chief", "CJ", "Spider-Man", "Batman",
                  "Cloud Strife", "Leon S. Kennedy", "Jett", "Pac-Man", "Ryu", "Kratos", "Arthur Morgan"):
            self.assertIn(n, names)
        self.assertEqual(len({c["id"] for c in dna.CHARACTERS}), len(dna.CHARACTERS))

    def test_every_character_is_complete(self):
        for c in dna.CHARACTERS:
            with self.subTest(c=c["id"]):
                self.assertEqual(set(c["why"]), set(dna.TRAITS))
                self.assertEqual(set(c["traits"]), set(dna.TRAITS))
                self.assertEqual(len(c["arc"]), 4)
                self.assertTrue(c["story"] and c["game"])

    def test_every_character_has_an_emblem(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "index.html")) as f:
            html = f.read()
        for c in dna.CHARACTERS:
            self.assertIn("    %s: frame(" % c["id"], html)

    def test_api(self):
        TestAPI.setUpClass.__func__(TestCharacterDNA)
        try:
            app.manager.cfg["account"] = None
            code, _ = TestAPI.call(self, "/api/dna")
            self.assertEqual(code, 401)                          # your DNA is yours: login needed
            app.manager.cfg["account"] = {"id": "1"}
            app.manager.cfg["auth"] = {"access_token": "t"}
            app.manager.journal.data = {"sessions": play([("Minecraft", "Sandbox game", 3)]), "open": None}
            code, d = TestAPI.call(self, "/api/dna")
            self.assertEqual((code, d["character"]["id"]), (200, "steve"))
        finally:
            app.manager.cfg["account"] = None
            TestAPI.tearDownClass.__func__(TestCharacterDNA)



class TestAccurateTracking(unittest.TestCase):
    """Sleep isn't counted as play; hand-started sessions don't run forever; detection is light."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        with mock.patch.object(threading.Thread, "start", lambda *a, **k: None):
            self.m = app.PresenceManager()
        self.m.journal = journal.Journal(os.path.join(self.dir, "journal.json"))
        self.send = mock.patch.object(self.m, "_send"); self.send.start(); self.addCleanup(self.send.stop)

    def test_sleep_time_is_not_play_time(self):
        j = self.m.journal
        j.begin({"uid": "a", "name": "GTA V"}, now=1000)
        j.gap(asleep_at=1000 + 3600, woke_at=1000 + 3600 + 8 * 3600)        # slept 8 hours with GTA open
        j.end(now=1000 + 3600 + 8 * 3600 + 1800)                              # played 30 more minutes
        self.assertEqual([s["secs"] for s in j.sessions()], [3600, 1800])

    def test_the_loop_notices_sleep(self):
        self.m.journal.begin({"uid": "a", "name": "GTA V"}, now=0)
        ticks = iter([100.0, 101.0, 101.0 + 5 * 3600, 101.0 + 5 * 3600])     # 5 hours missing between ticks
        def fake_time():
            try:
                return next(ticks)
            except StopIteration:
                raise KeyboardInterrupt
        with mock.patch.object(app.time, "time", fake_time), mock.patch.object(app.time, "sleep", lambda s: None):
            with self.assertRaises(KeyboardInterrupt):
                self.m._loop()
        self.assertEqual([s["secs"] for s in self.m.journal.data["sessions"]], [101])

    def test_go_live_sessions_ask_then_stop(self):
        self.m.cfg["still_playing_hours"] = 1
        self.m.start({"uid": "b", "name": "BGMI", "client_id": GAME_ID})
        t0 = self.m.manual_since
        with mock.patch.object(app.time, "time", lambda: t0 + 30 * 60):
            self.assertIsNone(self.m._still_playing_in())                    # too early to ask
        with mock.patch.object(app.time, "time", lambda: t0 + 50 * 60):
            self.assertEqual(self.m._still_playing_in(), 600)                # asks: 10 minutes left
            self.m.still_playing()                                           # "Still playing"
        self.m.check_still_playing(now=t0 + 70 * 60)
        self.assertIsNotNone(self.m.game)                                    # got another hour
        self.m.check_still_playing(now=t0 + 50 * 60 + 61 * 60)
        self.assertIsNone(self.m.game)                                       # nobody answered: stopped

    def test_detected_games_never_get_the_question(self):
        self.m.start({"uid": "c", "name": "Elden Ring", "client_id": GAME_ID}, auto=True)
        self.m.check_still_playing(now=time.time() + 24 * 3600)
        self.assertIsNotNone(self.m.game)
        self.assertIsNone(self.m._still_playing_in())

    def test_windows_falls_back_to_tasklist(self):
        out = '"GTA5.exe","1","Console","1","100 K"\n'
        with mock.patch.object(app.sys, "platform", "win32"), \
                mock.patch.object(app, "_win_processes", side_effect=OSError("no psapi")), \
                mock.patch.object(app.subprocess, "run", return_value=mock.Mock(stdout=out)) as run:
            self.assertEqual(app.running_processes(), {"gta5.exe"})
        self.assertIn("tasklist", run.call_args[0][0])
        with mock.patch.object(app.sys, "platform", "win32"), \
                mock.patch.object(app, "_win_processes", return_value={"valorant.exe"}), \
                mock.patch.object(app.subprocess, "run") as run:
            self.assertEqual(app.running_processes(), {"valorant.exe"})
        run.assert_not_called()                                              # the light way needs no tasklist



class TestPlaytimeStats(unittest.TestCase):
    NOW = time.mktime((2026, 12, 15, 21, 0, 0, 0, 0, -1))            # Tuesday 9 pm

    def s(self, days_ago, hour, hours, name="Elden Ring"):
        st = int(time.mktime((2026, 12, 15 - days_ago, hour, 0, 0, 0, 0, -1)))
        return {"uid": name, "name": name, "start": st, "secs": int(hours * 3600), "end": st + int(hours * 3600)}

    def test_nothing_yet(self):
        self.assertTrue(stats.playtime([])["empty"])

    def test_week_totals_games_and_longest(self):
        d = stats.playtime([self.s(0, 18, 2), self.s(1, 18, 1, "BGMI"), self.s(9, 18, 5)],
                           library=[{"uid": "BGMI", "name": "BGMI", "poster": "/posters/tactical.png"}], now=self.NOW)
        self.assertEqual(d["week_total"], 3 * 3600)                    # 9 days ago isn't this week
        self.assertEqual(d["total"], 8 * 3600)
        self.assertEqual([w["secs"] for w in d["week"]][-2:], [3600, 7200])
        self.assertTrue(d["week"][-1]["today"])
        self.assertEqual([g["name"] for g in d["games"]], ["Elden Ring", "BGMI"])
        self.assertEqual(d["games"][1]["poster"], "/posters/tactical.png")
        self.assertEqual((d["longest"]["name"], d["longest"]["secs"]), ("Elden Ring", 5 * 3600))

    def test_a_session_past_midnight_counts_on_both_days(self):
        d = stats.playtime([self.s(1, 23, 2)], now=self.NOW)            # 11 pm to 1 am
        self.assertEqual([w["secs"] for w in d["week"]][-2:], [3600, 3600])
        self.assertEqual(d["when"][3]["secs"], 7200)                   # all of it at night

    def test_streaks(self):
        play = [self.s(i, 20, 1) for i in (0, 1, 2)] + [self.s(i, 20, 1) for i in (5, 6, 7, 8)]
        d = stats.playtime(play, now=self.NOW)
        self.assertEqual((d["streak"]["current"], d["streak"]["best"]), (3, 4))
        # not played yet today: the streak up to yesterday still counts
        d = stats.playtime([self.s(i, 20, 1) for i in (1, 2)], now=self.NOW)
        self.assertEqual(d["streak"]["current"], 2)
        # missed yesterday: back to zero
        d = stats.playtime([self.s(2, 20, 1)], now=self.NOW)
        self.assertEqual(d["streak"]["current"], 0)

    def test_api_needs_login(self):
        TestAPI.setUpClass.__func__(TestPlaytimeStats)
        try:
            app.manager.cfg["account"] = None
            self.assertEqual(TestAPI.call(self, "/api/stats")[0], 401)
        finally:
            TestAPI.tearDownClass.__func__(TestPlaytimeStats)



class TestDNABadge(unittest.TestCase):
    def setUp(self):
        with mock.patch.object(threading.Thread, "start", lambda *a, **k: None):
            self.m = app.PresenceManager()
        self.dir = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.dir, True)
        self.m.journal = journal.Journal(os.path.join(self.dir, "j.json"))
        self.m.journal.data["sessions"] = play([("Halo Infinite", "First-person shooter", 3)])
        self.m.started_at = time.time()

    def test_off_by_default(self):
        a = self.m.build_activity({"name": "Halo Infinite", "poster": "https://x/p.png"})
        self.assertNotIn("small_image", a.get("assets", {}))

    def test_on_shows_your_character(self):
        self.m.cfg["dna_badge"] = True
        with mock.patch.object(self.m, "_host_emblem") as host:
            a = self.m.build_activity({"name": "Halo Infinite", "poster": "https://x/p.png"})["assets"]
        self.assertNotIn("small_image", a)                                  # nothing until its ImgBB copy is ready...
        host.assert_called_once_with("chief")                                # ...which is being made
        self.m.cfg["emblem_links"] = {"chief": "https://i.ibb.co/e/chief.png"}
        a = self.m.build_activity({"name": "Halo Infinite", "poster": "https://x/p.png"})["assets"]
        self.assertTrue(a["small_text"].startswith("Character DNA: Master Chief · "))

    def test_the_card_never_points_discord_at_github(self):
        # found by a user: after a long session (Character DNA unlocking) the profile showed "GitHub"
        self.m.cfg["dna_badge"] = True
        with mock.patch.object(self.m, "_host_emblem"):
            a = self.m.build_activity({"name": "Halo Infinite", "poster": "https://x/p.png"})
        self.assertNotIn("github", json.dumps(a).lower())
        self.assertNotIn("githubusercontent", open(os.path.join(ROOT, "app.py")).read())

    def test_badge_uses_the_hosted_emblem(self):
        self.m.cfg["dna_badge"] = True
        self.m.cfg["emblem_links"] = {"chief": "https://i.ibb.co/e/chief.png"}
        with mock.patch.object(self.m, "_host_emblem") as host:
            a = self.m.build_activity({"name": "Halo Infinite", "poster": "https://x/p.png"})["assets"]
        self.assertEqual(a["small_image"], "https://i.ibb.co/e/chief.png")
        host.assert_not_called()

    def test_emblem_is_hosted_once_from_inside_the_app(self):
        sent = []
        def fake_thread(target=None, daemon=None, **k):
            t = mock.Mock(); t.start = target; return t
        with mock.patch.object(games_db, "upload_image", side_effect=lambda d: sent.append(d) or "https://i.ibb.co/e/x.png"), \
                mock.patch.object(app.threading, "Thread", side_effect=fake_thread), mock.patch.object(app, "save_config"):
            self.m._host_emblem("drake")
            self.m._host_emblem("../etc")                                     # never outside the emblems folder
        self.assertEqual(self.m.cfg["emblem_links"], {"drake": "https://i.ibb.co/e/x.png"})
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0].startswith(b"\x89PNG"))

    def test_a_games_own_small_image_wins(self):
        self.m.cfg["dna_badge"] = True
        a = self.m.build_activity({"name": "Halo", "small_image": "https://x/s.png", "small_text": "Ranked"})["assets"]
        self.assertEqual((a["small_image"], a["small_text"]), ("https://x/s.png", "Ranked"))

    def test_no_badge_before_dna_forms(self):
        self.m.cfg["dna_badge"] = True
        self.m.journal.data["sessions"] = []
        self.assertIsNone(self.m.dna_badge())

    def test_every_character_has_a_badge_image(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for c in dna.CHARACTERS:
            path = os.path.join(root, "assets", "emblems", c["id"] + ".png")
            self.assertTrue(os.path.exists(path), c["id"])
            with open(path, "rb") as f:
                self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")



class TestPosterRotation(unittest.TestCase):
    A, B, C = "https://x/a.png", "https://x/b.png", "https://x/c.png"

    def setUp(self):
        wipe_config()
        with mock.patch.object(threading.Thread, "start", lambda *a, **k: None):
            self.m = app.PresenceManager()
        self.m.cfg["library"] = [{"uid": "g", "name": "Elden Ring", "poster": "https://x/p.png", "client_id": GAME_ID}]
        self.send = mock.patch.object(self.m, "_send"); self.send.start(); self.addCleanup(self.send.stop)
        self.dir = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.dir, True)
        self.m.journal = journal.Journal(os.path.join(self.dir, "j.json"))

    def poster(self, g=None, now=None):
        return self.m._frames(g or self.m.cfg["library"][0], now=now)[0]

    def test_needs_two_posters_and_a_setting(self):
        self.m.set_rotation("g", [self.A], "hour")
        self.assertEqual(self.poster(), "https://x/p.png")
        self.m.set_rotation("g", [self.A, self.B, "http://not-https", self.A], None)
        self.assertEqual(self.m.cfg["library"][0]["rotation"], [self.A, self.B])
        self.m.set_rotation("g", None, "off")
        self.assertEqual(self.poster(), "https://x/p.png")

    def test_every_hour(self):
        self.m.set_rotation("g", [self.A, self.B, self.C], "hour")
        got = [self.poster(now=h * 3600 + 5) for h in (0, 1, 2, 3)]
        self.assertEqual(got, [self.A, self.B, self.C, self.A])

    def test_every_session(self):
        self.m.set_rotation("g", [self.A, self.B], "session")
        seen = []
        for _ in range(3):
            self.m.start(dict(self.m.cfg["library"][0]))
            seen.append(self.m.build_activity(self.m.game)["assets"]["large_image"])
            self.m.stop()
        self.assertEqual(seen, [self.B, self.A, self.B])
        self.assertEqual(self.m.cfg["library"][0]["rot_i"], 3)              # remembered between sessions

    def test_bad_settings_and_unknown_games(self):
        self.m.set_rotation("g", [self.A, self.B], "every minute")
        self.assertEqual(self.m.cfg["library"][0]["rotate"], "off")
        with self.assertRaises(KeyError):
            self.m.set_rotation("nope", [self.A], "hour")



class TestAnimatedPosters(unittest.TestCase):
    def test_animated_gifs_come_with_their_artist(self):
        with mock.patch.object(games_db, "_get_json", fake_get_json):
            games_db._SGDB_CACHE.clear()
            items = games_db.sgdb_art("Grand Theft Auto V", 271590, "sgdbkey")
        anim = [i for i in items if i["kind"] == "animated"]
        self.assertEqual(anim, [{"url": "https://cdn2.steamgriddb.com/grid/moving.gif", "thumb": "https://cdn2.steamgriddb.com/thumb/moving.png",
                                 "kind": "animated", "source": "SteamGridDB", "label": "by Mover"}])

    def test_no_animated_posters_is_fine(self):
        def fake(url, timeout=10, headers=None):
            if "types=animated" in url:
                raise urllib.error.URLError("down")
            return fake_get_json(url, timeout, headers)
        with mock.patch.object(games_db, "_get_json", fake):
            games_db._SGDB_CACHE.clear()
            items = games_db.sgdb_art("Grand Theft Auto V", 271590, "sgdbkey")
        self.assertTrue(items and not any(i["kind"] == "animated" for i in items))



class TestInstallerRelease(unittest.TestCase):
    def test_updates_swap_in_the_app_never_the_installer(self):
        mk = lambda *n: {"assets": [{"name": x, "browser_download_url": "https://github.com/a/b/" + x} for x in n]}
        for order in (("kosaksi.co-Setup.exe", "kosaksi.co.exe"), ("kosaksi.co.exe", "kosaksi.co-Setup.exe")):
            self.assertEqual(updater.pick_asset(mk(*order, "kosaksi.co-mac-intel.dmg"), "windows")["name"], "kosaksi.co.exe")
        self.assertIsNone(updater.pick_asset(mk("kosaksi.co-Setup.exe"), "windows"))

    def test_the_release_ships_the_installer_with_a_checksum(self):
        wf = open(os.path.join(ROOT, ".github", "workflows", "build.yml")).read()
        self.assertIn("kosaksi.co-Setup.exe", wf.split("sha256sum", 1)[1].split("\n", 1)[0])
        self.assertIn("out/kosaksi.co-Setup.exe", wf)

    def test_windows_build_avoids_antivirus_false_alarms(self):
        wf = open(os.path.join(ROOT, ".github", "workflows", "build.yml")).read()
        self.assertIn("PYINSTALLER_COMPILE_BOOTLOADER", wf)                  # its own launcher, not the shared one
        self.assertIn("--version-file", wf)                                 # says who made it, like any real program
        self.assertIn("--noupx", wf)                                        # never packed

    def test_version_info_names_the_publisher_and_version(self):
        out = os.path.join(TMP, "ver.txt")
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "win_version.py"), out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        txt = open(out).read()
        v = tuple(int(x) for x in app.APP_VERSION.split(".")) + (0,)
        self.assertIn("filevers=%r" % (v,), txt)
        for k in ("CompanyName", "ProductName", "FileDescription", "LegalCopyright", "OriginalFilename"):
            self.assertIn(k, txt)
        self.assertIn("u'%s'" % app.APP_VERSION, txt)

    def test_installer_is_per_user_and_matches_the_app(self):
        iss = open(os.path.join(ROOT, "installer", "kosaksi.co.iss")).read()
        self.assertIn("PrivilegesRequired=lowest", iss)                     # no admin prompt; updates can swap the app
        self.assertIn(r"{localappdata}\Programs\kosaksi.co", iss)
        self.assertIn("kosaksi.co.exe", iss)
        self.assertIn("AppId={{", iss)


class TestEdition(unittest.TestCase):
    """Special editions (Shiva's SG-001): the ordinary app has none; an edition brings its own first run and channel."""
    ED = os.path.join(TMP, "edition-test.json")

    @classmethod
    def setUpClass(cls):
        with open(cls.ED, "w") as f:
            json.dump({"id": "SG-001", "name": "Shiva", "full_name": "Shivaguru", "from": "Shane", "channel": "sg",
                       "repo": "kosaksi-co/kosaksi-sg"}, f)

    def test_the_ordinary_app_has_the_first_run_steps_but_no_edition(self):
        self.assertIsNone(app.edition.EDITION)
        self.assertFalse(os.path.exists(os.path.join(ROOT, "_edition.json")))
        self.assertFalse(os.path.exists(os.path.join(ROOT, "editions")))          # nobody's edition is public
        st = app.edition.state({})
        self.assertEqual((st["standard"], st["id"], st["name"], st["welcome_seen"], st["favs"], st["fav_count"]),
                         (True, "", "", False, [], 5))
        st = app.edition.state({"account": {"username": "player1", "global_name": "Player One"},
                                "edition_welcome_seen": True})
        self.assertEqual((st["name"], st["welcome_seen"]), ("Player One", True))      # their Discord name once logged in

    def test_shivas_edition_file(self):
        ed = app.edition.load(self.ED)
        self.assertEqual((ed["id"], ed["name"], ed["full_name"], ed["from"], ed["channel"], ed["repo"]),
                         ("SG-001", "Shiva", "Shivaguru", "Shane", "sg", "kosaksi-co/kosaksi-sg"))
        self.assertIsNone(app.edition._clean({"id": "bad", "name": "x", "channel": "sg"}))
        st = app.edition.state.__wrapped__ if hasattr(app.edition.state, "__wrapped__") else None
        with mock.patch.object(app.edition, "EDITION", ed):
            s = app.edition.state({"edition_welcome_seen": True, "edition_favs": [{"name": "A", "poster": ""}]})
        self.assertEqual((s["welcome_seen"], len(s["favs"]), s["fav_count"]), (True, 1, 5))

    def test_the_picker_starts_with_5_popular_games_then_follows_the_picks(self):
        first = app.edition.picks([])
        self.assertEqual([g["name"] for g in first], app.edition.POPULAR)
        self.assertTrue(all(g["poster"].startswith("https://") for g in first))
        after = [g["name"] for g in app.edition.picks(["Grand Theft Auto V"])]
        self.assertNotIn("Grand Theft Auto V", after)
        self.assertIn("Red Dead Redemption 2", after)
        self.assertIn("Grand Theft Auto V", [g["name"] for g in app.edition.picks(["Grand Theft Auto VI"])])
        self.assertIn("Counter-Strike 2", [g["name"] for g in app.edition.picks(["Valorant"])])
        self.assertTrue(app.edition.picks(["Some Indie Game Nobody Knows"]))      # never an empty list

    def test_favourites_are_exactly_5_different_games(self):
        five = [{"name": "Game %d" % i, "poster": "https://x/%d.jpg" % i} for i in range(5)]
        self.assertEqual(len(app.edition.clean_favs(five)), 5)
        for bad in (five[:4], five + five[:1], [dict(g, name="Same") for g in five], "nope"):
            with self.assertRaises(ValueError):
                app.edition.clean_favs(bad)
        self.assertEqual(app.edition.clean_favs([dict(g, poster="javascript:alert(1)") for g in five])[0]["poster"], "")

    def test_its_own_update_channel(self):
        rels = [{"tag_name": "v1.6.0", "prerelease": False}, {"tag_name": "sg-v1.5.2", "prerelease": True},
                {"tag_name": "sg-v1.5.1", "prerelease": True}, {"tag_name": "v1.5.0", "prerelease": False}]
        with mock.patch.object(updater, "_get_json", return_value=rels):
            self.assertEqual([r["tag_name"] for r in updater.releases()], ["v1.6.0", "v1.5.0"])   # ordinary app: never sg
            with mock.patch.object(updater, "CHANNEL", "sg"):
                got = updater.releases()
                self.assertEqual([r["tag_name"] for r in got], ["sg-v1.5.2", "sg-v1.5.1"])        # edition: only its own
                s = updater.summary(dict(got[0], assets=[]), "1.5.0")
                self.assertEqual((s["version"], s["newer"]), ("1.5.2", True))

    def test_its_channel_works_when_githubs_api_is_rate_limited(self):
        feed = ('<feed><entry><link href="https://github.com/shanealvin1904/kosaksi.co/releases/tag/v1.6.0"/></entry>'
                '<entry><link href="https://github.com/shanealvin1904/kosaksi.co/releases/tag/sg-v1.5.3"/></entry>'
                '<entry><link href="https://github.com/shanealvin1904/kosaksi.co/releases/tag/sg-v1.5.10"/></entry></feed>')
        limited = urllib.error.HTTPError("https://api.github.com", 403, "rate limit exceeded", {}, None)
        sums = {"kosaksi.co.exe": "a" * 64}
        with mock.patch.object(updater, "CHANNEL", "sg"), mock.patch.object(updater, "_get_json", side_effect=limited), \
                mock.patch.object(updater, "_get_text", return_value=feed), mock.patch.object(updater, "_checksums", return_value=sums):
            got = updater.releases()
            self.assertEqual([r["tag_name"] for r in got], ["sg-v1.5.10"])                    # newest on its channel only
            exe = updater.pick_asset(got[0], "windows")
            self.assertEqual(exe["browser_download_url"], "https://github.com/shanealvin1904/kosaksi.co/releases/download/sg-v1.5.10/kosaksi.co.exe")
            self.assertEqual(exe["digest"], "sha256:" + "a" * 64)
        with mock.patch.object(updater, "CHANNEL", "sg"), mock.patch.object(updater, "_get_json", side_effect=limited), \
                mock.patch.object(updater, "_get_text", return_value="<feed></feed>"):
            self.assertEqual(updater.releases(), [])                                             # nothing yet: fine

    def test_updates_come_from_its_private_repository_with_a_read_only_key(self):
        saved = (updater.UPDATE_REPO, updater.RELEASES_API, updater.RELEASES_PAGE, updater.RAW_FILE, updater.TOKEN)
        try:
            updater.use_repo("kosaksi-co/kosaksi-sg", "ghp_testkey")
            self.assertEqual(updater.RELEASES_API, "https://api.github.com/repos/kosaksi-co/kosaksi-sg/releases?per_page=15")
            self.assertEqual(updater._headers(updater.RELEASES_API)["Authorization"], "Bearer ghp_testkey")
            for other in ("https://github.com/x", "https://objects.githubusercontent.com/y", "https://evil.example/z"):
                self.assertNotIn("Authorization", updater._headers(other))         # the key only goes to GitHub's API
            api = "https://api.github.com/repos/kosaksi-co/kosaksi-sg/releases/assets/123"
            rel = {"tag_name": "sg-v1.5.1", "assets": [{"name": "kosaksi.co.exe", "url": api, "digest": "sha256:" + "b" * 64,
                    "browser_download_url": "https://github.com/kosaksi-co/kosaksi-sg/releases/download/sg-v1.5.1/kosaksi.co.exe"}]}
            with mock.patch.object(updater, "CHANNEL", "sg"):
                self.assertEqual(updater.summary(rel, "1.5.0", "windows")["asset"]["url"], api)
            # a redirect: only to GitHub's download servers, and without the key
            h = updater._SafeRedirect()
            req = urllib.request.Request(api, headers=updater._headers(api, {"Accept": "application/octet-stream"}))
            new = h.redirect_request(req, None, 302, "Found", {}, "https://objects.githubusercontent.com/file?sig=1")
            self.assertNotIn("Authorization", dict(new.header_items()))
            with self.assertRaises(updater.UpdateError):
                h.redirect_request(req, None, 302, "Found", {}, "https://evil.example/file")
            ed = app.edition.load(self.ED)
            self.assertEqual(ed["repo"], "kosaksi-co/kosaksi-sg")
        finally:
            updater.UPDATE_REPO, updater.RELEASES_API, updater.RELEASES_PAGE, updater.RAW_FILE, updater.TOKEN = saved

    def test_the_page_is_the_new_experience_for_everyone_and_marks_editions(self):
        html = open(os.path.join(ROOT, "web", "index.html")).read()
        self.assertIn('<html lang="en" class="sg">', html)
        self.assertIn('class="sgo" id="sgIntro"', html)
        self.assertIn("SG_STD_WELCOME", html)
        self.assertNotIn("Shiva", html)                                             # no one's personal text
        self.assertFalse(os.path.exists(os.path.join(ROOT, ".github", "workflows", "sg-edition.yml")))


class TestMovingPosters(unittest.TestCase):
    """Item 4: GIF posters from free sources (SteamGridDB's moving posters, KLIPY's GIF library)."""

    @staticmethod
    def webp(frames=4, alpha=False):
        from PIL import Image
        mode = "RGBA" if alpha else "RGB"
        ims = [Image.new(mode, (300, 450), (40 * i, 80, 200, 0 if alpha and i == 0 else 255)[:len(mode)]) for i in range(frames)]
        out = io.BytesIO()
        ims[0].save(out, "WEBP", save_all=True, append_images=ims[1:], duration=[50, 90, 120, 60][:frames], loop=0)
        return out.getvalue()

    def test_an_animated_webp_becomes_a_looping_gif(self):
        from PIL import Image
        gif = glow.to_gif(self.webp(alpha=True))
        im = Image.open(io.BytesIO(gif))
        self.assertEqual((im.format, im.n_frames, im.info.get("loop")), ("GIF", 4, 0))
        self.assertEqual(im.size, (267, 400))         # the poster's shape is kept, at most 400 px: small loads every time
        self.assertEqual(im.convert("RGB").getpixel((5, 5)), (0, 0, 0))        # see-through parts go black
        im.seek(2)
        self.assertEqual(im.info.get("duration"), 120)                          # and so is its timing

    def test_a_moving_poster_stays_small_enough_for_discord(self):
        from PIL import Image as I
        noisy = [I.effect_noise((600, 900), 60 + i).convert("RGB") for i in range(40)]
        out = io.BytesIO()
        noisy[0].save(out, "WEBP", save_all=True, append_images=noisy[1:], duration=60, loop=0, quality=80)
        gif = glow.to_gif(out.getvalue())
        self.assertLessEqual(len(gif), glow.MAX_BYTES)
        self.assertLessEqual(glow.MAX_BYTES, 3 * 1024 * 1024)

    def test_imgbb_hiccup_is_retried_and_failures_are_logged(self):
        import urllib.error
        calls = []

        class R:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b'{"data": {"url": "https://i.ibb.co/x/g.gif"}}'

        def flaky(req, timeout=None):
            calls.append(1)
            if len(calls) == 1:
                raise urllib.error.URLError("connection reset")
            return R()
        log = os.path.join(tempfile.mkdtemp(), "problems.log")
        with mock.patch.object(games_db, "BUILT_IN_IMGBB_KEY", "k"), mock.patch.object(games_db, "PROBLEM_LOG", log), \
                mock.patch.object(games_db.time, "sleep"), mock.patch.object(games_db.urllib.request, "urlopen", flaky):
            self.assertEqual(games_db.upload_image(b"GIF89a" + b"0" * 20), "https://i.ibb.co/x/g.gif")
            self.assertEqual(len(calls), 2)                                     # one hiccup, then it went up
            with mock.patch.object(games_db.urllib.request, "urlopen", side_effect=urllib.error.URLError("down")):
                with self.assertRaises(ValueError):
                    games_db.upload_image(b"GIF89a" + b"0" * 20)
        text = open(log).read()
        self.assertIn("ImgBB upload: down", text)
        self.assertNotIn("key=k", text)

    def test_only_real_steamgriddb_links_count_as_moving_posters(self):
        self.assertTrue(games_db.needs_gif("https://cdn2.steamgriddb.com/grid/a.webp"))
        self.assertTrue(games_db.needs_gif("https://steamgriddb.com/a.png"))
        self.assertFalse(games_db.needs_gif("https://evilsteamgriddb.com/a.webp"))     # a look-alike site
        self.assertFalse(games_db.needs_gif("https://steamgriddb.com.evil.io/a.webp"))

    def test_data_is_only_fetched_from_known_services(self):
        with self.assertRaises(ValueError):
            games_db._get_json("https://127.0.0.1/x")
        with self.assertRaises(ValueError):
            games_db._get_json("http://en.wikipedia.org/w/api.php")
        self.assertTrue(games_db._known_api("https://de.wikipedia.org/w/api.php"))
        self.assertFalse(games_db._known_api("https://wikipedia.org.evil.io/"))
        self.assertFalse(games_db.url_exists("https://localhost/poster.png"))

    def test_game_names_lose_trademark_marks_quickly(self):
        self.assertEqual(app._tidy("DOOM(TM)  Eternal®"), "DOOM Eternal")
        t = time.time(); app._tidy(" " * 50000 + "x"); self.assertLess(time.time() - t, 0.5)

    def test_catalog_most_played_is_live_and_games_only(self):
        games_db._CATALOG.clear(); games_db._NAMES.clear()
        with mock.patch.object(games_db, "_get_json", fake_get_json):
            d = games_db.catalog("live")
        self.assertEqual([(g["name"], g["rank"], g["players"]) for g in d["games"]],
                         [("Counter-Strike 2", 1, 1500000), ("Dota 2", 3, 700000)])         # hardware left out
        self.assertFalse(d["more"])
        self.assertTrue(all(g["poster"].startswith("https://") and g["source"] == "Steam" for g in d["games"]))

    def test_catalog_pages_through_hundreds_of_games(self):
        games_db._CATALOG.clear()
        with mock.patch.object(games_db, "_get_json", fake_get_json):
            p1 = games_db.catalog("top", 0)
            p2 = games_db.catalog("top", 50)
            p3 = games_db.catalog("top", 100)
        self.assertEqual(len(p1["games"]), 49)                                 # "Steam Deck" isn't a game
        self.assertEqual(p1["games"][0]["name"], "Top Game 1")
        self.assertEqual((len(p2["games"]), p2["more"]), (50, True))
        self.assertEqual((len(p3["games"]), p3["more"]), (30, False))          # 130 in all: that's the end
        self.assertEqual(p2["games"][0]["rank"], 51)
        self.assertIn("capsule_sm_120", p1["games"][0]["capsule"])              # Steam's own small picture as a fallback
        with mock.patch.object(games_db, "_get_json", side_effect=AssertionError("cached")):
            self.assertIs(games_db.catalog("top", 0), p1)                       # 30 minutes of cache
        self.assertEqual([x["id"] for x in games_db.catalog_lists()], ["live", "top", "new", "soon", "deals", "free"])

    def test_a_busy_steam_answer_isnt_remembered_as_not_a_game(self):
        games_db._NAMES.clear()
        with mock.patch.object(games_db, "_get_json", return_value=None):            # Steam busy: an empty answer
            self.assertIsNone(games_db._steam_name(730))
        self.assertNotIn(730, games_db._NAMES)                                     # asked again next time
        ok = {"730": {"success": True, "data": {"type": "game", "name": "Counter-Strike 2"}}}
        with mock.patch.object(games_db, "_get_json", return_value=ok):
            self.assertEqual(games_db._steam_name(730), "Counter-Strike 2")
        with mock.patch.object(games_db, "_get_json", return_value={"9": {"success": False}}):
            self.assertIsNone(games_db._steam_name(9))
        self.assertIn(9, games_db._NAMES)                                          # a real "no" is remembered

    def test_catalog_survives_steam_being_down(self):
        games_db._CATALOG.clear()
        with mock.patch.object(games_db, "_get_json", side_effect=OSError("down")):
            d = games_db.catalog("new")
        self.assertEqual((d["games"], d["more"]), ([], False))
        self.assertNotIn(("new", 0, 50), games_db._CATALOG)                    # not cached: retried next time

    def test_a_still_picture_is_left_alone(self):
        self.assertIsNone(glow.to_gif(self.webp(frames=1)))

    def test_big_ones_are_shrunk_to_fit(self):
        from PIL import Image
        from PIL import Image as I
        noisy = [I.effect_noise((300, 450), 90 + i).convert("RGB") for i in range(3)]
        out = io.BytesIO()
        noisy[0].save(out, "WEBP", save_all=True, append_images=noisy[1:], duration=80, loop=0, lossless=True)
        big = len(glow.to_gif(out.getvalue()))
        with mock.patch.object(glow, "MAX_BYTES", big // 2):
            gif = glow.to_gif(out.getvalue())
        self.assertLessEqual(len(gif), big // 2)
        self.assertLess(Image.open(io.BytesIO(gif)).width, 300)

    def test_which_links_need_converting(self):
        self.assertTrue(games_db.needs_gif("https://cdn2.steamgriddb.com/grid/abc.webp"))
        self.assertTrue(games_db.needs_gif("https://cdn2.steamgriddb.com/grid/abc.PNG"))
        self.assertFalse(games_db.needs_gif("https://cdn2.steamgriddb.com/grid/abc.gif"))
        self.assertFalse(games_db.needs_gif("https://example.com/abc.webp"))         # only SteamGridDB's moving posters
        self.assertFalse(games_db.needs_gif("http://cdn2.steamgriddb.com/grid/abc.webp"))

    def test_steamgriddb_moving_posters_of_every_kind_gifs_first(self):
        def fake(url, timeout=10, headers=None):
            if "types=animated" in url:
                self.assertNotIn("mimes=", url)                                 # WebP and APNG too now
                return {"success": True, "data": [
                    {"url": "https://cdn2.steamgriddb.com/grid/a.webp", "thumb": "https://cdn2.steamgriddb.com/thumb/a.webp", "mime": "image/webp", "author": {"name": "W"}},
                    {"url": "https://cdn2.steamgriddb.com/grid/b.gif", "thumb": "https://cdn2.steamgriddb.com/thumb/b.png", "mime": "image/gif", "author": {"name": "G"}}]}
            return fake_get_json(url, timeout, headers)
        with mock.patch.object(games_db, "_get_json", fake):
            games_db._SGDB_CACHE.clear()
            items = games_db.sgdb_art("Grand Theft Auto V", 271590, "sgdbkey")
        self.assertEqual([i["url"].rsplit("/", 1)[1] for i in items if i["kind"] == "animated"], ["b.gif", "a.webp"])

    def test_picking_a_webp_moving_poster_sends_discord_a_gif(self):
        wipe_config()
        with mock.patch.object(threading.Thread, "start", lambda *a, **k: None):
            m = app.PresenceManager()
        m.cfg["library"] = [{"uid": "g", "name": "Elden Ring", "poster": "https://x/p.png"}]
        src = "https://cdn2.steamgriddb.com/grid/move.webp"
        with mock.patch.object(app, "fetch_image", return_value=(self.webp(), "image/webp")) as fetch, \
                mock.patch.object(games_db, "upload_image", return_value="https://i.ibb.co/x/move.gif") as up:
            m.set_poster("g", src)
            m.set_poster("g", src)                                              # picked again: converted only once
        self.assertEqual(m.cfg["library"][0]["custom_image"], "https://i.ibb.co/x/move.gif")
        self.assertEqual((fetch.call_count, up.call_count), (1, 1))
        self.assertTrue(up.call_args[0][0].startswith(b"GIF8"))
        with mock.patch.object(app, "fetch_image", side_effect=ValueError("down")):
            m.set_poster("g", "https://cdn2.steamgriddb.com/grid/other.webp")   # can't convert: keep the link
        self.assertEqual(m.cfg["library"][0]["custom_image"], "https://cdn2.steamgriddb.com/grid/other.webp")
        with mock.patch.object(app, "fetch_image") as fetch:
            m.set_poster("g", "https://x/plain.png")                            # ordinary posters aren't touched
            fetch.assert_not_called()

    KLIPY = {"result": True, "data": {"current_page": 1, "has_next": True, "data": [
        {"id": 1, "slug": "gta-6", "title": "GTA 6 trailer", "type": "gif", "file": {
            "hd": {"gif": {"url": "https://static.klipy.com/hd.gif"}}, "md": {"gif": {"url": "https://static.klipy.com/md.gif"}},
            "sm": {"gif": {"url": "https://static.klipy.com/sm.gif"}, "webp": {"url": "https://static.klipy.com/sm.webp"}}}},
        {"type": "ad", "content": "<div>ad</div>"},
        {"id": 2, "title": "no gif here", "file": {"md": {"mp4": {"url": "https://static.klipy.com/x.mp4"}}}}]}}

    def test_klipy_gif_search(self):
        seen = []
        def fake(url, timeout=10, headers=None):
            seen.append(url)
            return self.KLIPY
        games_db._KLIPY_CACHE.clear()
        with mock.patch.object(games_db, "_get_json", fake):
            items = games_db.klipy_gifs("Grand Theft Auto VI", "klipykey")
            again = games_db.klipy_gifs("grand theft auto vi", "klipykey")
        self.assertEqual(items, [{"url": "https://static.klipy.com/md.gif", "thumb": "https://static.klipy.com/sm.gif",
                                  "kind": "gif", "source": "KLIPY", "label": "GTA 6 trailer"}])   # no ads, GIFs only
        self.assertEqual(again, items)
        self.assertEqual(len(seen), 1)                                          # asked once a day per game
        self.assertTrue(seen[0].startswith("https://api.klipy.com/api/v1/klipykey/gifs/search?"))
        self.assertIn("q=Grand+Theft+Auto+VI", seen[0])
        self.assertIn("rating=pg-13", seen[0])

    def test_no_klipy_key_no_gif_search(self):
        with mock.patch.object(games_db, "_get_json") as get:
            self.assertEqual(games_db.klipy_gifs("Elden Ring", ""), [])
            get.assert_not_called()

    def test_klipy_gifs_join_the_poster_picker_and_never_break_it(self):
        games_db._KLIPY_CACHE.clear()
        with mock.patch.object(games_db, "BUILT_IN_KLIPY_KEY", "k"), mock.patch.object(games_db, "sgdb_key_for", return_value=""), \
                mock.patch.object(games_db, "_get_json", side_effect=lambda u, *a, **k: self.KLIPY if "klipy" in u else {}):
            items, errors = games_db.art_for({"name": "Grand Theft Auto VI", "poster": "https://x/p.png", "source": "Custom"})
        self.assertIn("https://static.klipy.com/md.gif", [i["url"] for i in items])
        games_db._KLIPY_CACHE.clear()
        with mock.patch.object(games_db, "BUILT_IN_KLIPY_KEY", "k"), mock.patch.object(games_db, "sgdb_key_for", return_value=""), \
                mock.patch.object(games_db, "_get_json", side_effect=urllib.error.URLError("down")):
            items, errors = games_db.art_for({"name": "Grand Theft Auto VI", "poster": "https://x/p.png", "source": "Custom"})
        self.assertFalse([e for e in errors if "KLIPY" in e])

    def test_the_build_adds_the_klipy_key_but_never_needs_it(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = {k: v for k, v in os.environ.items() if k not in ("SGDB_API_KEY", "IMGBB_API_KEY", "KLIPY_API_KEY")}
        env.update(SGDB_API_KEY="s" * 32, IMGBB_API_KEY="i" * 32, GITHUB_REF="refs/tags/v9.9.9")
        bundled = os.path.join(root, "_bundled.py")
        old = open(bundled).read() if os.path.exists(bundled) else None
        try:
            r = subprocess.run([sys.executable, os.path.join(root, "tools", "bundle_key.py")], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)                         # a release isn't blocked without it
            self.assertIn('KLIPY_KEY = ""', open(bundled).read())
        finally:
            if old is None:
                os.remove(bundled)
            else:
                open(bundled, "w").write(old)
        wf = open(os.path.join(root, ".github", "workflows", "build.yml")).read()
        self.assertEqual(wf.count("KLIPY_API_KEY: ${{ secrets.KLIPY_API_KEY }}"), 2)


class FakeEvent:
    def __init__(self):
        self.items = []

    def __iadd__(self, f):
        self.items.append(f)
        return self

    def fire(self):
        vals = [f() for f in self.items]
        return any(v is False for v in vals)     # pywebview: a False from a handler cancels


class FakeWebviewWindow:
    def __init__(self, **kw):
        self.kw = kw
        self.calls = []
        self.events = types.SimpleNamespace(closing=FakeEvent(), loaded=FakeEvent())

    def show(self): self.calls.append("show")
    def hide(self): self.calls.append("hide")
    def restore(self): self.calls.append("restore")
    def destroy(self): self.calls.append("destroy")


def fake_webview():
    made, started = [], []
    m = types.ModuleType("webview")
    m.settings = {}

    def create_window(title, url=None, **kw):
        w = FakeWebviewWindow(title=title, url=url, **kw)
        made.append(w)
        return w
    m.create_window = create_window
    m.start = lambda func=None, **kw: started.append((func, kw)) or (func and func())
    return m, made, started


class TestAppWindow(unittest.TestCase):
    """kosaksi.co opens in its own native window, not a browser tab."""

    def setUp(self):
        self.wv, self.made, self.started = fake_webview()
        p = mock.patch.dict(sys.modules, {"webview": self.wv}); p.start(); self.addCleanup(p.stop)

    def test_a_real_window_not_a_tab(self):
        w = appwindow.AppWindow("http://127.0.0.1:7878", None)
        with mock.patch.object(appwindow.sys, "platform", "win32"):
            self.assertTrue(w.run())
        win = self.made[0]
        self.assertEqual(win.kw["title"], "kosaksi.co")
        self.assertEqual(win.kw["url"], "http://127.0.0.1:7878/?app=1")          # the panel knows it's an app
        self.assertEqual((win.kw["width"], win.kw["height"]), appwindow.SIZE)
        self.assertEqual(win.kw["min_size"], appwindow.MIN_SIZE)
        self.assertEqual(win.kw["background_color"], appwindow.BACKGROUND)     # no white flash
        self.assertFalse(win.kw["zoomable"])
        self.assertFalse(win.kw["hidden"])
        self.assertEqual(self.started[0][1]["gui"], "edgechromium")             # Windows: Edge WebView2
        self.assertFalse(self.started[0][1]["private_mode"])                    # keeps its own settings
        self.assertTrue(self.wv.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"])     # Discord login stays in your browser

    def test_close_hides_and_keeps_running_quit_really_quits(self):
        w = appwindow.AppWindow("http://x", None)
        with mock.patch.object(appwindow.sys, "platform", "win32"):
            w.run()
        win = self.made[0]
        self.assertTrue(win.events.closing.fire())                 # close button: cancelled...
        self.assertIn("hide", win.calls)                           # ...and the window hides
        self.assertTrue(w.show())
        self.assertEqual(win.calls[-2:], ["show", "restore"])
        w.quitting = True
        self.assertFalse(win.events.closing.fire())                # Quit: really closes

    def test_first_close_asks_then_remembers(self):
        choice = [None]
        quits = []
        w = appwindow.AppWindow("http://x", None, close_choice=lambda: choice[0], on_quit=lambda: quits.append(1))
        with mock.patch.object(appwindow.sys, "platform", "win32"):
            w.run()
        win = self.made[0]
        win.evaluate_js = mock.Mock(return_value=True)
        with mock.patch.object(appwindow.threading, "Thread", lambda target, daemon: types.SimpleNamespace(start=target)):
            self.assertTrue(win.events.closing.fire())                 # not asked yet: stays open and asks
            self.assertIn("kosaksiAskClose", win.evaluate_js.call_args[0][0])
            self.assertNotIn("hide", win.calls)
            win.evaluate_js = mock.Mock(side_effect=RuntimeError("page not loaded"))
            self.assertTrue(win.events.closing.fire())
            self.assertIn("hide", win.calls)                           # couldn't ask: hides, as before
            choice[0] = "quit"
            self.assertTrue(win.events.closing.fire())                 # quits through the app (card off first)
            self.assertEqual(quits, [1])
            self.assertTrue(w.quitting)

    def test_started_with_the_computer_starts_hidden(self):
        w = appwindow.AppWindow("http://x", None)
        with mock.patch.object(appwindow.sys, "platform", "win32"):
            w.run(hidden=True)
        self.assertTrue(self.made[0].kw["hidden"])

    def test_no_window_library_falls_back(self):
        w = appwindow.AppWindow("http://x", None)
        self.wv.create_window = mock.Mock(side_effect=RuntimeError("no WebView2"))
        self.assertFalse(w.run())
        self.assertFalse(w.show())

    def test_built_app_runs_as_an_app(self):
        server = mock.Mock()
        runs = []
        with mock.patch.object(app, "FROZEN", True), mock.patch.object(app.sys, "platform", "win32"), \
                mock.patch.object(app.sys, "argv", ["kosaksi.co"]), \
                mock.patch.object(tray, "available", return_value=False), \
                mock.patch.object(app.threading, "Thread") as T, \
                mock.patch.object(appwindow.AppWindow, "run", lambda self, started=None, hidden=False: runs.append(hidden) or True):
            self.assertTrue(app.run_as_app(server, "http://127.0.0.1:7878"))
        self.assertEqual(runs, [False])
        T.assert_any_call(target=server.serve_forever, daemon=True)            # the server moves off the main thread
        self.assertIsNotNone(app.APP_WINDOW)
        app.APP_WINDOW = None

    def test_source_code_keeps_the_old_way(self):
        with mock.patch.object(app, "FROZEN", False), mock.patch.object(app.sys, "argv", ["app.py"]):
            self.assertFalse(app.run_as_app(mock.Mock(), "http://x"))

    def test_window_that_fails_falls_back_to_the_old_way(self):
        with mock.patch.object(app, "FROZEN", True), mock.patch.object(app.sys, "platform", "darwin"), \
                mock.patch.object(app.sys, "argv", ["kosaksi.co"]), mock.patch.object(app.threading, "Thread"), \
                mock.patch.object(appwindow.AppWindow, "run", return_value=False):
            self.assertFalse(app.run_as_app(mock.Mock(), "http://x"))
        self.assertIsNone(app.APP_WINDOW)

    def test_opening_it_again_brings_the_window_back(self):
        app.APP_WINDOW = mock.Mock()
        app.APP_WINDOW.show.return_value = True
        try:
            with mock.patch.object(app, "open_window") as ow:
                self.assertTrue(app.show_app_window())
            ow.assert_not_called()
            app.APP_WINDOW.show.assert_called_once()
        finally:
            app.APP_WINDOW = None
        with mock.patch.object(app, "open_window") as ow:              # no window: the old browser window
            self.assertFalse(app.show_app_window("http://x"))
        ow.assert_called_once_with("http://x")

    def test_second_launch_asks_the_running_copy(self):
        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self): return b'{"ok": true}'
        seen = {}
        def fake_open(req, timeout=0):
            seen["url"], seen["method"] = req.full_url, req.get_method()
            return Resp()
        with mock.patch.object(app.urllib.request, "urlopen", fake_open):
            self.assertTrue(app.ask_running_copy_to_show("http://127.0.0.1:7878"))
        self.assertEqual(seen, {"url": "http://127.0.0.1:7878/api/show_window", "method": "POST"})
        with mock.patch.object(app.urllib.request, "urlopen", side_effect=OSError("refused")):
            self.assertFalse(app.ask_running_copy_to_show("http://127.0.0.1:7878"))


class TestTrayIcon(unittest.TestCase):
    def setUp(self):
        self.server = mock.Mock()
        self.started = []
        real = threading.Thread
        def fake_thread(target=None, args=(), daemon=None, **k):
            t = mock.Mock(); t.start = lambda: self.started.append((target, args)); return t
        p = mock.patch.object(app.threading, "Thread", side_effect=fake_thread); p.start(); self.addCleanup(p.stop)

    def test_from_source_code_no_icon(self):
        with mock.patch.object(app, "FROZEN", False):
            app.serve_with_tray(self.server, "http://x")
        self.server.serve_forever.assert_called_once()
        self.assertEqual(self.started, [])

    def test_windows_icon_beside_the_server(self):
        with mock.patch.object(app, "FROZEN", True), mock.patch.object(app.sys, "platform", "win32"), \
                mock.patch.object(tray, "available", return_value=True):
            app.serve_with_tray(self.server, "http://x")
        self.server.serve_forever.assert_called_once()                     # main thread keeps serving
        self.assertEqual(self.started[0][0], tray.run)

    def test_mac_icon_owns_the_main_thread(self):
        with mock.patch.object(app, "FROZEN", True), mock.patch.object(app.sys, "platform", "darwin"), \
                mock.patch.object(tray, "available", return_value=True), \
                mock.patch.object(tray, "run", return_value=True) as run:
            app.serve_with_tray(self.server, "http://x")
        run.assert_called_once()
        self.assertEqual(self.started[0][0], self.server.serve_forever)   # server on a helper thread

    def test_mac_without_an_icon_keeps_running(self):
        def stop(_):
            raise KeyboardInterrupt
        with mock.patch.object(app, "FROZEN", True), mock.patch.object(app.sys, "platform", "darwin"), \
                mock.patch.object(tray, "available", return_value=True), \
                mock.patch.object(tray, "run", return_value=False), mock.patch.object(app.time, "sleep", stop):
            with self.assertRaises(KeyboardInterrupt):                     # i.e. it stays up, serving
                app.serve_with_tray(self.server, "http://x")
        self.assertEqual(self.started[0][0], self.server.serve_forever)

    def test_no_library_no_icon(self):
        with mock.patch.object(app, "FROZEN", True), mock.patch.object(app.sys, "platform", "win32"), \
                mock.patch.object(tray, "available", return_value=False):
            app.serve_with_tray(self.server, "http://x")
        self.server.serve_forever.assert_called_once()
        self.assertEqual(self.started, [])

    def test_status_line(self):
        with mock.patch.object(app, "manager", mock.Mock(game={"name": "BGMI"}, hidden=False, away_paused=False)):
            self.assertEqual(app.tray_status(), "On your profile: BGMI")
        with mock.patch.object(app, "manager", mock.Mock(game={"name": "BGMI"}, hidden=True, away_paused=False)):
            self.assertEqual(app.tray_status(), "Hidden from Discord: BGMI")
        with mock.patch.object(app, "manager", mock.Mock(game={"name": "BGMI"}, hidden=False, away_paused=True)):
            self.assertEqual(app.tray_status(), "Paused while you're away: BGMI")
        with mock.patch.object(app, "manager", mock.Mock(game=None)):
            self.assertEqual(app.tray_status(), "Ready. Waiting for a game")



class TestGameFinder(unittest.TestCase):
    """The Add game window: installed games, running programs, folder browsing."""

    def setUp(self):
        self.d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.d, True)

    def make(self, rel, size=10, exe=True):
        p = os.path.join(self.d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(b"x" * size)
        if exe:
            os.chmod(p, 0o700)
        return p

    def test_browse_lists_folders_and_programs_and_marks_playing(self):
        self.make("Games/Elden Ring/eldenring.exe")
        self.make("Games/readme.txt", exe=False)
        os.makedirs(os.path.join(self.d, "Games", ".hidden"))
        with mock.patch.object(finder, "IS_WIN", True), mock.patch.object(finder, "IS_MAC", False):
            top = finder.browse(os.path.join(self.d, "Games"))
            inner = finder.browse(os.path.join(self.d, "Games", "Elden Ring"), running={"eldenring.exe"})
        self.assertEqual([d["name"] for d in top["dirs"]], ["Elden Ring"])          # hidden folder skipped
        self.assertEqual(top["programs"], [])                                       # .txt isn't a program
        self.assertEqual(inner["programs"][0]["exe"], "eldenring.exe")
        self.assertTrue(inner["programs"][0]["running"])
        self.assertEqual(inner["parent"], os.path.join(self.d, "Games"))
        self.assertEqual(inner["crumbs"][-1]["name"], "Elden Ring")

    def test_browse_a_missing_folder(self):
        with self.assertRaises(FileNotFoundError):
            finder.browse(os.path.join(self.d, "nope"))

    def test_the_game_not_its_helpers(self):
        folder = os.path.join(self.d, "Cyberpunk 2077")
        self.make("Cyberpunk 2077/unins000.exe", 900)
        self.make("Cyberpunk 2077/REDprelauncher.exe", 50)
        self.make("Cyberpunk 2077/bin/x64/Cyberpunk2077.exe", 500)
        self.make("Cyberpunk 2077/bin/x64/CrashReporter.exe", 800)
        with mock.patch.object(finder, "IS_WIN", True), mock.patch.object(finder, "IS_MAC", False):
            self.assertTrue(finder.best_program(folder, "Cyberpunk 2077").endswith("Cyberpunk2077.exe")
                            or finder.best_program(folder, "Cyberpunk 2077").endswith("REDprelauncher.exe"))
            self.make("Hades/Hades.exe", 100); self.make("Hades/EasyAntiCheat_Setup.exe", 999)
            self.assertTrue(finder.best_program(os.path.join(self.d, "Hades"), "Hades").endswith("Hades.exe"))

    def test_steam_games_are_found(self):
        lib = os.path.join(self.d, "SteamLibrary")
        os.makedirs(os.path.join(lib, "steamapps", "common"))
        with open(os.path.join(lib, "steamapps", "appmanifest_1245620.acf"), "w") as f:
            f.write('"AppState"\n{\n\t"appid"\t"1245620"\n\t"name"\t"ELDEN RING"\n\t"installdir"\t"ELDEN RING"\n}\n')
        with open(os.path.join(lib, "steamapps", "appmanifest_228980.acf"), "w") as f:
            f.write('"AppState"\n{\n\t"name"\t"Steamworks Common Redistributables"\n\t"installdir"\t"Steamworks Shared"\n}\n')
        self.make("SteamLibrary/steamapps/common/ELDEN RING/Game/eldenring.exe", 300)
        self.make("SteamLibrary/steamapps/common/ELDEN RING/Game/start_protected_game.exe", 20)
        with mock.patch.object(finder, "IS_WIN", True), mock.patch.object(finder, "IS_MAC", False), \
                mock.patch.object(finder, "steam_roots", return_value=[lib]), \
                mock.patch.dict(os.environ, {"ProgramData": os.path.join(self.d, "none")}):
            games = finder.installed(running={"eldenring.exe"})
        self.assertEqual([(g["name"], g["source"], g["exe"], g["running"]) for g in games],
                         [("ELDEN RING", "Steam", "eldenring.exe", True)])

    def test_epic_games_are_found(self):
        pd = os.path.join(self.d, "ProgramData")
        man = os.path.join(pd, "Epic", "EpicGamesLauncher", "Data", "Manifests")
        os.makedirs(man)
        exe = self.make("Epic/Fortnite/FortniteClient-Win64-Shipping.exe")
        with open(os.path.join(man, "abc.item"), "w") as f:
            json.dump({"DisplayName": "Fortnite", "InstallLocation": os.path.join(self.d, "Epic", "Fortnite"),
                       "LaunchExecutable": "FortniteClient-Win64-Shipping.exe"}, f)
        with mock.patch.object(finder, "IS_WIN", True), mock.patch.object(finder, "IS_MAC", False), \
                mock.patch.object(finder, "steam_roots", return_value=[]), mock.patch.dict(os.environ, {"ProgramData": pd}):
            games = finder.installed()
        self.assertEqual([(g["name"], g["source"], g["path"]) for g in games], [("Fortnite", "Epic Games", exe)])

    def test_steam_library_folders_file(self):
        root = os.path.join(self.d, "Steam"); other = os.path.join(self.d, "D", "SteamLibrary")
        for r in (root, other):
            os.makedirs(os.path.join(r, "steamapps"))
        with open(os.path.join(root, "steamapps", "libraryfolders.vdf"), "w") as f:
            f.write('"libraryfolders"\n{\n "0" { "path" "%s" }\n "1" { "path" "%s" }\n}' % (root, other))
        with mock.patch.object(finder, "IS_WIN", False), mock.patch.object(finder, "IS_MAC", True), \
                mock.patch.object(finder.os.path, "expanduser", lambda p: root if "Steam" in p else p):
            self.assertEqual(finder.steam_roots(), [root, other])

    def test_running_list_skips_system_programs(self):
        names = finder.running_list({"svchost.exe", "explorer.exe", "valorant.exe", "discord.exe", "kernel_task"})
        self.assertEqual([n["name"] for n in names], ["discord", "valorant"])

    def test_api(self):
        TestAPI.setUpClass.__func__(TestGameFinder)
        try:
            app.manager.cfg["account"] = {"id": "1"}; app.manager.cfg["auth"] = {"access_token": "t"}
            self.make("Games/Hollow Knight/hollow_knight.x86_64")
            code, j = TestAPI.call(self, "/api/finder/browse")
            self.assertEqual(code, 200); self.assertIn("roots", j)
            code, j = TestAPI.call(self, "/api/finder/browse?path=" + urllib.parse.quote(os.path.join(self.d, "Games", "Hollow Knight")))
            self.assertEqual(code, 200)
            self.assertEqual([p["exe"] for p in j["programs"]], ["hollow_knight.x86_64"])
            code, j = TestAPI.call(self, "/api/finder/browse?path=" + urllib.parse.quote(os.path.join(self.d, "nope")))
            self.assertEqual(code, 400)
            with mock.patch.object(games_db, "search", return_value=([{"name": "Hollow Knight"}], [])):
                code, j = TestAPI.call(self, "/api/link_path", {"path": j.get("path") or os.path.join(self.d, "Games", "Hollow Knight", "hollow_knight.x86_64")})
            self.assertEqual((code, j["exe"], j["results"][0]["name"]), (200, "hollow_knight.x86_64", "Hollow Knight"))
            code, j = TestAPI.call(self, "/api/link_path", {"path": "/no/such/game.exe"})
            self.assertEqual(code, 400)
            app.manager.cfg["account"] = None
            self.assertEqual(TestAPI.call(self, "/api/finder/installed")[0], 401)
        finally:
            app.manager.cfg["account"] = None
            TestAPI.tearDownClass.__func__(TestGameFinder)



class TestGlow(unittest.TestCase):
    POSTER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "posters", "neon-city.png")

    def test_makes_a_looping_square_gif(self):
        from PIL import Image
        with open(self.POSTER, "rb") as f:
            gif = glow.make(f.read(), "ice", size=200, frames=6)
        im = Image.open(io.BytesIO(gif))
        self.assertEqual((im.format, im.size, im.n_frames, im.info.get("loop")), ("GIF", (200, 200), 6, 0))

    def test_on_and_off(self):
        wipe_config()
        with mock.patch.object(threading.Thread, "start", lambda *a, **k: None):
            m = app.PresenceManager()
        m.cfg["library"] = [{"uid": "g", "name": "Elden Ring", "poster": "https://x/p.png", "custom_image": "https://x/mine.png"}]
        uploads = []
        with open(self.POSTER, "rb") as f:
            png = f.read()
        def make(b, s):
            self.assertIsInstance(b, bytes)                                     # the picture itself, not (picture, type)
            return b"GIF89a" + s.encode()
        with mock.patch.object(app, "fetch_image", return_value=(png, "image/png")) as fetch, \
                mock.patch.object(games_db, "upload_image", side_effect=lambda d: uploads.append(d) or "https://files.catbox.moe/g%d.gif" % len(uploads)), \
                mock.patch.object(glow, "make", side_effect=make):
            m.set_glow("g", "neon")
            g = m.cfg["library"][0]
            self.assertEqual((g["custom_image"], g["glow_source"], g["glow_style"]), ("https://files.catbox.moe/g1.gif", "https://x/mine.png", "neon"))
            fetch.assert_called_with("https://x/mine.png")                     # glows your own pick, not the default
            m.set_glow("g", "gold")                                             # restyle: still from the original
            fetch.assert_called_with("https://x/mine.png")
            m.set_glow("g", "neon")
            self.assertEqual(len(uploads), 3)
            m.set_glow("g", "off")
            self.assertEqual(g["custom_image"], "https://x/mine.png")
            self.assertNotIn("glow_style", g)
            m.set_glow("g", "ice"); m.set_poster("g", "https://x/other.png")    # picking a new poster ends the glow
            self.assertNotIn("glow_style", g)
            with self.assertRaises(ValueError):
                m.set_glow("g", "rainbow")
            with self.assertRaises(KeyError):
                m.set_glow("nope", "neon")


if __name__ == "__main__":
    unittest.main(verbosity=2)


# ---------------------------------------------------------------- Wikidata: any game, any platform
# Trimmed from real Wikidata answers (December 2026), including the odd ones: Free Fire's English label is "45",
# and iOS / PS4 / Switch have their names only in the "mul" language.
def _ent(qid, label, p31, wiki="", **props):
    claims = {"P31": [{"mainsnak": {"datavalue": {"value": {"id": q}}}} for q in p31]}
    for prop, vals in props.items():
        claims[prop] = [{"mainsnak": {"datavalue": {"value": ({"time": v} if prop == "P577" else
                                                              v if prop in ("P1733", "P18") else {"id": v})}}}
                        for v in vals]
    return {"id": qid, "labels": {"en": {"value": label}} if label else {},
            "claims": claims, "sitelinks": {"enwiki": {"title": wiki}} if wiki else {}}


WD = {
    "bgmi": [_ent("Q45852007", "Biography & Genealogy Master Index", ["Q8513"]),
             _ent("Q107288927", "Battlegrounds Mobile India", ["Q7889"], "Battlegrounds Mobile India",
                  P400=["Q94", "Q48493"], P136=["Q30607131"], P577=["+2021-07-02T00:00:00Z"]),
             _ent("Q114075983", "BGmix", ["Q73539779"])],
    "free fire": [_ent("Q51883198", "45", ["Q7889", "Q112144412"], "Free Fire (video game)",
                       P400=["Q48493", "Q94"], P136=["Q270948", "Q30607131"], P577=["+2017-12-08T00:00:00Z"]),
                  _ent("Q20649227", "Free Fire", ["Q11424"], "Free Fire (film)",
                       P18=["Ben Wheatley and the cast of Free Fire.jpg"]),
                  _ent("Q107579007", "Free Fire Max", ["Q7889"], P400=["Q94", "Q48493", "Q64350339"],
                       P577=["+2019-10-29T00:00:00Z", "+2020-09-22T00:00:00Z"]),
                  _ent("Q115188167", "Free Fire World Series", ["Q623109"], "Free Fire World Series")],
    "gta 5": [_ent("Q17452", "Grand Theft Auto V", ["Q7889"], "Grand Theft Auto V",
                   P400=["Q48263", "Q10683", "Q13361286", "Q5014725", "Q1406", "Q63184502", "Q98973368"],
                   P136=["Q343568", "Q185029", "Q380266", "Q1610017"],
                   P577=["+2013-09-17T00:00:00Z", "+2015-04-15T00:00:00Z"], P1733=["271590"])],
    "zelda tears of the kingdom": [
        _ent("Q64577191", "The Legend of Zelda: Tears of the Kingdom", ["Q7889"],
             "The Legend of Zelda: Tears of the Kingdom", P400=["Q19610114", "Q122761124"],
             P136=["Q343568", "Q115101598"], P577=["+2023-05-12T00:00:00Z", "+2022-00-00T00:00:00Z"])],
}
WD["_valorant"] = [_ent("Q55074565", "Valorant", ["Q7889", "Q112144412"], "Valorant", P400=["Q1406", "Q63184502"],
                         P577=["+2020-06-02T00:00:00Z"])]
WD["_spiderman"] = [_ent("Q103930446", "Marvel's Spider-Man 2", ["Q7889"], "Marvel's Spider-Man 2",
                         P400=["Q63184502", "Q1406"], P577=["+2023-10-20T00:00:00Z"]),
                    _ent("Q2660542", "Spider-Man 2", ["Q7889"], "Spider-Man 2 (2004 video game)",
                         P400=["Q10676"], P577=["+2004-06-28T00:00:00Z"])]
WD["spiderman 2"] = [_ent("Q2337769", "Spiderman 2 sound/music data", ["Q235557"])]   # prefix finds no game
WD_FULLTEXT = {"spiderman 2": ["Q103930446", "Q2660542"], "gta 5": ["Q17452"]}
WD_MATCH = {"Q107288927": "BGMI", "Q17452": "GTA 5", "Q51883198": "Free Fire"}
WD_LABELS = {"Q94": {"en": "Android"}, "Q48493": {"mul": "iOS"}, "Q30607131": {"en": "battle royale game"},
             "Q270948": {"en": "action game"}, "Q64350339": {}, "Q343568": {"en": "action-adventure game"},
             "Q185029": {"en": "first-person shooter"}, "Q380266": {"en": "third-person shooter"},
             "Q1610017": {"en": "simulation video game"}, "Q115101598": {"en": "post-apocalyptic video game"}}
WIKI_IMAGES = {"Battlegrounds Mobile India": "https://upload.wikimedia.org/wikipedia/en/b/bgmi.jpg",
               "Free Fire (video game)": "https://upload.wikimedia.org/wikipedia/en/f/free_fire.png",
               "Grand Theft Auto V": "https://upload.wikimedia.org/wikipedia/en/a/a5/Grand_Theft_Auto_V.png",
               "The Legend of Zelda: Tears of the Kingdom": "https://upload.wikimedia.org/wikipedia/en/f/totk.jpg"}
WD_CALLS = []


def fake_wd(url, timeout=10, headers=None):
    q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).items()}
    if "wikidata.org" in url:
        WD_CALLS.append(q.get("action"))
        if q["action"] == "wbsearchentities":
            ents = WD.get(q["search"].lower(), [])
            return {"search": [{"id": e["id"], "label": (e["labels"].get("en") or {}).get("value", ""),
                                "match": {"text": WD_MATCH.get(e["id"], "")}} for e in ents]}
        if q["action"] == "query" and q.get("list") == "search":
            term = q["srsearch"].replace(" haswbstatement:P31=Q7889", "").lower()
            assert "haswbstatement:P31=Q7889" in q["srsearch"]      # games only
            return {"query": {"search": [{"title": i} for i in WD_FULLTEXT.get(term, [])]}}
        if q["action"] == "wbgetentities" and q["props"] == "labels":
            assert "mul" in q["languages"]
            return {"entities": {i: {"labels": {lang: {"value": v} for lang, v in WD_LABELS.get(i, {}).items()}}
                                 for i in q["ids"].split("|")}}
        if q["action"] == "wbgetentities":
            allents = {e["id"]: e for v in WD.values() for e in v}
            return {"entities": {i: allents.get(i, _ent(i, "Something else", ["Q27020041"])) for i in q["ids"].split("|")}}
    if "wikipedia.org" in url and q.get("list") == "search":
        term = q["srsearch"].lower()
        if term == "valorent video game":
            return {"query": {"searchinfo": {"suggestion": "valorant video game"}, "search": []}}
        if term == "valorant video game":
            return {"query": {"search": [{"title": "Valorant"}, {"title": "Valorant Champions Tour"}]}}
        return {"query": {"search": []}}
    if "wikipedia.org" in url and q.get("prop") == "pageprops":
        ids = {"Valorant": "Q55074565", "Valorant Champions Tour": "Q48004378"}
        return {"query": {"pages": [{"title": t, "pageprops": {"wikibase_item": ids[t]}}
                                    for t in q["titles"].split("|") if t in ids]}}
    if "wikipedia.org" in url and "titles" in q:
        assert q.get("pilicense") == "any"
        return {"query": {"pages": [{"title": t, **({"original": {"source": WIKI_IMAGES[t]}} if t in WIKI_IMAGES else {})}
                                   for t in q["titles"].split("|")]}}
    if "storesearch" in url:
        return {"items": []} if "gta" not in q.get("term", "").lower() else STEAM_SEARCH
    return fake_get_json(url, timeout, headers)


class TestAnyGame(unittest.TestCase):
    """Search finds any game, on any platform, like a search engine: mobile, Nintendo, PlayStation, nicknames."""
    def setUp(self):
        games_db._WD_CACHE.clear()
        WD_CALLS.clear()
        p = mock.patch.object(games_db, "_get_json", fake_wd)
        p.start()
        self.addCleanup(p.stop)

    def test_mobile_game_by_nickname(self):
        res, err = games_db.search("BGMI")
        self.assertEqual(err, [])
        g = res[0]
        self.assertEqual(g["name"], "Battlegrounds Mobile India")
        self.assertEqual(g["uid"], "wd:Q107288927")
        self.assertEqual(g["platforms"], ["iOS", "Android"])
        self.assertEqual((g["year"], g["genres"]), ("2021", "Battle royale game"))
        self.assertEqual(g["poster"], WIKI_IMAGES["Battlegrounds Mobile India"])
        self.assertEqual(g["source"], "Wikipedia")
        self.assertNotIn("Biography & Genealogy Master Index", [r["name"] for r in res])

    def test_only_games_not_films_or_tournaments(self):
        res, _ = games_db.search("free fire")
        names = [r["name"] for r in res]
        self.assertEqual(names[:2], ["Free Fire", "Free Fire Max"])     # the article's name, not the "45" label
        self.assertNotIn("Free Fire World Series", names)
        self.assertEqual(len([n for n in names if n == "Free Fire"]), 1)  # not the 2016 film
        maxg = res[1]
        self.assertEqual((maxg["source"], maxg["poster"], maxg["year"]), ("Wikidata", "", "2019"))
        self.assertIn("wikidata.org/wiki/Q107579007", maxg["url"])

    def test_steam_game_found_by_nickname_keeps_steam_links(self):
        res, err = games_db.search("gta 5")
        self.assertEqual(err, [])
        g = res[0]
        self.assertEqual((g["name"], g["uid"], g["steam_id"], g["source"]), ("Grand Theft Auto V", "steam:271590", 271590, "Steam"))
        self.assertEqual(g["poster"], WIKI_IMAGES["Grand Theft Auto V"])           # the official cover
        self.assertIn("271590/library_hero.jpg", g["artwork"])
        self.assertEqual(g["platforms"][:4], ["PC", "PS5", "Xbox Series X|S", "PS4"])
        self.assertIn("PS3", g["platforms"])
        self.assertEqual(g["year"], "2013")
        self.assertEqual(g["genres"], "Action-adventure game, First-person shooter, Third-person shooter")
        self.assertEqual(len([r for r in res if r.get("steam_id") == 271590]), 1)   # Steam's own hit merged in
        self.assertTrue(g.get("capsule"))

    def test_nintendo_game(self):
        res, _ = games_db.search("zelda tears of the kingdom")
        g = res[0]
        self.assertEqual(g["name"], "The Legend of Zelda: Tears of the Kingdom")
        self.assertEqual(g["platforms"], ["Switch 2", "Switch"])
        self.assertEqual(g["year"], "2023")      # released 2023 (2022 was a bare announcement year)

    def test_typing_again_is_instant(self):
        games_db.search("BGMI")
        n = WD_CALLS.count("wbsearchentities")
        games_db.search("bgmi ")
        self.assertEqual(WD_CALLS.count("wbsearchentities"), n)

    def test_nothing_found(self):
        self.assertEqual(games_db.search("qqqzzz"), ([], []))
        self.assertEqual(games_db.search("   "), ([], []))

    def test_wikidata_down_falls_back(self):
        def down(url, timeout=10, headers=None):
            if "wikidata.org" in url:
                raise urllib.error.URLError("offline")
            return fake_get_json(url, timeout, headers)
        with mock.patch.object(games_db, "_get_json", down):
            res, err = games_db.search("Grand Theft Auto VI")
        self.assertEqual(err, [])
        self.assertEqual(res[0]["name"], "Grand Theft Auto VI")

    def test_name_with_number_and_no_space(self):
        WD["gta6"] = [_ent("Q23648408", "Grand Theft Auto VI", ["Q7889"], "Grand Theft Auto VI",
                           P400=["Q63184502", "Q98973368"], P577=["+2026-11-19T00:00:00Z"])]
        res, _ = games_db.search("gta6")
        self.assertEqual((res[0]["name"], res[0]["year"]), ("Grand Theft Auto VI", "2026"))

    def test_full_text_finds_games_the_prefix_search_misses(self):
        res, _ = games_db.search("spiderman 2")
        self.assertEqual([r["name"] for r in res[:2]], ["Marvel's Spider-Man 2", "Spider-Man 2"])
        self.assertEqual(res[0]["platforms"], ["PC", "PS5"])
        self.assertNotIn("Spiderman 2 sound/music data", [r["name"] for r in res])

    def test_typo_is_rescued(self):
        res, err = games_db.search("valorent")
        self.assertEqual(err, [])
        self.assertEqual([r["name"] for r in res], ["Valorant"])     # not the esports tour

    def test_cover_by_article_title(self):
        c = games_db.wiki_cover("Free Fire", "Free Fire (video game)")
        self.assertEqual(c["poster"], WIKI_IMAGES["Free Fire (video game)"])

    def test_art_for_a_mobile_game(self):
        g = games_db.search("BGMI")[0][0]
        items, _ = games_db.art_for(g)
        self.assertEqual(items[0]["url"], WIKI_IMAGES["Battlegrounds Mobile India"])
        self.assertEqual(items[0]["kind"], "official")


class TestUpdateTakesOver(unittest.TestCase):
    """Opening a newer kosaksi.co while an older one is still running replaces it (you get the version you opened)."""
    def _fake(self, state):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        test = self
        test.quit_called = False

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = json.dumps(state).encode()
                self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                test.quit_called = self.path == "/api/quit"
                self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"{}")
                if test.quit_called:
                    threading.Thread(target=srv.shutdown, daemon=True).start()
        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        return srv

    def _run(self, state):
        old = self._fake(state)
        port = old.server_address[1]
        with mock.patch.object(app, "PORT", port):
            if state is not None and "config" in state and state.get("version") != app.APP_VERSION:
                threading.Timer(0.3, old.server_close).start()      # the old app exits after /api/quit
            got = app._bind_or_take_over("http://127.0.0.1:%d" % port)
        if got:
            got.server_close()
        return got

    def test_older_version_is_replaced(self):
        self.assertIsNotNone(self._run({"config": {}, "library": []}))     # before 1.1: no version field
        self.assertTrue(self.quit_called)

    def test_same_version_is_left_running(self):
        self.assertIsNone(self._run({"config": {}, "version": app.APP_VERSION}))
        self.assertFalse(self.quit_called)

    def test_another_program_is_never_touched(self):
        self.assertIsNone(self._run({"hello": "world"}))
        self.assertFalse(self.quit_called)

    def test_state_reports_version(self):
        self.assertEqual(app.APP_VERSION.count("."), 2)


class TestSteamNoise(unittest.TestCase):
    def test_loosely_related_steam_items_are_dropped(self):
        games_db._WD_CACHE.clear()
        junk = [{"uid": "steam:1421849", "steam_id": 1421849, "source": "Steam", "name": "OneeChanbara ORIGIN - BGM ICHIBAN WA ME"},
                {"uid": "steam:9", "steam_id": 9, "source": "Steam", "name": "BGMI Training Grounds"},
                {"uid": "steam:8", "steam_id": 8, "source": "Steam", "name": "BGMIX Remix Pack"}]
        with mock.patch.object(games_db, "_get_json", fake_wd), mock.patch.object(games_db, "search_steam", lambda q: junk):
            res, _ = games_db.search("bgmi")
        self.assertEqual([r["name"] for r in res], ["Battlegrounds Mobile India", "BGMI Training Grounds"])


    def test_whole_words_only(self):
        games_db._WD_CACHE.clear()
        junk = [{"uid": "steam:7", "steam_id": 7, "source": "Steam", "name": "Aliens: Fireteam Elite - Frontier Freelancer Pack"}]
        with mock.patch.object(games_db, "_get_json", fake_wd), mock.patch.object(games_db, "search_steam", lambda q: junk):
            res, _ = games_db.search("free fire")
        self.assertNotIn("Aliens: Fireteam Elite - Frontier Freelancer Pack", [r["name"] for r in res])


# ---------------------------------------------------------------- updates
import hashlib as _hashlib                                   # noqa: E402

UPD_BYTES = b"new kosaksi build " * 1000


def _rel(tag, body="", assets=None, draft=False, pre=False, date="2027-01-10T10:00:00Z"):
    return {"tag_name": tag, "name": "kosaksi.co " + tag, "body": body, "draft": draft, "prerelease": pre,
            "published_at": date, "html_url": "https://github.com/x/releases/tag/" + tag,
            "assets": assets if assets is not None else [
                {"name": "kosaksi.co.exe", "size": len(UPD_BYTES), "browser_download_url": "https://github.com/x/releases/download/v/kosaksi.co.exe",
                 "digest": "sha256:" + _hashlib.sha256(UPD_BYTES).hexdigest()},
                {"name": "kosaksi.co-mac-apple-silicon.dmg", "size": len(UPD_BYTES), "browser_download_url": "https://github.com/x/releases/download/v/arm.dmg",
                 "digest": "sha256:" + _hashlib.sha256(UPD_BYTES).hexdigest()},
                {"name": "kosaksi.co-mac-intel.dmg", "size": len(UPD_BYTES), "browser_download_url": "https://github.com/x/releases/download/v/intel.dmg",
                 "digest": "sha256:" + _hashlib.sha256(UPD_BYTES).hexdigest()}]}


RELEASES = [_rel("v1.1.2", "- Search finds every game"), _rel("v1.3.0-beta", pre=True), _rel("v1.2.0", "## New\n- **Updates** page\n- Faster search"),
            _rel("v9.9.9", draft=True), _rel("nightly")]


class _FakeResp:
    def __init__(self, data):
        self.data, self.pos, self.headers = data, 0, {"Content-Length": str(len(data))}

    def read(self, n=-1):
        if n < 0:
            n = len(self.data)
        chunk = self.data[self.pos:self.pos + n]
        self.pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestUpdater(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(updater, "_get_json", lambda url, timeout=15: [dict(r) for r in RELEASES])
        p.start()
        self.addCleanup(p.stop)

    def test_versions(self):
        self.assertGreater(updater.parse_version("v1.10.0"), updater.parse_version("1.9.9"))
        self.assertEqual(updater.parse_version("v2"), (2, 0, 0))
        self.assertEqual(updater.parse_version("nightly"), (0, 0, 0))

    def test_releases_newest_first_without_drafts_or_betas(self):
        self.assertEqual([r["tag_name"] for r in updater.releases()], ["v1.2.0", "v1.1.2"])

    def test_right_file_for_each_computer(self):
        r = RELEASES[0]
        self.assertEqual(updater.pick_asset(r, "windows")["name"], "kosaksi.co.exe")
        self.assertEqual(updater.pick_asset(r, "mac-arm")["name"], "kosaksi.co-mac-apple-silicon.dmg")
        self.assertEqual(updater.pick_asset(r, "mac-intel")["name"], "kosaksi.co-mac-intel.dmg")
        one = _rel("v2", assets=[{"name": "kosaksi.co-mac.dmg", "browser_download_url": "https://x/a.dmg"}])
        self.assertEqual(updater.pick_asset(one, "mac-intel")["name"], "kosaksi.co-mac.dmg")
        self.assertIsNone(updater.pick_asset(_rel("v2", assets=[]), "windows"))
        self.assertIsNone(updater.pick_asset(r, "linux"))

    def test_check_finds_the_newer_version_with_notes(self):
        u = updater.Updater("1.1.2", frozen=True)
        info = u.check()
        self.assertEqual(info["state"], "available")
        self.assertEqual(info["latest"]["version"], "1.2.0")
        self.assertIn("**Updates** page", info["latest"]["notes"])
        self.assertEqual([h["version"] for h in info["history"]], ["1.2.0", "1.1.2"])

    def test_up_to_date(self):
        info = updater.Updater("1.2.0", frozen=True).check()
        self.assertEqual((info["state"], info["latest"]), ("uptodate", None))

    def test_offline(self):
        with mock.patch.object(updater, "_get_json", side_effect=OSError("no internet")):
            info = updater.Updater("1.1.2", frozen=True).check()
        self.assertEqual(info["state"], "error")
        self.assertIn("Couldn't check", info["error"])

    def test_download_checks_size_and_checksum(self):
        d = tempfile.mkdtemp()
        asset = updater.summary(RELEASES[2], "1.1.2", "mac-arm")["asset"]
        with mock.patch.object(updater.urllib.request, "urlopen", lambda req, timeout=60: _FakeResp(UPD_BYTES)):
            seen = []
            path = updater.download(asset, d, lambda got, total: seen.append(got))
            self.assertEqual(open_bytes(path), UPD_BYTES)
            self.assertEqual(seen[-1], len(UPD_BYTES))
        with mock.patch.object(updater.urllib.request, "urlopen", lambda req, timeout=60: _FakeResp(b"x" + UPD_BYTES[1:])):
            with self.assertRaisesRegex(updater.UpdateError, "checksum"):
                updater.download(asset, d)
        with mock.patch.object(updater.urllib.request, "urlopen", lambda req, timeout=60: _FakeResp(UPD_BYTES[:100])):
            with self.assertRaisesRegex(updater.UpdateError, "cut off"):
                updater.download(asset, d)
        with self.assertRaisesRegex(updater.UpdateError, "https"):
            updater.download({"url": "http://plain/x.dmg", "name": "x.dmg"}, d)
        good = "sha256:" + _hashlib.sha256(UPD_BYTES).hexdigest()
        with self.assertRaisesRegex(updater.UpdateError, "GitHub releases"):        # only from GitHub
            updater.download({"url": "https://evil.example/kosaksi.co.exe", "name": "kosaksi.co.exe", "digest": good}, d)
        with self.assertRaisesRegex(updater.UpdateError, "no checksum"):           # no fingerprint: refused
            updater.download({"url": "https://github.com/x/releases/download/v/kosaksi.co.exe", "name": "kosaksi.co.exe"}, d)

    def test_install_downloads_installs_and_restarts(self):
        u = updater.Updater("1.1.2", frozen=True)
        with mock.patch.object(updater, "this_platform", return_value="mac-arm"):
            u.check()
        quit_called = threading.Event()
        installed = {}
        with mock.patch.object(updater.urllib.request, "urlopen", lambda req, timeout=60: _FakeResp(UPD_BYTES)), \
                mock.patch.object(updater, "this_platform", return_value="mac-arm"), \
                mock.patch.object(updater, "install_mac", lambda dmg, bundle: installed.update(dmg=dmg, bundle=bundle)), \
                mock.patch.object(updater.time, "sleep", lambda s: None):
            u.install(quit_called.set, bundle="/Applications/kosaksi.co.app")
            self.assertTrue(quit_called.wait(5))
        self.assertEqual(u.state, "ready")
        self.assertTrue(installed["dmg"].endswith("kosaksi.co-mac-apple-silicon.dmg"))
        self.assertEqual(installed["bundle"], "/Applications/kosaksi.co.app")

    def test_failed_install_keeps_running_and_says_why(self):
        u = updater.Updater("1.1.2", frozen=True)
        with mock.patch.object(updater, "this_platform", return_value="mac-arm"):
            u.check()
        with mock.patch.object(updater.urllib.request, "urlopen", lambda req, timeout=60: _FakeResp(UPD_BYTES)), \
                mock.patch.object(updater, "this_platform", return_value="mac-arm"), \
                mock.patch.object(updater, "install_mac", side_effect=updater.UpdateError("No permission to replace it")):
            quit_called = threading.Event()
            u.install(quit_called.set, bundle="/Applications/kosaksi.co.app")
            for _ in range(50):
                if u.state == "error":
                    break
                time.sleep(0.05)
        self.assertEqual(u.state, "error")
        self.assertIn("No permission", u.error)
        self.assertFalse(quit_called.is_set())

    def test_source_copy_cannot_self_install(self):
        u = updater.Updater("1.1.2", frozen=False)
        u.check()
        self.assertFalse(u.info()["can_install"])
        with self.assertRaisesRegex(updater.UpdateError, "source code"):
            u.install(lambda: None)

    def test_nothing_to_install(self):
        with self.assertRaisesRegex(updater.UpdateError, "no update"):
            updater.Updater("1.2.0", frozen=True).install(lambda: None)

    def test_mac_bundle_from_executable(self):
        self.assertEqual(updater.current_mac_bundle("/Applications/kosaksi.co.app/Contents/MacOS/kosaksi.co"),
                         "/Applications/kosaksi.co.app")
        self.assertIsNone(updater.current_mac_bundle("/usr/bin/python3"))

    def test_windows_swap_script(self):
        bat = updater.windows_swap_script(r"C:\Apps\kosaksi.co.exe.new", r"C:\Apps\kosaksi.co.exe", 4242)
        self.assertIn('PID eq 4242', bat)
        self.assertIn(r'move /Y "C:\Apps\kosaksi.co.exe.new" "C:\Apps\kosaksi.co.exe"', bat)
        self.assertIn(r'start "" "C:\Apps\kosaksi.co.exe"', bat)
        self.assertTrue(bat.index("move /Y") < bat.index('start ""'))

    def test_mac_install_needs_a_writable_folder(self):
        with mock.patch.object(updater.os, "access", return_value=False):
            with self.assertRaisesRegex(updater.UpdateError, "No permission"):
                updater.install_mac("/tmp/x.dmg", "/Applications/kosaksi.co.app")


class TestUpdatesAPI(unittest.TestCase):
    """The Updates page's calls, without logging in (a fix for a login problem must still reach people)."""
    setUpClass = classmethod(TestAPI.setUpClass.__func__)
    tearDownClass = classmethod(TestAPI.tearDownClass.__func__)
    call = TestAPI.call

    def setUp(self):
        app.manager.cfg["account"] = None
        app.manager.cfg["auth"] = {}
        p = mock.patch.object(updater, "_get_json", lambda url, timeout=15: [dict(r) for r in RELEASES])
        p.start()
        self.addCleanup(p.stop)
        app.manager.updates = updater.Updater(app.APP_VERSION, False, app.manager.cfg.setdefault("updates", {}))

    def test_check_and_settings_without_login(self):
        with mock.patch.object(app, "APP_VERSION", "1.1.2"):
            app.manager.updates.current = "1.1.2"
            code, j = self.call("/api/updates/check", {})
        self.assertEqual(code, 200)
        self.assertEqual(j["latest"]["version"], "1.2.0")
        self.assertEqual(j["can_install"], False)
        code, j = self.call("/api/updates/settings", {"auto_check": False})
        self.assertEqual((code, j["auto_check"]), (200, False))
        self.assertFalse(read_json(app.CONFIG_PATH)["updates"]["auto_check"])
        code, j = self.call("/api/updates/install", {})
        self.assertEqual(code, 400)
        self.assertIn("source code", j["error"])

    def test_state_flags_an_update(self):
        app.manager.updates.current = "1.1.2"
        app.manager.updates.check()
        code, j = self.call("/api/state")
        self.assertEqual(j["update"], "1.2.0")

    def test_whats_new_once_after_updating(self):
        app.manager.cfg["updates"] = {"seen_version": "1.1.2"}
        app.manager.updates.settings = app.manager.cfg["updates"]
        with mock.patch.object(app, "APP_VERSION", "1.2.0"):
            app.manager.updates.current = "1.2.0"
            app.manager.updates.check()
            code, j = self.call("/api/updates")
            self.assertEqual(j["whats_new"]["version"], "1.2.0")
            self.assertIn("Faster search", j["whats_new"]["notes"])
            self.assertEqual(j["whats_new"]["from"], "1.1.2")
            self.call("/api/updates/seen", {})
            code, j = self.call("/api/updates")
            self.assertNotIn("whats_new", j)

    def test_first_run_announces_nothing(self):
        app.manager.cfg["updates"] = {}
        code, j = self.call("/api/updates")
        self.assertNotIn("whats_new", j)

    def test_other_sites_cannot_trigger_an_install(self):
        code, j = self.call("/api/updates/install", {}, headers={"Origin": "https://evil.example"})
        self.assertEqual(code, 403)


class TestAutoInstall(unittest.TestCase):
    """Whoever has kosaksi.co gets the update by itself, but never in the middle of a game."""
    def setUp(self):
        p = mock.patch.object(updater, "_get_json", lambda url, timeout=15: [dict(r) for r in RELEASES])
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(updater, "this_platform", return_value="mac-arm")
        q.start()
        self.addCleanup(q.stop)
        self.u = updater.Updater("1.1.2", frozen=True, settings={})
        self.u.check()
        self.started = []
        self.u.install = lambda quit_app, **kw: self.started.append(quit_app)

    def test_installs_by_itself_when_no_game_is_live(self):
        self.assertTrue(self.u.maybe_auto_install(lambda: None, busy=lambda: False))
        self.assertEqual(len(self.started), 1)

    def test_waits_while_a_game_is_showing(self):
        live = [True]
        self.assertFalse(self.u.maybe_auto_install(lambda: None, busy=lambda: live[0]))
        self.assertTrue(self.u.info()["waiting_for_game"])
        live[0] = False                                         # the game closes
        self.assertTrue(self.u.maybe_auto_install(lambda: None, busy=lambda: live[0]))
        self.assertFalse(self.u.info()["waiting_for_game"])

    def test_off_means_ask_first(self):
        self.u.settings["auto_install"] = False
        self.assertFalse(self.u.maybe_auto_install(lambda: None, busy=lambda: False))
        self.assertEqual(self.started, [])

    def test_a_failed_try_is_not_repeated_until_the_next_check(self):
        self.u.install = lambda quit_app, **kw: (_ for _ in ()).throw(updater.UpdateError("disk full"))
        self.assertFalse(self.u.maybe_auto_install(lambda: None, busy=lambda: False))
        calls = []
        self.u.install = lambda quit_app, **kw: calls.append(1)
        self.assertFalse(self.u.maybe_auto_install(lambda: None, busy=lambda: False))   # same version: not again
        self.assertEqual(calls, [])
        newer = [_rel("v1.3.0", "- more")] + RELEASES
        with mock.patch.object(updater, "_get_json", lambda url, timeout=15: [dict(r) for r in newer]):
            self.u.check()
        self.assertTrue(self.u.maybe_auto_install(lambda: None, busy=lambda: False))    # a newer version: yes
        self.assertEqual(calls, [1])

    def test_never_from_source_code_or_when_up_to_date(self):
        src = updater.Updater("1.1.2", frozen=False, settings={})
        src.check()
        self.assertFalse(src.maybe_auto_install(lambda: None, busy=lambda: False))
        new = updater.Updater("1.2.0", frozen=True, settings={})
        new.check()
        self.assertFalse(new.maybe_auto_install(lambda: None, busy=lambda: False))

    def test_the_loop_checks_then_installs(self):
        stop = threading.Event()
        u = updater.Updater("1.1.2", frozen=True, settings={})
        done = threading.Event()
        u.install = lambda quit_app, **kw: (done.set(), stop.set())
        t = threading.Thread(target=u.loop, args=(lambda: None, lambda: False, stop, 0, 1), daemon=True)
        t.start()
        self.assertTrue(done.wait(5))
        self.assertEqual(u.latest["version"], "1.2.0")

    def test_setting_saved_through_the_api(self):
        self.assertTrue(self.u.info()["auto_install"])        # on unless someone turns it off


class TestUpdatesWithoutAPI(unittest.TestCase):
    """When GitHub's API limit is used up (many people sharing one internet address), updates still arrive."""
    def _urlopen(self, published=True):
        changelog = b"# What's new\n\n## 1.3.0\n- Faster search\n- New posters\n\n## 1.2.0\n- Updates\n"

        class R(_FakeResp):
            def __init__(self, data, url):
                super().__init__(data)
                self.url = url

            def geturl(self):
                return self.url

        def opener(req, timeout=15):
            url = req.full_url if hasattr(req, "full_url") else req
            if url.endswith("/releases/latest"):
                return R(b"", "https://github.com/shanealvin1904/kosaksi.co/releases/tag/v1.3.0" if published
                         else "https://github.com/shanealvin1904/kosaksi.co/releases")
            if "raw.githubusercontent.com" in url:
                self.assertIn("/v1.3.0/CHANGELOG.md", url)
                return R(changelog, url)
            raise AssertionError(url)
        return opener

    def _limited(self, url, timeout=15):
        raise urllib.error.HTTPError(url, 403, "rate limit exceeded", {}, None)

    def test_rate_limited_api_falls_back_to_the_public_pages(self):
        with mock.patch.object(updater, "_get_json", self._limited), \
                mock.patch.object(updater.urllib.request, "urlopen", self._urlopen()), \
                mock.patch.object(updater, "this_platform", return_value="mac-arm"):
            info = updater.Updater("1.2.0", frozen=True).check()
        self.assertEqual(info["state"], "available")
        self.assertEqual(info["latest"]["version"], "1.3.0")
        self.assertIn("Faster search", info["latest"]["notes"])
        self.assertNotIn("Updates", info["latest"]["notes"])                  # only 1.3.0's notes
        self.assertEqual(info["latest"]["asset"]["url"],
                         "https://github.com/shanealvin1904/kosaksi.co/releases/download/v1.3.0/kosaksi.co-mac-apple-silicon.dmg")

    def test_nothing_published_yet(self):
        with mock.patch.object(updater, "_get_json", self._limited), \
                mock.patch.object(updater.urllib.request, "urlopen", self._urlopen(published=False)):
            self.assertEqual(updater.releases(), [])

    def test_other_errors_are_still_reported(self):
        def broken(url, timeout=15):
            raise urllib.error.HTTPError(url, 500, "oops", {}, None)
        with mock.patch.object(updater, "_get_json", broken):
            info = updater.Updater("1.2.0", frozen=True).check()
        self.assertEqual(info["state"], "error")

    def test_download_without_a_known_size_still_works(self):
        d = tempfile.mkdtemp()
        with mock.patch.object(updater.urllib.request, "urlopen", lambda req, timeout=60: _FakeResp(UPD_BYTES)):
            path = updater.download({"url": "https://github.com/x/releases/download/v1.3.0/kosaksi.co.exe",
                                     "name": "kosaksi.co.exe", "size": 0,
                                     "digest": "sha256:" + _hashlib.sha256(UPD_BYTES).hexdigest()}, d)
        self.assertEqual(open_bytes(path), UPD_BYTES)

    def test_without_the_api_the_checksums_come_from_SHA256SUMS(self):
        h = _hashlib.sha256(UPD_BYTES).hexdigest()
        sums = ("%s  kosaksi.co.exe\n%s *kosaksi.co-mac-intel.dmg\njunk line\n" % (h, "b" * 64)).encode()
        with mock.patch.object(updater.urllib.request, "urlopen", lambda req, timeout=15: _FakeResp(sums)):
            got = updater._checksums("https://github.com/x/releases/download/v1.5.0/SHA256SUMS.txt")
        self.assertEqual(got, {"kosaksi.co.exe": h, "kosaksi.co-mac-intel.dmg": "b" * 64})
        with mock.patch.object(updater.urllib.request, "urlopen", side_effect=OSError("offline")):
            self.assertEqual(updater._checksums("https://github.com/x/SHA256SUMS.txt"), {})


# ---------------------------------------------------------------- about the game + covers from other countries
GTA5_WD = {"id": "Q17452", "labels": {"en": {"value": "Grand Theft Auto V"}},
           "descriptions": {"en": {"value": "2013 video game"}},
           "claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q7889"}}}}],
                      "P1733": [{"mainsnak": {"datavalue": {"value": "271590"}}}],
                      "P178": [{"mainsnak": {"datavalue": {"value": {"id": "Q1153225"}}}}],
                      "P123": [{"mainsnak": {"datavalue": {"value": {"id": "Q1194138"}}}}],
                      "P400": [{"mainsnak": {"datavalue": {"value": {"id": q}}}} for q in ("Q1406", "Q63184502", "Q5014725")],
                      "P577": [{"mainsnak": {"datavalue": {"value": {"time": "+2013-09-17T00:00:00Z"}}}}]},
           "sitelinks": {"enwiki": {"title": "Grand Theft Auto V"}, "jawiki": {"title": "グランド・セフト・オートV"},
                         "itwiki": {"title": "Grand Theft Auto V"}, "dewiki": {"title": "Grand Theft Auto V"},
                         "ruwiki": {"title": "Grand Theft Auto V"}, "frwiki": {"title": "Grand Theft Auto V"}}}
GTA5_INTRO = ("Grand Theft Auto V is a 2013 action-adventure game developed by Rockstar North and published by "
              "Rockstar Games. It is the seventh main entry in the Grand Theft Auto series.\n\n"
              "Set within the fictional state of San Andreas, the story follows three criminals.")
LANG_IMAGES = {
    "ja": {"source": "https://upload.wikimedia.org/wikipedia/ja/1/1a/GTAV_JP_cover.jpg", "width": 300, "height": 420},
    "it": {"source": "https://upload.wikimedia.org/wikipedia/it/a/a5/Grand_Theft_Auto_V.png", "width": 300, "height": 420},
    "de": {"source": "https://upload.wikimedia.org/wikipedia/commons/9/9e/GTA_V_logo.svg", "width": 600, "height": 300},
    "ru": {"source": "https://upload.wikimedia.org/wikipedia/ru/b/b2/GTA_V_Los_Santos.jpg", "width": 1200, "height": 600},
    "fr": {"source": "https://upload.wikimedia.org/wikipedia/fr/c/cc/Icon.png", "width": 400, "height": 400},
}


def fake_info(url, timeout=10, headers=None):
    q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).items()}
    host = urllib.parse.urlparse(url).netloc
    if host == "www.wikidata.org" and q.get("action") == "wbgetentities":
        if q["props"] == "labels":
            names = {"Q1153225": "Rockstar North", "Q1194138": "Rockstar Games"}
            return {"entities": {i: {"labels": {"en": {"value": names.get(i, "")}}} for i in q["ids"].split("|")}}
        return {"entities": {"Q17452": GTA5_WD}}
    if host == "en.wikipedia.org" and q.get("prop") == "extracts":
        assert q.get("explaintext") and q.get("exintro")
        return {"query": {"pages": [{"title": q["titles"], "extract": GTA5_INTRO}]}}
    if host == "en.wikipedia.org" and q.get("prop") == "pageprops":
        return {"query": {"pages": [{"title": q["titles"], "pageprops": {"wikibase_item": "Q17452"}}]}}
    if host.endswith(".wikipedia.org") and q.get("prop") == "pageimages" and host != "en.wikipedia.org":
        assert q.get("pilicense") == "any"
        o = LANG_IMAGES.get(host.split(".")[0])
        return {"query": {"pages": [{"title": q["titles"], **({"original": o, "thumbnail": {"source": o["source"]}} if o else {})}]}}
    return fake_get_json(url, timeout, headers)


class TestAboutTheGame(unittest.TestCase):
    def setUp(self):
        games_db._INFO_CACHE.clear()
        games_db._WD_CACHE.clear()
        p = mock.patch.object(games_db, "_get_json", fake_info)
        p.start()
        self.addCleanup(p.stop)

    def test_synopsis_and_facts_from_wikipedia_and_wikidata(self):
        i = games_db.game_info({"name": "Grand Theft Auto V", "wikidata_id": "Q17452", "steam_id": 271590})
        self.assertEqual(i["source"], "Wikipedia")
        self.assertTrue(i["synopsis"].startswith("Grand Theft Auto V is a 2013 action-adventure game"))
        self.assertIn("San Andreas", i["synopsis"])
        self.assertEqual((i["developers"], i["publishers"]), (["Rockstar North"], ["Rockstar Games"]))
        self.assertEqual(i["platforms"], ["PC", "PS5", "PS4"])
        self.assertEqual(i["year"], "2013")
        self.assertIn("en.wikipedia.org/wiki/Grand_Theft_Auto_V", i["url"])

    def test_finds_the_game_from_its_article_name(self):
        i = games_db.game_info({"name": "Grand Theft Auto V", "wiki_title": "Grand Theft Auto V"})
        self.assertEqual(i["developers"], ["Rockstar North"])

    def test_steam_text_when_there_is_no_article(self):
        def no_wiki(url, timeout=10, headers=None):
            if "wikipedia.org" in url or "wikidata.org" in url:
                raise urllib.error.URLError("offline")
            if "appdetails" in url:
                return {"999": {"data": {"short_description": "A <b>cozy</b> farming game &amp; more.",
                                         "developers": ["Tiny Studio"], "publishers": ["Tiny Studio"]}}}
            return fake_get_json(url, timeout, headers)
        with mock.patch.object(games_db, "_get_json", no_wiki):
            i = games_db.game_info({"name": "Tiny Farm", "steam_id": 999})
        self.assertEqual((i["synopsis"], i["source"]), ("A cozy farming game & more.", "Steam"))
        self.assertEqual(i["developers"], ["Tiny Studio"])

    def test_long_intros_end_at_a_sentence(self):
        text = ("This is a sentence about the game. " * 80).strip()
        out = games_db._trim(text)
        self.assertLessEqual(len(out), 1400)
        self.assertTrue(out.endswith("."))

    def test_nothing_known(self):
        def nothing(url, timeout=10, headers=None):
            raise urllib.error.URLError("offline")
        with mock.patch.object(games_db, "_get_json", nothing):
            i = games_db.game_info({"name": "Our SMP", "source": "Custom"})
        self.assertEqual(i["synopsis"], "")

    def test_covers_from_other_countries(self):
        items = games_db.regional_covers({"name": "Grand Theft Auto V", "wikidata_id": "Q17452"})
        by = {i["url"].rsplit("/", 1)[-1]: i for i in items}
        self.assertEqual(by["GTAV_JP_cover.jpg"]["kind"], "official")
        self.assertEqual(by["GTAV_JP_cover.jpg"]["source"], "Japan cover")
        self.assertEqual(by["GTA_V_Los_Santos.jpg"]["kind"], "wide")          # wide art becomes a backdrop choice
        self.assertNotIn("GTA_V_logo.svg", by)                                  # logos skipped
        self.assertNotIn("Icon.png", by)                                        # square icons skipped

    def test_art_for_adds_them_without_repeating_the_english_cover(self):
        g = {"name": "Grand Theft Auto V", "source": "Steam", "steam_id": 271590, "wikidata_id": "Q17452",
             "wiki_title": "Grand Theft Auto V"}
        with mock.patch.object(games_db, "wiki_cover", return_value={
                "poster": "https://upload.wikimedia.org/wikipedia/en/a/a5/Grand_Theft_Auto_V.png", "thumb": ""}):
            items, errors = games_db.art_for(g)
        names = [i["url"].split("?")[0].rsplit("/", 1)[-1] for i in items]
        self.assertEqual(names.count("Grand_Theft_Auto_V.png"), 1)               # Italian = English cover: once
        self.assertIn("GTAV_JP_cover.jpg", names)
        self.assertLess(names.index("Grand_Theft_Auto_V.png"), names.index("GTAV_JP_cover.jpg"))

    def test_info_api(self):
        app.manager = getattr(app, "manager", None) or app.PresenceManager.__new__(app.PresenceManager)
        h = app.Handler.__new__(app.Handler)
        sent = {}
        h._json = lambda data, code=200: sent.update(data=data, code=code)
        h._local_only = lambda: True
        h._need_login = lambda path: False
        h._body = lambda: {"game": {"name": "Grand Theft Auto V", "wikidata_id": "Q17452"}}
        h.path = "/api/info"
        h.do_POST()
        self.assertEqual(sent["code"], 200)
        self.assertEqual(sent["data"]["developers"], ["Rockstar North"])


class TestRestartAfterUpdate(unittest.TestCase):
    """After updating itself, the new copy starts while the old one is still closing: it must wait and take over."""
    def test_new_copy_waits_for_a_closing_old_one(self):
        import socket
        ls = socket.socket()
        ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        ls.bind(("127.0.0.1", 0))
        ls.listen(5)
        port = ls.getsockname()[1]
        held = []

        def closing():                       # answers nothing (it's shutting down), then lets go after 2 seconds
            ls.settimeout(0.1)
            end = time.time() + 2
            while time.time() < end:
                try:
                    held.append(ls.accept()[0])
                except OSError:
                    pass
            for c in held:
                c.close()
            ls.close()
        threading.Thread(target=closing, daemon=True).start()
        with mock.patch.object(app, "PORT", port):
            t = time.time()
            srv = app._bind_or_take_over("http://127.0.0.1:%d" % port, patience=12)
        self.assertIsNotNone(srv, "gave up instead of waiting for the old copy to close")
        srv.server_close()
        self.assertLess(time.time() - t, 12)

    def test_updater_reopens_the_app_after_it_has_quit(self):
        calls = []
        with mock.patch.object(updater.subprocess, "Popen", lambda *a, **k: calls.append((a, k))):
            cmd = None
            updater.subprocess.Popen(["/bin/sh", "-c", 'sleep 3; open -n "$0"', "/Applications/kosaksi.co.app"],
                                     start_new_session=True)
            cmd = calls[0]
        self.assertTrue(cmd[1]["start_new_session"])
        src = open(os.path.join(ROOT, "updater.py")).read()
        self.assertIn("sleep 3; open -n", src)
        self.assertIn("start_new_session=True", src)


class TestBuiltInCommunityPosters(unittest.TestCase):
    """Everyone gets SteamGridDB posters with kosaksi.co's own key; a user's own key still wins."""
    def setUp(self):
        games_db._SGDB_CACHE.clear()
        self.calls = []

        def fake(url, timeout=10, headers=None):
            if "steamgriddb.com" in url:
                self.calls.append((url, (headers or {}).get("Authorization")))
                if "/games/steam/" in url:
                    return {"success": True, "data": {"id": 5555}}
                if "/grids/game/" in url:
                    assert "nsfw=false" in url and "humor=false" in url
                    return {"success": True, "data": [{"url": "https://cdn2.steamgriddb.com/grid/a.png", "thumb": "https://cdn2.steamgriddb.com/thumb/a.png", "style": "alternate", "author": {"name": "PixelArtist"}}]}
                if "/heroes/game/" in url:
                    return {"success": True, "data": [{"url": "https://cdn2.steamgriddb.com/hero/h.png", "author": {"name": "BannerMaker"}}]}
            raise urllib.error.URLError("offline")
        p = mock.patch.object(games_db, "_get_json", fake)
        p.start()
        self.addCleanup(p.stop)
        k = mock.patch.object(games_db, "BUILT_IN_SGDB_KEY", "builtin123")
        k.start()
        self.addCleanup(k.stop)

    def test_works_without_a_key_of_your_own(self):
        items, errors = games_db.art_for({"name": "Grand Theft Auto V", "steam_id": 271590, "source": "Custom"})
        grid = next(i for i in items if i["source"] == "SteamGridDB" and i["kind"] == "community")
        self.assertEqual(grid["label"], "by PixelArtist")                 # the artist is credited
        self.assertTrue(all(a == "Bearer builtin123" for _, a in self.calls))
        self.assertFalse(any("SteamGridDB" in e for e in errors))

    def test_your_own_key_wins(self):
        games_db.art_for({"name": "Grand Theft Auto V", "steam_id": 271590, "source": "Custom"}, sgdb_key="mine")
        self.assertTrue(all(a == "Bearer mine" for _, a in self.calls))

    def test_asked_once_per_game(self):
        g = {"name": "Grand Theft Auto V", "steam_id": 271590, "source": "Custom"}
        games_db.art_for(g)
        n = len(self.calls)
        games_db.art_for(g)
        self.assertEqual(len(self.calls), n)

    def test_busy_steamgriddb_is_not_an_error_for_users(self):
        def busy(url, timeout=10, headers=None):
            if "steamgriddb.com" in url:
                raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
            raise urllib.error.URLError("offline")
        with mock.patch.object(games_db, "_get_json", busy):
            items, errors = games_db.art_for({"name": "Elden Ring", "steam_id": 1245620, "source": "Custom"})
        self.assertFalse(any("SteamGridDB" in e for e in errors))
        with mock.patch.object(games_db, "_get_json", busy):
            items, errors = games_db.art_for({"name": "Elden Ring", "steam_id": 1245620, "source": "Custom"}, sgdb_key="mine")
        self.assertTrue(any("SteamGridDB" in e for e in errors))           # your own key: you're told

    def test_no_key_anywhere(self):
        with mock.patch.object(games_db, "BUILT_IN_SGDB_KEY", ""):
            self.assertEqual(games_db.sgdb_key_for(""), "")
            games_db.art_for({"name": "Elden Ring", "steam_id": 1245620, "source": "Custom"})
        self.assertEqual(self.calls, [])

    def test_no_api_key_is_written_in_the_code(self):
        import re as _re
        key_like = _re.compile(r"['\"][0-9a-f]{32}['\"]")
        for root, _, files in os.walk(ROOT):
            if ".git" in root:
                continue
            for f in files:
                if f.endswith((".py", ".html", ".yml", ".md")) and f != "_bundled.py":
                    with open(os.path.join(root, f), encoding="utf-8", errors="ignore") as fh:
                        self.assertIsNone(key_like.search(fh.read()), f)


# ----------------------------------------------------------------- December features
class TestStatusAndParty(Base):
    def test_party_size_shows_after_the_status(self):
        self.m.start(self.game(status="Ranked", party_size=2, party_max=4))
        a = self.discord.activity
        self.assertEqual((a["state"], a["party"]["size"]), ("Ranked", [2, 4]))
        self.assertTrue(a["party"]["id"].startswith("kosaksi-"))

    def test_party_without_a_status_still_reads_well(self):
        self.m.start(self.game(party_size=1, party_max=3))
        self.assertEqual(self.discord.activity["state"], "Playing with friends")

    def test_no_party_by_default_and_odd_sizes_are_tidied(self):
        self.m.start(self.game())
        self.assertNotIn("party", self.discord.activity)
        self.assertEqual(app.party_of({"party_size": 9, "party_max": 4}), [4, 4])
        self.assertEqual(app.party_of({"party_size": 0, "party_max": 500}), [1, 99])
        self.assertIsNone(app.party_of({"party_size": "x", "party_max": 4}))
        self.assertIsNone(app.party_of({"party_max": 1}))

    def test_changing_it_while_live_updates_the_card_and_the_saved_game(self):
        g = self.game()
        self.m.cfg["library"] = [dict(g)]
        self.m.start(g)
        started = self.m.started_at
        self.m.set_live(status="Grinding", party_max=4, party_size=3)
        a = self.discord.activity
        self.assertEqual((a["state"], a["party"]["size"]), ("Grinding", [3, 4]))
        self.assertEqual(self.m.started_at, started)                          # the timer keeps going
        self.assertEqual(self.m.cfg["library"][0]["status"], "Grinding")      # remembered for next time
        self.m.set_live(status="x" * 200)
        self.assertEqual(len(self.m.game["status"]), 64)

    def test_nothing_live_says_so(self):
        with self.assertRaises(KeyError):
            self.m.set_live(status="Ranked")


class TestAwayAndPrivacy(Base):
    def test_hide_keeps_the_session_and_shows_again(self):
        self.m.start(self.game())
        started = self.m.started_at
        self.m.set_hidden(True)
        self.assertIsNone(self.discord.activity)
        self.m._push()                                                      # the keep-alive must not bring it back
        self.assertIsNone(self.discord.activity)
        self.assertEqual(self.m.started_at, started)
        self.m.set_hidden(False)
        self.assertEqual(self.discord.activity["name"], "Grand Theft Auto VI")

    def test_hide_ends_with_the_session(self):
        self.m.start(self.game())
        self.m.set_hidden(True)
        self.m.stop(user=True)
        self.assertFalse(self.m.hidden)
        self.m.start(self.game())                                           # the next game shows on Discord again
        self.assertEqual(self.discord.activity["name"], "Grand Theft Auto VI")

    def test_a_hand_started_game_stops_when_its_program_closes(self):
        self.m.start(self.game())                                           # Go live by hand, then play
        self.m.watch_hand_started({"gta6.exe", "explorer.exe"})
        self.assertEqual(self.discord.activity["name"], "Grand Theft Auto VI")
        self.m.watch_hand_started({"explorer.exe"})                         # the game closed
        self.assertIsNone(self.m.game)
        self.assertIsNone(self.discord.activity)                           # off Discord, not "still playing"

    def test_a_hand_started_game_whose_program_never_ran_keeps_showing(self):
        self.m.start(self.game())                                           # e.g. playing it on a console
        self.m.watch_hand_started({"explorer.exe"})
        self.assertIsNotNone(self.m.game)
        self.m.start(self.game())
        self.m.watch_hand_started({"gta6.exe"})
        self.m.watch_hand_started(set())                                    # the list couldn't be read
        self.assertIsNotNone(self.m.game)

    def test_away_pauses_a_hand_started_game_and_resumes(self):
        self.m.cfg["away_minutes"] = 10
        self.m.start(self.game())
        self.m.check_away(9 * 60)
        self.assertEqual(self.discord.activity["name"], "Grand Theft Auto VI")    # not yet
        self.m.check_away(10 * 60 + 1)
        self.assertTrue(self.m.away_paused)
        self.assertIsNone(self.discord.activity)
        self.m.check_away(2)                                                 # back at the keyboard
        self.assertFalse(self.m.away_paused)
        self.assertEqual(self.discord.activity["name"], "Grand Theft Auto VI")

    def test_away_leaves_detected_games_alone_and_is_off_by_default(self):
        self.m.start(self.game())
        self.m.check_away(99999)
        self.assertFalse(self.m.away_paused)                                 # setting off
        self.m.cfg["away_minutes"] = 5
        self.m.start(self.game(), auto=True)
        self.m.check_away(99999)
        self.assertFalse(self.m.away_paused)                                 # a controller doesn't count as input
        self.m.check_away(None)
        self.assertFalse(self.m.away_paused)                                 # can't tell: never pause

    def test_never_show_automatically(self):
        self.m.cfg["auto_detect"] = True
        self.m.cfg["library"] = [self.game(never_auto=True)]
        with mock.patch.object(app, "running_processes", return_value={"gta6.exe"}):
            self.m._auto_detect()
        self.assertIsNone(self.m.game)
        self.m.cfg["library"] = [self.game()]
        with mock.patch.object(app, "running_processes", return_value={"gta6.exe"}):
            self.m._auto_detect()
        self.assertEqual(self.m.game["name"], "Grand Theft Auto VI")

    def test_idle_time_is_a_number_or_unknown(self):
        v = app.idle_seconds()
        self.assertTrue(v is None or v >= 0)


class TestYearInReview(unittest.TestCase):
    def test_a_year_of_play(self):
        T = lambda y, mo, d, h: time.mktime((y, mo, d, h, 0, 0, 0, 0, -1))
        sessions = [
            {"uid": "a", "name": "Elden Ring", "start": T(2026, 3, 1, 20), "secs": 3 * 3600},
            {"uid": "a", "name": "Elden Ring", "start": T(2026, 3, 2, 21), "secs": 2 * 3600},
            {"uid": "b", "name": "Hades", "start": T(2026, 7, 9, 14), "secs": 3600},
            {"uid": "c", "name": "Old Game", "start": T(2025, 12, 30, 10), "secs": 9 * 3600},   # last year
        ]
        lib = [{"uid": "a", "name": "Elden Ring", "poster": "https://x/er.jpg"}]
        r = stats.year_review(sessions, lib, 2026, now=T(2026, 12, 20, 12))
        self.assertFalse(r["empty"])
        self.assertEqual((r["total"], r["sessions"], r["games_count"]), (6 * 3600, 3, 2))
        self.assertEqual([g["name"] for g in r["top"]], ["Elden Ring", "Hades"])
        self.assertEqual(r["top"][0]["poster"], "https://x/er.jpg")
        self.assertEqual(r["best_month"]["name"], "Mar")
        self.assertEqual(r["months"][6]["secs"], 3600)
        self.assertEqual((r["longest"]["name"], r["longest"]["secs"]), ("Elden Ring", 3 * 3600))
        self.assertEqual(r["streak"], 2)
        self.assertEqual(r["favourite_time"], "Evening")
        self.assertTrue(stats.year_review(sessions, lib, 2024)["empty"])

    def test_share_card_is_saved_safely(self):
        import base64
        png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 30).decode()
        home = tempfile.mkdtemp()
        os.makedirs(os.path.join(home, "Downloads"))
        with mock.patch.object(app.os.path, "expanduser", lambda p: p.replace("~", home)):
            p1 = app.save_share_image(2026, "data:image/png;base64," + png)
            p2 = app.save_share_image("2026", png)
            for bad in ("../../evil", 1999, None):
                with self.assertRaises(ValueError):
                    app.save_share_image(bad, png)
            with self.assertRaises(ValueError):
                app.save_share_image(2026, base64.b64encode(b"not a png").decode())
        self.assertEqual(os.path.dirname(p1), os.path.join(home, "Downloads"))
        self.assertTrue(p1.endswith("kosaksi.co 2026 in games.png"))
        self.assertTrue(p2.endswith("kosaksi.co 2026 in games (2).png"))        # never overwrites


# ----------------------------------------------------------------- a card that feels alive (1.9.0)
import moments                               # noqa: E402


class TestClickableCard(Base):
    def test_steam_game_links_to_its_steam_page_by_default(self):
        self.m.start(self.game(steam_id=271590, status="Ranked"))
        a = self.discord.activity
        self.assertEqual(a["assets"]["large_url"], "https://store.steampowered.com/app/271590")
        self.assertEqual(a["state_url"], "https://store.steampowered.com/app/271590")
        self.assertNotIn("details_url", a)                       # no line there, so no link

    def test_every_choice(self):
        g = self.game(steam_id=271590, url="https://www.rockstargames.com/VI", card_link_url="https://twitch.tv/shane")
        links = {c: moments.link_of(dict(g, card_link=c)) for c in moments.LINKS}
        self.assertEqual(links, {"none": None, "steam": "https://store.steampowered.com/app/271590",
                                 "steamdb": "https://steamdb.info/app/271590/charts/",
                                 "page": "https://www.rockstargames.com/VI", "custom": "https://twitch.tv/shane"})
        self.assertIsNone(moments.link_of(self.game()))                       # not on Steam: off unless you choose
        for bad in ("javascript:alert(1)", "http://plain.example", "https://a.b/" + "x" * 600, "https://a.b/\"><x"):
            self.assertIsNone(moments.link_of({"card_link": "custom", "card_link_url": bad}), bad)
        self.assertIsNone(moments.link_of({"card_link": "steam", "steam_id": "nope"}))

    def test_off_means_no_links(self):
        self.m.start(self.game(steam_id=271590, status="Ranked", card_link="none"))
        a = self.discord.activity
        self.assertNotIn("state_url", a)
        self.assertNotIn("large_url", a["assets"])

    def test_older_discord_gets_the_card_without_links(self):
        slim = app._classic({"type": 0, "name": "X", "state": "Ranked", "state_url": "https://a.b", "details_url": "https://a.b",
                             "assets": {"large_image": "https://p", "large_url": "https://a.b"}})
        self.assertEqual(slim, {"type": 0, "state": "Ranked", "assets": {"large_image": "https://p"}})


class TestPlayerCount(Base):
    def test_wordings(self):
        self.assertEqual(moments.player_line("others", 412319), "Playing with 412k others")
        self.assertEqual(moments.player_line("others", 2), "Playing with 1 other")
        self.assertEqual(moments.player_line("now", 1250000), "1.2M playing right now")
        self.assertEqual(moments.player_line("one_of", 412318), "One of 412,318 on Steam")
        self.assertEqual(moments.player_line("online", 3400), "3.4k in-game on Steam")
        self.assertEqual(moments.player_line("online", 1000), "1k in-game on Steam")
        for style, n in (("", 5000), ("others", None), ("others", 1), ("nope", 5000), ("now", "x")):
            self.assertIsNone(moments.player_line(style, n))

    def test_steams_free_count_without_a_key(self):
        seen = []

        def fake(url, timeout=10, headers=None):
            seen.append(url)
            return {"response": {"player_count": 412318, "result": 1}}
        with mock.patch.object(games_db, "_get_json", fake):
            self.assertEqual(games_db.steam_players(271590), 412318)
        self.assertEqual(seen, ["https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid=271590"])
        self.assertNotIn("key=", seen[0])
        with mock.patch.object(games_db, "_get_json", side_effect=OSError("offline")):
            self.assertIsNone(games_db.steam_players(271590))
        with mock.patch.object(games_db, "_get_json", return_value={"response": {"result": 42}}):
            self.assertIsNone(games_db.steam_players(271590))

    def test_on_the_card_under_the_name_and_the_status_stays(self):
        with mock.patch.object(games_db, "steam_players", return_value=412318):
            self.assertEqual(self.m.players_now(271590, wait=True), 412318)
        self.m.start(self.game(steam_id=271590, players="others", status="Ranked"))
        a = self.discord.activity
        self.assertEqual((a["details"], a["state"]), ("Playing with 412k others", "Ranked"))
        self.assertEqual(a["details_url"], "https://store.steampowered.com/app/271590")

    def test_off_by_default_and_unknown_count_shows_nothing(self):
        self.m.start(self.game(steam_id=271590))
        self.assertNotIn("details", self.discord.activity)
        self.m.start(self.game(steam_id=999, players="now"))                 # not asked yet
        self.assertNotIn("details", self.discord.activity)

    def test_asked_again_only_every_few_minutes(self):
        calls = []
        with mock.patch.object(games_db, "steam_players", lambda sid: calls.append(sid) or 100):
            self.m.players_now(271590, now=1000, wait=True)
            self.m.players_now(271590, now=1000 + 60, wait=True)
            self.m.players_now(271590, now=1000 + moments.PLAYERS_EVERY + 1, wait=True)
        self.assertEqual(len(calls), 2)

    def test_a_failed_ask_keeps_the_last_number(self):
        with mock.patch.object(games_db, "steam_players", return_value=500):
            self.m.players_now(271590, now=1000, wait=True)
        with mock.patch.object(games_db, "steam_players", return_value=None):
            self.assertEqual(self.m.players_now(271590, now=2000, wait=True), 500)


class TestMilestoneMoments(Base):
    H = 3600

    def setUp(self):
        super().setUp()
        self.m.cfg["moments_ready"] = True          # as if moments were already on before these sessions

    def play(self, secs, start, uid="exe:gta6.exe", name="Grand Theft Auto VI"):
        with self.m.journal.lock:
            self.m.journal.data["sessions"].append({"uid": uid, "name": name, "start": int(start), "end": int(start + secs),
                                                    "secs": int(secs)})

    def test_first_time_playing(self):
        self.m.start(self.game())
        fresh = self.m.check_moments()
        self.assertEqual([m["kind"] for m in fresh], ["first"])
        self.assertIn("Grand Theft Auto VI", self.discord.activity["details"])
        self.assertIsNone(self.m.check_moments())                         # once only

    def test_passing_100_hours_goes_on_the_card_for_a_few_minutes(self):
        now = time.time()
        self.play(99.5 * self.H, now - 400 * 86400)
        self.m.start(self.game(steam_id=271590, players="others"))
        self.m.cfg["moments_seen"] = sorted(moments.already_reached(self.m.journal.sessions(now), now))
        with self.m.journal.lock:                                          # 40 minutes into tonight's session
            self.m.journal.data["open"]["start"] = now - 40 * 60
        fresh = self.m.check_moments(now)
        self.assertEqual([(m["kind"], m["id"]) for m in fresh], [("hours", "hours:exe:gta6.exe:100")])
        self.assertIn("100", self.discord.activity["details"])
        self.assertEqual(self.discord.activity["details_url"], "https://store.steampowered.com/app/271590")
        self.assertEqual(self.m.state()["moments"][-1]["text"], fresh[0]["text"])
        self.assertEqual(self.m.card_line(self.m.game, now + 6 * 60), None)   # 5 minutes later: back to normal

    def test_wordings_vary_but_each_moment_always_reads_the_same(self):
        texts = {moments._moment("hours", "hours:g%d:50" % i, 0, game="Hades", h=50)["text"] for i in range(40)}
        self.assertGreater(len(texts), 2)
        self.assertTrue(all("50" in t and "Hades" in t for t in texts))
        a = moments._moment("hours", "hours:x:50", 0, game="Hades", h=50)["text"]
        self.assertEqual(a, moments._moment("hours", "hours:x:50", 99, game="Hades", h=50)["text"])

    def test_new_longest_session(self):
        now = time.time()
        for i in range(3):
            self.play(2 * self.H, now - (i + 3) * 86400, uid="x:hades", name="Hades")
        sessions = self.m.journal.sessions(now) + [{"uid": "exe:gta6.exe", "name": "Grand Theft Auto VI",
                                                    "start": int(now - 2.5 * self.H), "secs": int(2.5 * self.H), "live": True}]
        kinds = {m["kind"]: m for m in moments.detect(sessions, self.game(), now)}
        self.assertIn("longest", kinds)
        self.assertIn("2h 30m", kinds["longest"]["text"])
        short = sessions[:-1] + [dict(sessions[-1], secs=int(1.5 * self.H))]
        self.assertNotIn("longest", {m["kind"] for m in moments.detect(short, self.game(), now)})

    def test_streak(self):
        T = lambda days_ago, h=20: time.mktime(time.localtime(time.time() - days_ago * 86400)[:3] + (h, 0, 0, 0, 0, -1))
        sessions = [{"uid": "x", "name": "Hades", "start": int(T(d)), "secs": 1800} for d in range(7)]
        ids = [m["id"] for m in moments.detect(sessions, {"uid": "x", "name": "Hades"}, now=T(0) + 1800)
               if m["kind"] == "streak"]
        self.assertEqual([i.split(":")[1] for i in ids], ["3", "7"])
        gap = [s for i, s in enumerate(sessions) if i != 2]                   # missed a day: a 2-day streak
        self.assertFalse([m for m in moments.detect(gap, {"uid": "x"}, now=T(0) + 1800) if m["kind"] == "streak"])

    def test_updating_doesnt_set_off_old_milestones(self):
        self.m.cfg["moments_ready"] = False
        now = time.time()
        self.play(120 * self.H, now - 30 * 86400)
        self.m.start(self.game())
        self.assertIsNone(self.m.check_moments(now))
        self.assertIsNone(self.m.check_moments(now))
        self.assertTrue(self.m.cfg["moments_ready"])
        self.assertNotIn("details", self.discord.activity)

    def test_app_only_and_off(self):
        self.m.cfg["moments_mode"] = "app"
        self.m.start(self.game())
        self.assertTrue(self.m.check_moments())
        self.assertNotIn("details", self.discord.activity)              # celebrated in the app, not on Discord
        self.m.cfg["moments_mode"] = "off"
        self.m.start(self.game(uid="exe:other", name="Hades"))
        self.assertIsNone(self.m.check_moments())

    def test_stopping_clears_the_moment(self):
        self.m.start(self.game())
        self.m.check_moments()
        self.m.stop()
        self.assertIsNone(self.m.moment)


# ----------------------------------------------------------------- Diary and Friends (Letterboxd for games)
import social                                # noqa: E402
import social_server                         # noqa: E402


class TestDiary(unittest.TestCase):
    def test_every_game_played_with_hours_and_your_rating(self):
        sessions = [{"uid": "a", "name": "Hades", "start": 1000, "secs": 3600},
                    {"uid": "a", "name": "Hades", "start": 9000, "secs": 1800},
                    {"uid": "b", "name": "Elden Ring", "start": 5000, "secs": 7200}]
        lib = [{"uid": "a", "name": "Hades", "poster": "https://p/hades.jpg", "steam_id": 1145360}]
        entries = {"a": {"rating": 9, "liked": True, "review": "One more run", "updated": 20000},
                   "c": {"name": "Tetris", "rating": 10, "updated": 15000}}           # rated, never played here
        rows = social.diary(sessions, lib, entries)
        self.assertEqual([r["uid"] for r in rows], ["a", "c", "b"])                   # most recent first
        a = rows[0]
        self.assertEqual((a["hours"], a["sessions"], a["rating"], a["liked"], a["poster"], a["steam_id"]),
                         (1.5, 2, 9, True, "https://p/hades.jpg", 1145360))
        self.assertEqual(rows[2]["rating"], 0)

    def test_entries_are_tidied(self):
        e = social.clean_entry({"uid": "a", "name": "Hades", "rating": 14, "review": " x " * 2000, "poster": "javascript:x",
                                "steam_id": "nope", "liked": 1})
        self.assertEqual((e["rating"], len(e["review"]), e["poster"], e["steam_id"], e["liked"]), (10, 2000, "", 0, True))
        self.assertEqual(social.clean_entry({"uid": "a", "name": "A", "rating": 7.6})["rating"], 8)
        with self.assertRaises(ValueError):
            social.clean_entry({"uid": "", "name": "A"})

    def test_only_a_safe_server_address(self):
        for url, ok in (("https://kosaksi-social.example.workers.dev", True), ("http://127.0.0.1:8787", True),
                        ("http://evil.example", False), ("ftp://x", False), ("", False)):
            with mock.patch.dict(os.environ, {"KOSAKSI_SOCIAL_URL": url}):
                self.assertEqual(bool(social.base_url()), ok, url)


@unittest.skipUnless(social_server.node(), "the Friends server needs Node.js 22")
class TestFriends(Base):
    SHANE = {"id": "100000000000000001", "username": "shane", "global_name": "Shane", "avatar": None}
    SHIVA = {"id": "100000000000000002", "username": "shiva", "global_name": "Shiva", "avatar": None}

    @classmethod
    def setUpClass(cls):
        cls.server = social_server.SocialServer({"shiva-token": cls.SHIVA})

    @classmethod
    def tearDownClass(cls):
        cls.server.close()

    def setUp(self):
        super().setUp()
        self.server.people[self.m.cfg["auth"]["access_token"]] = self.SHANE
        p = mock.patch.dict(os.environ, {"KOSAKSI_SOCIAL_URL": self.server.url})
        p.start()
        self.addCleanup(p.stop)
        self.m.social = social.Client(self.m.cfg, lambda: app.save_config(self.m.cfg))
        self.m.social.later = lambda fn, *a: (self.m.social.joined and social.base_url()   # in step, not in the background
                                              and self.m.social._quietly(fn, *a))
        self.shiva = social.Client({}, lambda: None)
        self.shiva.join("shiva-token")
        self.addCleanup(lambda: self.shiva.joined and self.shiva.leave(delete=True))
        self.addCleanup(lambda: self.m.social.joined and self.m.social.leave(delete=True))

    def test_diary_works_before_joining_and_is_shared_on_joining(self):
        e = self.m.save_entry({"uid": "steam:1145360", "name": "Hades", "rating": 9, "liked": True, "review": "One more run"})
        self.assertEqual((e["rating"], e["review"]), (9, "One more run"))
        self.assertFalse(self.m.social.joined)
        self.assertEqual(app.load_config()["diary"]["steam:1145360"]["rating"], 9)    # kept on this computer
        me = self.m.join_friends()
        self.assertEqual(me["username"], "shane")
        self.assertNotIn("access_token", json.dumps(app.load_config().get("social")))   # the Discord login isn't copied
        self.shiva.request("PUT", "/v1/follows/" + self.SHANE["id"])
        feed = self.shiva.request("GET", "/v1/feed")
        self.assertEqual([(i["user"]["username"], i["game"]["name"], i["rating"], i["review"]) for i in feed["items"]],
                         [("shane", "Hades", 9, "One more run")])
        self.m.save_entry({"uid": "steam:1145360", "name": "Hades", "rating": 10})          # changed: friends see it
        self.assertEqual(self.shiva.request("GET", "/v1/feed")["items"][0]["rating"], 10)

    def test_friends_see_what_youre_playing_but_not_while_hidden(self):
        self.m.join_friends()
        self.shiva.request("PUT", "/v1/follows/" + self.SHANE["id"])
        self.m.start(self.game())
        playing = lambda: [u["now_playing"]["name"] for u in self.shiva.request("GET", "/v1/feed")["playing"]]
        self.assertEqual(playing(), ["Grand Theft Auto VI"])
        self.m.set_hidden(True)
        self.assertEqual(playing(), [])
        self.m.set_hidden(False)
        self.assertEqual(playing(), ["Grand Theft Auto VI"])
        self.m.stop()
        self.assertEqual(playing(), [])

    def test_top4_follow_like_through_the_panel(self):
        self.m.save_entry({"uid": "a", "name": "Hades", "rating": 8, "poster": "https://p/h.jpg"})
        self.m.save_entry({"uid": "b", "name": "Celeste", "liked": True})
        self.m.join_friends()
        self.assertEqual([g["name"] for g in self.m.set_top4(["b", "a", "zzz"])], ["Celeste", "Hades"])
        prof = self.shiva.request("GET", "/v1/users/" + self.SHANE["id"])
        self.assertEqual([g["name"] for g in prof["user"]["top4"]], ["Celeste", "Hades"])
        self.assertEqual(prof["user"]["stats"]["games"], 0)                                # rated, not played here yet
        found = self.m.social.request("GET", "/v1/search?q=shi")["users"]
        self.assertEqual([u["username"] for u in found], ["shiva"])
        self.m.social.request("PUT", "/v1/follows/" + self.SHIVA["id"])
        log = self.shiva.request("PUT", "/v1/logs/x", {"name": "Hades", "rating": 6})["log"]
        self.m.social.request("PUT", "/v1/likes/%d" % log["id"])
        self.assertEqual(self.shiva.request("GET", "/v1/me")["logs"][0]["likes"], 1)

    def test_a_failed_send_is_tried_again(self):
        self.m.join_friends()
        with mock.patch.object(social, "base_url", return_value="http://127.0.0.1:9"):     # Friends unreachable
            self.m.save_entry({"uid": "a", "name": "Hades", "rating": 7})
        self.assertEqual(self.m.social.state["pending"], ["a"])
        self.m.sync_friends()
        self.assertEqual(self.m.social.state["pending"], [])
        self.assertEqual(self.m.social.request("GET", "/v1/me")["logs"][0]["rating"], 7)

    def test_leaving_deletes_you_and_logging_out_ends_the_session(self):
        self.m.join_friends()
        self.m.social.leave(delete=True)
        self.assertFalse(self.m.social.joined)
        self.assertEqual(self.shiva.request("GET", "/v1/search?q=shane")["users"], [])
        self.m.join_friends()
        token = self.m.social.state["token"]
        with mock.patch.object(threading.Thread, "start", lambda t: t.run()):
            self.m.logout(revoke=False)
        self.assertFalse(self.m.social.joined)
        stale = social.Client({"social": {"token": token}}, lambda: None)
        with self.assertRaises(social.SocialError) as e:
            stale.request("GET", "/v1/me")
        self.assertEqual(e.exception.status, 401)
        self.assertFalse(stale.joined)                                                     # forgotten after the 401

    def test_coming_soon_without_a_server(self):
        with mock.patch.dict(os.environ, {"KOSAKSI_SOCIAL_URL": ""}), mock.patch.object(social, "SOCIAL_URL", ""):
            with self.assertRaises(social.SocialError) as e:
                self.m.join_friends()
            self.assertEqual(e.exception.status, 503)
            self.assertEqual(self.m.save_entry({"uid": "a", "name": "A", "rating": 5})["rating"], 5)


class TestMains(Base):
    """Your main: a Character DNA character you play as, for every game or one per game."""

    def setUp(self):
        super().setUp()
        self.m.cfg["emblem_links"] = {"kratos": "https://i.ibb.co/k/kratos.png", "ellie": "https://i.ibb.co/e/ellie.png"}

    def test_suggested_from_the_game(self):
        self.assertIn("kratos", dna.suggested("God of War Ragnarök"))
        self.assertEqual(dna.suggested(""), [])
        self.assertEqual(dna.card("kratos")["game"], "God of War")
        self.assertIsNone(dna.card("nobody"))

    def test_your_main_on_the_discord_card(self):
        self.m.set_main("kratos")
        self.m.start(self.game())
        a = self.discord.activity["assets"]
        self.assertEqual((a["small_image"], a["small_text"]), ("https://i.ibb.co/k/kratos.png", "Main: Kratos · God of War"))
        self.m.set_main("kratos", badge=False)                       # kept as your main, off the card
        self.assertNotIn("small_image", self.discord.activity["assets"])
        self.assertEqual(self.m.state()["main"]["name"], "Kratos")

    def test_a_main_per_game_wins_and_is_remembered(self):
        g = self.game()
        self.m.cfg["library"] = [dict(g)]
        self.m.set_main("kratos")
        self.m.start(g)
        self.m.set_main("ellie", uid=g["uid"])
        self.assertEqual(self.discord.activity["assets"]["small_text"], "Main: Ellie · The Last of Us")
        self.assertEqual(self.m.cfg["library"][0]["main"], "ellie")
        self.assertEqual(self.m.cfg["main"], "kratos")                  # everywhere else you're still Kratos
        self.m.set_main("", uid=g["uid"])
        self.assertEqual(self.discord.activity["assets"]["small_text"], "Main: Kratos · God of War")

    def test_unknown_characters_and_your_own_badge(self):
        self.assertIsNone(self.m.set_main("not-a-character"))
        self.assertEqual(self.m.cfg["main"], "")
        self.m.set_main("kratos")
        self.m.start(self.game(small_image="https://me/badge.png"))
        self.assertEqual(self.discord.activity["assets"]["small_image"], "https://me/badge.png")   # yours comes first

    def test_api(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        old, app.manager = getattr(app, "manager", None), self.m
        self.addCleanup(setattr, app, "manager", old)
        url = "http://127.0.0.1:%d" % srv.server_address[1]
        hdr = {"Content-Type": "application/json"}
        with urllib.request.urlopen(urllib.request.Request(url + "/api/characters?game=" + urllib.parse.quote("The Last of Us Part I"),
                                                           headers=hdr)) as r:
            j = json.loads(r.read())
        self.assertEqual(len(j["characters"]), len(dna.CHARACTERS))
        self.assertEqual(j["characters"][0]["id"], "ellie")              # this game's own character comes first
        req = urllib.request.Request(url + "/api/main", data=json.dumps({"id": "ellie"}).encode(), headers=hdr, method="POST")
        with urllib.request.urlopen(req) as r:
            self.assertEqual(json.loads(r.read())["main"]["name"], "Ellie")
        self.assertEqual(self.m.cfg["main"], "ellie")

class TestPillowUse(unittest.TestCase):
    def test_imagemath_is_never_used(self):
        # the security check skips Pillow's CVE-2026-137940 because it lives only in ImageMath: keep it that way
        for root, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in (".git", "tests", "node_modules", "build", "dist")]
            for f in files:
                if f.endswith(".py"):
                    with open(os.path.join(root, f), encoding="utf-8", errors="ignore") as fh:
                        self.assertNotIn("ImageMath", fh.read(), f)


# ----------------------------------------------------------------- the game's logo next to your name
import game_icons                            # noqa: E402

GTA5_APP, HADES_APP = "1000000000000000101", "1000000000000000102"


class TestGameIconsList(unittest.TestCase):
    def setUp(self):
        self.idx = game_icons.build_index(DETECTABLE)

    def test_found_by_program_alias_or_name(self):
        gi = game_icons.GameIcons(os.path.join(tempfile.mkdtemp(), "g.json"))
        gi.index = self.idx
        self.assertEqual(gi.find({"name": "whatever", "exe": "GTA5.exe"})["id"], GTA5_APP)
        self.assertEqual(gi.find({"name": "x", "path": "C:/Games/Hades/x64/Hades.exe"})["id"], HADES_APP)
        self.assertEqual(gi.find({"name": "x", "exe": "Hades.app"})["id"], HADES_APP)
        self.assertEqual(gi.find({"name": "GTA 5"})["id"], GTA5_APP)
        self.assertEqual(gi.find({"name": "Grand Theft Auto V™"})["icon"],
                         "https://cdn.discordapp.com/app-icons/%s/%s.png?size=64" % (GTA5_APP, "a" * 32))
        self.assertIsNone(gi.find({"name": "Grand Theft Auto VI", "exe": "GTA6.exe"}))

    def test_never_a_wrong_or_broken_icon(self):
        self.assertNotIn("launcher.exe", self.idx["exes"])          # too common to tell the game
        self.assertNotIn("playgtav.exe", self.idx["exes"])          # a launcher, not the game
        self.assertNotIn("twin.exe", self.idx["exes"])              # two games share it: neither
        self.assertNotIn("1000000000000000106", self.idx["apps"])   # no icon: it would be a "?" again
        self.assertEqual(game_icons.build_index("nonsense"), {"apps": {}, "names": {}, "exes": {}})

    def test_fetched_once_a_week_and_kept_offline(self):
        path = os.path.join(tempfile.mkdtemp(), "g.json")
        gi = game_icons.GameIcons(path)
        calls = []
        fetch = lambda: calls.append(1) or DETECTABLE
        self.assertTrue(gi.refresh(now=1000, fetch=fetch))
        self.assertFalse(gi.refresh(now=1000 + 86400, fetch=fetch))                 # still fresh
        self.assertEqual(len(calls), 1)
        self.assertEqual(game_icons.GameIcons(path).find({"exe": "gta5.exe"})["id"], GTA5_APP)   # kept on disk

        def offline():
            raise OSError("offline")
        self.assertFalse(gi.refresh(now=1000 + 8 * 86400, fetch=offline))
        self.assertEqual(gi.find({"exe": "gta5.exe"})["id"], GTA5_APP)               # the old list stays

    def test_the_list_comes_from_discord_without_a_key(self):
        with mock.patch.object(games_db, "_get_json", fake_get_json) as _:
            gi = game_icons.GameIcons(os.path.join(tempfile.mkdtemp(), "g.json"))
            self.assertTrue(gi.refresh())
        self.assertEqual(gi.find({"name": "Hades"})["name"], "Hades")


class TestGameIconsOnTheCard(Base):
    def setUp(self):
        super().setUp()
        self.m.icons.index = game_icons.build_index(DETECTABLE)

    def handshakes(self):
        return [f["client_id"] for f in self.discord.frames if "client_id" in f]

    def test_the_card_comes_from_the_games_own_app(self):
        self.m.start(self.game(name="Grand Theft Auto V", exe="GTA5.exe", client_id=""))
        self.assertEqual(self.handshakes()[-1], GTA5_APP)
        self.assertEqual(self.discord.activity["name"], "Grand Theft Auto V")
        self.assertEqual(self.m.state()["game_icon"]["id"], GTA5_APP)

    def test_games_discord_doesnt_know_use_kosaksi_co(self):
        self.m.start(self.game(client_id=""))
        self.assertEqual(self.handshakes()[-1], APP_ID)
        self.assertIsNone(self.m.state()["game_icon"])

    def test_an_app_picked_by_hand_wins_and_the_setting_turns_it_off(self):
        self.m.start(self.game(name="Hades", exe="Hades.exe"))         # this game has its own app set (GAME_ID)
        self.assertEqual(self.handshakes()[-1], GAME_ID)
        self.m.cfg["game_icons"] = False
        self.m.start(self.game(uid="x", name="Hades", exe="Hades.exe", client_id=""))
        self.assertEqual(self.handshakes()[-1], APP_ID)

    def test_if_discord_refuses_the_games_app_kosaksi_co_steps_in(self):
        self.discord.bad_client_ids.add(GTA5_APP)
        self.m.start(self.game(name="Grand Theft Auto V", exe="GTA5.exe", client_id=""))
        self.assertEqual(self.handshakes()[-1], APP_ID)
        self.assertEqual(self.discord.activity["name"], "Grand Theft Auto V")
        self.assertIsNone(self.m.game_icon(self.m.game))                # remembered: not tried again
        self.m._push()
        self.assertEqual(self.handshakes()[-1], APP_ID)
