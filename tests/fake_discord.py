"""A stand-in for the Discord desktop app's local IPC socket, for tests (macOS/Linux)."""
import json
import os
import socket
import struct
import threading


class FakeDiscord:
    def __init__(self, folder, user=None, reject_fields=(), bad_client_ids=()):
        self.path = os.path.join(folder, "discord-ipc-0")
        self.user = user or {"id": "111", "username": "shane", "global_name": "Shane", "avatar": None}
        self.reject_fields = set(reject_fields)
        self.bad_client_ids = set(bad_client_ids)
        self.frames = []            # every command received
        self.close_next = 0         # say goodbye (OP_CLOSE) instead of answering the next N commands
        self.drop_next = 0          # hang up without a word on the next N commands (Discord restarting)
        self.activity = "unset"     # what the profile currently shows
        self.conns = []
        self._stop = False
        if os.path.exists(self.path):
            os.remove(self.path)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.path)
        self.sock.listen(5)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while not self._stop:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            self.conns.append(c)
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    @staticmethod
    def _rd(c, n):
        b = b""
        while len(b) < n:
            x = c.recv(n - len(b))
            if not x:
                raise EOFError
            b += x
        return b

    def _send(self, c, op, obj):
        b = json.dumps(obj).encode()
        c.sendall(struct.pack("<II", op, len(b)) + b)

    def _serve(self, c):
        try:
            while True:
                op, ln = struct.unpack("<II", self._rd(c, 8))
                d = json.loads(self._rd(c, ln))
                self.frames.append(d)
                if op == 0:
                    if d.get("client_id") in self.bad_client_ids:
                        self._send(c, 2, {"code": 4000, "message": "Invalid Client ID"})
                        c.close()
                        return
                    self._send(c, 1, {"cmd": "DISPATCH", "evt": "READY", "data": {"v": 1, "user": self.user}})
                    continue
                if self.close_next:
                    self.close_next -= 1
                    self._send(c, 2, {"code": 1000, "message": "Discord closed the connection (going away)."})
                    c.close()
                    return
                if self.drop_next:
                    self.drop_next -= 1
                    c.shutdown(socket.SHUT_RDWR)
                    c.close()
                    return
                act = d.get("args", {}).get("activity")
                bad = self.reject_fields & set(act or {})
                if bad:
                    self._send(c, 1, {"cmd": d["cmd"], "evt": "ERROR", "nonce": d["nonce"],
                                      "data": {"code": 4000, "message": "child \"activity\" fails because [\"%s\" is not allowed]" % sorted(bad)[0]}})
                    continue
                self.activity = act
                self._send(c, 1, {"cmd": d["cmd"], "evt": None, "nonce": d["nonce"], "data": act})
        except (EOFError, OSError):
            pass

    def restart(self):
        """Simulate quitting and reopening Discord: drop every connection, profile goes blank."""
        for c in self.conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
                c.close()
            except OSError:
                pass
        self.conns = []
        self.activity = "unset"

    def close(self):
        self._stop = True
        self.restart()
        self.sock.close()
        if os.path.exists(self.path):
            os.remove(self.path)


class FakeDiscordLogin:
    """Stands in for discord.com's OAuth2 server: patch discord_auth._request with .request."""

    def __init__(self, user=None, public_client=True):
        import base64, hashlib, urllib.parse
        self._b64, self._sha, self._up = base64, hashlib, urllib.parse
        self.user = user or {"id": "111", "username": "shane", "global_name": "Shane", "avatar": None}
        self.public_client = public_client
        self.codes = {}          # code -> (challenge, redirect_uri, client_id)
        self.tokens = {}         # access token -> user
        self.refresh_tokens = {}
        self.revoked = []
        self.calls = []
        self.offline = False
        self._n = 0

    def approve(self, authorize_url):
        """What happens when the user clicks Authorize: returns the callback URL Discord redirects to."""
        q = dict(self._up.parse_qsl(self._up.urlparse(authorize_url).query))
        assert q["response_type"] == "code" and q["code_challenge_method"] == "S256"
        self._n += 1
        code = "code%d" % self._n
        self.codes[code] = (q["code_challenge"], q["redirect_uri"], q["client_id"])
        return q["redirect_uri"] + "?" + self._up.urlencode({"code": code, "state": q["state"]})

    def deny(self, authorize_url):
        q = dict(self._up.parse_qsl(self._up.urlparse(authorize_url).query))
        return q["redirect_uri"] + "?" + self._up.urlencode({"error": "access_denied", "state": q["state"]})

    def _new_tokens(self):
        self._n += 1
        at, rt = "at%d" % self._n, "rt%d" % self._n
        self.tokens[at] = dict(self.user)
        self.refresh_tokens[rt] = True
        return {"access_token": at, "refresh_token": rt, "expires_in": 604800, "scope": "identify", "token_type": "Bearer"}

    def request(self, method, url, form=None, token=None, timeout=15):
        from discord_auth import AuthError, _friendly
        self.calls.append((method, url, dict(form or {}), token))
        if self.offline:
            raise AuthError("Couldn't reach Discord. Check your internet connection. (offline)")
        if url.endswith("/oauth2/token"):
            if "client_secret" in (form or {}):
                raise AssertionError("a desktop app must never send a client secret")
            if not self.public_client:
                raise AuthError(_friendly(401, {"error": "invalid_client"}))
            if form["grant_type"] == "authorization_code":
                entry = self.codes.pop(form["code"], None)
                if not entry:
                    raise AuthError(_friendly(400, {"error": "invalid_grant"}))
                challenge, redirect, cid = entry
                want = self._b64.urlsafe_b64encode(self._sha.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
                if want != challenge or redirect != form["redirect_uri"] or cid != form["client_id"]:
                    raise AuthError(_friendly(400, {"error": "invalid_grant"}))
                return self._new_tokens()
            if form["grant_type"] == "refresh_token":
                if not self.refresh_tokens.pop(form["refresh_token"], None):
                    raise AuthError(_friendly(400, {"error": "invalid_grant"}))
                return self._new_tokens()
        if url.endswith("/users/@me"):
            if token not in self.tokens:
                raise AuthError(_friendly(401, {"message": "401: Unauthorized"}))
            return dict(self.tokens[token])
        if url.endswith("/oauth2/token/revoke"):
            self.revoked.append(form["token"])
            self.tokens.pop(form["token"], None)
            return {}
        raise AssertionError("unexpected Discord call " + url)
