"""Game lookups and artwork.

- Wikidata: the main game search, no key needed. Every notable game on every platform (PC, PlayStation, Xbox,
  Nintendo, mobile, browser), found by name or nickname ("gta 5", "BGMI"), with year, platforms and genres
- Steam store: search and official art, no key needed
- RAWG: 500k+ games across platforms (free key)
- SteamGridDB: community-made posters and banners (free key), like choosing a poster on Letterboxd
- ImgBB: gives your own image a public link, because Discord can only show images from the web
  (Discord won't load anything from catbox.moe, so older catbox links are moved to ImgBB)
"""
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import secrets
import urllib.error
import urllib.parse
import uuid
import urllib.request

def _public_hostname(host):
    """True unless the name points at this computer or the local network (a link must never reach those)."""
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


UA = {"User-Agent": "kosaksi.co/1.0 (Discord presence tool; https://github.com/shanealvin1904/kosaksi.co)"}
WIKI_API = "https://en.wikipedia.org/w/api.php"
WD_API = "https://www.wikidata.org/w/api.php"


# The only hosts kosaksi.co asks for data (Wikipedia/Wikidata in any language, Steam, RAWG, SteamGridDB, KLIPY, GitHub, Discord).
API_HOSTS = ("wikipedia.org", "wikidata.org", "steampowered.com", "rawg.io", "steamgriddb.com", "klipy.com", "github.com",
             "discord.com")


def _known_api(url):
    p = urllib.parse.urlparse(url)
    host = (p.hostname or "").lower()
    return p.scheme == "https" and any(host == h or host.endswith("." + h) for h in API_HOSTS)


def _get_json(url, timeout=10, headers=None):
    if not _known_api(url):
        raise ValueError("Not a service kosaksi.co uses.")
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def url_exists(url, timeout=6):
    """Whether a public https link answers (a poster checked before it goes on the card)."""
    p = urllib.parse.urlparse(str(url or ""))
    if p.scheme != "https" or not p.hostname or not _public_hostname(p.hostname):
        return False
    try:
        req = urllib.request.Request(url, headers=UA, method="HEAD")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 400
    except Exception:
        return False


def _year(date):
    return (date or "")[:4]


def search_rawg(query, key):
    q = urllib.parse.urlencode({"key": key, "search": query, "page_size": 12, "search_precise": "true"})
    data = _get_json("https://api.rawg.io/api/games?" + q)
    out = []
    for g in data.get("results", []):
        shots = [s.get("image") for s in (g.get("short_screenshots") or []) if s.get("image")]
        bg = g.get("background_image")
        out.append({
            "uid": "rawg:%s" % g.get("id"),
            "rawg_id": g.get("id"),
            "source": "RAWG",
            "name": g.get("name"),
            "year": "TBA" if g.get("tba") else _year(g.get("released")),
            "poster": bg,
            "artwork": bg,
            "screenshots": [s for s in shots if s != bg][:8],
            "url": "https://rawg.io/games/%s" % g.get("slug"),
            "genres": ", ".join(x["name"] for x in (g.get("genres") or [])[:3]),
        })
    return out


def search_steam(query):
    q = urllib.parse.urlencode({"term": query, "l": "english", "cc": "US"})
    data = _get_json("https://store.steampowered.com/api/storesearch/?" + q)
    out = []
    for g in data.get("items", [])[:12]:
        aid = g.get("id")
        cdn = "https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/%s/" % aid
        out.append({
            "uid": "steam:%s" % aid,
            "source": "Steam",
            "steam_id": aid,
            "name": g.get("name"),
            "year": "",
            "poster": cdn + "library_600x900.jpg",   # vertical box art
            "artwork": cdn + "library_hero.jpg",
            "header": cdn + "header.jpg",
            "capsule": g.get("tiny_image"),           # always valid, used if Steam moved the bigger images
            "screenshots": [],
            "url": "https://store.steampowered.com/app/%s" % aid,
            "genres": "",
        })
    return out


# ---------------------------------------------------------------- live catalog (Steam's public charts and store lists)
STEAM_CHARTS = "https://api.steampowered.com/ISteamChartsService/GetMostPlayedGames/v1/"
STEAM_LIST = "https://store.steampowered.com/search/results/?json=1&cc=US&l=english&category1=998"   # games only
CATALOG_LISTS = [            # id, title, the store list's own filter (None: the live player chart)
    ("live", "Most played", None),
    ("top", "Top sellers", "filter=topsellers"),
    ("new", "New & trending", "filter=popularnew"),
    ("soon", "Coming soon", "filter=popularcomingsoon"),
    ("deals", "Deals", "specials=1&filter=topsellers"),
    ("free", "Free to play", "maxprice=free&filter=topsellers"),
]
CATALOG_TTL = 1800           # the lists change slowly: refresh every 30 minutes
CATALOG_PAGE = 50
_CATALOG = {}                # (list, start) -> (time, page)
_NAMES = {}                  # Steam app id -> name, learnt from the lists (saves asking Steam one by one)
_NOT_GAMES = re.compile(r"^(steam (deck|machine|frame|controller|link)|valve index|wallpaper engine|soundpad)\b", re.I)


def _steam_card(aid, name, **extra):
    cdn = "https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/%s/" % aid
    return dict({"uid": "steam:%s" % aid, "source": "Steam", "steam_id": aid, "name": name, "year": "",
                 "poster": cdn + "library_600x900.jpg", "artwork": cdn + "library_hero.jpg", "header": cdn + "header.jpg",
                 "capsule": cdn + "capsule_231x87.jpg", "screenshots": [],
                 "url": "https://store.steampowered.com/app/%s" % aid, "genres": ""}, **extra)


def _steam_name(aid):
    """A Steam app's name if it is a game (None if it isn't, or Steam doesn't say)."""
    if aid in _NAMES:
        return _NAMES[aid]
    try:
        d = (_get_json("https://store.steampowered.com/api/appdetails?appids=%d&filters=basic&l=english" % int(aid),
                       timeout=8) or {}).get(str(aid)) or {}
    except Exception:
        return None
    data = d.get("data") or {}
    name = data.get("name") if d.get("success") and data.get("type") == "game" else None
    _NAMES[aid] = name
    return name


def _store_list(params, start, count):
    """One page of a Steam store list: [(app id, name, small picture)], and whether there is more."""
    d = _get_json("%s&%s&start=%d&count=%d" % (STEAM_LIST, params, start, count), timeout=12) or {}
    out = []
    for it in d.get("items") or []:
        m = re.search(r"/apps/(\d+)/", it.get("logo") or "")
        name = (it.get("name") or "").strip()
        if m and name:
            out.append((int(m.group(1)), name, it.get("logo")))
    return out, len(d.get("items") or []) >= count


