"""Animated glow frames for posters: a neon border that sweeps round and pulses, as a looping GIF.

Discord crops a game's picture to a square, so the result is square: the poster fills the middle and the glow
runs round its edge. Needs Pillow (bundled with the app).
"""
import io
import math

STYLES = {
    "neon":  ("#ff4fa3", "#ffb347"),
    "ice":   ("#5ee7ff", "#b388ff"),
    "gold":  ("#f5c451", "#ff7a1a"),
    "toxic": ("#39ff88", "#00d4ff"),
    "blood": ("#ff2a3d", "#ff9a3c"),
}
SIZE = 400
FRAMES = 18
FRAME_MS = 70
# Discord fetches card pictures with a short time limit: a big GIF loads slowly or not at all (and is slow to put on
# ImgBB). Its poster shows at about 120 px, so a small GIF looks the same and loads every time.
MAX_BYTES = int(2.5 * 1024 * 1024)


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _cover(img, w, h):
    """Scale and crop to fill w x h, keeping the middle (like Discord's own crop)."""
    from PIL import Image
    sw, sh = img.size
    s = max(w / sw, h / sh)
    img = img.resize((max(1, round(sw * s)), max(1, round(sh * s))), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def _rounded_mask(size, box, r):
    from PIL import Image, ImageDraw
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).rounded_rectangle(box, r, fill=255)
    return m


def _sweep(size, c1, c2, angle):
    """A two-colour gradient that turns with angle (degrees)."""
    from PIL import Image
    n = size * 2
    a, b = _rgb(c1), _rgb(c2)
    strip = Image.new("RGB", (n, 1))
    px = strip.load()
    for x in range(n):
        t = (math.sin(x / n * math.pi * 2) + 1) / 2
        px[x, 0] = tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))
    big = strip.resize((n, n)).rotate(angle, resample=Image.BILINEAR)
    o = (n - size) // 2
    return big.crop((o, o, o + size, o + size))


def make(poster_bytes, style="neon", size=SIZE, frames=FRAMES):
    """GIF bytes: the poster with an animated glowing frame."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    c1, c2 = STYLES.get(style, STYLES["neon"])
    src = Image.open(io.BytesIO(poster_bytes))
    src.seek(0)
    src = src.convert("RGB")
    pad = round(size * 0.07)                       # room for the glow
    inner = (pad, pad, size - pad, size - pad)
    radius = round(size * 0.06)
    poster = _cover(src, size - 2 * pad, size - 2 * pad)
    pmask = _rounded_mask(poster.size, (0, 0, poster.width - 1, poster.height - 1), radius)
    ring_w = max(3, round(size * 0.012))
    ring = Image.new("L", (size, size), 0)
    ImageDraw.Draw(ring).rounded_rectangle(inner, radius, outline=255, width=ring_w)
    halo = ring.filter(ImageFilter.GaussianBlur(size * 0.03))
    halo2 = ring.filter(ImageFilter.GaussianBlur(size * 0.012))
    bg = Image.new("RGB", (size, size), (7, 7, 11))
    out = []
    for i in range(frames):
        t = i / frames
        pulse = 0.65 + 0.35 * (math.sin(t * math.pi * 2) + 1) / 2
        colour = _sweep(size, c1, c2, 360 * t)
        frame = bg.copy()
        glow = Image.composite(colour, Image.new("RGB", (size, size)), halo.point(lambda v: min(255, int(v * 2.6 * pulse))))
        frame = ImageChops.screen(frame, glow)
        glow2 = Image.composite(colour, Image.new("RGB", (size, size)), halo2.point(lambda v: min(255, int(v * 2.2))))
        frame = ImageChops.screen(frame, glow2)
        frame.paste(poster, (pad, pad), pmask)
        # a soft light running round the inside edge
        sheen = Image.composite(colour, Image.new("RGB", (size, size)),
                                ring.filter(ImageFilter.GaussianBlur(size * 0.006)).point(lambda v: int(v * 0.9)))
        frame = ImageChops.screen(frame, sheen)
        frame.paste(colour, (0, 0), ring)
        out.append(frame.convert("P", palette=Image.ADAPTIVE, colors=255))
    buf = io.BytesIO()
    out[0].save(buf, "GIF", save_all=True, append_images=out[1:], duration=FRAME_MS, loop=0, optimize=True,
                disposal=1)
    data = buf.getvalue()
    if len(data) > MAX_BYTES and size > 260:
        return make(poster_bytes, style, size=round(size * 0.75), frames=frames)
    return data


def first_frame_png(gif_bytes):
    from PIL import Image
    im = Image.open(io.BytesIO(gif_bytes))
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "PNG")
    return buf.getvalue()


def to_gif(data, max_side=400):
    """An animated WebP or APNG as a looping GIF, the moving format Discord plays. Transparent parts go black,
    timing is kept, and it shrinks until it fits under MAX_BYTES. Returns None for a still image."""
    from PIL import Image, ImageSequence
    src = Image.open(io.BytesIO(data))
    if getattr(src, "n_frames", 1) < 2:
        return None
    frames, times = [], []
    for f in ImageSequence.Iterator(src):
        rgba = f.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
        bg.alpha_composite(rgba)
        frames.append(bg.convert("RGB"))
        times.append(max(20, int(f.info.get("duration") or 80)))
        if len(frames) >= 150:
            break
    side = max_side
    while True:
        if side < 300 and len(frames) > 24:            # rather fewer frames than a tiny poster
            frames, times = frames[::2], [a + b for a, b in zip(times[::2], times[1::2] + [0])]
            side = max_side
        s = min(1.0, side / max(frames[0].size))
        size = (max(1, round(frames[0].width * s)), max(1, round(frames[0].height * s)))
        pal = [f.resize(size, Image.LANCZOS).quantize(colors=256, method=Image.MEDIANCUT, dither=Image.FLOYDSTEINBERG)
               for f in frames]
        out = io.BytesIO()
        pal[0].save(out, "GIF", save_all=True, append_images=pal[1:], duration=times, loop=0, disposal=1)
        if out.tell() <= MAX_BYTES or side <= 200:
            return out.getvalue() if out.tell() <= MAX_BYTES else None
        side = int(side * 0.75)
