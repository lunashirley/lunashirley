"""Draws the tiny paper theatre: assets/theatre.webp and theatre-m.webp (moving), theatre-still.webp and theatre-m-still.webp.

    python assets/src/theatre.py <folder of the paper-theatre project>
    python assets/src/theatre.py <folder> check.png 1.5 4.6 12      moments side by side, nothing written to assets

The drawing is stills/github-profile.js in that project (private), 12 drawings a second on purpose. Needs Playwright and Pillow."""
import io
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

OUT, SECS, FPS, STILL = Path(__file__).parents[1], 15, 12, 5.1
SCALE = {"": .72, "phone": .72}
ACTION = ((1, 3.3), (4.1, 5.6), (6, 8), (8, 9.3), (9.5, 11.6), (12.1, 14.8))  # seconds; between them everyone only breathes, so half the drawings do


def frames(job):
    root, part, times = job
    sys.path.insert(0, root)
    from render import easel
    with sync_playwright() as p:
        br, pg, w, h, _ = easel(p, "github-profile")
        w, h = pg.evaluate("show", part)
        pg.set_viewport_size({"width": w, "height": h})
        shots = []
        for t in times:
            pg.evaluate("([t, n]) => { LOOP = n; const s = DRAW(t); LOOP = 0; document.getElementById('s').innerHTML = s; }", [t, SECS])
            im = Image.open(io.BytesIO(pg.screenshot())).convert("RGB")
            shots.append(im.resize((round(w * SCALE[part]), round(h * SCALE[part])), Image.LANCZOS))
        br.close()
    return shots


def draw(root, part, times, workers=3):
    n = -(-len(times) // workers)
    with ProcessPoolExecutor(workers) as ex:
        return [im for part_ in ex.map(frames, [(root, part, times[i:i + n]) for i in range(0, len(times), n)]) for im in part_]


def movie(root, part, name):
    busy = [any(a <= i / FPS < b for a, b in ACTION) for i in range(SECS * FPS)] + [True]
    keep, i = [], 0
    while i < SECS * FPS:
        keep.append((i, 1 if busy[i] or busy[i + 1] else 2))
        i += keep[-1][1]
    *shots, rest = draw(root, part, [i / FPS for i, _ in keep] + [STILL])
    shots[0].save(OUT / f"{name}.webp", save_all=True, append_images=shots[1:], duration=[round(1000 * n / FPS) for _, n in keep], loop=0, quality=76, method=4, kmin=15, kmax=30)
    rest.save(OUT / f"{name}-still.webp", quality=86, method=6)
    return f"{name} {rest.size} {len(shots)} drawings, {(OUT / f'{name}.webp').stat().st_size // 1024} KB"


if __name__ == "__main__":
    root = sys.argv[1]
    if len(sys.argv) > 2:
        times = [float(x) for x in sys.argv[3:]]
        for part in SCALE:
            shots = draw(root, part, times)
            w, h = shots[0].size
            sheet = Image.new("RGB", (w * 2, h * -(-len(shots) // 2)))
            for i, im in enumerate(shots):
                sheet.paste(im, (i % 2 * w, i // 2 * h))
            sheet.save(sys.argv[2].replace(".png", f"{'-' + part if part else ''}.png"))
        sys.exit()
    with ThreadPoolExecutor(2) as ex:
        print(*ex.map(lambda p: movie(root, *p), (("", "theatre"), ("phone", "theatre-m"))), sep="\n")
