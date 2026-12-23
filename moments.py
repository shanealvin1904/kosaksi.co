"""What makes the card feel alive: where it links to, how many others play the game, and milestone moments.

- Clickable card: Discord can open a link when someone clicks your poster or the lines under the game's name.
- Live player count: "Playing with 412k others", from Steam's free public count (no key, no account).
- Milestone moments: 10, 50, 100 hours in a game, a new longest session, a play streak, a first time playing.
  Worked out from the play journal on this computer; nothing is sent anywhere but your own Discord card.
"""
import hashlib
import time
import urllib.parse

import stats

DAY = 86400

# ---------------------------------------------------------------- clickable card
LINKS = ("none", "steam", "steamdb", "page", "custom")


def _https(url):
    url = str(url or "").strip()
    p = urllib.parse.urlparse(url)
    if p.scheme != "https" or not p.hostname or len(url) > 512 or any(c in url for c in " \"'<>\n\r\t"):
        return None
    return url


def _steam_id(g):
    try:
        sid = int(g.get("steam_id") or 0)
    except (TypeError, ValueError):
        return 0
    return sid if 0 < sid < 10 ** 10 else 0


def link_of(g):
    """Where a click on the card goes, or None. A Steam game links to its Steam page unless you choose otherwise."""
    choice = g.get("card_link")
    sid = _steam_id(g)
    if choice not in LINKS:
        choice = "steam" if sid else "none"
    if choice == "steam" and sid:
        return "https://store.steampowered.com/app/%d" % sid
    if choice == "steamdb" and sid:
        return "https://steamdb.info/app/%d/charts/" % sid
    if choice == "page":
        return _https(g.get("url"))
    if choice == "custom":
        return _https(g.get("card_link_url"))
    return None


# ---------------------------------------------------------------- live player count
PLAYER_STYLES = {
    "others": "Playing with {n} others",
    "now": "{n} playing right now",
    "one_of": "One of {full} on Steam",
    "online": "{n} in-game on Steam",
}
PLAYERS_EVERY = 300          # seconds between asking Steam again