def catalog(list_id="live", start=0, count=CATALOG_PAGE):
    """A page of the live catalog: {"list", "start", "games", "more", "updated"}. Cached for 30 minutes;
    a page that can't be fetched comes back empty (and isn't cached) rather than failing."""
    lists = {x[0]: x for x in CATALOG_LISTS}
    list_id = list_id if list_id in lists else "live"
    start, count = max(0, int(start)), max(1, min(100, int(count)))
    now = time.time()
    hit = _CATALOG.get((list_id, start, count))
    if hit and now - hit[0] < CATALOG_TTL:
        return hit[1]
    games, more = [], False
    try:
        if lists[list_id][2] is None:
            ranks = [r for r in (((_get_json(STEAM_CHARTS, timeout=10) or {}).get("response") or {}).get("ranks") or [])
                     if r.get("appid")]
            part = ranks[start:start + count]
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(8) as pool:
                names = list(pool.map(lambda r: _steam_name(r["appid"]), part))
            for r, name in zip(part, names):
                if name and not _NOT_GAMES.match(name):
                    games.append(_steam_card(r["appid"], name, rank=r.get("rank") or start + len(games) + 1,
                                             players=int(r.get("peak_in_game") or 0)))
            more = start + count < len(ranks)
        else:
            rows, more = _store_list(lists[list_id][2], start, count)
            for n, (aid, name, logo) in enumerate(rows):
                _NAMES.setdefault(aid, name)
                if not _NOT_GAMES.match(name):
                    games.append(_steam_card(aid, name, rank=start + n + 1, capsule=logo or None))
    except Exception as e:
        log_problem("Catalog (%s): %s" % (list_id, e))
    page = {"list": list_id, "start": start, "next": start + count, "games": games, "more": more, "updated": int(now)}
    if games:
        _CATALOG[(list_id, start, count)] = (now, page)
    return page


def catalog_lists():
    return [{"id": i, "title": t} for i, t, _ in CATALOG_LISTS]


def steam_players(app_id):
    """How many people are playing a Steam game right now (Steam's free public count, no key), or None."""
    try:
        data = _get_json("https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid=%d"
                         % int(app_id), timeout=8)
        r = data.get("response") or {}
        n = int(r.get("player_count"))
        return n if r.get("result") == 1 and n >= 0 else None
    except Exception:
        return None


def steam_details(app_id):
    data = _get_json("https://store.steampowered.com/api/appdetails?appids=%s&l=english" % int(app_id))
    d = (data.get(str(app_id)) or {}).get("data") or {}
    return {
        "screenshots": [s.get("path_full") for s in d.get("screenshots", [])][:8],
        "genres": ", ".join(x["description"] for x in d.get("genres", [])[:3]),
        "year": (re.findall(r"\d{4}", (d.get("release_date") or {}).get("date", "")) or [""])[0],
        "header": d.get("header_image"),
        "capsule": d.get("capsule_imagev5") or d.get("capsule_image"),
        "background": d.get("background_raw") or d.get("background"),
        "about": _plain(d.get("short_description") or ""),
        "developers": d.get("developers") or [],
        "publishers": d.get("publishers") or [],
    }


def _plain(html):
    """Store text (it can carry HTML) as plain text."""
    import html as _h
    t = re.sub(r"<br\s*/?>|</p>", "\n", html or "", flags=re.I)
    t = _h.unescape(re.sub(r"<[^>]+>", "", t))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", t)).strip()


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def search_wikipedia(query, limit=6):
    """Official cover art for almost any notable game, from its Wikipedia article (no key needed).
    Game covers are non-free images, so pilicense=any is required to get them."""
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "formatversion": 2,
        "generator": "search", "gsrsearch": "%s video game" % query, "gsrlimit": limit, "gsrnamespace": 0,
        "prop": "pageimages|description", "piprop": "original|thumbnail", "pithumbsize": 400, "pilicense": "any",
    })
    data = _get_json(WIKI_API + "?" + q)
    pages = sorted((data.get("query") or {}).get("pages") or [], key=lambda p: p.get("index", 99))
    out = []
    for p in pages:
        desc = (p.get("description") or "").lower()
        img = (p.get("original") or {}).get("source")
        # a game's own article says e.g. "2026 video game" or "Action-adventure video game"; skip its soundtrack,
        # score, trailer, film, series... ("Soundtrack album of the 2026 video game", "2026 video game trailer")
        if not img or not re.search(r"video game$", desc) or re.search(
                r"soundtrack|album|score|trailer|film|series|franchise|character|novel|music|of the", desc):
            continue
        title = p.get("title", "")
        out.append({
            "uid": "wiki:%s" % p.get("pageid"),
            "source": "Wikipedia",
            "wiki_title": title,
            "name": re.sub(r"\s*\((?:\d{4} )?video game\)$", "", title),
            "year": (re.findall(r"\b(?:19|20)\d\d\b", desc) or [""])[0],
            "poster": img,
            "thumb": (p.get("thumbnail") or {}).get("source") or img,
            "artwork": "",
            "screenshots": [],
            "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
            "genres": "",
        })
    return out



# ---------------------------------------------------------------- Wikidata: every game, every platform
VIDEO_GAME = "Q7889"
# short names for the platforms people see most; anything else uses Wikidata's own name for it
PLATFORMS = {
    "Q1406": "PC", "Q16338": "PC", "Q14116": "Mac", "Q388": "Linux", "Q48493": "iOS", "Q94": "Android",
    "Q63184502": "PS5", "Q5014725": "PS4", "Q10683": "PS3", "Q10676": "PS2", "Q10677": "PS1", "Q170323": "PSP",
    "Q188808": "PS Vita", "Q98973368": "Xbox Series X|S", "Q13361286": "Xbox One", "Q48263": "Xbox 360",
    "Q132020": "Xbox", "Q19610114": "Switch", "Q122761124": "Switch 2", "Q8079": "Wii", "Q56942": "Wii U",
    "Q170325": "Nintendo 3DS", "Q170319": "Nintendo DS", "Q184839": "Nintendo 64",
    "Q182172": "GameCube", "Q186437": "Game Boy Advance", "Q17862": "Stadia",
    "Q83016": "Web browser", "Q2584224": "Steam Deck", "Q1032449": "Arcade", "Q192851": "Arcade",
}
PLATFORM_ORDER = ["PC", "PS5", "Xbox Series X|S", "Switch 2", "Switch", "PS4", "Xbox One", "Mac", "Linux",
                  "iOS", "Android"]
