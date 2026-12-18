"""Clicks through the first run and the later starts in a real browser: the standard app by default, or a
special edition (an example one written here) with --edition.
Run:  python tests/sg_check.py [--edition] [screenshot-folder]"""
import json
import os
import re
import sys
import threading
import time
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", os.path.join(os.path.expanduser("~"), ".cache", "ms-playwright"))
os.environ.setdefault("KOSAKSI_ROADMAP_URL", "http://127.0.0.1:9/roadmap.json")
import test_kosaksi as T                    # noqa: E402  (temp folders + fake answers)
from playwright.sync_api import sync_playwright  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402

app, games_db, updater = T.app, T.games_db, T.updater
edition = app.edition
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDMODE = "--edition" in sys.argv
ARGS = [a for a in sys.argv[1:] if a != "--edition"]
ED = None
if EDMODE:
    _f = os.path.join(T.TMP, "example-edition.json")
    with open(_f, "w") as f:
        json.dump({"id": "SG-001", "name": "Shiva", "full_name": "Shivaguru", "from": "Shane", "channel": "sg",
                   "repo": "kosaksi-co/kosaksi-sg"}, f)
    ED = edition.load(_f)
NAME = "Shiva" if EDMODE else "Shane"               # the edition's name, or the Discord name once logged in
login = T.FakeDiscordLogin()
opened = []
shots = ARGS[0] if ARGS else None
T.wipe_config()
discord = T.FakeDiscord(T.TMP)
patches = [mock.patch.object(edition, "EDITION", ED), mock.patch.object(updater, "CHANNEL", "sg" if EDMODE else ""),
           mock.patch.object(games_db, "_get_json", T.fake_get_json),
           mock.patch.object(games_db, "url_exists", return_value=True),
           mock.patch.object(app, "running_processes", lambda: set()),
           mock.patch.object(app, "KOSAKSI_APP_ID", T.BUILT_IN_ID),
           mock.patch.object(T.discord_auth, "_request", login.request),
           mock.patch.object(app.webbrowser, "open", lambda url: opened.append(url))]
for p in patches:
    p.start()
with mock.patch.object(threading.Thread, "start", lambda *a, **k: None):
    app.manager = app.PresenceManager()
server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
URL = "http://127.0.0.1:%d" % server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()
results = []


def check(name, ok, extra=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + ("  " + str(extra) if extra and not ok else ""))


def shot(name, el=None):
    if shots:
        (pg.locator(el) if el else pg).screenshot(path=os.path.join(shots, name))


def browser_visits(url):
    with urllib.request.urlopen(url.replace("http://127.0.0.1:7878", URL)) as r:
        return r.read().decode()


