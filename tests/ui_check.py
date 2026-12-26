"""Clicks through the real control panel in a browser (needs: pip install playwright; playwright install chromium).
Run:  python tests/ui_check.py [screenshot-folder]"""
import json
import os
import re
import sys
import threading
import time
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# the tests below move HOME to a temporary folder; keep finding the browser Playwright installed in the real one
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", os.path.join(os.path.expanduser("~"), ".cache", "ms-playwright"))
os.environ.setdefault("KOSAKSI_ROADMAP_URL", "http://127.0.0.1:9/roadmap.json")   # use the list built into the app
import test_kosaksi as T                    # sets up temp folders + fake answers
import social
import social_server
from playwright.sync_api import sync_playwright
from http.server import ThreadingHTTPServer

app, games_db, updater = T.app, T.games_db, T.updater
import urllib.request
login = T.FakeDiscordLogin()
GTA_EXE = os.path.join(T.TMP, "Games", "GTA6", "GTA6.exe")
os.makedirs(os.path.dirname(GTA_EXE), exist_ok=True)
open(GTA_EXE, "wb").write(b"MZ")
opened = []                                   # pages kosaksi.co asked the system browser to open
shots = sys.argv[1] if len(sys.argv) > 1 else None
T.wipe_config()
# this check is about the main app: the welcome message and the 5 favourites are done already (sg_check covers them)
os.makedirs(os.path.dirname(app.CONFIG_PATH), exist_ok=True)
json.dump({"edition_welcome_seen": True, "edition_favs": [
    {"name": n, "poster": "https://x/%d.png" % i} for i, n in enumerate(app.edition.POPULAR)]}, open(app.CONFIG_PATH, "w"))
discord = T.FakeDiscord(T.TMP)
procs = set()
patches = [mock.patch.object(games_db, "_get_json", T.fake_get_json),
           mock.patch.object(games_db, "BUILT_IN_KLIPY_KEY", "klipykey"),
           mock.patch.object(games_db, "url_exists", return_value=True),
           mock.patch.object(app, "running_processes", lambda: set(procs)),
           mock.patch.object(app, "pick_exe_dialog", return_value="C:/Games/GTA6/GTA6.exe"),
           mock.patch.object(app.finder, "installed", lambda running=(): [
               {"name": "Grand Theft Auto VI", "path": GTA_EXE, "exe": "GTA6.exe", "running": True, "source": "Steam"},
               {"name": "Hades", "path": GTA_EXE, "exe": "Hades.exe", "running": False, "source": "Epic Games"}]),
           mock.patch.object(app, "KOSAKSI_APP_ID", T.BUILT_IN_ID),
           mock.patch.object(T.discord_auth, "_request", login.request),
           mock.patch.object(app.webbrowser, "open", lambda url: opened.append(url)),
           mock.patch.object(games_db, "upload_image", lambda data: uploads.append(data) or "https://files.catbox.moe/mine%d.png" % len(uploads)),
           mock.patch.object(app, "fetch_image", lambda url: fake_fetch(url))]
uploads = []


def make_png(w, h, rgb_top, rgb_bottom):
    """A gradient PNG standing in for real game art (different sizes and colours)."""
    import zlib, struct
    rows = []
    for y in range(h):
        t = y / max(1, h - 1)
        px = bytes(int(a + (b - a) * t) for a, b in zip(rgb_top, rgb_bottom))
        rows.append(b"\x00" + px * w)
    chunk = lambda tg, d: struct.pack(">I", len(d)) + tg + d + struct.pack(">I", zlib.crc32(tg + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))


ART = {"wide": make_png(960, 310, (30, 60, 160), (240, 120, 40)), "tall": make_png(300, 450, (200, 30, 90), (20, 20, 40)),
       "shot": make_png(640, 360, (20, 140, 90), (230, 230, 120))}
fetched = []


def fake_fetch(url):
    fetched.append(url)
    if "library_600x900" in url or "/grid/" in url:
        return ART["tall"], "image/png"
    if "ss" in url or "shot" in url:
        return ART["shot"], "image/png"
    return ART["wide"], "image/png"
PNG = os.path.join(T.TMP, "my-poster.png")
with open(PNG, "wb") as f:                    # a real 2x3 PNG for the upload test
    import zlib, struct
    raw = b"".join(b"\x00" + b"\xff\x4f\xa3" * 2 for _ in range(3))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 3, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
for p in patches:
    p.start()
with mock.patch.object(threading.Thread, "start", lambda *a, **k: None):
    app.manager = app.PresenceManager()
m = app.manager
m.cfg["moments_mode"] = "off"      # milestone moments are checked in 4d; elsewhere they'd pop up mid-click
server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
URL = "http://127.0.0.1:%d" % server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()

results = []


def browser_visits(url):
    """Be the user's browser: follow Discord's redirect back to kosaksi.co."""
    with urllib.request.urlopen(url.replace("http://127.0.0.1:7878", URL)) as r:
        return r.read().decode()


def check(name, ok, extra=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + ("  " + str(extra) if extra and not ok else ""))


def wait(cond, t=4):
    """Poll while still letting the browser run (a plain sleep would freeze Playwright's event handling)."""
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        if "pg" in globals():
            pg.wait_for_timeout(100)
        else:
            time.sleep(0.1)
    return False


def reopen(url=None):
    """Start the app again: the intro plays, then Welcome back (skipped here), then the app."""
    pg.goto(url) if url else pg.reload()
    pg.wait_for_selector("#sgBack.on", timeout=12000)
    pg.click("#sgBackSkip")
    pg.wait_for_selector("#sgBack", state="hidden", timeout=4000)
    pg.wait_for_timeout(300)