_WD_CACHE = {}
_WD_LOCK = threading.Lock()
_WD_TTL = 15 * 60


def _claim_ids(claims, prop):
    out = []
    for c in claims.get(prop) or []:
        v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(v, dict) and v.get("id"):
            out.append(v["id"])
        elif isinstance(v, str):
            out.append(v)
    return out


def _claim_year(claims):
    """The first release year. Exact dates beat bare years (a bare year is often when it was announced)."""
    dated, bare = [], []
    for c in claims.get("P577") or []:
        v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value") or {}
        m = re.match(r"[+-]?(\d{4})-(\d\d)", v.get("time") or "")
        if m:
            (dated if m.group(2) != "00" else bare).append(m.group(1))
    return min(dated or bare) if (dated or bare) else ""


def _label(entity):
    labels = (entity or {}).get("labels") or {}
    for lang in ("en", "mul"):
        if (labels.get(lang) or {}).get("value"):
            return labels[lang]["value"]
    return next((l.get("value") for l in labels.values() if l.get("value")), "")


def _wiki_name(title):
    return re.sub(r"\s*\((?:\d{4} )?(?:video )?game\)$", "", title or "")


def wiki_page_images(titles):
    """Each English Wikipedia article's main image (for a game: its official cover). {title: (original, thumb)}"""
    titles = [t for t in titles if t][:20]
    if not titles:
        return {}
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "formatversion": 2, "redirects": 1, "titles": "|".join(titles),
        "prop": "pageimages", "piprop": "original|thumbnail", "pithumbsize": 400, "pilicense": "any",
    })
    data = (_get_json(WIKI_API + "?" + q) or {}).get("query") or {}
    back = {}
    for r in (data.get("normalized") or []) + (data.get("redirects") or []):
        back[r.get("to")] = back.get(r.get("from"), r.get("from"))
    out = {}
    for p in data.get("pages") or []:
        img = (p.get("original") or {}).get("source")
        if img:
            pair = (img, (p.get("thumbnail") or {}).get("source") or img)
            out[p.get("title")] = pair
            if p.get("title") in back:
                out[back[p["title"]]] = pair
    return out



def _wd_candidates(query):
    """Wikidata items that could be the game: by name or nickname as you type (prefix), and by full-text search
    over games only, which also finds "spiderman 2" and small typos like "grand thef auto 6"."""
    def prefix():
        q = urllib.parse.urlencode({"action": "wbsearchentities", "search": query, "language": "en", "uselang": "en",
                                    "type": "item", "limit": 20, "format": "json"})
        return [{"id": f["id"], "label": f.get("label", ""), "match": f.get("match") or {}}
                for f in (_get_json(WD_API + "?" + q) or {}).get("search") or [] if f.get("id")]

    def fulltext():
        q = urllib.parse.urlencode({"action": "query", "list": "search", "srnamespace": 0, "srlimit": 10,
                                    "srsearch": "%s haswbstatement:P31=%s" % (query, VIDEO_GAME), "srprop": "",
                                    "format": "json"})
        return [{"id": h["title"], "label": "", "match": {}}
                for h in ((_get_json(WD_API + "?" + q) or {}).get("query") or {}).get("search") or []
                if re.match(r"Q\d+$", h.get("title", ""))]

    with ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(prefix), pool.submit(fulltext)]
        lists, fails = [], []
        for j in jobs:
            try:
                lists.append(j.result())
            except Exception as e:
                lists.append([])
                fails.append(e)
    if len(fails) == 2:
        raise fails[0]
    out, seen = [], set()
    for f in lists[0] + lists[1]:
        if f["id"] not in seen:
            seen.add(f["id"])
            out.append(f)
    return out


def _wiki_rescue(query):
    """For a misspelt game ("valorent"): Wikipedia's "did you mean", then the Wikidata items of its best pages."""
    def titles(text):
        q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": text + " video game",
                                    "srlimit": 6, "srinfo": "suggestion", "srprop": "", "format": "json"})
        d = (_get_json(WIKI_API + "?" + q) or {}).get("query") or {}
        return [h["title"] for h in d.get("search") or []], (d.get("searchinfo") or {}).get("suggestion") or ""
    try:
        found, suggestion = titles(query)
        if suggestion:
            better, _ = titles(re.sub(r"\s*video game$", "", suggestion))
            found = better + [t for t in found if t not in better]
        if not found:
            return []
        q = urllib.parse.urlencode({"action": "query", "prop": "pageprops", "ppprop": "wikibase_item", "redirects": 1,
                                    "titles": "|".join(found[:8]), "format": "json", "formatversion": 2})
        pages = ((_get_json(WIKI_API + "?" + q) or {}).get("query") or {}).get("pages") or []
        order = {t: i for i, t in enumerate(found)}
        pages.sort(key=lambda p: order.get(p.get("title"), 99))
        return [{"id": p["pageprops"]["wikibase_item"], "label": "", "match": {}}
                for p in pages if (p.get("pageprops") or {}).get("wikibase_item")]
    except Exception:
        return []


