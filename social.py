"""Diary and Friends: a Letterboxd for your games.

- Diary: every game you've played (from the play journal) with your rating (half a star to 5 stars), a heart and a
  short review. It's kept on this computer and works with no internet.
- Friends: if you join, your diary, your top 4, your totals and the game you're playing now go to kosaksi.co's
  social server (server/), where people you let follow you see them in their feed. Joining uses the Discord login
  kosaksi.co already has; leaving deletes everything about you there.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

# The social server's address (see server/README.md). Empty until it's online: the diary still works without it.
SOCIAL_URL = ""
NOW_EVERY = 10 * 60          # remind the server you're still playing (it fades what isn't confirmed for 15 minutes)
SYNC_AT_JOIN = 40            # diary entries sent straight away when you join (the rest follow a few minutes later)


class SocialError(Exception):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


def base_url():
    url = (os.environ.get("KOSAKSI_SOCIAL_URL") or SOCIAL_URL or "").strip().rstrip("/")
    p = urllib.parse.urlparse(url)
    if p.scheme == "https" and p.hostname:
        return url
    if p.scheme == "http" and p.hostname in ("127.0.0.1", "localhost"):     # a copy running on this computer
        return url
    return ""


# ---------------------------------------------------------------- the diary (on this computer)
def _clean_rating(v):
    try:
        r = int(round(float(v)))
    except (TypeError, ValueError):
        return 0
    return max(0, min(10, r))


def _https(v):
    v = str(v or "").strip()
    return v if v.startswith("https://") and len(v) <= 512 and not any(c in v for c in " \"'<>\\") else ""


def clean_entry(d):
    """What the diary keeps for one game, tidied."""
    uid = str(d.get("uid") or "").strip()[:120]
    name = str(d.get("name") or "").strip()[:120]
    if not uid or not name:
        raise ValueError("Which game is this?")
    try:
        sid = int(d.get("steam_id") or 0)
    except (TypeError, ValueError):
        sid = 0
    return {"uid": uid, "name": name, "poster": _https(d.get("poster")), "steam_id": sid if 0 < sid < 10 ** 10 else 0,
            "rating": _clean_rating(d.get("rating")), "liked": bool(d.get("liked")),
            "review": str(d.get("review") or "").strip()[:2000]}


def diary(sessions, library, entries):
    """Every game you've played or written about, most recent first, with hours and your rating/heart/review."""
    games = {}
    for s in sessions:
        uid = s.get("uid") or s.get("name")
        if not uid:
            continue
        g = games.setdefault(uid, {"uid": uid, "name": s.get("name") or uid, "secs": 0, "sessions": 0, "first": s["start"],
                                   "last": 0})
        g["secs"] += s["secs"]
        g["sessions"] += 1
        g["first"] = min(g["first"], s["start"])
        g["last"] = max(g["last"], s["start"] + s["secs"])
    lib = {g.get("uid"): g for g in library or () if g.get("uid")}
    for uid, e in (entries or {}).items():
        games.setdefault(uid, {"uid": uid, "name": e.get("name") or uid, "secs": 0, "sessions": 0,
                               "first": e.get("updated", 0), "last": e.get("updated", 0)})
    out = []
    for uid, g in games.items():
        e = (entries or {}).get(uid) or {}
        L = lib.get(uid) or {}
        out.append({"uid": uid, "name": L.get("name") or g["name"],
                    "poster": L.get("custom_image") or L.get("poster") or e.get("poster") or "",
                    "steam_id": L.get("steam_id") or e.get("steam_id") or 0,
                    "hours": round(g["secs"] / 3600, 1), "sessions": g["sessions"], "first": int(g["first"]),
                    "last": int(g["last"]), "rating": e.get("rating", 0), "liked": bool(e.get("liked")),
                    "review": e.get("review", ""), "updated": e.get("updated", 0)})
    out.sort(key=lambda x: -max(x["last"], x["updated"]))
    return out


def worth_sharing(e):
    return bool(e.get("rating") or e.get("liked") or e.get("review"))


# ---------------------------------------------------------------- the social server
class Client:
    """Talks to the social server. The session token lives in config.json next to the Discord login."""

    def __init__(self, cfg, save):
        self.cfg, self.save = cfg, save
        self.lock = threading.Lock()

    @property
    def state(self):
        return self.cfg.setdefault("social", {})

    @property
    def joined(self):
        return bool(self.state.get("token"))

    def request(self, method, path, body=None, auth=True, timeout=12):
        url = base_url()
        if not url:
            raise SocialError("Friends is coming soon. Your diary works already.", 503)
        headers = {"Content-Type": "application/json", "User-Agent": "kosaksi.co"}
        if auth:
            if not self.joined:
                raise SocialError("Join Friends first.", 401)
            headers["Authorization"] = "Bearer " + self.state["token"]
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode("utf-8")).get("error")
            except Exception:
                msg = None
            if e.code == 401 and auth:
                with self.lock:                 # the server forgot us (or we left elsewhere): join again
                    self.state.pop("token", None)
                    self.save()
            raise SocialError(msg or "Friends had a problem (%d)." % e.code, e.code)
        except (urllib.error.URLError, OSError, ValueError):
            raise SocialError("Couldn't reach Friends. Check your internet and try again.", 0)

    def join(self, discord_token):
        r = self.request("POST", "/v1/session", {"discord_token": discord_token}, auth=False)
        with self.lock:
            self.state.update(token=r["token"], me=r.get("me"), joined_at=int(time.time()), pending=[])
            self.save()
        return r.get("me")

    def leave(self, delete=False):
        try:
            if delete:
                self.request("DELETE", "/v1/me")
            elif self.joined:
                self.request("DELETE", "/v1/session")
        finally:
            with self.lock:
                self.cfg["social"] = {}          # this computer forgets the session either way
                self.save()

    # -- things that happen by themselves (in the background, never in the way)
    def later(self, fn, *a):
        if not (base_url() and self.joined):
            return
        threading.Thread(target=self._quietly, args=(fn,) + a, daemon=True).start()

    def _quietly(self, fn, *a):
        try:
            fn(*a)
        except SocialError as e:
            print("Friends:", e)

    def send_entry(self, e):
        """Share one diary entry (or take it back if it no longer says anything)."""
        q = urllib.parse.quote(e["uid"], safe="")
        try:
            if worth_sharing(e):
                self.request("PUT", "/v1/logs/" + q, {k: e.get(k) for k in
                                                     ("name", "poster", "steam_id", "rating", "liked", "review", "hours")})
            else:
                self.request("DELETE", "/v1/logs/" + q)
            self._pending(e["uid"], False)
        except SocialError as err:
            if err.status in (0, 429, 500, 502, 503):
                self._pending(e["uid"], True)    # try again later
            raise

    def _pending(self, uid, add):
        with self.lock:
            p = [u for u in self.state.get("pending") or [] if u != uid]
            if add:
                p.append(uid)
            self.state["pending"] = p[-500:]
            self.save()

    def send_profile(self, body):
        r = self.request("PUT", "/v1/me", body)
        with self.lock:
            self.state["me"] = r.get("me")
            self.save()
        return r.get("me")

    def now_playing(self, game):
        g = {"uid": str(game.get("uid") or game.get("name") or "")[:120], "name": str(game.get("name") or "")[:120],
             "poster": _https(game.get("custom_image") or game.get("poster")),
             "main": str(game.get("main") or "")[:40]} if game else None
        self.request("PUT", "/v1/me", {"now_playing": g})
