"""Runs the real Friends server (server/worker.js) on this computer for the tests, with a stand-in Discord.
Needs Node.js 22 or newer: `node` on the PATH, or KOSAKSI_NODE pointing at it."""
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def node():
    exe = os.environ.get("KOSAKSI_NODE") or shutil.which("node")
    if not exe:
        return None
    try:
        v = subprocess.run([exe, "-p", "process.versions.node"], capture_output=True, text=True, timeout=20).stdout.strip()
        major, minor = (int(x) for x in v.split(".")[:2])
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return exe if (major, minor) >= (22, 5) else None


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class SocialServer:
    """people: Discord access token -> Discord user, as Discord's /users/@me would answer."""

    def __init__(self, people=None):
        self.people = dict(people or {})
        outer = self

        class FakeDiscordApi(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                tok = (self.headers.get("Authorization") or "").replace("Bearer ", "")
                user = outer.people.get(tok) if self.path.endswith("/users/@me") else None
                body = json.dumps(user or {"message": "401: Unauthorized"}).encode()
                self.send_response(200 if user else 401)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

        self.discord = ThreadingHTTPServer(("127.0.0.1", 0), FakeDiscordApi)
        threading.Thread(target=self.discord.serve_forever, daemon=True).start()
        self.port = _free_port()
        env = dict(os.environ, DISCORD_API="http://127.0.0.1:%d/api" % self.discord.server_address[1])
        self.proc = subprocess.Popen([node(), "--experimental-sqlite", "--no-warnings", os.path.join(ROOT, "server", "dev.mjs"),
                                      str(self.port)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.url = "http://127.0.0.1:%d" % self.port
        end = time.time() + 15
        while time.time() < end:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.5):
                    return
            except OSError:
                time.sleep(0.1)
        self.close()
        raise RuntimeError("the Friends server didn't start")

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc.stdout.close()
        self.discord.shutdown()
        self.discord.server_close()