def search_wikidata(query, limit=10):
    """Search every game in Wikidata by name or nickname, as you type. Returns games only (not films, series,
    tournaments...), best match first, with year, platforms, genres and the official cover from Wikipedia."""
    key = _norm(query)
    with _WD_LOCK:
        hit = _WD_CACHE.get(key)
        if hit and time.time() - hit[0] < _WD_TTL:
            return [dict(g) for g in hit[1]]
    found = _wd_candidates(query) or _wiki_rescue(query)
    if not found:
        return []
    ids = [f["id"] for f in found]
    q = urllib.parse.urlencode({"action": "wbgetentities", "ids": "|".join(ids[:50]), "props": "claims|sitelinks|labels",
                                "languages": "en|mul", "sitefilter": "enwiki", "format": "json"})
    ents = (_get_json(WD_API + "?" + q) or {}).get("entities") or {}
    if not any(VIDEO_GAME in _claim_ids((ents.get(i) or {}).get("claims") or {}, "P31") for i in ids):
        # nothing that is a game: maybe a typo ("valorent"); ask Wikipedia what was meant
        more = [f for f in _wiki_rescue(query) if f["id"] not in ents]
        if more:
            found = more
            q = urllib.parse.urlencode({"action": "wbgetentities", "ids": "|".join(f["id"] for f in more),
                                        "props": "claims|sitelinks|labels", "languages": "en|mul",
                                        "sitefilter": "enwiki", "format": "json"})
            ents = (_get_json(WD_API + "?" + q) or {}).get("entities") or {}
    games = []
    for f in found:
        e = ents.get(f.get("id")) or {}
        claims = e.get("claims") or {}
        if VIDEO_GAME not in _claim_ids(claims, "P31"):
            continue
        games.append((f, e, claims))
        if len(games) >= limit:
            break
    if not games:
        return []
    # names of platforms and genres we don't know by heart, and the Wikipedia covers, fetched side by side
    extra = []
    for _, _, c in games:
        extra += [p for p in _claim_ids(c, "P400") if p not in PLATFORMS] + _claim_ids(c, "P136")[:3]
    extra = list(dict.fromkeys(extra))[:50]
    titles = [((e.get("sitelinks") or {}).get("enwiki") or {}).get("title") for _, e, _ in games]

    def names():
        if not extra:
            return {}
        q = urllib.parse.urlencode({"action": "wbgetentities", "ids": "|".join(extra), "props": "labels",
                                    "languages": "en|mul", "format": "json"})
        return {k: _label(v) for k, v in ((_get_json(WD_API + "?" + q) or {}).get("entities") or {}).items()}

    with ThreadPoolExecutor(2) as pool:
        f_names, f_imgs = pool.submit(names), pool.submit(wiki_page_images, titles)
        try:
            label_of = f_names.result()
        except Exception:
            label_of = {}
        try:
            imgs = f_imgs.result()
        except Exception:
            imgs = {}
    out = []
    for (f, e, c), title in zip(games, titles):
        plats = []
        for p in _claim_ids(c, "P400"):
            n = PLATFORMS.get(p) or label_of.get(p) or ""
            n = {"Microsoft Windows": "PC", "macOS": "Mac", "Linux": "Linux"}.get(n, n)
            if n and n not in plats:
                plats.append(n)
        plats.sort(key=lambda n: PLATFORM_ORDER.index(n) if n in PLATFORM_ORDER else 99)
        genres = [label_of.get(g, "") for g in _claim_ids(c, "P136")[:3]]
        genres = [g[:1].upper() + g[1:] for g in genres if g]
        steam = next(iter(_claim_ids(c, "P1733")), "")
        cover, thumb = imgs.get(title) or ("", "")
        commons = next(iter(_claim_ids(c, "P18")), "")
        name = _wiki_name(title) or _label(e) or f.get("label") or ""
        g = {
            "uid": "wd:%s" % f["id"],
            "wikidata_id": f["id"],
            "source": "Wikipedia" if cover else "Wikidata",
            "wiki_title": title or "",
            "name": name,
            "year": _claim_year(c),
            "platforms": plats,
            "genres": ", ".join(genres),
            "poster": cover or ("https://commons.wikimedia.org/wiki/Special:FilePath/%s?width=600"
                                % urllib.parse.quote(commons.replace(" ", "_")) if commons else ""),
            "thumb": thumb or "",
            "artwork": "",
            "screenshots": [],
            "url": ("https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))) if title
                   else "https://www.wikidata.org/wiki/" + f["id"],
            "matched": (f.get("match") or {}).get("text", ""),
        }
        if steam.isdigit():
            # also on Steam: use its store page, screenshots and wide art too (the cover stays the official one)
            cdn = "https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/%s/" % steam
            g.update({"uid": "steam:%s" % steam, "steam_id": int(steam), "source": "Steam",
                      "artwork": cdn + "library_hero.jpg", "header": cdn + "header.jpg",
                      "poster": g["poster"] or cdn + "library_600x900.jpg",
                      "url": "https://store.steampowered.com/app/%s" % steam})
        out.append(g)
    with _WD_LOCK:
        if len(_WD_CACHE) > 300:
            _WD_CACHE.clear()
        _WD_CACHE[key] = (time.time(), [dict(g) for g in out])
    return out

def wiki_cover(name, wiki_title=""):
    """The official cover for one game: its own article if known, else the best search match."""
    if wiki_title:
        try:
            got = wiki_page_images([wiki_title]).get(wiki_title)
            if got:
                return {"poster": got[0], "thumb": got[1], "wiki_title": wiki_title, "name": _wiki_name(wiki_title)}
        except Exception:
            pass
    hits = search_wikipedia(wiki_title or name, limit=5)
    want = _norm(wiki_title or name)
    hits.sort(key=lambda g: (_norm(g["wiki_title"]) != want and _norm(g["name"]) != want))
    return hits[0] if hits and (_norm(hits[0]["name"]) == _norm(name) or _norm(hits[0]["wiki_title"]) == want) else None


def search(query, rawg_key=""):
    """Find any game, like a search engine: Wikidata (every platform) first, then Steam and RAWG matches it missed.
    The sources are asked side by side, so a search takes about as long as the slowest one."""
    query = (query or "").strip()
    if not query:
        return [], []
    errors = []
    with ThreadPoolExecutor(3) as pool:
        jobs = {"Wikidata": pool.submit(search_wikidata, query), "Steam": pool.submit(search_steam, query)}
        if rawg_key:
            jobs["RAWG"] = pool.submit(search_rawg, query, rawg_key)
        got = {}
        for name, job in jobs.items():
            try:
                got[name] = job.result()
            except Exception as e:
                got[name] = []
                errors.append("%s: %s" % (name, e))
    if "Wikidata" in [e.split(":")[0] for e in errors]:
        # Wikidata is down: Steam and RAWG as before, plus Wikipedia covers for games that aren't on Steam
        errors = [e for e in errors if not e.startswith("Wikidata")]
        results, seen = [], set()
        for r in (got.get("RAWG") or []) + (got.get("Steam") or []):
            if _norm(r.get("name")) not in seen:
                seen.add(_norm(r.get("name")))
                results.append(r)
        try:
            by_name = {_norm(r["name"]): r for r in results}
            for w in search_wikipedia(query):
                other = by_name.get(_norm(w["name"]))
                if other:
                    other.setdefault("wiki_title", w["wiki_title"])
                else:
                    results.append(w)
        except Exception as e:
            errors.append("Wikipedia: %s" % e)
        want = _norm(query)
        results.sort(key=lambda r: 0 if _norm(r["name"]) == want else 1)
        return results, errors
    results = list(got.get("Wikidata") or [])
    by_steam = {r.get("steam_id"): r for r in results if r.get("steam_id")}
    by_name = {_norm(r["name"]): r for r in results}
    words = _norm(query).split()
    for r in (got.get("RAWG") or []) + (got.get("Steam") or []):
        same = by_steam.get(r.get("steam_id")) or by_name.get(_norm(r.get("name")))
        if not same and not all(re.search(r"\b%s\b" % re.escape(w), _norm(r.get("name"))) for w in words):
            continue        # Steam also returns loosely related add-ons ("... BGM" for "bgmi"): keep real matches only
        if same:
            for k in ("capsule", "rawg_id", "steam_id"):     # keep the extra art links this source has
                if r.get(k) and not same.get(k):
                    same[k] = r[k]
            if not same.get("poster"):
                same["poster"] = r.get("poster")
            continue
        results.append(r)
        by_name[_norm(r.get("name"))] = r
        if r.get("steam_id"):
            by_steam[r["steam_id"]] = r
    want = _norm(query)
    results.sort(key=lambda r: 0 if _norm(r["name"]) == want or _norm(r.get("matched")) == want else 1)
    for r in results:
        r.pop("matched", None)
    return results[:24], errors



# ---------------------------------------------------------------- about the game, and covers from around the world
_INFO_CACHE = {}
# Wikipedias whose game articles often carry a different cover (other regions' box art); asked side by side
COVER_WIKIS = [("ja", "Japan"), ("it", "Italy"), ("ru", "Russia"), ("pt", "Brazil / Portugal"), ("zh", "China"),
               ("ko", "Korea"), ("fr", "France"), ("es", "Spain"), ("de", "Germany"), ("pl", "Poland"),
               ("uk", "Ukraine"), ("tr", "Turkey")]


def _wiki_api(lang):
    return "https://%s.wikipedia.org/w/api.php" % lang


def wikidata_id(game):
    """The game's Wikidata item, from what we know about it (search result, Wikipedia article or name)."""
    if game.get("wikidata_id"):
        return game["wikidata_id"]
    title = game.get("wiki_title")
    if title:
        q = urllib.parse.urlencode({"action": "query", "prop": "pageprops", "ppprop": "wikibase_item", "redirects": 1,
                                    "titles": title, "format": "json", "formatversion": 2})
        for p in ((_get_json(WIKI_API + "?" + q) or {}).get("query") or {}).get("pages") or []:
            qid = (p.get("pageprops") or {}).get("wikibase_item")
            if qid:
                return qid
    name = (game.get("name") or "").strip()
    if name:
        hits = search_wikidata(name, limit=3)
        exact = [h for h in hits if _norm(h["name"]) == _norm(name)]
        if exact:
            return exact[0].get("wikidata_id")
    return ""


def game_info(game):
    """A short synopsis and the main facts about a game, for its page: from Wikipedia (any platform),
    then Steam's store text, then Wikidata's one-line description."""
    key = game.get("wikidata_id") or game.get("wiki_title") or game.get("steam_id") or _norm(game.get("name"))
    hit = _INFO_CACHE.get(key)
    if hit and time.time() - hit[0] < 3600:
        return dict(hit[1])
    info = {"synopsis": "", "source": "", "url": "", "developers": [], "publishers": [], "platforms": [],
            "year": game.get("year") or ""}
    qid, title = "", game.get("wiki_title") or ""
    try:
        qid = wikidata_id(game)
    except Exception:
        pass
    if qid:
        try:
            q = urllib.parse.urlencode({"action": "wbgetentities", "ids": qid, "props": "claims|sitelinks|descriptions",
                                        "languages": "en", "sitefilter": "enwiki", "format": "json"})
            e = ((_get_json(WD_API + "?" + q) or {}).get("entities") or {}).get(qid) or {}
            c = e.get("claims") or {}
            title = title or ((e.get("sitelinks") or {}).get("enwiki") or {}).get("title", "")
            ids = list(dict.fromkeys(_claim_ids(c, "P178")[:3] + _claim_ids(c, "P123")[:3] +
                                     [p for p in _claim_ids(c, "P400") if p not in PLATFORMS]))
            names = {}
            if ids:
                q = urllib.parse.urlencode({"action": "wbgetentities", "ids": "|".join(ids[:40]), "props": "labels",
                                            "languages": "en|mul", "format": "json"})
                names = {k: _label(v) for k, v in ((_get_json(WD_API + "?" + q) or {}).get("entities") or {}).items()}
            info["developers"] = [names[i] for i in _claim_ids(c, "P178")[:3] if names.get(i)]
            info["publishers"] = [names[i] for i in _claim_ids(c, "P123")[:3] if names.get(i)]
            plats = []
            for p in _claim_ids(c, "P400"):
                n = PLATFORMS.get(p) or {"Microsoft Windows": "PC", "macOS": "Mac"}.get(names.get(p, ""), names.get(p, ""))
                if n and n not in plats:
                    plats.append(n)
            info["platforms"] = sorted(plats, key=lambda n: PLATFORM_ORDER.index(n) if n in PLATFORM_ORDER else 99)
            info["year"] = info["year"] or _claim_year(c)
            info["description"] = ((e.get("descriptions") or {}).get("en") or {}).get("value", "")
        except Exception:
            pass
    if title:
        try:
            q = urllib.parse.urlencode({"action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1,
                                        "redirects": 1, "titles": title, "format": "json", "formatversion": 2})
            pages = ((_get_json(WIKI_API + "?" + q) or {}).get("query") or {}).get("pages") or []
            text = (pages[0].get("extract") or "").strip() if pages else ""
            if text:
                info.update(synopsis=_trim(text), source="Wikipedia",
                            url="https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")))
        except Exception:
            pass
    if game.get("steam_id") and (not info["synopsis"] or not info["developers"]):
        try:
            d = steam_details(game["steam_id"])
            if not info["synopsis"] and d.get("about"):
                info.update(synopsis=d["about"], source="Steam",
                            url="https://store.steampowered.com/app/%s" % int(game["steam_id"]))
            info["developers"] = info["developers"] or d.get("developers", [])[:3]
            info["publishers"] = info["publishers"] or d.get("publishers", [])[:3]
        except Exception:
            pass
    if not info["synopsis"] and info.get("description"):
        info.update(synopsis=info["description"][:1].upper() + info["description"][1:] + ".", source="Wikidata",
                    url="https://www.wikidata.org/wiki/" + qid)
    info["platforms"] = info["platforms"] or list(game.get("platforms") or [])
    info.pop("description", None)
    _INFO_CACHE[key] = (time.time(), dict(info))
    return info


