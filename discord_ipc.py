"""Minimal Discord Rich Presence client over the local IPC pipe (no dependencies).

Discord desktop exposes a named pipe (Windows) or unix socket (macOS/Linux)
called discord-ipc-N. We handshake with an Application ID, then send
SET_ACTIVITY commands.
"""
import json
import os
import socket
import struct
import sys
import threading
import uuid

OP_HANDSHAKE, OP_FRAME, OP_CLOSE = 0, 1, 2
TIMEOUT = 5          # seconds to wait for Discord to answer (macOS/Linux)


class DiscordIPCError(Exception):
    pass


class DiscordIPC:
    def __init__(self, client_id):
        self.client_id = str(client_id).strip()
        self._pipe = None
        self._sock = None
        self.user = None
        self.lock = threading.Lock()

    # ---------- connection ----------
    @staticmethod
    def _candidate_paths():
        if sys.platform == "win32":
            return [r"\\?\pipe\discord-ipc-%d" % i for i in range(10)]
        bases = [os.environ.get(k) for k in ("XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP")]
        if sys.platform == "darwin":  # Discord's socket lives in the per-user temp folder
            try:
                bases.append(os.confstr("CS_DARWIN_USER_TEMP_DIR"))
            except (ValueError, OSError, AttributeError):
                pass
        bases = [b for b in dict.fromkeys(bases) if b] + ["/tmp"]
        subs = ["", "app/com.discordapp.Discord", "snap.discord",
                ".flatpak/com.discordapp.Discord/xdg-run", "app/dev.vencord.Vesktop"]
        return [os.path.join(b, s, "discord-ipc-%d" % i) for b in bases for s in subs for i in range(10)]

    @property
    def connected(self):
        return self._pipe is not None or self._sock is not None

    def connect(self):
        if not self.client_id.isdigit():
            raise DiscordIPCError("Set a valid Discord Application ID in Settings first.")
        self.close()
        for path in self._candidate_paths():
            try:
                if sys.platform == "win32":
                    self._pipe = open(path, "r+b", buffering=0)
                else:
                    if not os.path.exists(path):
                        continue
                    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    s.settimeout(TIMEOUT)
                    s.connect(path)
                    self._sock = s
                break
            except OSError:
                continue
        else:
            raise DiscordIPCError("Couldn't find Discord. Make sure the Discord desktop app is open "
                                  "(the browser version can't show game activity).")
        try:
            self._send(OP_HANDSHAKE, {"v": 1, "client_id": self.client_id})
            op, data = self._recv()
        except (OSError, struct.error, ValueError) as e:
            # Discord is starting, restarting or busy: it took the connection but didn't answer properly.
            # Say so as a normal Discord error, so the app waits and tries again instead of stopping.
            self.close()
            raise DiscordIPCError("Discord didn't answer (%s). Trying again in a moment." % (e or "no reply"))
        if not isinstance(data, dict):
            self.close()
            raise DiscordIPCError("Discord didn't answer properly. Trying again in a moment.")
        if op == OP_CLOSE or data.get("evt") == "ERROR":
            msg = data.get("message") or data.get("data", {}).get("message") or "handshake refused"
            self.close()
            raise DiscordIPCError("Discord refused the connection: %s (check the Application ID)" % msg)
        self.user = (data.get("data") or {}).get("user")
        return self.user

    def close(self):
        for h in (self._pipe, self._sock):
            try:
                if h:
                    h.close()
            except OSError:
                pass
        self._pipe = self._sock = None

    # ---------- framing ----------
    def _write(self, b):
        if self._pipe:
            self._pipe.write(b)
            self._pipe.flush()
        else:
            self._sock.sendall(b)

    def _read_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self._pipe.read(n - len(buf)) if self._pipe else self._sock.recv(n - len(buf))
            if not chunk:
                raise DiscordIPCError("Discord closed the connection.")
            buf += chunk
        return buf

    def _send(self, op, payload):
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self._write(struct.pack("<II", op, len(data)) + data)

    def _recv(self):
        op, length = struct.unpack("<II", self._read_exact(8))
        return op, json.loads(self._read_exact(length).decode("utf-8"))

    def _command(self, cmd, args):
        with self.lock:
            if not self.connected:
                self.connect()
            nonce = str(uuid.uuid4())
            try:
                self._send(OP_FRAME, {"cmd": cmd, "args": args, "nonce": nonce})
                while True:
                    op, data = self._recv()
                    if op == OP_CLOSE:
                        raise DiscordIPCError(data.get("message", "Discord closed the connection."))
                    if data.get("nonce") == nonce:
                        break
            except (OSError, struct.error, ValueError) as e:     # ValueError: a garbled reply
                self.close()
                raise DiscordIPCError("Lost connection to Discord (%s)." % e)
            if data.get("evt") == "ERROR":
                raise DiscordIPCError((data.get("data") or {}).get("message", "Discord rejected the activity."))
            return data

    # ---------- public ----------
    def set_activity(self, activity):
        return self._command("SET_ACTIVITY", {"pid": os.getpid(), "activity": activity})

    def clear_activity(self):
        if self.connected:
            try:
                self._command("SET_ACTIVITY", {"pid": os.getpid()})
            except DiscordIPCError:
                pass