def compact(n):
    """412318 -> 412k, 1250000 -> 1.2M, 950 -> 950."""
    n = int(n)
    if n >= 1_000_000:
        s = "%.1fM" % (n / 1_000_000)
    elif n >= 10_000:
        return "%dk" % (n // 1000)
    elif n >= 1000:
        s = "%.1fk" % (n / 1000)
    else:
        return str(n)
    return s.replace(".0", "")


def player_line(style, count):
    """The line for the card, or None when it's off or the count isn't known (or is too small to be worth showing)."""
    tpl = PLAYER_STYLES.get(style or "")
    try:
        count = int(count)
    except (TypeError, ValueError):
        return None
    if not tpl or count < 2:
        return None
    if style == "others":
        n = count - 1                                  # you're one of them
        return ("Playing with 1 other" if n == 1 else tpl.format(n=compact(n)))
    return tpl.format(n=compact(count), full="{:,}".format(count))


# ---------------------------------------------------------------- milestone moments
HOURS = (1, 5, 10, 25, 50, 100, 250, 500, 1000)
STREAKS = (3, 7, 14, 30, 50, 100, 365)
LONGEST_MIN = 3600            # a "new longest session" only counts from an hour up
LONGEST_AFTER = 3             # ... and once you've played a few sessions to beat
MOMENT_MINUTES = (2, 5, 10, 15)
MODES = ("card", "app", "off")    # on the app and your Discord card / in the app only / off

WORDS = {
    "first": ["First time playing {game}", "Starting {game} for the first time", "New game: {game}"],
    "hour1": ["First hour in {game}", "One hour into {game}", "{game}: the first hour"],
    "hours": ["{h} hours in {game}", "{game}: {h} hours deep", "Hour {h} of {game}", "Just passed {h} hours in {game}"],
    "longest": ["New longest session: {d}", "Personal best: {d} in one go", "Longest session ever: {d}"],
    "streak": ["{n}-day play streak", "{n} days in a row", "Day {n} of the streak"],
}
TITLES = {"first": "NEW GAME", "hour1": "MILESTONE", "hours": "MILESTONE", "longest": "PERSONAL BEST", "streak": "STREAK"}


def duration(secs):
    h, m = int(secs // 3600), int(secs % 3600 // 60)
    return "%dh %02dm" % (h, m) if h else "%dm" % m


def _word(kind, mid, **kw):
    """One of a few ways to say it, picked by the moment itself, so the same moment always reads the same."""
    options = WORDS[kind]
    pick = int(hashlib.sha256(mid.encode("utf-8")).hexdigest()[:8], 16) % len(options)
    return options[pick].format(**kw)


def _game_name(name, limit=60):
    name = str(name or "this game").strip() or "this game"
    return name if len(name) <= limit else name[:limit - 1].rstrip() + "…"


def _streak(sessions, now, local=time.localtime):
    """Days in a row with some play, ending today, and the day it began. (0, None) if today has no play yet."""
    days = {}
    for s in sessions:
        if s["start"] + s["secs"] < now - 400 * DAY:
            continue
        for d, secs in stats._split_by_day(s, local).items():
            days[d] = days.get(d, 0) + secs
    d = stats._midnight(now, local)
    if days.get(d, 0) < 60:
        return 0, None
    n = 0
    while days.get(d, 0) >= 60:
        n += 1
        first = d
        d = stats._midnight(d - DAY + 3600, local)
    return n, int(first)


def _moment(kind, mid, now, **kw):
    return {"id": mid, "kind": kind, "title": TITLES[kind], "text": _word(kind, mid, **kw)[:128], "at": int(now)}


def detect(sessions, game, now=None, local=time.localtime):
    """Every milestone the game you're playing has reached by now (the caller drops the ones already shown).
    sessions: the play journal, including the session running now."""
    now = time.time() if now is None else now
    uid = str(game.get("uid") or game.get("name") or "")
    name = _game_name(game.get("name"))
    mine = [s for s in sessions if (s.get("uid") or s.get("name")) == uid]
    past = [s for s in mine if not s.get("live")]
    out = []
    if not past:
        out.append(_moment("first", "first:" + uid, now, game=name))
    total = sum(s["secs"] for s in mine)
    for h in HOURS:
        if total >= h * 3600:
            mid = "hours:%s:%d" % (uid, h)
            out.append(_moment("hour1", mid, now, game=name) if h == 1 else _moment("hours", mid, now, game=name, h=h))
    live = next((s for s in sessions if s.get("live")), None)
    finished = [s for s in sessions if not s.get("live")]
    if live and live["secs"] >= LONGEST_MIN and len(finished) >= LONGEST_AFTER \
            and live["secs"] > max(s["secs"] for s in finished):
        out.append(_moment("longest", "longest:%d" % int(live["start"]), now, d=duration(live["secs"])))
    n, began = _streak(sessions, now, local)
    for k in STREAKS:
        if n >= k:
            out.append(_moment("streak", "streak:%d:%d" % (k, began), now, n=k))
    return out


def already_reached(sessions, now=None, local=time.localtime):
    """The ids of every milestone reached before moments existed, so updating doesn't set off a pile of old ones."""
    now = time.time() if now is None else now
    ids = set()
    totals = {}
    for s in sessions:
        uid = s.get("uid") or s.get("name")
        totals[uid] = totals.get(uid, 0) + s["secs"]
    for uid, total in totals.items():
        ids.add("first:%s" % uid)
        ids.update("hours:%s:%d" % (uid, h) for h in HOURS if total >= h * 3600)
    n, began = _streak(sessions, now, local)
    ids.update("streak:%d:%d" % (k, began) for k in STREAKS if n >= k)
    live = next((s for s in sessions if s.get("live")), None)
    if live:
        ids.add("longest:%d" % int(live["start"]))
    return ids