def _trim(text, limit=1400):
    """The intro, at most about 1,400 characters, cut at the end of a sentence."""
    text = re.sub(r"\n{2,}", "\n\n", text).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind(".\n"))
    return (cut[:end + 1] if end > limit * 0.5 else cut.rstrip() + "…").strip()


def regional_covers(game, limit=10):
    """The game's covers as other countries' Wikipedias show them (Japanese, Italian, Russian box art...).
    Wide pictures come back as backdrops; logos and drawings (SVG) are skipped."""
    qid = wikidata_id(game)
    if not qid:
        return []
    q = urllib.parse.urlencode({"action": "wbgetentities", "ids": qid, "props": "sitelinks", "format": "json"})
    links = (((_get_json(WD_API + "?" + q) or {}).get("entities") or {}).get(qid) or {}).get("sitelinks") or {}
    wanted = [(lang, region, (links.get(lang + "wiki") or {}).get("title")) for lang, region in COVER_WIKIS]
    wanted = [w for w in wanted if w[2]]

    def one(job):
        lang, region, title = job
        q = urllib.parse.urlencode({"action": "query", "prop": "pageimages", "piprop": "original|thumbnail",
                                    "pithumbsize": 400, "pilicense": "any", "redirects": 1, "titles": title,
                                    "format": "json", "formatversion": 2})
        pages = ((_get_json(_wiki_api(lang) + "?" + q, timeout=8) or {}).get("query") or {}).get("pages") or []
        o = (pages[0].get("original") or {}) if pages else {}
        if not o.get("source"):
            return None
        return {"url": o["source"], "thumb": ((pages[0].get("thumbnail") or {}).get("source")) or o["source"],
                "w": o.get("width") or 0, "h": o.get("height") or 0, "region": region, "lang": lang}

    out = []
    with ThreadPoolExecutor(6) as pool:
        for r in pool.map(lambda j: _safe(one, j), wanted):
            if r:
                out.append(r)
    seen, items = set(), []
    for r in out:
        name = urllib.parse.unquote(r["url"].rsplit("/", 1)[-1]).lower()
        if name in seen or name.endswith(".svg") or not r["url"].startswith("https://"):
            continue
        seen.add(name)
        ratio = (r["h"] / r["w"]) if r["w"] else 0
        if ratio >= 1.1:
            items.append({"url": r["url"], "thumb": r["thumb"], "kind": "official",
                          "source": "%s cover" % r["region"], "label": "%s Wikipedia" % r["lang"]})
        elif 0 < ratio <= 0.75:
            items.append({"url": r["url"], "thumb": r["thumb"], "kind": "wide",
                          "source": "%s Wikipedia" % r["region"], "label": "artwork"})
        if len(items) >= limit:
            break
    return items