with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda msg: msg.type == "error" and "Failed to load resource" not in msg.text and errors.append(msg.text))
    PNG_BYTES = open(PNG, "rb").read()
    # stand in for the internet: every outside image loads as a small picture
    # (a regex is matched inside the browser; a Python function would pause every request until Python answers)
    pg.route(re.compile(r"^https?://(?!127\.0\.0\.1|localhost|fonts\.g)"),
             lambda route: route.fulfill(status=200, content_type="image/png", body=PNG_BYTES))
    pg.goto(URL)
    check("opening animation: the Player One intro plays when the app opens", pg.is_visible("#sgIntro") or
          pg.wait_for_selector("#sgIntro.on", timeout=6000) is not None)
    check("the logo's own typeface is loaded", pg.evaluate("document.fonts.check('700 40px \"Space Grotesk\"')"))
    pg.wait_for_selector("#sgBack.on", timeout=12000)
    pg.click("#sgBackSkip")
    pg.wait_for_selector("#sgBack", state="hidden", timeout=4000)
    check("the intro and welcome back are gone, nothing blocks clicks", pg.locator(".sgo.on").count() == 0)

    # 1. first open -> welcome + Discord login
    check("first open shows the welcome screen", pg.is_visible("#welcome"))
    if shots:
        pg.screenshot(path=os.path.join(shots, "1-welcome.png"))
    check("login page has one Continue with Discord button", pg.is_visible("#wLogin") and "Continue with Discord" in pg.inner_text("#wLogin"))
    st = pg.evaluate("fetch('/api/search?q=gta').then(r => r.status)")
    check("features are locked before login", st == 401, st)
    # first try: the user clicks Cancel on Discord's page
    pg.click("#wLogin")
    pg.wait_for_selector("#wWait", state="visible", timeout=4000)
    check("opens Discord's official login page", opened and opened[-1].startswith("https://discord.com/oauth2/authorize?"), opened[-1:])
    check("shows 'approve in your browser'", "Approve in your browser" in pg.inner_text("#wWait"))
    if shots:
        pg.screenshot(path=os.path.join(shots, "1b-waiting.png"))
    page = browser_visits(login.deny(opened[-1]))
    pg.wait_for_selector("#wStep1", state="visible", timeout=4000)
    check("cancel on Discord is explained", "Login cancelled" in pg.inner_text("#wErr") and "didn" in page)
    # second try: the user clicks Authorize
    pg.click("#wLogin")
    pg.wait_for_selector("#wWait", state="visible", timeout=4000)
    page = browser_visits(login.approve(opened[-1]))
    check("browser tab says you're in", "Logged in as Shane" in page)
    pg.wait_for_selector("#wStep2", state="visible", timeout=5000)
    check("login shows the Discord account", pg.inner_text("#wName") == "Shane" and "@shane" in pg.inner_text("#wUser"))
    if shots:
        pg.screenshot(path=os.path.join(shots, "2-logged-in.png"))
    pg.click("#wGo")
    pg.wait_for_timeout(300)
    check("continue opens My Games", not pg.is_visible("#welcome") and pg.is_visible("#p-library"))
    check("account is saved", T.read_json(app.CONFIG_PATH)["account"]["username"] == "shane")

    # 2. reload: no welcome again
    reopen()
    check("welcome does not show again after login", not pg.is_visible("#welcome"))

    # 2b. Trending: a preview on the main screen, the full live catalog, and a one-click quick sheet
    pg.wait_for_selector("#trRow .card", timeout=8000)
    check("Trending now shows on the main screen", pg.is_visible("#trend") and pg.locator("#trRow .card").count() == 2)
    check("with rank and today's peak players", "#1" in pg.inner_text("#trRow") and "1.5M at peak today" in pg.inner_text("#trRow"))
    check("it says it's live from Steam", "Live from Steam" in pg.inner_text("#trWhen"))
    if shots: pg.screenshot(path=os.path.join(shots, "ui-trending.png"))
    pg.click("#trAll")
    pg.wait_for_selector("#p-catalog.on #catGrid .card", timeout=6000)
    check("Browse all opens the catalog", pg.is_visible("#p-catalog"))
    check("the catalog has six live lists", pg.locator("#catTabs .chip").count() == 6, pg.inner_text("#catTabs"))
    pg.click("#catTabs .chip:has-text('Top sellers')")
    pg.wait_for_function("document.querySelectorAll('#catGrid .card').length >= 49", timeout=6000)
    check("a list shows lots of games, not a few", pg.locator("#catGrid .card").count() >= 49)
    check("hardware isn't in it", "Steam Deck" not in pg.inner_text("#catGrid"))
    pg.locator("#catMore").scroll_into_view_if_needed()
    pg.wait_for_function("document.querySelectorAll('#catGrid .card').length >= 99", timeout=6000)
    check("more games load as you scroll", pg.locator("#catGrid .card").count() >= 99)
    if shots: pg.screenshot(path=os.path.join(shots, "ui-catalog.png"))
    pg.fill("#catQ", "grand theft auto")
    pg.wait_for_function("document.querySelector('#catGrid').innerText.includes('Grand Theft Auto')", timeout=8000)
    check("the catalog can search any game", "Grand Theft Auto" in pg.inner_text("#catGrid"))
    pg.fill("#catQ", ""); pg.dispatch_event("#catQ", "input")
    pg.wait_for_function("document.querySelectorAll('#catGrid .card').length >= 99", timeout=6000)
    pg.click("#catGrid .card >> nth=0")
    pg.wait_for_selector("#qs.on", timeout=3000)
    check("clicking a game opens a quick sheet with Go live now", pg.is_visible("#qsLive") and "Top Game 1" in pg.inner_text("#qsName"))
    if shots: pg.screenshot(path=os.path.join(shots, "ui-quicksheet.png"))
    pg.keyboard.press("Escape")
    pg.wait_for_selector("#qs.on", state="detached", timeout=3000)
    check("Escape closes it", not pg.locator("#qs.on").count())
    pg.click("#catGrid .card >> nth=0"); pg.wait_for_selector("#qs.on", timeout=3000)
    pg.click("#qsEdit")
    pg.wait_for_selector("#p-customize.on", timeout=4000)
    check("Customize first opens it, ready to style", "Top Game 1" in pg.inner_text("#p-customize"))
    pg.click(".nav[data-page=library]")
    pg.evaluate("sel=null; preview()")          # back to how the rest of this check expects it: nothing being customized

    # 3. add a game: the Add game window lists installed games, running programs and folders
    pg.click("#addExe")
    pg.wait_for_selector("#ag.on", timeout=4000)
    pg.wait_for_selector("#agList .ag-row", timeout=6000)
    if shots:
        pg.locator("#ag .sheet").screenshot(path=os.path.join(shots, "03a-add-game.png"))
    check("Add game lists installed games", "Grand Theft Auto VI" in pg.inner_text("#agList") and "Hades" in pg.inner_text("#agList"))
    check("an open game says PLAYING", pg.locator("#agList .ag-row", has_text="Grand Theft Auto VI").locator(".playing").count() == 1
          and pg.locator("#agList .ag-row", has_text="Hades").locator(".playing").count() == 0)
    pg.fill("#agFilter", "had")
    check("the list can be filtered", pg.locator("#agList .ag-row").count() == 1)
    pg.fill("#agFilter", "")
    pg.click('#agTabs button[data-t="browse"]')
    pg.wait_for_selector("#agList .ag-row.dir", timeout=5000)
    check("Browse folders starts at your drives and folders", pg.locator("#agList .ag-row.dir").count() >= 1)
    pg.evaluate("p => agBrowse(p)", os.path.dirname(GTA_EXE))
    pg.wait_for_selector("#agCrumbs button", timeout=5000)
    check("and opens folders", "GTA6" in pg.inner_text("#agCrumbs"))
    if shots:
        pg.locator("#ag .sheet").screenshot(path=os.path.join(shots, "03b-add-game-folders.png"))
    procs.add("discord.exe")
    pg.click('#agTabs button[data-t="running"]')
    pg.wait_for_selector("#agList .ag-row", timeout=5000)
    check("Running now lists open programs", "discord" in pg.inner_text("#agList").lower())
    procs.discard("discord.exe")
    pg.click('#agTabs button[data-t="installed"]')
    pg.wait_for_selector("#agList .ag-row", timeout=6000)
    pg.locator("#agList .ag-row", has_text="Grand Theft Auto VI").click()
    pg.wait_for_selector("#wiz.on", timeout=6000)
    check("choosing it goes on to pick the poster", pg.is_hidden("#ag"))
    check("link window shows the detected game", pg.input_value("#wizName") == "Grand Theft Auto VI")
    check("posters from the database are listed", pg.locator("#wizGrid .card").count() >= 2)
    check("best match is preselected", pg.locator("#wizGrid .card.sel").count() == 1)
    top = pg.locator("#wizGrid .card").nth(0)
    check("the exact game comes first, even though it isn't on Steam", top.locator("b").inner_text() == "Grand Theft Auto VI" and "Wikipedia" in top.inner_text(),
          top.inner_text())
    check("with its real cover", "Grand_Theft_Auto_VI.png" in top.locator("img").get_attribute("src"))
    pg.locator("#wizGrid .card").nth(1).click()
    check("picking a poster fills in its name", pg.input_value("#wizName") == pg.locator("#wizGrid .card").nth(1).locator("b").inner_text())
    pg.locator("#wizGrid .card").nth(0).click()
    pg.fill("#wizName", "GTA VI")
    check("the name can still be changed", pg.input_value("#wizName") == "GTA VI")
    pg.fill("#wizName", "Grand Theft Auto VI")
    if shots:
        pg.screenshot(path=os.path.join(shots, "3-link-game.png"))
    pg.click("#wizSave")
    pg.wait_for_timeout(800)
    lib = T.read_json(app.CONFIG_PATH)["library"]
    check("game saved with its .exe", lib and lib[0]["exe"] == "GTA6.exe" and lib[0]["name"] == "Grand Theft Auto VI", lib)
    check("game appears in My Games as WAITING", "WAITING" in pg.inner_text("#libGrid"))
    check("saved with the official cover", lib and lib[0]["poster"] == "https://upload.wikimedia.org/wikipedia/en/4/46/Grand_Theft_Auto_VI.png", lib[0].get("poster"))
    check("no Steam button for a game that isn't on Steam", lib and lib[0]["buttons"] == [])

    # 4. open the game -> shows on profile
    procs.add("gta6.exe")
    m._auto_detect()
    check("opening the game puts it on the profile", isinstance(discord.activity, dict) and discord.activity.get("name") == lib[0]["name"],
          discord.activity)
    check("uses kosaksi.co's built-in Discord app", discord.frames[0].get("client_id") == T.BUILT_IN_ID, discord.frames[:1])
    pg.wait_for_timeout(3500)
    check("panel shows it live", "LIVE" in pg.inner_text("#libGrid") and "LIVE" in pg.inner_text("#liveBadge"))
    check("preview shows the game", pg.inner_text("#pvApp") == lib[0]["name"])
    if shots:
        pg.screenshot(path=os.path.join(shots, "4-live.png"))

    # 4b. while live: status line, party size, hide, from the side panel
    pg.wait_for_selector("#liveCtl", state="visible", timeout=5000)
    check("live controls show while a game is live", pg.is_visible("#lcChips") and pg.is_visible("#lcHide"))
    pg.click("#lcChips .chip >> text=Ranked")
    check("a status chip goes straight to Discord", wait(lambda: isinstance(discord.activity, dict) and discord.activity.get("state") == "Ranked", 5))
    pg.select_option("#lcMax", "4")
    pg.click("#lcPlus")
    check("party size shows on the card", wait(lambda: isinstance(discord.activity, dict) and (discord.activity.get("party") or {}).get("size") == [2, 4], 5),
          discord.activity)
    # Discord gets the change before the panel hears back, so give the preview a moment to catch up
    check("and in the preview", wait(lambda: "Ranked (2 of 4)" in pg.inner_text("#pvState"), 3), pg.inner_text("#pvState"))
    if shots:
        pg.screenshot(path=os.path.join(shots, "4b-live-controls.png"))
    pg.click("#lcHide")
    check("Hide from Discord takes the card off", wait(lambda: discord.activity is None, 5))
    check("and says the timer goes on", wait(lambda: "timer go on" in pg.inner_text("#lcNote"), 3), pg.inner_text("#lcNote"))
    pg.click("#lcHide")
    check("showing it again brings it back", wait(lambda: isinstance(discord.activity, dict) and discord.activity.get("state") == "Ranked", 5))
    pg.select_option("#lcMax", "0")
    pg.click("#lcChips .chip >> text=Ranked")                 # back to the clean card for the rest of this check
    wait(lambda: isinstance(discord.activity, dict) and not discord.activity.get("state") and "party" not in discord.activity, 5)
    # 4d. a card that feels alive: clickable, live player count, milestone moments (a Steam game)
    steam_game = {"uid": "steam:271590", "name": "Grand Theft Auto V", "steam_id": 271590, "source": "Steam",
                  "poster": "https://cdn/271590/library_600x900.jpg", "style": "poster", "timer": "elapsed", "keep_timer": True,
                  "status": "", "buttons": []}
    with m.lock:
        m.cfg["library"] = [steam_game] + [g for g in m.cfg.get("library", []) if g.get("uid") != steam_game["uid"]]
    m.start(dict(steam_game))
    wait(lambda: pg.evaluate("S && S.current && S.current.uid") == steam_game["uid"], 6)    # the panel has caught up
    m.icons.refresh()                                         # the background loop does this (it's off in this check)
    check("Discord's game list was fetched (no key)", bool(m.icons.index))
    m.start(dict(steam_game))
    check("the card comes from the game's own Discord app, so its logo shows beside your name",
          wait(lambda: m.ipc and m.ipc.client_id == T.GTA5_APP, 5), m.ipc and m.ipc.client_id)
    pg.evaluate("sel=null; preview()")                       # the preview follows the live game
    check("the panel shows that logo in the member list preview", wait(lambda: pg.is_visible("#pvMemIcon")
          and "app-icons/" + T.GTA5_APP in __import__("urllib.parse").parse.unquote(pg.get_attribute("#pvMemIcon", "src") or ""), 6),
          pg.get_attribute("#pvMemIcon", "src"))
    if shots:
        pg.locator(".dc-member").screenshot(path=os.path.join(shots, "4c2-member-icon.png"))
    pg.click("[data-page=settings]"); pg.wait_for_timeout(300)
    check("Settings: the game's logo is on by default", "on" in (pg.get_attribute("#s_gameicons", "class") or ""))
    pg.click("#s_gameicons")
    check("switching it off goes back to kosaksi.co's own app", wait(lambda: m.ipc and m.ipc.client_id == T.BUILT_IN_ID, 5)
          and wait(lambda: pg.is_visible("#pvMemQ") is False and not pg.is_visible("#pvMemIcon"), 3))
    check("the switch shows it's off", wait(lambda: "on" not in (pg.get_attribute("#s_gameicons", "class") or "").split(), 3))
    pg.click("#s_gameicons")
    check("and on again", wait(lambda: m.ipc and m.ipc.client_id == T.GTA5_APP, 5),
          (m.ipc and m.ipc.client_id, m.cfg.get("game_icons"), m._bad_apps, m.game and m.game.get("name")))
    check("a Steam game's card is clickable: the poster opens its Steam page",
          wait(lambda: isinstance(discord.activity, dict) and (discord.activity.get("assets") or {}).get("large_url")
               == "https://store.steampowered.com/app/271590", 3), discord.activity)
    pg.wait_for_timeout(2500)
    pg.evaluate("sel=null; go('customize')")
    pg.wait_for_selector("#plChips .chip", timeout=5000)
    check("Customize shows where a click on the card goes", pg.input_value("#c_link") == "steam")
    check("the live count asks Steam (no key) and shows the real number",
          wait(lambda: "412,318 on Steam now" in pg.inner_text("#plNote"), 5), pg.inner_text("#plNote"))
    check("five ways to show it, each with the real number",
          pg.locator("#plChips .chip").count() == 5 and "Playing with 412k others" in pg.inner_text("#plChips")
          and "One of 412,318 on Steam" in pg.inner_text("#plChips"), pg.inner_text("#plChips"))
    pg.click("#plChips .chip[data-v=others]")
    check("picking one shows it in the preview, under the name", pg.inner_text("#pvDetails") == "Playing with 412k others",
          pg.inner_text("#pvDetails"))
    pg.select_option("#c_link", "steamdb")
    check("the link can go to SteamDB instead", "steamdb.info/app/271590/charts" in pg.inner_text("#c_linkHint"))
    pg.select_option("#c_link", "custom")
    check("or to your own link", pg.is_visible("#c_linkUrl"))
    pg.fill("#c_linkUrl", "https://twitch.tv/shane")
    check("the preview marks what's clickable", "lnk" in (pg.get_attribute("#pvDetails", "class") or "")
          and "twitch.tv/shane" in (pg.get_attribute("#pvImg", "title") or ""))
    if shots:
        pg.locator("#aliveBox").scroll_into_view_if_needed()
        pg.screenshot(path=os.path.join(shots, "4d-alive-customize.png"))
    pg.click("#goLive")
    check("on Discord: the count under the name, clickable to your link",
          wait(lambda: isinstance(discord.activity, dict) and discord.activity.get("details") == "Playing with 412k others"
               and discord.activity.get("details_url") == "https://twitch.tv/shane", 5), discord.activity)
    # milestone moments: the first time playing a game
    with m.lock:
        m.cfg.update(moments_mode="card", moments_ready=True, moments_seen=[])
    fresh = m.check_moments()
    check("a milestone is found", fresh and fresh[0]["kind"] == "first", fresh)
    check("it takes the line under the name on Discord for a few minutes",
          wait(lambda: isinstance(discord.activity, dict) and "Grand Theft Auto V" in (discord.activity.get("details") or ""), 3),
          discord.activity)
    pg.wait_for_selector("#moment.on", timeout=6000)
    check("the app celebrates it in the corner", fresh and pg.inner_text("#momentText") == fresh[0]["text"]
          and "NEW GAME" in pg.inner_text("#momentTitle"), pg.inner_text("#moment"))
    check("and under the live controls", "Latest:" in pg.inner_text("#lcMoment"))
    pg.wait_for_timeout(700)
    if shots:
        pg.screenshot(path=os.path.join(shots, "4e-moment.png"))
    pg.click("#moment")
    check("a click puts it away", wait(lambda: not pg.locator("#moment.on").count(), 3))
    pg.click("[data-page=settings]"); pg.wait_for_timeout(300)
    check("Settings: milestone moments are on, on the card for 5 min",
          pg.input_value("#s_moments") == "card" and pg.input_value("#s_momentMin") == "5")
    pg.select_option("#s_momentMin", "10")
    check("how long it stays is saved", wait(lambda: m.cfg.get("moment_minutes") == 10, 3))
    pg.select_option("#s_moments", "app")
    check("in the app only takes it off the card straight away", wait(lambda: m.cfg.get("moments_mode") == "app"
          and isinstance(discord.activity, dict) and discord.activity.get("details") == "Playing with 412k others", 4),
          discord.activity)
    if shots:
        pg.locator("#s_moments").scroll_into_view_if_needed()
        pg.screenshot(path=os.path.join(shots, "4f-moments-setting.png"))
    with m.lock:
        m.cfg["moments_mode"] = "off"
        m.cfg["library"] = [g for g in m.cfg["library"] if g.get("uid") != steam_game["uid"]]
    m.stop()
    m._auto_detect()                                          # back to GTA VI, found running, for the rest of the check
    pg.evaluate("sel=null"); pg.click("[data-page=library]")
    wait(lambda: isinstance(discord.activity, dict) and discord.activity.get("name") == lib[0]["name"], 5)
    pg.wait_for_timeout(2500)

    # 4c. Year in review, with some of this year's play in the journal
    _Y = time.localtime().tm_year
    _T = lambda mo, d, h: time.mktime((_Y, mo, d, h, 0, 0, 0, 0, -1))
    with m.journal.lock:
        m.journal.data["sessions"] += [
            {"uid": lib[0]["uid"], "name": lib[0]["name"], "start": _T(3, 1, 20), "end": _T(3, 1, 23), "secs": 3 * 3600},
            {"uid": lib[0]["uid"], "name": lib[0]["name"], "start": _T(3, 2, 21), "end": _T(3, 2, 23), "secs": 2 * 3600},
            {"uid": "x:hades", "name": "Hades", "start": _T(7, 9, 14), "end": _T(7, 9, 15), "secs": 3600}]
    pg.click(".nav[data-page=year]")
    pg.wait_for_selector("#yrBox .ytile", timeout=5000)
    check("Year in review opens", "in games" in pg.inner_text("#yrBox") and "Your top games" in pg.inner_text("#yrBox"))
    check("with your top game first", pg.locator("#yrBox .ytop .tg b").first.inner_text() == lib[0]["name"])
    pg.wait_for_timeout(900)
    if shots:
        pg.screenshot(path=os.path.join(shots, "4c-year.png"))
    _saved = []
    with mock.patch.object(app, "save_share_image", lambda y, p: _saved.append((y, p)) or "/tmp/card.png"):
        pg.click("#yrSave")
        check("Save my card makes a picture", wait(lambda: bool(_saved), 8) and _saved[0][1].startswith("data:image/png;base64,")
              and len(_saved[0][1]) > 20000, _saved[:1] and len(_saved[0][1]))
    if _saved and shots:
        import base64 as _b64
        with open(os.path.join(shots, "4d-year-card.png"), "wb") as f:
            f.write(_b64.b64decode(_saved[0][1].split(",", 1)[1]))
    pg.click(".nav[data-page=library]")

    # 4g. Diary: rate, heart and review what you've played (works with no Friends server)
    os.environ.pop("KOSAKSI_SOCIAL_URL", None)
    pg.click(".nav[data-page=diary]")
    pg.wait_for_selector("#diList .di-row", timeout=5000)
    check("Diary lists the games you've played", lib[0]["name"] in pg.inner_text("#diList"), pg.inner_text("#diList")[:200])
    row = pg.locator("#diList .di-row", has_text=lib[0]["name"]).first
    row.locator("[data-act=review]").click()
    pg.wait_for_selector("#rv.on", timeout=3000)
    star = pg.locator("#rvStars i").nth(4)                       # the 5th star, left half: 4½ stars
    box = star.bounding_box()
    pg.mouse.click(box["x"] + box["width"] * 0.25, box["y"] + box["height"] / 2)
    check("half stars: the left half of the 5th star is 4½", pg.locator("#rvStars i.on").count() == 4
          and pg.locator("#rvStars i.half").count() == 1)
    pg.click("#rvHeart")
    pg.fill("#rvText", "Vice City never looked this good.")
    if shots:
        pg.screenshot(path=os.path.join(shots, "4g-review.png"))
    pg.click("#rvSave")
    check("the rating, heart and review are kept", wait(lambda: (m.cfg.get("diary") or {}).get(lib[0]["uid"], {}).get("rating") == 9
          and m.cfg["diary"][lib[0]["uid"]]["liked"] and "Vice City" in m.cfg["diary"][lib[0]["uid"]]["review"], 4),
          (m.cfg.get("diary") or {}).get(lib[0]["uid"]))
    pg.wait_for_timeout(300)
    pg.locator("#diList .di-row", has_text=lib[0]["name"]).first.locator("[data-act=pin]").click()
    check("pinned to your top 4", wait(lambda: pg.locator("#diTop .slot.full").count() == 1, 3))
    pg.click("#diFilter .chip[data-f=reviewed]")
    check("filters: only reviewed games", pg.locator("#diList .di-row").count() == 1)
    pg.click("#diFilter .chip[data-f=all]")
    pg.wait_for_timeout(600)
    if shots:
        pg.screenshot(path=os.path.join(shots, "4h-diary.png"))
    pg.click(".nav[data-page=friends]")
    pg.wait_for_timeout(500)
    check("Friends says it's coming soon while there's no server", "coming soon" in pg.inner_text("#frBox"))

    # 4i. Friends, against the real server (server/worker.js) running on this computer
    if social_server.node():
        ME = {"id": "100000000000000001", "username": "shane", "global_name": "Shane", "avatar": None}
        SHIVA = {"id": "100000000000000002", "username": "shiva", "global_name": "Shiva", "avatar": None}
        srv = social_server.SocialServer({m.cfg["auth"]["access_token"]: ME, "shiva-token": SHIVA})
        os.environ["KOSAKSI_SOCIAL_URL"] = srv.url
        try:
            shiva = social.Client({}, lambda: None)
            shiva.join("shiva-token")
            shiva.request("PUT", "/v1/logs/steam%3A1145360", {"name": "Hades", "poster": "https://cdn/hades.jpg", "rating": 9,
                                                              "liked": True, "review": "One more run. Always one more run.", "hours": 61})
            shiva.request("PUT", "/v1/logs/steam%3A367520", {"name": "Hollow Knight", "rating": 10, "hours": 40})
            shiva.request("PUT", "/v1/me", {"bio": "Roguelikes and long nights.", "top4": [{"uid": "steam:1145360", "name": "Hades",
                          "poster": "https://cdn/hades.jpg"}], "stats": {"hours": 412, "games": 23, "dna": "Zagreus"},
                          "now_playing": {"uid": "steam:2868840", "name": "Slay the Spire 2", "poster": "https://cdn/sts2.jpg"}})
            pg.click(".nav[data-page=diary]"); pg.click(".nav[data-page=friends]")
            pg.wait_for_selector("#frJoin", timeout=5000)
            check("Friends explains what joining shares", "Join with Discord" in pg.inner_text("#frBox")
                  and "never while it's hidden" in pg.inner_text("#frBox"))
            if shots:
                pg.screenshot(path=os.path.join(shots, "4i-friends-join.png"))
            pg.click("#frJoin")
            check("joining uses the Discord login you already have", wait(lambda: m.social.joined, 5))
            pg.wait_for_selector("#frQ", timeout=5000)
            pg.fill("#frQ", "shiv")
            pg.wait_for_selector("#frRes [data-follow]", timeout=5000)
            pg.click("#frRes [data-follow]")
            check("follow someone by their Discord name", wait(lambda: shiva.request("GET", "/v1/me")["followers"] == 1, 4))
            check("your diary was shared when you joined", wait(lambda: any(
                l["review"] == "Vice City never looked this good." for l in
                shiva.request("GET", "/v1/users/" + ME["id"])["logs"]), 6))
            pg.click(".fr-tabs .chip[data-t=feed]")
            pg.wait_for_selector("#frBody .fr-item", timeout=5000)
            txt = pg.inner_text("#frBody")
            check("the feed shows their review and stars", "One more run" in txt and "Hades" in txt, txt[:300])
            check("and what they're playing now", "Slay the Spire 2" in txt and "LIVE" in txt)
            pg.locator("#frBody [data-like]").first.click()
            check("like a review", wait(lambda: any(l["likes"] == 1 for l in shiva.request("GET", "/v1/me")["logs"]), 4))
            pg.wait_for_timeout(700)
            if shots:
                pg.screenshot(path=os.path.join(shots, "4j-friends-feed.png"))
            pg.locator("#frBody [data-user]").first.click()
            pg.wait_for_selector(".fr-pp .head", timeout=5000)
            txt = pg.inner_text("#frBody")
            check("their profile: top 4, totals, bio, diary", "Roguelikes and long nights." in txt and "412" in txt
                  and "Hollow Knight" in txt and pg.locator(".fr-pp .grid4 div[title]").count() == 1, txt[:300])
            pg.wait_for_timeout(600)
            if shots:
                pg.screenshot(path=os.path.join(shots, "4k-friends-profile.png"))
            check("friends see what you're playing", wait(lambda: any(
                u["id"] == ME["id"] for u in (shiva.request("PUT", "/v1/follows/" + ME["id"]) and shiva.request("GET", "/v1/feed"))["playing"]), 4))
            pg.click(".fr-tabs .chip[data-t=me]")
            pg.wait_for_selector("#frLeave", timeout=5000)
            pg.once("dialog", lambda d: d.accept())
            pg.click("#frLeave")
            check("leave Friends deletes you there", wait(lambda: not m.social.joined
                  and not shiva.request("GET", "/v1/search?q=shane")["users"], 5))
        finally:
            os.environ.pop("KOSAKSI_SOCIAL_URL", None)
            srv.close()
    else:
        print("SKIP Friends against the real server: Node.js 22 isn't installed")

    # 4l. your main: a character you play as, from Character DNA's cast, everywhere or per game
    pg.click(".nav[data-page=library]"); pg.wait_for_timeout(300)
    pg.click("#mainChip")
    pg.wait_for_selector("#mp.on .mp-card", timeout=5000)
    check("the main picker shows the whole cast", pg.locator("#mp .mp-card").count() == len(app.dna.CHARACTERS))
    pg.fill("#mpQ", "last of us")
    check("search by character or game", pg.locator("#mp .mp-card").count() == 1 and "Ellie" in pg.inner_text("#mpBody"))
    pg.fill("#mpQ", "")
    pg.dispatch_event("#mpQ", "input")
    pg.wait_for_timeout(500)
    if shots:
        pg.screenshot(path=os.path.join(shots, "4l-main-picker.png"))
    pg.click("#mpBadge")
    check("the main picker's card switch flips", wait(lambda: "on" not in (pg.get_attribute("#mpBadge", "class") or "").split(), 3)
          and m.cfg.get("main_badge") is False)
    pg.click("#mpBadge")
    wait(lambda: "on" in (pg.get_attribute("#mpBadge", "class") or "").split() and m.cfg.get("main_badge") is True, 3)
    pg.click("#mp .mp-card[data-id=ellie]")
    check("pick a main", wait(lambda: m.cfg.get("main") == "ellie", 4))
    check("the app shows your main", wait(lambda: pg.inner_text("#mainChipName") == "Ellie", 4)
          and pg.evaluate("document.body.classList.contains('has-main')"))
    check("and so does your Discord card", wait(lambda: isinstance(discord.activity, dict) and
          (discord.activity.get("assets") or {}).get("small_text") == "Main: Ellie · The Last of Us", 6), discord.activity)
    pg.wait_for_timeout(800)
    if shots:
        pg.screenshot(path=os.path.join(shots, "4m-main-app.png"))
    pg.evaluate("sel=null; go('customize')")
    pg.wait_for_selector("#gmNow b", timeout=5000)
    check("Customize: your main in this game, Ellie until you pick one", "Ellie" in pg.inner_text("#gmNow"))
    pg.click("#gmPick")
    pg.wait_for_selector("#mp.on .mp-card", timeout=5000)
    check("for this game: titled for it, with the whole cast to pick from (GTA VI has no cast member yet)",
          "YOUR MAIN IN GRAND THEFT AUTO VI" in pg.inner_text("#mpKicker") and "THE CAST" in pg.inner_text("#mpBody")
          and pg.locator("#mp .mp-card").count() == len(app.dna.CHARACTERS), pg.inner_text("#mpBody")[:120])
    pg.click("#mp .mp-card[data-id=cj]")
    check("a main for just this game", wait(lambda: (next((g for g in m.cfg.get("library", []) if g.get("uid") == lib[0]["uid"]), {})
          .get("main") == "cj") and m.cfg.get("main") == "ellie", 4))
    check("which is the one on the card while it's live", wait(lambda: isinstance(discord.activity, dict) and
          ((discord.activity.get("assets") or {}).get("small_text") or "").startswith("Main: CJ"), 6), discord.activity)
    pg.wait_for_timeout(600)
    if shots:
        pg.locator("#gmBox").scroll_into_view_if_needed()
        pg.screenshot(path=os.path.join(shots, "4n-main-per-game.png"))
    m.set_main("", uid=lib[0]["uid"])
    m.set_main("")                                            # back to no main for the rest of the check
    pg.click(".nav[data-page=library]")

    # 5. customise it
    pg.locator("#libGrid .card").first.click()
    pg.wait_for_timeout(500)
    check("clicking a game opens Customize", pg.is_visible("#p-customize"))
    # the live controls above changed this game's saved status and party; the library cards weren't redrawn,
    # so a card must open the latest copy, or Customize (and Save) would bring back the old party size
    check("a game opens with its latest live changes, not an old copy",
          pg.evaluate("() => [sel.status||'', +sel.party_max||0]") == ["", 0], pg.evaluate("() => [sel.status, sel.party_max]"))
    pg.click("#statusChips .chip >> text=Story Mode")
    check("preview updates instantly", wait(lambda: pg.inner_text("#pvState") == "Story Mode", 3), pg.inner_text("#pvState"))
    _t0 = time.time()
    pg.click("#goLive")
    _ok = wait(lambda: isinstance(discord.activity, dict) and discord.activity.get("state") == "Story Mode", 15)
    check("Go live sends the change to Discord", _ok,
          (discord.activity, pg.evaluate("JSON.stringify({sel:sel&&sel.status, box:$('#c_status').value, btn:$('#goLive').innerText, toast:$('#toast').innerText})")))
    pg.click("#styleSeg button[data-v=off]") if pg.locator("#styleSeg button[data-v=off]").count() else None
    pg.click("#timerSeg button[data-v=off]")
    check("hidden timer hides it in preview", not pg.is_visible("#pvTime"))
    pg.click("#timerSeg button[data-v=elapsed]")

    # 5b. Letterboxd-style: ••• on the game → Change poster
    COVER = "https://upload.wikimedia.org/wikipedia/en/4/46/Grand_Theft_Auto_VI.png"
    pg.evaluate("fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sgdb_key:'sgdbkey'})})")
    pg.evaluate("refresh()")
    pg.click("[data-page=library]")
    pg.wait_for_timeout(600)

    def open_menu_item(card_text, item):
        card = pg.locator("#libGrid .card", has_text=card_text).first
        card.hover()
        card.locator(".dots").click()
        pg.wait_for_selector("#menu.on", timeout=3000)
        pg.locator("#menu button", has_text=item).click()

    open_menu_item("Grand Theft Auto VI", "Change poster")
    pg.wait_for_selector("#pp.on", timeout=4000)
    check("picker says 'Select your preferred poster' for the game", pg.inner_text("#lbKicker").lower() == "select your preferred poster" and pg.inner_text("#lbTitle") == "Grand Theft Auto VI")
    pg.wait_for_selector("#ppGrid .pp", timeout=8000)
    first = pg.locator("#ppGrid .pp").first
    check("the current poster comes first and is marked CURRENT", first.get_attribute("data-u") == COVER and "CURRENT" in first.inner_text())
    check("nothing to save or reset yet", pg.is_disabled("#ppSave") and pg.is_disabled("#ppReset") and "default" in pg.inner_text("#ppState"))
    pg.click("#ppTabs button[data-k=community]")
    check("community covers listed", pg.locator("#ppGrid .pp").count() == 2 and "SteamGridDB" in pg.inner_text("#ppGrid"))
    if shots:
        pg.screenshot(path=os.path.join(shots, "6-poster-picker.png"))
    pg.locator("#ppGrid .pp").nth(1).click()
    check("picking one marks it and enables Save", pg.locator("#ppGrid .pp.on").count() == 1 and not pg.is_disabled("#ppSave") and "Not saved" in pg.inner_text("#ppState"))
    check("preview shows the picked poster", "grid/b.png" in pg.eval_on_selector("#ppPrev", "e => e.style.backgroundImage"))
    pg.click("#ppSave")
    pg.wait_for_selector("#pp.on", state="hidden", timeout=4000)
    check("saved as your preferred poster", T.read_json(app.CONFIG_PATH)["library"][0]["custom_image"] == "https://cdn2.steamgriddb.com/grid/b.png")
    check("live Discord card switches poster at once", wait(lambda: discord.activity.get("assets", {}).get("large_image") == "https://cdn2.steamgriddb.com/grid/b.png"), discord.activity.get("assets"))
    pg.wait_for_timeout(400)
    check("game is marked as customized", pg.locator("#libGrid .card", has_text="Grand Theft Auto VI").locator(".cust").count() == 1)
    pg.locator("#libBar .chip", has_text="Customized").click()
    check("Customized filter lists it", pg.locator("#libGrid .card").count() == 1)
    pg.locator("#libBar .chip", has_text="All").click()
    # reopen: Current and Default are both marked; reset goes back
    open_menu_item("Grand Theft Auto VI", "Change poster")
    pg.wait_for_selector("#ppGrid .pp", timeout=8000)
    check("your choice is CURRENT and the official cover is DEFAULT",
          "CURRENT" in pg.locator("#ppGrid .pp[data-u='https://cdn2.steamgriddb.com/grid/b.png']").inner_text()
          and "DEFAULT" in pg.locator(f"#ppGrid .pp[data-u='{COVER}']").inner_text())
    pg.click("#ppReset")
    pg.wait_for_selector("#pp.on", state="hidden", timeout=4000)
    check("Reset to default brings back the official poster", T.read_json(app.CONFIG_PATH)["library"][0]["custom_image"] == "" and
          wait(lambda: discord.activity.get("assets", {}).get("large_image") == COVER))

    # kosaksi.co designs made from the game's own art
    open_menu_item("Grand Theft Auto VI", "Change poster")
    pg.wait_for_selector("#pp.on", timeout=4000)
    pg.click("#ppTabs button[data-k=designs]")
    pg.wait_for_selector("#ppMade .pp", timeout=10000)
    names = pg.locator("#ppMade .pp .name").all_inner_texts()
    check("designs posters from the game's own art", len(names) >= 5, names)
    check("the game's real art was fetched through kosaksi.co", any("Grand_Theft_Auto_VI" in u for u in fetched), fetched[:3])
    pg.locator("#ppMade .pp", has_text="Duotone").click()
    check("a design previews on the card", "data:image/jpeg" in pg.eval_on_selector("#ppPrev", "e => e.style.backgroundImage"))
    first = pg.eval_on_selector("#ppMade .pp img", "e => e.src")
    pg.click("#ppFont button[data-v=retro]")
    pg.wait_for_function("s => document.querySelector('#ppMade .pp img') && document.querySelector('#ppMade .pp img').src !== s", arg=first, timeout=6000)
    check("changing the name style redraws the designs", True)
    pg.locator("#ppMade .pp", has_text="Duotone").click()
    n_up = len(uploads)
    pg.click("#ppSave")
    pg.wait_for_selector("#pp.on", state="hidden", timeout=6000)
    import struct as _st2
    made = uploads[-1] if len(uploads) > n_up else b""
    def jpeg_size(b):
        i = 2
        while i < len(b) - 9:
            if b[i] == 0xFF and b[i + 1] in (0xC0, 0xC2):
                return _st2.unpack(">HH", b[i + 5:i + 9])[::-1]
            i += 2 + _st2.unpack(">H", b[i + 2:i + 4])[0]
        return None
    check("saved design is a full 600x900 poster", made.startswith(b"\xff\xd8") and jpeg_size(made) == (600, 900), jpeg_size(made))
    # your own image
    open_menu_item("Grand Theft Auto VI", "Change poster")
    pg.wait_for_selector("#pp.on", timeout=4000)
    pg.click("#ppTabs button[data-k=yours]")
    n_own = len(uploads)
    pg.set_input_files("#ppFile", PNG)
    pg.wait_for_timeout(400)
    check("own image previews before upload", "data:image/png" in pg.eval_on_selector("#ppPrev", "e => e.style.backgroundImage"))
    pg.click("#ppSave")
    pg.wait_for_selector("#pp.on", state="hidden", timeout=4000)
    own_url = "https://files.catbox.moe/mine%d.png" % len(uploads)
    check("own image uploaded once and used", len(uploads) == n_own + 1 and T.read_json(app.CONFIG_PATH)["library"][0]["custom_image"] == own_url)
    check("Discord shows your own image", wait(lambda: discord.activity.get("assets", {}).get("large_image") == own_url))

    # backdrop
    open_menu_item("Grand Theft Auto VI", "Change backdrop")
    pg.wait_for_selector("#pp.on", timeout=4000)
    check("picker says 'Select your preferred backdrop'", pg.inner_text("#lbKicker").lower() == "select your preferred backdrop")
    pg.wait_for_selector("#ppGrid .pp.wide", timeout=8000)
    check("backdrops are wide images", pg.locator("#ppGrid .pp.wide").count() >= 1 and pg.is_visible("#ppPrevBack") and not pg.is_visible("#ppPrevPoster"))
    pg.locator("#ppGrid .pp", has_text="SteamGridDB").first.click()
    frames_before = len(discord.frames)
    pg.click("#ppSave")
    pg.wait_for_selector("#pp.on", state="hidden", timeout=4000)
    check("backdrop saved", T.read_json(app.CONFIG_PATH)["library"][0].get("backdrop") == "https://cdn2.steamgriddb.com/hero/c.png")
    check("backdrop isn't sent to Discord", len(discord.frames) == frames_before)
    pg.locator("#libGrid .card", has_text="Grand Theft Auto VI").first.click()
    pg.wait_for_timeout(500)
    check("game page shows the backdrop, poster and name", "hero/c.png" in pg.eval_on_selector("#gpage", "e => e.style.backgroundImage")
          and pg.inner_text("#gTitle") == "Grand Theft Auto VI" and own_url in pg.eval_on_selector("#gPoster", "e => e.style.backgroundImage"))
    check("profile preview uses the backdrop", "hero/c.png" in pg.eval_on_selector("#pvBanner", "e => e.style.backgroundImage"))
    if shots:
        pg.screenshot(path=os.path.join(shots, "10-game-page.png"))
    pg.click("#gReset")
    pg.wait_for_timeout(800)
    lib0 = T.read_json(app.CONFIG_PATH)["library"][0]
    check("Reset on the game page clears both", lib0["custom_image"] == "" and lib0["backdrop"] == "")

    # 5b+. poster rotation: ↻ two posters, then "Every hour"
    pg.click("[data-page=library]"); pg.wait_for_timeout(300)
    open_menu_item("Grand Theft Auto VI", "Change poster")
    pg.wait_for_selector("#ppGrid .pp .rotb", state="attached", timeout=8000)
    urls = []
    for kind in ("posters", "gifs"):                     # one poster and one GIF take turns
        pg.click('#ppKind button[data-v="%s"]' % kind); pg.wait_for_timeout(300)
        u_ = pg.eval_on_selector_all("#ppGrid .pp[data-u]", "els => els.map(e => e.dataset.u).filter(u => u.startsWith('https://'))")[0]
        pg.locator('#ppGrid .pp[data-u="%s"]' % u_).hover()
        pg.locator('#ppGrid .pp[data-u="%s"] .rotb' % u_).click()
        pg.wait_for_timeout(300)
        urls.append(u_)
    check("↻ adds posters to the rotation", len(urls) == 2 and T.read_json(app.CONFIG_PATH)["library"][0].get("rotation") == urls
          and pg.locator("#ppGrid .rotb.on").count() == 1 and urls[1].endswith(".gif"),
          repr((urls, T.read_json(app.CONFIG_PATH)["library"][0].get("rotation"), T.read_json(app.CONFIG_PATH)["library"][0].get("name"), pg.locator("#ppGrid .rotb.on").count())))
    check("clicking ↻ doesn't pick the poster", pg.is_disabled("#ppSave"))
    pg.click('#ppKind button[data-v="posters"]'); pg.wait_for_timeout(300)
    check("Posters don't mix in GIFs", "moving.gif" not in pg.inner_html("#ppGrid"))
    pg.click('#ppKind button[data-v="gifs"]'); pg.wait_for_timeout(300)
    check("GIFs: animated posters come first", pg.locator("#ppGrid .pp .badge.anim").count() >= 1 and "moving.gif" in pg.inner_html("#ppGrid"))
    pg.click('#ppTabs button[data-k="gifsearch"]'); pg.wait_for_timeout(300)
    check("GIFs: a GIF search tab, powered by KLIPY", "static.klipy.com/md.gif" in pg.inner_html("#ppGrid") and "KLIPY" in pg.inner_text("#ppGrid")
          and "moving.gif" not in pg.inner_html("#ppGrid"))
    if shots:
        pg.locator("#pp .sheet").screenshot(path=os.path.join(shots, "11d-gif-search.png"))
    pg.click('#ppTabs button[data-k="glow"]'); pg.wait_for_timeout(300)
    check("GIFs: glowing versions of your poster", pg.locator("#ppGrid .pp.glow").count() == 5)
    if shots:
        pg.locator("#pp .sheet").screenshot(path=os.path.join(shots, "11c-glow.png"))
    pg.locator('#ppGrid .pp.glow[data-glow="ice"]').click()
    check("picking a glow can be saved", not pg.is_disabled("#ppSave"))
    pg.click('#ppTabs button[data-k="gifyours"]'); pg.wait_for_timeout(200)
    check("GIFs: paste or upload your own GIF", pg.is_visible("#ppYours") and "gif" in pg.get_attribute("#ppLink", "placeholder"))
    pg.click('#ppKind button[data-v="posters"]'); pg.wait_for_timeout(200)
    pg.click("#ppClose"); pg.wait_for_selector("#pp.on", state="hidden", timeout=4000)
    pg.locator("#libGrid .card", has_text="Grand Theft Auto VI").first.click()
    pg.click("[data-page=customize]"); pg.wait_for_timeout(400)
    check("Customize offers rotation", pg.is_visible("#rotWrap") and pg.locator("#rotThumbs i").count() == 2)
    pg.click('#rotSeg button[data-v="hour"]'); pg.wait_for_timeout(500)
    check("every hour is saved", T.read_json(app.CONFIG_PATH)["library"][0].get("rotate") == "hour")
    check("the preview shows a poster from the rotation", any(x in pg.eval_on_selector("#pvImg", "e => e.src") for x in urls))
    pg.click('#rotSeg button[data-v="off"]'); pg.wait_for_timeout(400)
    pg.click("[data-page=library]")

    # 5c. a custom game that isn't in any database
    pg.click("[data-page=library]")
    pg.click("#addCustom")
    pg.wait_for_selector("#cg.on", timeout=3000)
    pg.fill("#cgName", "Our SMP")
    pg.fill("#cgStatus", "Survival · Day 120")
    pg.click("#cgPoster")
    pg.wait_for_selector("#pp.on", timeout=4000)
    pg.click("#ppTabs button[data-k=designs]")
    pg.wait_for_selector("#ppGrid [data-theme]", timeout=6000)
    check("16 theme designs to pick from", pg.locator("#ppGrid [data-theme]").count() >= 16)
    try:
        pg.wait_for_function("[...document.querySelectorAll('#ppGrid [data-theme] img')].filter(i=>i.complete&&i.naturalWidth===600).length >= 4", timeout=5000)
        loaded = True
    except Exception:
        loaded = False
    check("theme designs load (the ones on screen)", loaded)
    pg.uncheck("#ppTitleOn")
    pg.locator("#ppGrid [data-theme=synthwave]").click()
    check("picking a theme previews it", "/posters/synthwave.png" in pg.eval_on_selector("#ppPrev", "e => e.style.backgroundImage"))
    pg.check("#ppTitleOn")
    pg.wait_for_function("document.querySelector('#ppPrev').style.backgroundImage.includes('data:image/png')", timeout=4000)
    check("name overlay previews live", True)
    if shots:
        pg.screenshot(path=os.path.join(shots, "8-builtin.png"))
    n_up = len(uploads)
    pg.click("#ppSave")
    pg.wait_for_selector("#pp.on", state="hidden", timeout=4000)
    made = uploads[-1] if len(uploads) > n_up else b""
    check("titled theme is a full 600x900 image", made.startswith(b"\x89PNG") and _st2.unpack(">II", made[16:24]) == (600, 900))
    pg.click("#cgPoster")
    pg.wait_for_selector("#pp.on", timeout=4000)
    pg.click("#ppTabs button[data-k=designs]")
    pg.uncheck("#ppTitleOn")
    pg.locator("#ppGrid [data-theme=aurora]").click()
    n_up = len(uploads)
    pg.click("#ppSave")
    pg.wait_for_selector("#pp.on", state="hidden", timeout=4000)
    check("plain theme goes up once as the bundled image, never as a GitHub link", len(uploads) == n_up + 1 and
          "githubusercontent" not in pg.eval_on_selector("#cgPoster", "e => e.style.backgroundImage"))
    pg.click("#cgPoster")
    pg.wait_for_selector("#pp.on", timeout=4000)
    pg.click("#ppTabs button[data-k=yours]")
    pg.fill("#ppLink", "https://example.com/smp.png")
    pg.click("#ppSave")
    pg.wait_for_selector("#pp.on", state="hidden", timeout=4000)
    check("custom game shows the chosen picture", "smp.png" in pg.eval_on_selector("#cgPoster", "e => e.style.backgroundImage"))
    if shots:
        pg.screenshot(path=os.path.join(shots, "7-custom-game.png"))
    pg.click("#cgSave")
    pg.wait_for_selector("#cg.on", state="hidden", timeout=4000)
    lib = T.read_json(app.CONFIG_PATH)["library"]
    smp = next((g for g in lib if g["name"] == "Our SMP"), None)
    check("custom game saved", smp and smp["source"] == "Custom" and smp["custom_image"] == "https://example.com/smp.png", smp)
    pg.wait_for_timeout(500)
    check("custom game in My Games", "Our SMP" in pg.inner_text("#libGrid") and "Custom" in pg.inner_text("#libGrid"))
    pg.locator("#libGrid .card", has_text="Our SMP").click()
    pg.wait_for_timeout(400)
    pg.click("#goLive")
    check("custom game goes live on Discord", wait(lambda: discord.activity.get("name") == "Our SMP" and
          discord.activity.get("state") == "Survival · Day 120" and
          discord.activity.get("assets", {}).get("large_image") == "https://example.com/smp.png"), discord.activity)
    pg.click("#gChangePoster")
    pg.wait_for_selector("#pp.on", timeout=4000)
    pg.wait_for_selector("#ppGrid .pp", timeout=6000)
    check("Change poster works from the game page too", pg.locator("#ppGrid .pp").count() >= 1)
    pg.keyboard.press("Escape")
    pg.wait_for_selector("#pp.on", state="hidden", timeout=3000)
    # wizard shortcut
    pg.click("[data-page=library]")
    pg.click("#addExe")
    pg.wait_for_selector("#ag.on", timeout=4000)
    pg.click("#agSystem")
    pg.wait_for_selector("#wiz.on", timeout=4000)
    pg.fill("#wizName", "My Homebrew Game")
    pg.click("#wizCustom")
    pg.wait_for_selector("#cg.on", timeout=3000)
    check("'Add it as a custom game' carries the name and program over",
          pg.input_value("#cgName") == "My Homebrew Game" and pg.input_value("#cgExe") == "GTA6.exe")
    pg.click("#cgClose")
    # back to the linked game for the rest of the checks
    lib = T.read_json(app.CONFIG_PATH)["library"]
    gta = next(g for g in lib if g.get("exe") == "GTA6.exe")
    pg.evaluate("g => fetch('/api/start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({game:g})}).then(r => r.status)", gta)
    wait(lambda: m.game and m.game.get("exe") == "GTA6.exe")
    pg.wait_for_timeout(3500)   # let the panel's next refresh see it

    # 6. Stop while the game runs stays stopped
    pg.click("#stopLive")
    check("Stop clears the profile", wait(lambda: discord.activity is None), (discord.activity, m.game and m.game.get("name"), pg.is_visible("#pp.on"), pg.is_visible("#cg.on"), pg.is_visible("#wiz.on")))
    m._auto_detect()
    check("Stop is not undone while the game is still open", m.game is None)

    # 7. close and reopen the game
    procs.clear(); m._auto_detect(); procs.add("gta6.exe"); m._auto_detect()
    check("next launch shows again", isinstance(discord.activity, dict))
    procs.clear(); m._auto_detect()
    check("closing the game clears the profile", wait(lambda: discord.activity is None))
    pg.click("[data-page=library]")
    pg.wait_for_timeout(3500)
    check("LIVE badge clears after the game closes", "LIVE" not in pg.inner_text("#liveBadge") and "LIVE" not in pg.inner_text("#libGrid"))

    # 7b. updates: a newer version is published
    rels = [T._rel("v9.0.0", "## New\n- **Faster** posters\n- Fixed *login* on Windows"), T._rel(app.APP_VERSION, "- Updates page")]
    with mock.patch.object(updater, "_get_json", lambda url, timeout=15: [dict(r) for r in rels]):
        pg.click("[data-page=updates]")
        pg.click("#uCheck")
        pg.wait_for_function("document.querySelector('#uTitle').textContent.includes('9.0.0')", timeout=6000)
        check("Updates page shows the new version", "Version 9.0.0 is available" in pg.inner_text("#uTitle"))
        check("release notes are shown nicely", pg.locator("#uNotes b", has_text="Faster").count() == 1 and pg.locator("#uNotes i", has_text="login").count() == 1)
        check("history lists both versions, the installed one marked", pg.locator("#uHist details").count() == 2 and "INSTALLED" in pg.inner_text("#uHist"))
        check("a dot on Updates in the menu", pg.is_visible("#uDot"))
        check("from source code it offers the download page", pg.inner_text("#uAction") == "Download")
        pg.wait_for_selector("#soonBox .soon", timeout=12000)
        soon = pg.inner_text("#soonList")
        check("Coming soon lists the planned features (Character DNA shipped in 1.5.0)",
              pg.locator("#soonList .soon").count() == 3 and all(t in soon for t in ("Playtime stats", "Poster rotation", "Shareable card"))
              and "Character DNA" not in soon)
        if shots:
            pg.screenshot(path=os.path.join(shots, "12-updates.png"))
            pg.wait_for_timeout(1200)
            pg.locator("#soonBox").screenshot(path=os.path.join(shots, "12b-coming-soon.png"))
        _next = (app.updater.clean_roadmap(T.read_json(os.path.join(T.ROOT, "web", "roadmap.json"))) or {}).get("next")
        _counting = bool(_next and _next["ts"] > time.time())
        _just_out = bool(_next and not _counting and _next["ts"] > time.time() - 6 * 3600 + 60)   # "it's here" for 6 hours
        if _counting:      # a launch is set in the built-in list: its countdown shows, with its title
            check("the countdown to the next launch shows", pg.is_visible("#cdBox") and _next["title"] in pg.inner_text("#cdBox"))
        elif _just_out:
            check("a launch from the last few hours still shows that it's here", pg.is_visible("#cdBox") and "It's here" in pg.inner_text("#cdBox"))
        else:
            check("no countdown until the next launch is set", not pg.is_visible("#cdBox"))
        check("each planned feature has its own moving preview",
              all(pg.locator("#soonList " + c).count() == 1 for c in (".pv-stats", ".pv-rot", ".pv-share")))
        check("no emojis anywhere in Coming soon", not __import__("re").search("[\U0001F000-\U0001FAFF\u2600-\u27BF]", pg.inner_text("#soonBox") + pg.inner_text("#soonStrip")))
        # after the launch: a copy that a later check found up to date says it has the update, not that it's fetching one
        _have = pg.evaluate("""() => { const keepN = NEXT, keepU = U, now = Math.floor(Date.now()/1000);
            showNext({ts: now - 60, title: "Test launch", items: []});
            U = {...keepU, state: "uptodate", checked_at: now}; cdTick(); const a = $("#cdWhen").innerText;
            U = {...keepU, state: "uptodate", checked_at: now - 3600}; cdTick(); const b = $("#cdWhen").innerText;
            U = keepU; showNext(keepN); if(!keepN) clearInterval(cdTimer);
            return [a, b]; }""")
        check("after a launch an up-to-date copy says it already has the update", "you have it" in _have[0] and "fetching" not in _have[0], _have)
        check("after a launch a copy not yet checked says the update is on its way", "fetching" in _have[1], _have)
        pg.click("[data-page=library]")
        check("My Games tells you features are coming", pg.is_visible("#soonStrip") and "coming soon" in pg.inner_text("#soonStrip").lower()
              and (("Next update in" in pg.inner_text("#soonStrip")) == _counting), pg.inner_text("#soonStrip"))
        if shots:
            pg.wait_for_timeout(600)
            pg.locator("#soonStrip").screenshot(path=os.path.join(shots, "12c-coming-soon-strip.png"))
        pg.click("#soonStripGo")
        check("the teaser opens the Coming soon list", pg.is_visible("#p-updates") and pg.is_visible("#soonBox"))
        pg.click("[data-page=library]")
        pg.click("#soonStripX")
        reopen()
        check("hiding the teaser keeps it hidden", not pg.is_visible("#soonStrip"))
        pg.click("[data-page=updates]")
        pg.click("[data-page=library]")
        check("My Games shows the update banner", pg.is_visible("#uBanner") and "9.0.0" in pg.inner_text("#uBanner"))
        pg.click("#uBanGo")
        check("the banner opens Updates", pg.is_visible("#p-updates"))
        check("automatic installs are on by default (greyed out when run from source)",
              "on" in pg.get_attribute("#uAutoInstall", "class") and pg.is_disabled("#uAutoInstall"))
        pg.click("#uAuto")
        pg.wait_for_timeout(300)
        check("automatic checks can be turned off", T.read_json(app.CONFIG_PATH)["updates"]["auto_check"] is False)
        pg.click("#uAuto")

    # 8. search (logged in)
    pg.click("[data-page=discover]")
    pg.fill("#q", "gta")
    pg.click("#searchForm button")
    pg.wait_for_timeout(800)
    check("search shows results", pg.locator("#results .card").count() >= 2)
    # any game, any platform, as you type (no button press)
    games_db._WD_CACHE.clear()
    with mock.patch.object(games_db, "_get_json", T.fake_wd):
        pg.fill("#q", "")
        pg.type("#q", "bgmi", delay=60)
        pg.wait_for_function("document.querySelector('#results .card .meta b') && document.querySelector('#results .card .meta b').textContent==='Battlegrounds Mobile India'", timeout=6000)
        check("typing finds a mobile game by its nickname, no button needed", True)
        check("results show the game's platforms", pg.locator("#results .card").first.locator(".plats i").all_inner_texts() == ["iOS", "Android"])
        if shots:
            pg.screenshot(path=os.path.join(shots, "11-search-any-game.png"))
        pg.fill("#q", "gta 5")
        pg.wait_for_function("document.querySelector('#results .card .meta b') && document.querySelector('#results .card .meta b').textContent==='Grand Theft Auto V'", timeout=6000)
        check("console + PC game shows PC, PS5, Xbox...", pg.locator("#results .card").first.locator(".plats i").all_inner_texts()[:3] == ["PC", "PS5", "Xbox Series X|S"])
        pg.fill("#q", "qqqzzz")
        pg.wait_for_selector("#asCustom", timeout=6000)
        pg.click("#asCustom")
        pg.wait_for_selector("#cg.on", timeout=3000)
        check("nothing found offers to add it as a custom game", pg.input_value("#cgName") == "qqqzzz")
        pg.click("#cgClose")

    # 8b. about the game + poster choices
    def fake_both(url, timeout=10, headers=None):
        if "wbsearchentities" in url or "list=search" in url:
            return T.fake_wd(url, timeout, headers)
        return T.fake_info(url, timeout, headers)
    games_db._WD_CACHE.clear(); games_db._INFO_CACHE.clear()
    with mock.patch.object(games_db, "_get_json", fake_both):
        pg.click("[data-page=discover]")
        pg.fill("#q", "gta 5")
        pg.wait_for_function("document.querySelector('#results .card .meta b') && document.querySelector('#results .card .meta b').textContent==='Grand Theft Auto V'", timeout=6000)
        pg.locator("#results .card").first.click()
        pg.wait_for_function("document.querySelector('#gSyn').textContent.includes('Rockstar North')", timeout=8000)
        check("the game page shows a synopsis", "seventh main entry" in pg.inner_text("#gSyn"))
        facts = pg.inner_text("#gFacts")
        check("and its developer, publisher, year and platforms", all(w in facts for w in ("Rockstar North", "Rockstar Games", "2013", "PS5")))
        check("with where it's from", "Wikipedia" in pg.inner_text("#gSrc"))
        pg.wait_for_function("document.querySelectorAll('#gVar .gv').length >= 3", timeout=8000)
        check("poster choices on the game page include other countries' covers",
              pg.locator("#gVar .gv[title*='Japan']").count() == 1)
        jp = pg.get_attribute("#gVar .gv[title*='Japan']", "data-u")
        pg.click("#gVar .gv[title*='Japan']")
        pg.wait_for_timeout(500)
        check("one click uses it as the poster", "GTAV_JP_cover" in pg.eval_on_selector("#gPoster", "e => e.style.backgroundImage"))
        if shots:
            pg.screenshot(path=os.path.join(shots, "13-about.png"), full_page=False)
        pg.click("#gVarAll")
        pg.wait_for_selector("#pp.on", timeout=4000)
        pg.wait_for_function("document.querySelector('#lbSyn').textContent.length > 20", timeout=5000)
        check("the poster picker shows the synopsis too", "Grand Theft Auto V" in pg.inner_text("#lbSyn"))
        pg.click("#ppTabs button[data-k=official]")
        try:
            pg.wait_for_selector("#ppGrid .pp[title*='Japan cover']", timeout=8000)
        except Exception:
            pass
        check("Official tab has the Japanese cover", pg.locator("#ppGrid .pp[title*='Japan cover']").count() == 1,
              pg.locator("#ppGrid .pp").evaluate_all("els => els.map(e => e.title)"))
        pg.click("#ppTabs button[data-k=designs]")
        pg.wait_for_function("document.querySelectorAll('#ppMade .pp').length >= 10", timeout=15000)
        made = pg.locator("#ppMade .pp .name").all_inner_texts()
        check("12 kosaksi.co designs (10+ with this art)", len(made) >= 10 and all(n in made for n in ("Minimal", "Magazine", "VHS", "Halftone", "Polaroid")), made)
        if shots:
            pg.screenshot(path=os.path.join(shots, "14-designs.png"))
        pg.click("#ppTabs button[data-k=community]")
        cta = pg.locator("#ppSgdb").count() == 1 if not app.manager.cfg.get("sgdb_key") else True
        check("Community tab offers to turn on fan posters right there (no key yet)", cta)
        pg.keyboard.press("Escape")
        pg.wait_for_selector("#pp.on", state="hidden", timeout=3000)

    # 9. the Discord app on this computer is signed in to a different account
    discord.user = {"id": "222", "username": "friend", "global_name": "Friend", "avatar": None}
    m.ipc.close(); m._client(T.BUILT_IN_ID)
    pg.click("[data-page=library]")
    pg.wait_for_timeout(3500)
    check("warns when the Discord app is on a different account", pg.is_visible("#mismatch") and "@friend" in pg.inner_text("#mismatch"))
    pg.click("#mismatchBtn")
    pg.wait_for_selector("#welcome.on", timeout=4000)
    login.user = dict(discord.user)
    pg.click("#wLogin")
    pg.wait_for_selector("#wWait", state="visible", timeout=4000)
    browser_visits(login.approve(opened[-1]))
    pg.wait_for_selector("#wStep2", state="visible", timeout=5000)
    pg.click("#wGo")
    pg.wait_for_timeout(3500)
    check("switching account fixes it", not pg.is_visible("#mismatch") and T.read_json(app.CONFIG_PATH)["account"]["username"] == "friend")

    # 9-. Go live straight from a game card (show it without the game running)
    pg.click("[data-page=library]"); pg.wait_for_timeout(500)
    if m.game: m.stop()
    pg.wait_for_timeout(3200)
    card = pg.locator("#libGrid .card").first
    card.hover()
    card.locator(".golive").click()
    pg.wait_for_timeout(700)
    check("Go live on a card shows the game on Discord", m.game is not None and not m.started_by_auto)
    if shots:
        pg.wait_for_timeout(2600); card.hover(); pg.locator("#libGrid").screenshot(path=os.path.join(shots, "16-card-golive.png"))
    pg.wait_for_timeout(2600)
    card.hover(); pg.locator("#libGrid .card").first.locator(".golive.stop").click()
    pg.wait_for_timeout(700)
    check("and Stop takes it off again", m.game is None)

    # 9a. Playtime stats
    saved = m.journal.data
    m.journal.data = {"sessions": T.play([("Red Dead Redemption 2", "Action-adventure game, Open world", 2.5)]), "open": None}
    pg.click("[data-page=stats]")
    pg.wait_for_selector("#stMain", state="visible", timeout=5000)
    check("Stats shows totals, a 7-day chart and hours per game", pg.inner_text("#stAll").endswith("m") or pg.inner_text("#stAll").endswith("h"))
    check("the chart has 7 days ending today", pg.locator("#stDays .st-day").count() == 7 and "Today" in pg.inner_text("#stDays"))
    check("each game is listed", "Red Dead Redemption 2" in pg.inner_text("#stGames"))
    if shots:
        pg.wait_for_timeout(1200); pg.screenshot(path=os.path.join(shots, "14-stats.png"), full_page=True)
    m.journal.data = saved

    # 9b. Character DNA
    saved = m.journal.data
    m.journal.data = {"sessions": [], "open": None}
    pg.click("[data-page=dna]")
    pg.wait_for_selector("#dnaWait", state="visible", timeout=5000)
    check("Character DNA waits for an hour of play", "60 min" in pg.inner_text("#dnaWait") or "/ 60" in pg.inner_text("#dnaWait"))
    m.journal.data = {"sessions": T.play([("Red Dead Redemption 2", "Action-adventure game, Open world", 2.5)]), "open": None}
    pg.click("[data-page=library]"); pg.click("[data-page=dna]")
    pg.wait_for_selector("#dnaMain .em svg", timeout=5000)
    check("Character DNA names your character", pg.inner_text("#dnaName") == "Arthur Morgan" and pg.inner_text("#dnaMatch").endswith("%"))
    check("it explains why", pg.locator("#dnaWhy > div").count() >= 3 and "Red Dead Redemption 2" in pg.inner_text("#dnaWhy"))
    check("it shows your arc, one chapter at a time", pg.locator("#dnaArc .dna-ch").count() == 4 and pg.locator("#dnaArc .now").count() == 1)
    check("the emblem is animated", pg.evaluate("document.querySelector('#dnaEm').getAnimations({subtree:true}).length") > 0)
    check("close matches have emblems too", pg.locator("#dnaClose .em svg").count() == 2)
    check("gamer profile: play-style tags, what and when you play", pg.locator("#gpTags .gp-tag").count() >= 1
          and pg.locator("#gpKinds .gp-bar").count() >= 1 and pg.locator("#gpTimes .gp-bar").count() == 4 and pg.locator("#gpNums div").count() == 5)
    check("'Because you play' suggests games with reasons", pg.locator("#gsForYou .gs-card").count() >= 3 and ("Because you play" in pg.inner_text("#gsForYou") or "series" in pg.inner_text("#gsForYou")))
    check("'Predicted next' suggests games too", pg.locator("#gsNext .gs-card").count() >= 2)
    check("suggestions never repeat a game you play", "Red Dead Redemption 2" not in pg.locator(".gs-card b").all_inner_texts())
    pg.locator("#gpTags").scroll_into_view_if_needed(); pg.wait_for_timeout(900)
    if shots: pg.screenshot(path=os.path.join(shots, "15b-dna-profile.png"))
    pg.locator("#gsForYou").scroll_into_view_if_needed(); pg.wait_for_timeout(900)
    if shots: pg.screenshot(path=os.path.join(shots, "15c-dna-suggestions.png"))
    bad = pg.evaluate("""async()=>{ const bad=[]; for(const id of Object.keys(EMBLEMS)){ try{ await svgImage(emblem(id)); }catch(e){ bad.push(id); } } return bad; }""")
    check("every emblem also works as a picture (share card, Discord badge)", bad == [])
    pg.click("#dnaShare")
    pg.wait_for_function("document.querySelector('#shareImg').naturalWidth > 0", timeout=8000)
    check("Share my DNA makes a story-size card", pg.evaluate("[document.querySelector('#shareImg').naturalWidth, document.querySelector('#shareImg').naturalHeight]") == [1080, 1920])
    pg.click("#shareFmt button[data-f=square]")
    pg.wait_for_function("document.querySelector('#shareImg').naturalHeight === 1080", timeout=8000)
    check("and a square one for Discord", True)
    pg.click("#shareClose")
    if shots:
        pg.wait_for_timeout(1400)
        pg.screenshot(path=os.path.join(shots, "15-character-dna.png"), full_page=True)
    # the "Show on my Discord profile" switch flips and stays flipped (it used to save without moving)
    _before = "on" in (pg.get_attribute("#s_dnabadge", "class") or "").split()
    pg.click("#s_dnabadge")
    check("the Character DNA switch flips", wait(lambda: ("on" in (pg.get_attribute("#s_dnabadge", "class") or "").split()) != _before, 3)
          and bool(app.manager.cfg.get("dna_badge")) != _before)
    pg.click("#s_dnabadge")
    wait(lambda: ("on" in (pg.get_attribute("#s_dnabadge", "class") or "").split()) == _before, 3)
    m.journal.data = saved

    # 11y. Customize opened straight from the side menu: choose a game right there
    reopen(URL)
    pg.evaluate("sel=null; S.current=null; go('customize')"); pg.wait_for_timeout(300)
    n = pg.evaluate("(S.library||[]).length")
    check("Customize lists your games to choose from", pg.is_visible("#custPick") and pg.locator("#custPick .cpcard").count() == n and n > 0)
    pg.locator("#custPick .cpcard").first.click(); pg.wait_for_timeout(400)
    check("choosing one opens its settings", pg.is_visible("#custForm") and not pg.is_visible("#custPick"))
    if n > 1:
        check("Switch game menu lists your games", pg.locator("#custSwitch option").count() >= n)
    if shots:
        pg.screenshot(path=os.path.join(shots, "18-customize.png"))

    # 10. settings + logout
    pg.click("[data-page=settings]")
    pg.wait_for_timeout(300)
    check("settings shows the account", pg.inner_text("#sName") == "Friend")
    if shots:
        pg.screenshot(path=os.path.join(shots, "5-settings.png"))
    # the Settings switch must move when clicked (it used e.currentTarget after an await, which is null by then)
    m.cfg["close_action"] = "background"
    pg.evaluate("S.config.close_action='background'; fillSettings()")
    check("the 'keep running' switch starts on", "on" in (pg.get_attribute("#s_closeBg", "class") or "").split())
    pg.evaluate("document.querySelector('#s_closeBg').click()")
    check("clicking it saves 'quit' and the switch goes off",
          wait(lambda: m.cfg.get("close_action") == "quit" and "on" not in (pg.get_attribute("#s_closeBg", "class") or "").split(), 4),
          (m.cfg.get("close_action"), pg.get_attribute("#s_closeBg", "class")))
    pg.evaluate("document.querySelector('#s_closeBg').click()")
    check("and clicking again goes back on", wait(lambda: m.cfg.get("close_action") == "background"
          and "on" in (pg.get_attribute("#s_closeBg", "class") or "").split(), 4))
    revoked_before = len(login.revoked)
    pg.click("#sLogout")
    pg.wait_for_timeout(800)
    check("log out returns to the login page", pg.is_visible("#welcome") and pg.is_visible("#wLogin"))
    check("log out cancels the login at Discord", wait(lambda: len(login.revoked) > revoked_before))
    st = pg.evaluate("fetch('/api/library', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'}).then(r => r.status)")
    check("features locked again after logout", st == 401, st)

    # 11z. Auto-start program: chosen from your folders, not from running programs
    pg.goto(URL); pg.wait_for_timeout(500)
    check("no 'Show running programs' button", pg.locator("text=Show running programs").count() == 0)
    check("a 'Choose file…' button for the auto-start program", pg.locator("#pickProgram").count() == 1)

    # 12. Inside kosaksi.co's own window (?app=1): an app, not a web page
    pg.goto(URL + "/?app=1")
    pg.wait_for_timeout(600)
    check("app window mode is on", pg.evaluate("document.documentElement.classList.contains('native')"))
    blocked = pg.evaluate("""() => { const e = new MouseEvent('contextmenu', {bubbles:true, cancelable:true});
        const b = document.querySelector('button'); b.dispatchEvent(e); return e.defaultPrevented; }""")
    check("no web-page right-click menu on buttons", blocked)
    allowed = pg.evaluate("""() => { const i = document.createElement('input'); document.body.appendChild(i);
        const e = new MouseEvent('contextmenu', {bubbles:true, cancelable:true}); i.dispatchEvent(e); i.remove();
        return !e.defaultPrevented; }""")
    check("right-click still works in text boxes (paste)", allowed)
    check("labels aren't selectable like a web page", pg.evaluate("getComputedStyle(document.body).userSelect") == "none")
    reload_blocked = pg.evaluate("""() => { const e = new KeyboardEvent('keydown', {key:'r', metaKey:true, bubbles:true, cancelable:true});
        window.dispatchEvent(e); return e.defaultPrevented; }""")
    check("Cmd/Ctrl+R doesn't reload the app", reload_blocked)
    # closing the window the first time asks: keep running in the background, or quit
    check("the app window has the 'keep running when I close' switch",
          pg.evaluate("getComputedStyle(document.querySelector('#s_closeBg').closest('.toggle')).display") != "none")
    m.cfg.pop("close_action", None)
    with mock.patch.object(app, "APP_WINDOW", mock.Mock()) as win:
        check("closing asks first", pg.evaluate("kosaksiAskClose()") is True and pg.is_visible("#cc")
              and "background" in pg.inner_text("#cc") and pg.is_visible("#ccQuit"))
        pg.click("#ccBg")
        check("keep running: remembered and the window hides",
              wait(lambda: m.cfg.get("close_action") == "background" and win.hide.called) and not pg.is_visible("#cc"))
    pg.goto(URL)
    pg.wait_for_timeout(400)
    check("in a normal browser tab it stays a web page", not pg.evaluate("document.documentElement.classList.contains('native')"))
    check("a browser tab has no 'keep running when I close' switch",
          pg.evaluate("getComputedStyle(document.querySelector('#s_closeBg').closest('.toggle')).display") == "none")

    check("no errors in the page", not errors, errors)
    b.close()

server.shutdown()
server.server_close()
discord.close()
failed = [n for n, ok in results if not ok]
print("\n%d/%d checks passed" % (len(results) - len(failed), len(results)))
sys.exit(1 if failed else 0)
