#!/usr/bin/env python3
"""
Records the particle show from index.html in headless Chromium and saves an
endlessly looping animated WebP for the GitHub profile README.

  python tools/render_preview.py --show full  --out preview.webp   # eagle + photo + formations
  python tools/render_preview.py --show eagle --out eagle.webp     # only the 3D dot eagle
  python tools/render_preview.py --show photo --img myphoto__front.png
"""
import argparse, datetime, functools, http.server, io, json, os, re, socketserver, sys, threading
from urllib.parse import quote
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXT = (".png", ".jpg", ".jpeg", ".webp")

def parse_name(fn):
    """name__front.png | name__side-left.png | name__side-right.png | name.png (auto)"""
    stem = os.path.splitext(fn)[0]
    name, pose, facing = stem, "auto", "left"
    if "__" in stem:
        name, tag = stem.split("__", 1)
        m = re.match(r"(front|side|auto)(?:-(left|right))?$", tag)
        if m:
            pose = m.group(1)
            facing = m.group(2) or "left"
    return {"file": "images/" + fn, "name": name, "pose": pose, "facing": facing}

def build_manifest():
    d = os.path.join(ROOT, "images")
    os.makedirs(d, exist_ok=True)
    items = [parse_name(f) for f in sorted(os.listdir(d)) if f.lower().endswith(EXT)]
    with open(os.path.join(ROOT, "images.json"), "w", encoding="utf-8") as fh:
        json.dump(items, fh, indent=2, ensure_ascii=False)
    return items

def rotation_index(n, mode, today=None):
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    if mode == "monthly":
        return (today.year * 12 + today.month - 1) % n
    days = today.toordinal() - datetime.date(1970, 1, 5).toordinal()   # 1970-01-05 is a Monday
    return (days // 7) % n

def serve():
    class Q(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a, **k): pass
    srv = socketserver.TCPServer(("127.0.0.1", 0), functools.partial(Q, directory=ROOT))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv

def save_webp(frames, out, fps, quality, max_mb):
    """Save as a looping WebP; lower quality / size only if it is too big."""
    dur = int(1000 / fps)
    mb, q, fr = 0, quality, frames
    for scale in (1.0, 0.85, 0.7):
        fr = frames if scale == 1.0 else [
            f.resize((int(f.width * scale), int(f.height * scale)), Image.LANCZOS) for f in frames]
        q = quality
        while True:
            fr[0].save(out, save_all=True, append_images=fr[1:], duration=dur,
                       loop=0, quality=q, method=4)
            mb = os.path.getsize(out) / 1e6
            if mb <= max_mb:
                return mb, q, fr[0].width
            if q <= 50:
                break
            q -= 8
    return mb, q, fr[0].width

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", choices=["full", "eagle", "photo"], default="full")
    ap.add_argument("--img", help="photo in images/ to use (default: this week's)")
    ap.add_argument("--fps", type=int, default=12)
    ap.add_argument("--width", type=int, default=1000)
    ap.add_argument("--height", type=int, default=500)
    ap.add_argument("--quality", type=int, default=80)
    ap.add_argument("--n", type=int, default=26000, help="number of dots")
    ap.add_argument("--max-mb", type=float, default=9.0)
    ap.add_argument("--out", default="preview.webp")
    ap.add_argument("--gif", action="store_true")
    a = ap.parse_args()

    items = build_manifest()
    cfg = {}
    p = os.path.join(ROOT, "config.json")
    if os.path.exists(p):
        cfg = json.load(open(p, encoding="utf-8"))

    params = {"capture": 1, "n": a.n, "show": a.show, "tint": cfg.get("tint", "gold")}
    if items:
        if a.img:
            pick = next((i for i in items if i["file"].endswith(a.img)), None)
            if not pick:
                sys.exit(f"{a.img} not found in images/")
        else:
            pick = items[rotation_index(len(items), cfg.get("rotate", "weekly"))]
        params["img"] = pick["file"]
        print("photo:", pick["file"])
    elif a.show == "photo":
        sys.exit("images/ folder is empty - add a photo first")
    if cfg.get("word"):
        params["word"] = cfg["word"]
    qs = "&".join(f"{k}={quote(str(v), safe='/')}" for k, v in params.items())
    print("show:", a.show, "| size:", a.width, "x", a.height, "| dots:", a.n)

    from playwright.sync_api import sync_playwright
    srv = serve(); port = srv.server_address[1]
    frames = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=["--force-color-profile=srgb"])
        pg = b.new_page(viewport={"width": a.width, "height": a.height}, device_scale_factor=1)
        pg.goto(f"http://127.0.0.1:{port}/index.html?{qs}")
        pg.wait_for_function("window.__ready===true", timeout=60000)
        dt = 1.0 / a.fps
        for _ in range(a.fps * 150):
            done = pg.evaluate("dt=>window.__advance(dt)", dt)
            png = pg.screenshot(type="png")
            frames.append(Image.open(io.BytesIO(png)).convert("RGB"))
            if done:
                break
        b.close()
    srv.shutdown()

    out = os.path.join(ROOT, a.out)
    mb, q, w = save_webp(frames, out, a.fps, a.quality, a.max_mb)
    print(f"frames: {len(frames)} ({len(frames)/a.fps:.1f}s) -> {out} {mb:.2f} MB, quality {q}, width {w}")
    if a.gif:
        g = os.path.join(ROOT, os.path.splitext(a.out)[0] + ".gif")
        pal = [f.quantize(colors=96, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE) for f in frames]
        pal[0].save(g, save_all=True, append_images=pal[1:], duration=int(1000 / a.fps), loop=0, optimize=True)
        print("gif ->", g, round(os.path.getsize(g) / 1e6, 2), "MB")

if __name__ == "__main__":
    main()