def _safe(fn, arg):
    try:
        return fn(arg)
    except Exception:
        return None

# ---------------------------------------------------------------- artwork gallery
def _add(items, url, kind, source, label="", thumb=None):
    if not (url and url.startswith("https://")):
        return
    for i in items:
        if i["url"] == url:
            if i["kind"] == "custom" and kind != "custom":     # your pick came from a known source: say which
                i.update(kind=kind, source=source, label=label, thumb=thumb or i["thumb"])
            return
    items.append({"url": url, "thumb": thumb or url, "kind": kind, "source": source, "label": label})


def _sgdb(path, key):
    data = _get_json("https://www.steamgriddb.com/api/v2" + path, headers={"Authorization": "Bearer " + key})
    if not data.get("success", True):
        raise ValueError(", ".join(data.get("errors") or ["SteamGridDB error"]))
    return data.get("data") or []


# kosaksi.co's own SteamGridDB key is added at build time from a private GitHub secret (never in the public
# code), so everyone gets community posters without a key of their own. A key in Settings still wins.
try:
    from _bundled import SGDB_KEY as BUILT_IN_SGDB_KEY      # written by the build; not in the repository
except Exception:
    BUILT_IN_SGDB_KEY = ""
_SGDB_CACHE = {}
_SGDB_TTL = 24 * 3600            # ask SteamGridDB once a day per game at most


def sgdb_key_for(user_key=""):
    return (user_key or "").strip() or BUILT_IN_SGDB_KEY


def sgdb_art(name, steam_id, key):
    """Community posters (grids) and wide banners (heroes) from SteamGridDB, each credited to its artist.
    Read-only, safe-for-work, and cached so SteamGridDB is asked about a game at most once a day."""
    import hashlib
    ck = (str(steam_id or ""), _norm(name), hashlib.sha256((key or "").encode()).hexdigest()[:16])
    hit = _SGDB_CACHE.get(ck)
    if hit and time.time() - hit[0] < _SGDB_TTL:
        return [dict(i) for i in hit[1]]
    items = _sgdb_art(name, steam_id, key)
    if len(_SGDB_CACHE) > 500:
        _SGDB_CACHE.clear()
    _SGDB_CACHE[ck] = (time.time(), [dict(i) for i in items])
    return items


def _sgdb_art(name, steam_id, key):
    if steam_id:
        game = _sgdb("/games/steam/%s" % int(steam_id), key)
        gid = game.get("id") if isinstance(game, dict) else None
    else:
        found = _sgdb("/search/autocomplete/" + urllib.parse.quote(name), key)
        gid = found[0]["id"] if found else None
    if not gid:
        return []
    items = []
    flt = "nsfw=false&humor=false&types=static"
    def by(x):
        a = (x.get("author") or {}).get("name") or ""
        return ("by " + a) if a else (x.get("style") or "")
    for g in _sgdb("/grids/game/%s?dimensions=600x900,342x482,660x930&%s" % (gid, flt), key)[:40]:
        _add(items, g.get("url"), "community", "SteamGridDB", by(g), g.get("thumb"))
    for h in _sgdb("/heroes/game/%s?%s" % (gid, flt), key)[:12]:
        _add(items, h.get("url"), "wide", "SteamGridDB", by(h) or "banner", h.get("thumb"))
    # moving posters: GIFs, plus animated WebP and APNG, which kosaksi.co turns into a GIF when you pick one
    # (GIF is the moving format Discord plays)
    try:
        anim = _sgdb("/grids/game/%s?dimensions=600x900,342x482,660x930&nsfw=false&humor=false&types=animated"
                     % gid, key)
    except Exception:
        anim = []
    anim = sorted(anim or [], key=lambda g: g.get("mime") != "image/gif")      # ready-made GIFs first
    for g in anim[:30]:
        _add(items, g.get("url"), "animated", "SteamGridDB", by(g), g.get("thumb"))
    return items