with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda msg: msg.type == "error" and "Failed to load resource" not in msg.text and errors.append(msg.text))
    PNG = T.TestMovingPosters.webp(frames=1)
    pg.route(re.compile(r"^https?://(?!127\.0\.0\.1|localhost|fonts\.g)"),
             lambda route: route.fulfill(status=200, content_type="image/webp", body=PNG))

    # watch for the app showing through: the cover must be up from the first paint until the welcome steps end
    pg.add_init_script("""addEventListener('DOMContentLoaded',()=>{const c=document.getElementById('sgCover');
      window.__coverAtStart=c&&getComputedStyle(c).display; window.__peeks=[];
      setInterval(()=>{ const gone=c.classList.contains('gone'), any=[...document.querySelectorAll('.sgo.on')].length,
        login=document.getElementById('welcome').classList.contains('on');
        if(gone && (any || login)) window.__peeks.push([...document.querySelectorAll('.sgo.on')].map(e=>e.id).join()); },40);});""")
    covered = lambda: pg.evaluate("!document.getElementById('sgCover').classList.contains('gone')")
    # ---- first start ----
    pg.goto(URL)
    check("a black cover hides the app from the very first paint", pg.evaluate("window.__coverAtStart") == "block")
    check("the page has the new first-run look", pg.evaluate("document.documentElement.classList.contains('sg')"))
    check("marked as an edition only in an edition", pg.evaluate("document.documentElement.classList.contains('ed')") == EDMODE)
    check("the ordinary intro is hidden", not pg.is_visible("#intro svg"))
    pg.wait_for_selector("#sgIntro.on", timeout=6000)
    check("the special intro plays", pg.is_visible("#sgIntro"))
    check("the login waits for its turn: not behind the intro", not pg.evaluate("document.getElementById('welcome').classList.contains('on')"))
    pg.wait_for_timeout(1700); shot("sg-01-intro-lock.png")
    pg.wait_for_timeout(1900); shot("sg-02-intro-slide.png")
    pg.wait_for_timeout(2700); shot("sg-03-intro-connected.png")
    want = "PLAYER ONE · SHIVA · CONNECTED" if EDMODE else "PLAYER ONE · CONNECTED"     # no name before the login
    check("it says " + want, re.sub(r"\s+", " ", pg.inner_text("#sgTxt").replace("\xa0", " ")) == want, pg.inner_text("#sgTxt"))
    pg.wait_for_selector("#sgWelcome.on", timeout=6000)
    check("nor behind the message", not pg.evaluate("document.getElementById('welcome').classList.contains('on')"))
    check("then the special message", pg.is_visible("#sgWelcome") and not pg.is_visible("#sgIntro"))
    pg.wait_for_timeout(1000); shot("sg-04-welcome-decoding.png")
    pg.wait_for_timeout(5600); shot("sg-05-welcome.png")
    txt = pg.inner_text("#sgWBox")
    if EDMODE:
        check("the message: welcome, made for you, special edition, updates, edition number, Settings, signed by Shane",
              all(s in txt for s in ("Welcome, Shiva.", "made for you, and only you", "special edition", "updated often",
                                     "SG-001 is your edition number", "Settings → About this edition", "SHANE")), txt)
    else:
        check("the standard message, nothing from a special edition", "Welcome to kosaksi.co." in txt
              and not any(s in txt for s in ("special edition", "SG-001", "only you")), txt)
    check("nothing is saved before Continue", not T.read_json(app.CONFIG_PATH).get("edition_welcome_seen"))
    pg.click("#sgWGo")
    pg.wait_for_selector("#sgWelcome", state="hidden", timeout=3000)
    check("between the message and the login the app stays hidden", covered())
    check("Continue remembers the message was read", T.read_json(app.CONFIG_PATH).get("edition_welcome_seen") is True)

    # ---- Discord login ----
    check("then the Discord login", pg.is_visible("#welcome") and pg.is_visible("#wLogin"))
    shot("sg-06-login.png")
    pg.click("#wLogin")
    pg.wait_for_selector("#wWait", state="visible", timeout=4000)
    browser_visits(login.approve(opened[-1]))
    pg.wait_for_selector("#wStep2", state="visible", timeout=5000)
    pg.click("#wGo")

    # ---- 5 favourites ----
    pg.wait_for_selector("#sgPick.on", timeout=4000)
    check("the app is still hidden behind the picker", covered())
    pg.wait_for_selector("#sgGrid .sgcard", timeout=4000)
    names = pg.locator("#sgGrid .sgcard b").all_inner_texts()
    check("the picker opens with 5 popular games", names == edition.POPULAR, names)
    check("Continue waits for 5 picks", pg.is_disabled("#sgPickGo"))
    shot("sg-07-pick-popular.png")
    pg.locator("#sgGrid .sgcard", has_text="Grand Theft Auto V").click()
    pg.wait_for_function("document.querySelector('#sgSub').textContent.includes('BECAUSE YOU PICKED GRAND THEFT AUTO V')", timeout=4000)
    names2 = pg.locator("#sgGrid .sgcard b").all_inner_texts()
    check("picking a game updates the list with games like it", names2 and "Grand Theft Auto V" not in names2 and names2 != names, names2)
    check("the pick fills the first slot", "Grand Theft Auto V" in pg.inner_text("#sgSlots"))
    pg.fill("#sgQ", "gta")
    pg.wait_for_function("document.querySelector('#sgSub').textContent.startsWith('RESULTS FOR')", timeout=5000)
    check("the search finds games", pg.locator("#sgGrid .sgcard").count() > 0)
    shot("sg-08-pick-search.png")
    pg.locator("#sgGrid .sgcard").first.click()
    pg.fill("#sgQ", "")
    pg.wait_for_function("!document.querySelector('#sgSub').textContent.startsWith('RESULTS')", timeout=4000)
    while pg.locator("#sgSlots .sgslot.full").count() < 5:
        pg.locator("#sgGrid .sgcard:not(.picked)").first.click()
        pg.wait_for_timeout(250)
    check("5 picks fill the slots and Continue is ready", pg.locator("#sgSlots .sgslot.full").count() == 5 and not pg.is_disabled("#sgPickGo"))
    shot("sg-09-pick-five.png")
    pg.locator("#sgSlots .sgslot.full").nth(4).click()
    check("a slot can be emptied again", pg.locator("#sgSlots .sgslot.full").count() == 4 and pg.is_disabled("#sgPickGo"))
    pg.locator("#sgGrid .sgcard:not(.picked)").first.click()
    pg.click("#sgPickGo")

    # ---- DNA locked ----
    pg.wait_for_selector("#sgLock.on", timeout=4000)
    favs = T.read_json(app.CONFIG_PATH).get("edition_favs") or []
    check("the 5 favourites are saved", len(favs) == 5 and favs[0]["name"] == "Grand Theft Auto V", favs)
    check("then: your Character DNA is locked", "Your Character DNA is locked." in pg.inner_text("#sgLock")
          and "games you play and how long you play" in pg.inner_text("#sgLock"))
    check("it shows the 5 favourites", pg.locator("#sgLockFavs div").count() == 5)
    pg.wait_for_timeout(2400); shot("sg-10-dna-locked.png")
    check("still hidden at the DNA lock", covered())
    pg.click("#sgLockGo")
    pg.wait_for_selector("#sgLock", state="hidden", timeout=3000)
    check("the app appears only after the last step", not covered())
    check("then the main app", pg.is_visible("#p-library"))
    pg.wait_for_timeout(700); shot("sg-11-main.png")
    pg.click("[data-page=settings]"); pg.wait_for_timeout(700)
    shot("sg-12-settings.png")
    if EDMODE:
        check("Settings has About this edition", pg.is_visible("#aboutEd") and "SG-001" in pg.inner_text("#aboutEd")
              and "Shivaguru" in pg.inner_text("#aboutEd"))
        pg.click("#aeWelcome")
        pg.wait_for_selector("#sgWelcome.on", timeout=3000)
        pg.wait_for_timeout(6200)
        pg.click("#sgWGo"); pg.wait_for_selector("#sgWelcome", state="hidden", timeout=3000)
        check("the message can be read again from Settings", pg.is_visible("#p-settings"))
    else:
        check("no About this edition in the standard app", not pg.is_visible("#aboutEd"))
    pg.click("[data-page=dna]"); pg.wait_for_timeout(800); shot("sg-13-dna-page.png")

    # ---- every later start ----
    pg.reload()
    pg.wait_for_selector("#sgIntro.on", timeout=6000)
    check("later starts: the app is hidden during the intro", covered())
    pg.wait_for_selector("#sgBack.on", timeout=12000)
    check("and during Welcome back", covered())
    check("later starts: intro, then 'Welcome back, %s.'" % NAME, not pg.is_visible("#sgWelcome"))
    pg.wait_for_timeout(1500); shot("sg-14-welcome-back.png")
    check("it says Welcome back, %s." % NAME, pg.inner_text("#sgBackH") == "Welcome back, %s." % NAME, pg.inner_text("#sgBackH"))
    pg.wait_for_selector("#sgBack", state="hidden", timeout=5000)
    check("then straight into the app, no picker or login", pg.is_visible("#p-library") and not pg.is_visible("#sgPick")
          and not pg.is_visible("#welcome"))
    check("the app never showed through between screens", pg.evaluate("window.__peeks.length") == 0, pg.evaluate("window.__peeks.slice(0,5)"))
    check("no page errors", not errors, errors[:5])

ok = sum(1 for _, r in results if r)
print("%d/%d checks passed" % (ok, len(results)))
sys.exit(0 if ok == len(results) else 1)
