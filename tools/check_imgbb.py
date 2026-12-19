"""Build check: uploads a tiny test picture to ImgBB with kosaksi.co's built-in key (IMGBB_API_KEY secret) and
says whether it worked. The picture deletes itself after 10 minutes; the key is never printed."""
import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

key = os.environ.get("IMGBB_API_KEY", "").strip()
if not key:
    print("No ImgBB key in this build (a pull request from a fork has no secrets): skipped.")
    sys.exit(0)
png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGD4DwABBAEAwS2OUAAAAABJRU5ErkJggg==")
body = urllib.parse.urlencode({"image": base64.b64encode(png).decode(), "expiration": "600"}).encode()
req = urllib.request.Request("https://api.imgbb.com/1/upload?key=" + urllib.parse.quote(key), data=body,
                             headers={"User-Agent": "kosaksi.co build check"})
try:
    with urllib.request.urlopen(req, timeout=60) as r:
        j = json.loads(r.read().decode())
except urllib.error.HTTPError as e:
    try:
        msg = (json.loads(e.read().decode()).get("error") or {}).get("message")
    except ValueError:
        msg = None
    sys.exit("ImgBB refused the built-in key: HTTP %s %s" % (e.code, msg or ""))
except OSError as e:
    sys.exit("Couldn't reach ImgBB: %s" % e)
url = (j.get("data") or {}).get("url", "")
if not url.startswith("https://"):
    sys.exit("ImgBB answered without a link: %s" % str(j)[:200])
print("ImgBB works with the built-in key (test picture: %s, deletes itself in 10 minutes)." % url)