def needs_gif(url):
    """A SteamGridDB moving poster that isn't a GIF yet (animated WebP or APNG)."""
    p = urllib.parse.urlparse(str(url or ""))
    host = (p.hostname or "").lower()
    return (p.scheme == "https" and (host == "steamgriddb.com" or host.endswith(".steamgriddb.com"))
            and p.path.lower().endswith((".webp", ".png")))


# ---------------------------------------------------------------- GIFs (KLIPY)
# Tenor's API closed on 30 June 2026; KLIPY is the free GIF library Discord itself moved to. kosaksi.co's key is
# added at build time from a private GitHub secret, like SteamGridDB's, and is never in the public code.
try:
    from _bundled import KLIPY_KEY as BUILT_IN_KLIPY_KEY    # written by the build; not in the repository
except Exception:
    BUILT_IN_KLIPY_KEY = ""
_KLIPY_CACHE = {}
_KLIPY_USER = uuid.uuid4().hex          # KLIPY asks for a per-user id; a random one per run, nothing about you


def _klipy_gif(it):
    """The best GIF link in one KLIPY result: medium first (sharp but small), then the others."""
    files = it.get("file") or it.get("files") or {}
    for size in ("md", "hd", "sm", "xs"):
        f = files.get(size) or {}
        g = f.get("gif") if isinstance(f, dict) else None
        if isinstance(g, dict) and str(g.get("url", "")).startswith("https://"):
            thumb = ((files.get("sm") or {}).get("gif") or {}).get("url") or g["url"]
            return g["url"], thumb
    g = files.get("gif")
    if isinstance(g, dict) and str(g.get("url", "")).startswith("https://"):
        return g["url"], g["url"]
    return None, None


def klipy_gifs(name, key=None):
    """GIFs about a game from KLIPY's free library, safe-for-work, cached for a day per game."""
    key = BUILT_IN_KLIPY_KEY if key is None else key
    name = (name or "").strip()
    if not key or not name:
        return []
    ck = _norm(name)
    hit = _KLIPY_CACHE.get(ck)
    if hit and time.time() - hit[0] < _SGDB_TTL:
        return [dict(i) for i in hit[1]]
    q = urllib.parse.urlencode({"q": name, "per_page": 30, "page": 1, "rating": "pg-13", "customer_id": _KLIPY_USER,
                                "locale": "en_US"})
    data = _get_json("https://api.klipy.com/api/v1/%s/gifs/search?%s" % (urllib.parse.quote(key, safe=""), q))
    body = data.get("data") if isinstance(data, dict) else None
    found = body.get("data") if isinstance(body, dict) else body
    items = []
    for it in found or []:
        if not isinstance(it, dict) or it.get("type") == "ad":
            continue
        url, thumb = _klipy_gif(it)
        _add(items, url, "gif", "KLIPY", str(it.get("title") or "")[:60], thumb)
    if len(_KLIPY_CACHE) > 300:
        _KLIPY_CACHE.clear()
    _KLIPY_CACHE[ck] = (time.time(), [dict(i) for i in items])
    return items


def rawg_art(rawg_id, key):
    items = []
    d = _get_json("https://api.rawg.io/api/games/%s?key=%s" % (int(rawg_id), urllib.parse.quote(key)))
    _add(items, d.get("background_image"), "wide", "RAWG", "cover art")
    _add(items, d.get("background_image_additional"), "wide", "RAWG", "artwork")
    shots = _get_json("https://api.rawg.io/api/games/%s/screenshots?key=%s" % (int(rawg_id), urllib.parse.quote(key)))
    for sh in (shots.get("results") or [])[:12]:
        _add(items, sh.get("image"), "shot", "RAWG", "screenshot")
    return items


def art_for(game, rawg_key="", sgdb_key=""):
    """Every image that could be this game's poster, best first. Returns (items, errors)."""
    items, errors = [], []
    name = (game.get("name") or "").strip()
    sid = game.get("steam_id")
    _add(items, game.get("custom_image"), "custom", "Yours", "current")
    if name:
        try:
            w = wiki_cover(name, game.get("wiki_title", ""))
            if w:
                _add(items, w["poster"], "official", "Wikipedia", "official cover", w.get("thumb"))
        except Exception as e:
            errors.append("Wikipedia: %s" % e)
    if sid:
        cdn = "https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/%s/" % int(sid)
        _add(items, cdn + "library_600x900.jpg", "official", "Steam", "box art")
        _add(items, cdn + "library_600x900_2x.jpg", "official", "Steam", "box art (large)")
        try:
            d = steam_details(sid)
            _add(items, d.get("header"), "wide", "Steam", "header")
            _add(items, d.get("capsule"), "wide", "Steam", "capsule")
            _add(items, d.get("background"), "wide", "Steam", "background")
            for sh in d.get("screenshots", []):
                _add(items, sh, "shot", "Steam", "screenshot")
        except Exception as e:
            errors.append("Steam: %s" % e)
        _add(items, cdn + "library_hero.jpg", "wide", "Steam", "hero")
    if name and game.get("source") != "Custom":
        try:
            for r in regional_covers(game):
                mine = next((i for i in items if i["url"] == r["url"] and i["kind"] == "custom"), None)
                if mine:
                    mine.update(kind=r["kind"], source=r["source"], label=r["label"], thumb=r["thumb"])
                elif r["url"] not in {i["url"] for i in items} and \
                        urllib.parse.unquote(r["url"].rsplit("/", 1)[-1]).lower() not in \
                        {urllib.parse.unquote(i["url"].split("?")[0].rsplit("/", 1)[-1]).lower() for i in items}:
                    items.append(r)
        except Exception:
            pass                       # a bonus: never an error message if other countries' Wikipedias don't answer
    _add(items, game.get("poster"), "official" if game.get("source") in ("Steam", "Wikipedia") else "poster",
         game.get("source") or "Current", "current poster")
    _add(items, game.get("artwork"), "wide", game.get("source") or "Current", "artwork")
    for sh in game.get("screenshots") or []:
        _add(items, sh, "shot", game.get("source") or "Current", "screenshot")
    if game.get("rawg_id") and rawg_key:
        try:
            items += [i for i in rawg_art(game["rawg_id"], rawg_key) if i["url"] not in {x["url"] for x in items}]
        except Exception as e:
            errors.append("RAWG: %s" % e)
    sgdb_key = sgdb_key_for(sgdb_key)
    if sgdb_key and name:
        try:
            items += [i for i in sgdb_art(name, sid, sgdb_key) if i["url"] not in {x["url"] for x in items}]
        except Exception as e:
            if sgdb_key != BUILT_IN_SGDB_KEY:      # your own key: say what went wrong; the built-in one: stay quiet
                errors.append("SteamGridDB: %s" % e)
    if name:
        try:
            items += [i for i in klipy_gifs(name) if i["url"] not in {x["url"] for x in items}]
        except Exception:
            pass                       # a bonus: GIF search never puts an error on the poster picker
    if name and len(items) < 6:          # custom or obscure game: suggest art from similar database matches
        try:
            for g in search(name, rawg_key)[0][:8]:
                _add(items, g.get("poster"), "poster", g.get("source"), g.get("name"))
        except Exception as e:
            errors.append("Search: %s" % e)
    return items, errors


