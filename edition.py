"""First-run steps for everyone, and special editions of kosaksi.co (a copy made for one person).

Everyone gets the intro, a welcome message, 5 favourite games and the Character DNA lock (state()). A special
edition is the same app plus a small
_edition.json, added by its own build (tools/bundle_edition.py, from editions/<id>.json). It brings:
- its own intro, welcome message and first-run steps (in web/index.html, switched on by <html class="sg">),
- 5 favourite games picked at first run,
- its own update channel: releases tagged "<channel>-v1.2.3" in its own PRIVATE repository ("repo"), read with a
  read-only key added at build time (UPDATE_TOKEN in _bundled.py); it never takes an ordinary release.
"""
import json
import os
import re

import dna
import game_catalog

HERE = os.path.dirname(os.path.abspath(__file__))
FAV_COUNT = 5
# the first 5 posters of the picker: big games with an official Steam poster
POPULAR = ["Grand Theft Auto V", "Counter-Strike 2", "Elden Ring", "Red Dead Redemption 2", "Cyberpunk 2077"]


def _clean(e):
    if not isinstance(e, dict):
        return None
    ident = str(e.get("id") or "").strip()
    name = str(e.get("name") or "").strip()
    channel = str(e.get("channel") or "").strip().lower()
    repo = str(e.get("repo") or "").strip()
    if not (re.fullmatch(r"[A-Z]{2,4}-\d{3}", ident) and name and re.fullmatch(r"[a-z]{2,8}", channel)):
        return None
    return {"id": ident, "name": name[:40], "full_name": str(e.get("full_name") or name)[:60],
            "from": str(e.get("from") or "")[:40], "channel": channel,
            "repo": repo if re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", repo) else ""}


def load(path=None):
    """This copy's edition, or None for the ordinary app. KOSAKSI_EDITION (a file path) is for tests."""
    for p in [path, os.environ.get("KOSAKSI_EDITION"), os.path.join(HERE, "_edition.json")]:
        if p and os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as f:
                    return _clean(json.load(f))
            except (OSError, ValueError):
                return None
    return None


EDITION = load()


def _catalog_entry(name):
    n = dna._norm(name)
    for entry in game_catalog.CATALOG:
        cname, kinds, series, app = entry
        if dna._norm(cname) == n or (series and re.search(series, name.lower())):
            return entry
    return None


def _card(entry, why=""):
    name, kinds, series, app = entry
    return {"name": name, "poster": game_catalog.STEAM_POSTER % app, "kinds": list(kinds)[:3], "why": why}


def picks(picked=None, limit=10):
    """Games for the favourites picker. Nothing picked yet: the 5 popular ones. Then games like the ones picked,
    best match first, never one already picked. Only games with an official poster are offered."""
    picked = [str(p) for p in (picked or []) if str(p).strip()][:FAV_COUNT]
    chosen = [e for e in (_catalog_entry(p) for p in picked) if e]
    pool = [e for e in game_catalog.CATALOG if e[3] and not dna._already(e, picked)]   # GTA VI still offers GTA V
    if not chosen:
        if picked:                                        # games from search that aren't in the catalog
            return [_card(e) for e in pool if e[0] in POPULAR] or [_card(e) for e in pool[:limit]]
        by = {e[0]: e for e in game_catalog.CATALOG}
        return [_card(by[n]) for n in POPULAR]
    scored = []
    for rank, e in enumerate(pool):
        best, why = 0.0, ""
        for c in chosen:
            a, b = set(e[1]), set(c[1])
            s = len(a & b) / max(1, len(a | b))
            if c[2] and re.search(c[2], e[0].lower()):
                s += 1                                    # same series
            if s > best:
                best, why = s, "Like " + c[0]
        if best > 0:
            scored.append((best, rank, e, why))
    scored.sort(key=lambda x: (-x[0], x[1]))              # ties: the catalog's own order (better known first)
    return [_card(e, why) for _, _, e, why in scored[:limit]]


def clean_favs(games):
    """Exactly 5 favourites, each a name and an https poster (or none)."""
    if not isinstance(games, list) or len(games) != FAV_COUNT:
        raise ValueError("Pick exactly %d games." % FAV_COUNT)
    out, seen = [], set()
    for g in games:
        g = g if isinstance(g, dict) else {}
        name = str(g.get("name") or "").strip()[:80]
        poster = str(g.get("poster") or "").strip()
        if not name:
            raise ValueError("Every favourite needs a name.")
        if poster and not poster.startswith("https://"):
            poster = ""
        if dna._norm(name) in seen:
            raise ValueError("Pick %d different games." % FAV_COUNT)
        seen.add(dna._norm(name))
        out.append({"name": name, "poster": poster[:500]})
    return out


def state(cfg):
    """The first-run steps everyone gets (intro, a welcome message, 5 favourites, the DNA lock). A special
    edition adds its own name, message and number; the standard app uses the Discord name once logged in."""
    acc = cfg.get("account") or {}
    me = str(acc.get("global_name") or acc.get("username") or "").strip()[:40]
    base = {"welcome_seen": bool(cfg.get("edition_welcome_seen")), "favs": list(cfg.get("edition_favs") or []),
            "fav_count": FAV_COUNT}
    if not EDITION:
        return dict(base, id="", name=me, full_name=me, standard=True)
    return dict(EDITION, standard=False, **base)