# ---------------------------------------------------------------- your own image
IMAGE_TYPES = {b"\x89PNG": ("png", "image/png"), b"\xff\xd8\xff": ("jpg", "image/jpeg"),
               b"GIF8": ("gif", "image/gif"), b"RIFF": ("webp", "image/webp")}
MAX_UPLOAD = 8 * 1024 * 1024


def image_type(data):
    for magic, t in IMAGE_TYPES.items():
        if data.startswith(magic) and (magic != b"RIFF" or data[8:12] == b"WEBP"):
            return t
    return None


# kosaksi.co's own ImgBB key is added at build time from a private GitHub secret, like the SteamGridDB key.
try:
    from _bundled import IMGBB_KEY as BUILT_IN_IMGBB_KEY    # written by the build; not in the repository
except Exception:
    BUILT_IN_IMGBB_KEY = ""
IMGBB_URL = "https://api.imgbb.com/1/upload"
# Hosts never handed to Discord: catbox images show as a "?", and GitHub links (raw.githubusercontent.com, where
# older versions kept built-in posters and DNA emblems) could turn the card into "GitHub". Moved to ImgBB instead.
NOT_FOR_DISCORD = ("catbox.moe", "githubusercontent.com", "github.com")


# Hosts whose pictures Discord is known to show on a card (and in the little icon beside your name). A poster
# from anywhere else (Wikipedia, RAWG, SteamGridDB, any site) is copied to ImgBB once and that copy is used:
# when Discord can't load a picture it shows a "?" instead.
SAFE_FOR_DISCORD = ("steamstatic.com", "akamaihd.net", "ibb.co", "discordapp.com", "discordapp.net")


def discord_safe(url):
    host = urllib.parse.urlsplit(str(url or "")).hostname or ""
    return any(host == h or host.endswith("." + h) for h in SAFE_FOR_DISCORD)


def discord_cant_show(url):
    """True for a link on a host whose images Discord won't load."""
    host = urllib.parse.urlsplit(str(url or "")).hostname or ""
    return any(host == h or host.endswith("." + h) for h in NOT_FOR_DISCORD)


PROBLEM_LOG = None      # set by the app: a small file of recent upload/GIF problems, to trace what went wrong


def log_problem(text):
    """Note a problem (never a key or a login) in the app's small problems log; keeps the last 200 lines."""
    if not PROBLEM_LOG:
        return
    try:
        lines = []
        if os.path.exists(PROBLEM_LOG):
            with open(PROBLEM_LOG, encoding="utf-8") as f:
                lines = f.read().splitlines()[-199:]
        lines.append(time.strftime("%Y-%m-%d %H:%M:%S ") + re.sub(r"key=[^&\s]+", "key=…", str(text))[:300])
        with open(PROBLEM_LOG, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass


def _imgbb(field, filename=None, ctype=None, key=None):
    key = key if key is not None else BUILT_IN_IMGBB_KEY
    if not key:
        raise ValueError("Image uploads aren't set up in this copy of kosaksi.co. You can paste an image link instead.")
    boundary = "kosaksi" + secrets.token_hex(12)
    if filename:
        head = ("--%s\r\nContent-Disposition: form-data; name=\"image\"; filename=\"%s\"\r\n"
                "Content-Type: %s\r\n\r\n" % (boundary, filename, ctype)).encode()
    else:
        head = ("--%s\r\nContent-Disposition: form-data; name=\"image\"\r\n\r\n" % boundary).encode()
    body = head + field + ("\r\n--%s--\r\n" % boundary).encode()
    req = urllib.request.Request(IMGBB_URL + "?key=" + urllib.parse.quote(key), data=body, method="POST",
                                 headers={**UA, "Content-Type": "multipart/form-data; boundary=" + boundary})
    j = None
    for attempt in range(3):                     # ImgBB sometimes drops a request or is busy: try again, then give up
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                j = json.loads(r.read().decode("utf-8", "replace") or "{}")
            break
        except urllib.error.HTTPError as e:
            try:
                j = json.loads(e.read().decode("utf-8", "replace") or "{}")
            except ValueError:
                j = {}
            msg = ((j.get("error") or {}).get("message") if isinstance(j.get("error"), dict) else "") or "HTTP %s" % e.code
            if (e.code >= 500 or e.code == 429) and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            log_problem("ImgBB upload: " + msg)
            raise ValueError("Couldn't upload the image (%s). You can paste an image link instead." % msg)
        except (urllib.error.URLError, OSError, ValueError) as e:
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            log_problem("ImgBB upload: %s" % getattr(e, "reason", e))
            raise ValueError("Couldn't upload the image (%s). You can paste an image link instead." % getattr(e, "reason", e))
    url = ((j.get("data") or {}).get("url") or "") if isinstance(j, dict) else ""
    if not url.startswith("https://"):
        raise ValueError("The image host didn't give a link back. You can paste an image link instead.")
    return url


def upload_image(data):
    """Put an image online (ImgBB) so Discord can show it. Returns its https link."""
    if len(data) > MAX_UPLOAD:
        raise ValueError("That image is too big (max 8 MB).")
    t = image_type(data)
    if not t:
        raise ValueError("That file isn't a PNG, JPG, GIF or WebP image.")
    return _imgbb(data, "poster.%s" % t[0], t[1])


def rehost(url):
    """Copy an image that mustn't go to Discord (a catbox or GitHub link) to ImgBB and return the new link."""
    if not str(url or "").startswith("https://"):
        raise ValueError("Not an https image link.")
    return _imgbb(str(url).encode("utf-8"))
