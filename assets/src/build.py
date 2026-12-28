"""Builds the animated README panels: assets/*.svg (desktop) and assets/*-m.svg (phones, one column).

    uv run --no-project --with fonttools --with uharfbuzz python assets/src/build.py

GitHub shows an SVG only as an image: no scripts, no outside fonts. So the text is drawn as outlines and all motion is
CSS keyframes. Every element's base style is its finished state, which is what reduced motion and still renderers show.
In the grid panels one shared clock gives each cell its own slot, so only one thing moves at a time."""
import io
import re
from math import cos, pi, sin
from pathlib import Path
from random import Random

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

SRC = Path(__file__).parent
OUT = SRC.parent
BG, EDGE, RULE = "#0D1B2A", "#22344F", "#263A58"
PAPER, BODY, MUTED, DIM = "#F2F0EC", "#BCC4CF", "#8494A6", "#54667F"
GOLD, GOLD_L, ROSE = "#B0893C", "#DDB76C", "#EC93A5"
EASE = "cubic-bezier(.16,1,.3,1)"

FILES = {"D": "bodoni-moda-latin-500-normal", "E": "bodoni-moda-latin-600-normal", "I": "bodoni-moda-latin-400-italic",
         "r": "hanken-grotesk-latin-400-normal", "m": "hanken-grotesk-latin-500-normal", "b": "hanken-grotesk-latin-700-normal"}


EXT = 10000


class Font:
    """Letters outside the latin subset (the ř in "Po předcích") come from a latin-ext file, their glyph ids shifted by EXT."""
    def __init__(self, name):
        ext = name.replace("latin", "latin-ext")
        self.ext = Font(ext) if ext != name and "latin-ext" not in name and (SRC / "fonts" / f"{ext}.woff").exists() else None
        self.name, tt = name, TTFont(SRC / "fonts" / f"{name}.woff")
        tt.flavor = None
        raw = io.BytesIO()
        tt.save(raw)
        self.hb = hb.Font(hb.Face(raw.getvalue()))
        self.upm, self.names, self.set = tt["head"].unitsPerEm, tt.getGlyphOrder(), tt.getGlyphSet()
        self.cmap = tt.getBestCmap()

    def shape(self, text):
        if self.ext:
            runs = re.findall("|".join(f"[{k}]+" for k in self._split(text)), text)
            if len(runs) > 1:
                return [(gid + (0 if ord(r[0]) in self.cmap else EXT), adv) for r in runs
                        for gid, adv in (self if ord(r[0]) in self.cmap else self.ext).shape(r)]
        missing = [c for c in text if ord(c) not in self.cmap]
        assert not missing, f"{self.name} has no {missing}"
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self.hb, buf, {"kern": True, "liga": False})
        return [(i.codepoint, p.x_advance) for i, p in zip(buf.glyph_infos, buf.glyph_positions)]

    def _split(self, text):
        own = {c for c in text if ord(c) in self.cmap}
        return [re.escape("".join(sorted(k))) for k in (own, set(text) - own) if k]

    def path(self, gid):
        if gid >= EXT:
            return self.ext.path(gid - EXT)
        pen = SVGPathPen(self.set, ntos=lambda v: str(round(v)))
        self.set[self.names[gid]].draw(TransformPen(pen, (1, 0, 0, -1, 0, 0)))
        return pen.getCommands()


FONTS = {k: Font(n) for k, n in FILES.items()}


def width(text, font, size, ls=0):
    f = FONTS[font]
    return sum(a for _, a in f.shape(text)) * size / f.upm + ls * size * len(text)


def wrap(text, font, size, room):
    """Greedy wrap, then narrowed while the line count holds, so no line ends up with one stray word."""
    lines = _wrap(text, font, size, room)
    while len(tighter := _wrap(text, font, size, room - 6)) == len(lines) > 1 and width(lines[-1], font, size) < room * .4:
        lines, room = tighter, room - 6
    return lines


def _wrap(text, font, size, room):
    lines = [""]
    for word in text.split():
        trial = f"{lines[-1]} {word}".strip()
        if width(trial, font, size) <= room:
            lines[-1] = trial
        else:
            lines.append(word)
    return lines


class Panel:
    def __init__(self, w, clock=None):
        self.w, self.clock, self.css, self.body, self.defs, self.n = w, clock, [], [], {}, 0

    def add(self, *parts):
        self.body.extend(parts)

    def text(self, s, x, y, size, font, fill, anchor="start", ls=0):
        f, at, uses = FONTS[font], 0, []
        for gid, adv in f.shape(s):
            d = f.path(gid)
            if d:
                self.defs[f"{font}{gid}"] = d
                uses.append(f'<use href="#{font}{gid}" x="{round(at)}"/>')
            at += adv + ls * f.upm
        k = size / f.upm
        x -= {"start": 0, "middle": .5, "end": 1}[anchor] * (at - ls * f.upm) * k
        return f'<g transform="translate({x:.1f} {y:.1f}) scale({k:.5f})" fill="{fill}">{"".join(uses)}</g>'

    def once(self, name, dur, delay, ease=EASE, more=""):
        """A one-off entrance (hero). `name` is a keyframe already in self.css."""
        self.n += 1
        self.css.append(f".o{self.n}{{animation:{name} {dur}s {ease} {delay}s backwards{more}}}")
        return f"o{self.n}"

    def cycle(self, *frames, ease="ease-in-out"):
        """frames: (second on the panel's clock, css). First holds from 0, last until the end."""
        self.n += 1
        t = self.clock
        stops = [(0, frames[0][1]), *frames, (t, frames[-1][1])]
        assert all(a[0] <= b[0] for a, b in zip(stops, stops[1:])), frames
        self.css.append(f"@keyframes k{self.n}{{" + "".join(f"{s / t * 100:.2f}%{{{c}}}" for s, c in stops)
                        + f"}}.k{self.n}{{animation:k{self.n} {t}s {ease} infinite}}")
        return f"k{self.n}"

    def save(self, name, h, title, gap=0):
        """gap: clear space under the panel, for cards that stack on a phone."""
        defs = "".join(f'<path id="{k}" d="{d}"/>' for k, d in self.defs.items())
        style = ("".join(self.css) + ".f{transform-box:fill-box}.l{transform-origin:0 50%}.c{transform-origin:50% 50%}"
                 ".t{transform-origin:50% 0}.u{transform-origin:50% 100%}.z{transform-origin:0 0}"
                 "@media (prefers-reduced-motion:reduce){*{animation:none!important}}")
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {h + gap:g}" width="{self.w}" height="{h + gap:g}" role="img">'
               f"<title>{title}</title><style>{style}</style><defs>{defs}</defs>"
               f'<rect x=".5" y=".5" width="{self.w - 1}" height="{h - 1:g}" fill="{BG}" stroke="{EDGE}"/>{"".join(self.body)}</svg>')
        (OUT / f"{name}.svg").write_text(svg, encoding="utf-8", newline="\n")
        print(f"{name:14} {self.w}x{h:g} {len(svg) / 1024:.0f} KB")


def g(cls, *parts, extra=""):
    return f'<g class="{cls}"{extra}>{"".join(parts)}</g>'


def at(x, y, *parts):
    return f'<g transform="translate({x:.1f} {y:.1f})">{"".join(parts)}</g>'


def rect(x, y, w, h, fill, extra=""):
    return f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" fill="{fill}" {extra}/>'


def stroke(d, color, sw=1.5, extra=""):
    return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round" {extra}/>'


def dot(x, y, r, fill, extra=""):
    return f'<circle cx="{x:g}" cy="{y:g}" r="{r:g}" fill="{fill}" {extra}/>'


def tick(x, y, color=GOLD_L, sw=1.8):
    return stroke(f"M{x:g} {y:g}l3.5 3.5l7 -8", color, sw)


# ---------------------------------------------------------------- hero

def site_chart(x0, x1, y0, y1):
    """The chart from lunashirley.work (src/lib/heroChart.ts), its climb fitted into a box; the plateau becomes the rule."""
    data = (SRC / "chart.txt").read_text().split("\n")
    pts = [tuple(map(float, p)) for p in re.findall(r"[ML](-?[\d.]+) ([\d.]+)", data[0])]
    bars = [tuple(map(float, p)) for p in re.findall(r"\[(\d+), ([\d.]+)\]", data[1])]
    return (pts, bars, lambda x: x0 + (x - 612) / (1360 - 612) * (x1 - x0),
            lambda y: y0 - (661 - y) / (661 - 210) * (y0 - y1))


def hero(name, w, m, h1, h1_size, h1_lh, sub, sub_size, sub_lh, cols, stat, turn, top, room):
    p = Panel(w)
    p.css += ["@keyframes rise{from{opacity:0;transform:translateY(14px)}}", "@keyframes fade{from{opacity:0}}",
              "@keyframes grow{from{transform:scaleX(0)}}", "@keyframes up{from{transform:scaleY(0)}}",
              "@keyframes settle{from{opacity:1}to{opacity:.8}}",
              "@keyframes ring{0%{opacity:.9;transform:scale(1)}28%,100%{opacity:0;transform:scale(5)}}",
              "@keyframes neon{0%,16%,46%{opacity:0}5%{opacity:.35}8%{opacity:0}12%{opacity:.5}51%{opacity:1}54%{opacity:.15}"
              "58%{opacity:1}61%{opacity:.4}66%,100%{opacity:1}}",
              "@keyframes hum{0%,91%,93.2%,95%,100%{opacity:1}92%{opacity:.35}94%{opacity:.55}}"]
    y = m + 2
    p.add(rect(m, y, 40, 3, GOLD, f'class="f l {p.once("grow", .6, .1)}"'))
    y += 32
    p.add(g(p.once("rise", .7, .2), p.text("LUNA SHIRLEY · BRNO", m, y, stat[0] + 1, "m", GOLD_L, ls=.16)))
    y += h1_lh + 9
    for i, line in enumerate(h1):
        assert width(line, "D", h1_size) <= w - 2 * m, line
        p.add(g(p.once("rise", .8, round(.3 + i * .12, 2)), p.text(line, m, y + i * h1_lh, h1_size, "D", PAPER)))
    y += (len(h1) - 1) * h1_lh + sub_lh + 14
    front = []
    for i, (plain, neon) in enumerate(sub):
        yy = y + i * sub_lh
        if plain:
            front.append(g(p.once("rise", .7, round(.55 + i * .08, 2)), p.text(plain, m, yy, sub_size, "r", BODY)))
        if neon:
            nx = m + (width(plain + " ", "r", sub_size) if plain else 0)
            glyphs = p.text(neon, nx, yy, sub_size, "m", "currentColor")
            front.append(g(p.once("rise", .7, .55), g("", glyphs, extra=' color="#8A5765"')))
            front.append(g(p.once("neon", 2.4, 1.3, "linear"),
                           g("hum", f'<g filter="url(#wide)" color="#C2284B">{glyphs}</g>'
                             f'<g filter="url(#tight)" color="#FF5F82">{glyphs}</g><g color="#FFE6EB">{glyphs}</g>')))
    p.css.append(".hum{animation:hum 11s linear 6s infinite}")
    base = y + (len(sub) - 1) * sub_lh + room

    pts, bars, fx, fy = site_chart(turn, w - m - 8, base, top)
    line = [(m, base)] + [(fx(x), min(base, fy(yy))) for x, yy in pts if x >= 612]
    d = "M" + "L".join(f"{x:.1f} {yy:.1f}" for x, yy in line)
    length = sum(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5 for a, b in zip(line, line[1:])) + 2
    p.css.append(f"@keyframes plot{{from{{stroke-dashoffset:{length:.0f}}}}}")
    p.add(f'<path d="M{turn} {base}H{w - m}" stroke="{GOLD}" stroke-dasharray="3 7" opacity=".45" class="{p.once("fade", 1, 1.4)}"/>')
    for x, bh in bars:
        if x >= 640 and (w > 600 or (x // 16) % 2):
            bh *= (base - top) / (330 if w > 600 else 190)
            p.add(rect(round(fx(x), 1), round(base - bh, 1), 2, round(bh, 1), GOLD,
                       f'opacity=".34" class="f u {p.once("up", .5, round(1 + (fx(x) - m) / (w - 2 * m) * 1.7, 2))}"'))
    p.add(g(p.once("settle", 1.2, 3.1, "ease", ";opacity:.8"),
            stroke(d, GOLD, 1.7, f'stroke-dasharray="{length:.0f}" class="{p.once("plot", 2.5, .5, "cubic-bezier(.45,.05,.55,.95)")}"')))
    ex, ey = line[-1]
    p.css.append(".ring{animation:ring 5s ease-out 3s infinite}")
    p.add(g(p.once("fade", .3, 2.9), f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="4.5" fill="none" stroke="{ROSE}" class="f c ring" opacity="0"/>',
            dot(round(ex, 1), round(ey, 1), 3.6, ROSE)))
    p.add(*front)

    stats = [("NOW", "CMO at ABUGO"), ("BEFORE", "CRO at ROI Hunter"), ("PEAK", "€1.25M MRR"), ("WORKED WITH", "40+ businesses")]
    y = base + 32
    step = (w - 2 * m) / cols
    for i, (label, value) in enumerate(stats):
        x, yy = m + (i % cols) * step, y + (i // cols) * 58
        p.add(g(p.once("rise", .7, round(.9 + i * .3, 2)), p.text(label, x, yy, stat[0], "m", MUTED, ls=.1),
                p.text(value, x, yy + stat[1] + 8, stat[1], "b", PAPER)))
    h = y + ((len(stats) - 1) // cols) * 58 + stat[1] + 8 + m - 8
    p.add('<defs><filter id="tight" x="-20%" y="-80%" width="140%" height="260%"><feGaussianBlur stdDeviation="2.6"/></filter>'
          '<filter id="wide" x="-20%" y="-150%" width="140%" height="400%"><feGaussianBlur stdDeviation="9"/></filter></defs>')
    p.save(name, round(h), "Luna Shirley: I bring AI systems into how commercial teams work.")


# ---------------------------------------------------------------- principles: scenes are 250x44

OFF, ON = "opacity:0", "opacity:1"


def s_compute(p, t):
    out, x = [], 17
    for i, n in enumerate(("12", "7", "31", "4")):
        a, b = t + .3 + i * .2, t + 2.5 + i * .2
        c = p.cycle((a, "opacity:.45"), (a + .2, ON), (t + 1.9, ON), (t + 2.3, "opacity:.45"), (b, "opacity:.45"), (b + .2, ON),
                    (t + 4.2, ON), (t + 4.8, "opacity:.45"))
        out.append(g(c, p.text(n, x, 26, 17, "m", PAPER)))
        x += width(n, "m", 17) + 15
    end = x - 15
    sweep = p.cycle((t + .2, "transform:scaleX(0);opacity:1"), (t + 1.1, "transform:scaleX(1);opacity:1"), (t + 2.2, "transform:scaleX(1);opacity:0"),
                    (t + 2.3, "transform:scaleX(0);opacity:0"), (t + 2.4, "transform:scaleX(0);opacity:1"), (t + 3.3, "transform:scaleX(1);opacity:1"))
    out.append(rect(17, 35, end - 17, 1.5, GOLD, f'class="f l {sweep}"'))
    out.append(stroke(f"M{end + 16:.0f} 20h18m-5 -5l5 5l-5 5", DIM))
    res = p.cycle((t, ON), (t + .15, OFF), (t + 1.1, OFF), (t + 1.4, ON), (t + 2.2, ON), (t + 2.4, OFF), (t + 3.3, OFF), (t + 3.6, ON))
    rx = end + 52
    out.append(g(res, p.text("54", rx, 28, 24, "E", GOLD_L)))
    for i, a in enumerate((1.6, 3.8)):
        c = p.cycle((t, ON), (t + .15, OFF), (t + a, OFF), (t + a + .25, ON))
        out.append(g(c, tick(rx + 46 + i * 20, 20)))
    return out


def s_gate(p, t):
    y, gx = 32, 118
    out = [stroke(f"M0 {y}H{gx - 7}M{gx + 7} {y}H250", RULE)]
    shut, up = "transform:none", "transform:scaleY(.12)"
    bar = p.cycle((t, up), (t + .2, shut), (t + 1.7, shut), (t + 1.95, up), (t + 2.35, up), (t + 2.55, shut), (t + 3.0, shut), (t + 3.2, up))
    out.append(rect(gx - 1.5, 20, 3, 24, GOLD, f'class="f u {bar}" rx="1.5"'))
    here, away = "transform:none;opacity:1", "transform:translateX(34px);opacity:.45"
    person = p.cycle((t, away), (t + .3, here), (t + 3.3, here), (t + 3.9, away))
    out.append(g(person, dot(gx, 4, 3.6, ROSE), f'<path d="M{gx - 7} 16a7 6.5 0 0 1 14 0z" fill="{ROSE}"/>'))
    runs = [(.3, .9, 1.9, 2.5), (2.0, 2.5, 3.15, 3.7), (3.4, None, None, 4.3), (3.65, None, None, 4.55), (3.9, None, None, 4.8)]
    for a, stop, go, end in runs:
        f = [(t + a, "transform:none;opacity:0"), (t + a + .1, "transform:translateX(8px);opacity:1")]
        if stop:
            f += [(t + stop, f"transform:translateX({gx - 12}px);opacity:1"), (t + go, f"transform:translateX({gx - 12}px);opacity:1")]
        f += [(t + end, "transform:translateX(244px);opacity:1"), (t + end + .15, "transform:translateX(250px);opacity:0")]
        out.append(dot(0, y, 4, GOLD_L, f'opacity="0" class="{p.cycle(*f, ease="linear")}"'))
    return out


def s_layers(p, t):
    xs, out = (78, 128, 178), [stroke(f"M0 {y}H250", RULE, 1, 'stroke-dasharray="1 6"') for y in (8, 22, 36)]
    caught = {0: (.95, 8), 1: (2.35, 36), 2: (3.75, 22)}
    for i, x in enumerate(xs):
        a = caught[i][0]
        c = p.cycle((t + a - .05, "opacity:.5"), (t + a + .1, ON), (t + a + .7, "opacity:.5"))
        out.append(rect(x - 1.5, 0, 3, 44, GOLD, f'rx="1.5" opacity=".75" class="{c}"'))
    speed = 150
    for a, y in ((.1, 22), (.7, 36), (1.5, 8), (2.1, 22), (2.7, 8), (3.1, 36)):
        b = a + 250 / speed
        c = p.cycle((t + a, "transform:none;opacity:0"), (t + a + .1, "transform:translateX(15px);opacity:1"),
                    (t + b, "transform:translateX(250px);opacity:1"), (t + b + .1, "transform:translateX(250px);opacity:0"), ease="linear")
        out.append(dot(0, y, 4, GOLD_L, f'opacity="0" class="{c}"'))
    for i, (hit, y) in caught.items():
        x = xs[i] - 6
        a = hit - x / speed
        c = p.cycle((t + a, "transform:none;opacity:0"), (t + a + .05, "transform:translateX(7px);opacity:1"),
                    (t + hit, f"transform:translateX({x}px);opacity:1"), (t + hit + .45, f"transform:translateX({x}px);opacity:1"),
                    (t + hit + .8, f"transform:translateX({x - 4}px);opacity:0"), ease="linear")
        out.append(dot(0, y, 4, ROSE, f'opacity="0" class="{c}"'))
    return out


def s_loop(p, t):
    laps = [(.2, 1.7), (1.8, 3.0), (3.1, 4.0)]  # each lap is quicker than the last
    out = [f'<circle cx="22" cy="22" r="19" fill="none" stroke="{RULE}" stroke-width="1.5"/>']
    f = []
    for i, (a, b) in enumerate(laps):
        f += [(t + a, f"transform:rotate({i * 360}deg)"), (t + b, f"transform:rotate({(i + 1) * 360}deg)")]
    out.append(f'<g style="transform-origin:22px 22px" class="{p.cycle(*f)}">'
               + stroke("M22 3A19 19 0 0 0 5.5 12.5", GOLD, 2, 'opacity=".55"') + dot(22, 3, 4, GOLD_L) + "</g>")
    for i, ((_, b), wd) in enumerate(zip(laps, (150, 118, 172))):
        y = 6 + i * 15
        lay = p.cycle((t, "transform:scaleX(1);opacity:1"), (t + .15, "transform:scaleX(1);opacity:0"), (t + .2, "transform:scaleX(0);opacity:0"),
                      (t + b - .1, "transform:scaleX(0);opacity:1"), (t + b + .4, "transform:scaleX(1);opacity:1"))
        glow = p.cycle((t + b - .2, f"fill:{DIM}"), (t + b - .1, f"fill:{GOLD_L}"), (t + min(b + .5, 4.6), f"fill:{GOLD_L}"), (t + min(b + 1.2, 4.95), f"fill:{DIM}"))
        mark = p.cycle((t, ON), (t + .15, OFF), (t + b - .15, OFF), (t + b, ON))
        out.append(dot(62, y + 1.5, 2.4, GOLD, f'class="{mark}"'))
        out.append(g(glow, f'<rect x="72" y="{y}" width="{wd}" height="3" rx="1.5" class="f l {lay}"/>', extra=f' fill="{DIM}"'))
    return out


PRINCIPLES = [
    ("Scripts compute, models interpret", "No number comes from a model’s head. A script computes it over saved data, so anyone can re-run it and get the same result.", s_compute),
    ("Meaningful gates", "Work that needs judgment or spends money starts with a human review, but once the agents keep getting it right, people get out of the way.", s_gate),
    ("Verification in layers", "Instructions reduce hallucination but don’t remove it, so every system rests on independent checks. “We don’t know” is always a welcome answer.", s_layers),
    ("Loops that learn", "Every mistake, in code or in judgment, becomes a written lesson the agents read before their next run. The system should get a little better every week, not repeat itself.", s_loop)]


def grid(p, w, m, cols, cells, y, pad):
    """cells: (height, draw(x, y, room)). Draws the rules between cells and returns the bottom y."""
    gap, y0 = 56, y
    room = (w - 2 * m - (cols - 1) * gap) / cols
    rows = [cells[i:i + cols] for i in range(0, len(cells), cols)]
    for r, row in enumerate(rows):
        if r:
            p.add(rect(m, y, w - 2 * m, 1, RULE))
            y += pad
        for c, (_, draw) in enumerate(row):
            draw(m + c * (room + gap), y, room)
        y += max(h for h, _ in row) + pad
    if cols == 2:
        p.add(rect(w / 2, y0, 1, y - pad - y0, RULE))
    return y - pad


def principles(name, w, m, cols, ts, bs, lh):
    p = Panel(w, 20)
    room = (w - 2 * m - (cols - 1) * 56) / cols
    cells = []
    for i, (title, body, scene) in enumerate(PRINCIPLES):
        lines = wrap(body, "r", bs, room)
        assert width(title, "E", ts) <= room, title

        def draw(x, y, room, i=i, title=title, lines=lines, scene=scene):
            t = i * 5
            lit = p.cycle((t, "opacity:.6"), (t + .3, ON), (t + 4.7, ON), (t + 5, "opacity:.6"))
            p.add(g(lit, p.text(f"0{i + 1}", x, y + 28, 22, "I", GOLD_L)))
            p.add(at(x + room - 250, y, *scene(p, t)))
            p.add(p.text(title, x, y + 50 + ts, ts, "E", PAPER))
            for j, s in enumerate(lines):
                p.add(p.text(s, x, y + 50 + ts + lh * (j + 1) + 5, bs, "r", BODY))
        cells.append((50 + ts + lh * len(lines) + 9, draw))
    h = grid(p, w, m, cols, cells, m - 4, 32) + m - 4
    p.save(name, round(h), "How I build: four principles")


# ---------------------------------------------------------------- built: scenes are 76x44

def b_words(p, t):
    out, words = [], ("Hello", "Hola", "Ciao", "Hallo")
    hid, on, away = "opacity:0;transform:translateY(8px)", "opacity:1;transform:none", "opacity:0;transform:translateY(-8px)"
    for i, s in enumerate(words):
        a, b = t + i * .65, t + (i + 1) * .65
        if i == 0:
            c = p.cycle((t + .4, on), (t + .65, away), (t + 2.5, away), (t + 2.51, hid), (t + 2.8, on))
            ok = p.cycle((t + .4, ON), (t + .5, OFF), (t + 2.75, OFF), (t + 2.95, ON))
        else:
            c = p.cycle((a - .2, hid), (a + .05, on), (b - .2, on), (b + .05, away))
            ok = p.cycle((a + .1, OFF), (a + .25, ON), (b - .2, ON), (b - .05, OFF))
        base = "" if i == 0 else ' opacity="0"'
        out += [g(c, p.text(s, 56, 29, 22, "I", PAPER, "end"), extra=base), g(ok, tick(63, 23), extra=base)]
    return out


def b_channels(p, t):
    out = []
    for i, hh in enumerate((22, 30, 18, 34, 26, 38)):
        x, a = 8 + i * 12, t + .2 + i * .25
        lit = ROSE if i == 3 else GOLD_L
        c = p.cycle((a, f"fill:{DIM}"), (a + .2, f"fill:{lit}"), (t + 2.6, f"fill:{lit}"), (t + 3, f"fill:{DIM}"))
        out.append(rect(x, 43 - hh, 5, hh, ROSE if i == 3 else DIM, f'class="{c}"'))
        if i == 3:
            ping = p.cycle((a, "opacity:0;transform:scale(.4)"), (a + .25, "opacity:1;transform:scale(1.3)"), (a + .5, "opacity:1;transform:none"),
                           (t + 1.6, "opacity:.3;transform:none"), (t + 1.9, "opacity:1;transform:scale(1.3)"), (t + 2.7, "opacity:1;transform:none"),
                           (t + 3, "opacity:0;transform:none"))
            out.append(dot(x + 2.5, 36.5 - hh, 2.8, ROSE, f'class="f c {ping}"'))
    return out


def b_diff(p, t):
    out = [stroke("M26 34V3H56", DIM), stroke("M34 9H66V43H34Z", MUTED)]
    for y, wd in ((16, 20), (22, 14), (36, 17)):
        out.append(rect(40, y, wd, 2, DIM))
    old = p.cycle((t, "opacity:0;transform:none"), (t + .1, "opacity:1;transform:none"), (t + .6, "opacity:1;transform:none"), (t + 1, "opacity:0;transform:translateX(-9px)"))
    new = p.cycle((t, "transform:scaleX(1);opacity:1"), (t + .1, "transform:scaleX(0);opacity:0"), (t + 1, "transform:scaleX(0);opacity:1"), (t + 1.6, "transform:scaleX(1);opacity:1"))
    scan = p.cycle((t + .1, "transform:none;opacity:0"), (t + .2, "transform:none;opacity:1"), (t + .8, "transform:translateY(20px);opacity:1"), (t + 1.7, "transform:translateY(20px);opacity:0"))
    return out + [rect(40, 28.5, 12, 2, DIM, f'opacity="0" class="{old}"'), rect(40, 28, 21, 3, GOLD_L, f'class="f l {new}"'),
                  stroke("M30 9.5H70", GOLD, 1, f'opacity="0" class="{scan}"')]


def b_radar(p, t):
    cx, cy = 54, 22
    out = [f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{c}" stroke-width="1.3"/>' for r, c in ((20.5, MUTED), (11, DIM))]
    turn = p.cycle((t + .1, "transform:rotate(0deg)"), (t + 2.7, "transform:rotate(720deg)"), ease="linear")
    out.append(f'<g style="transform-origin:{cx}px {cy}px" class="{turn}"><path d="M{cx} {cy}V{cy - 20}A20 20 0 0 0 {cx - 14.1:.1f} {cy - 14.1:.1f}Z" fill="{GOLD}" opacity=".28"/>'
               + stroke(f"M{cx} {cy}V{cy - 19.5}", GOLD_L) + "</g>")
    lo, hi = "opacity:.45;transform:none", "opacity:1;transform:scale(1.7)"
    blip = p.cycle((t + .5, lo), (t + .6, hi), (t + 1.6, lo), (t + 1.8, lo), (t + 1.9, hi), (t + 2.9, lo))
    out.append(dot(cx + 12, cy + 7, 2.6, ROSE, f'class="f c {blip}"'))
    return out


def b_ticket(p, t):
    gate = p.cycle((t + 1.3, "transform:none"), (t + 1.5, "transform:scaleY(.25)"), (t + 2.1, "transform:scaleY(.25)"), (t + 2.3, "transform:none"))
    go = p.cycle((t, "transform:none;opacity:1"), (t + .15, "transform:none;opacity:0"), (t + .16, "transform:translateX(-46px);opacity:0"),
                 (t + .4, "transform:translateX(-42px);opacity:1"), (t + .8, "transform:translateX(-39px);opacity:1"),
                 (t + 1.5, "transform:translateX(-39px);opacity:1"), (t + 2.1, "transform:none;opacity:1"))
    ok = p.cycle((t, ON), (t + .1, OFF), (t + 2.1, OFF), (t + 2.35, ON))
    return [rect(39, 3, 3, 38, GOLD, f'rx="1.5" class="f t {gate}"'),
            g(go, stroke("M48 12H74V32H48Z", MUTED), rect(52, 17, 10, 2, DIM), g(ok, tick(58, 25, GOLD_L, 1.7)))]


def b_grow(p, t):
    """Separate modules join, one after another, and one plant grows out of all of them."""
    out = [stroke("M29 38H77", DIM, 1.4)]
    for i in range(5):
        a = t + .2 + i * .14
        lit = p.cycle((t, f"fill:{GOLD_L}"), (t + .15, f"fill:{DIM}"), (a, f"fill:{DIM}"), (a + .15, f"fill:{GOLD_L}"))
        out.append(rect(25 + i * 12, 34, 8, 8, GOLD_L, f'class="{lit}"'))
    stem = p.cycle((t, "transform:none;opacity:1"), (t + .15, "transform:none;opacity:0"), (t + .2, "transform:scaleY(0);opacity:0"),
                   (t + .95, "transform:scaleY(0);opacity:1"), (t + 1.7, "transform:none;opacity:1"))
    out.append(stroke("M53 33C53 22 52 14 54 7", GOLD, 2, f'class="f u {stem}"'))
    for d, a, side in (("M53 24C45 25 40 21 39 14C47 13 52 17 53 24Z", 1.2, "100% 100%"), ("M53 18C61 19 66 15 67 8C59 7 54 11 53 18Z", 1.5, "0 100%"),
                       ("M54 8C50 5 50 1 53 -2C57 1 57 5 54 8Z", 1.8, "50% 100%")):
        leaf = p.cycle((t, "transform:none;opacity:1"), (t + .15, "transform:none;opacity:0"), (t + .2, "transform:scale(0);opacity:0"),
                       (t + a, "transform:scale(0);opacity:1"), (t + a + .35, "transform:scale(1.12);opacity:1"), (t + a + .55, "transform:none;opacity:1"))
        out.append(f'<path d="{d}" fill="{GOLD_L}" class="f {leaf}" style="transform-origin:{side}"/>')
    return [at(-4, 0, *out)]


BUILT = [
    ("Brand-safe localization", "ABUGO", "Any marketer translates a page for four brands with that brand’s glossary and tone, checked by fixed rules in code and saved to the CMS as a draft with undo.", "Translation doesn’t have to wait on one specialist, and the same text always gets the same verdict.", b_words),
    ("Channel Watch", "ABUGO", "Every morning it reads six ad and analytics sources for four brands and asks: what happened, do the sources agree, is anything broken or wasting money?", "The day starts from data the team can trust. A dead tag or runaway spend shows up the same morning.", b_channels),
    ("Competitor Watch", "ABUGO", "Snapshots competitors’ pages every week. A script finds what really changed, and Claude explains only what matters for our brand, with the source linked.", "One dated, checkable record instead of “did you see their pricing?” threads.", b_diff),
    ("Eng Radar", "ABUGO", "Reads the engineering board every week for anything marketing must know before it ships, and asks the PM at most three questions.", "Lead time for launches. “No conversation needed this week” replaces status meetings about nothing.", b_radar),
    ("Ticketflow", "ABUGO", "Drafts Jira updates and handovers from the evidence work leaves. A gate in code decides what may be posted, never the text it reads.", "A tracker that tells the truth without anyone doing the admin.", b_ticket),
    ("Abugrow", "ABUGO", "One growth engine to automate our marketing. Ads, landing pages, content, translations and newsletters become modules of one system, sharing the same data, rules and lessons.", "So the routine can run itself, and people step in where only they add value.", b_grow)]
EARLIER = "Earlier, at ROI Hunter: a negotiation sparring partner in Slack for live deals, and a MEDDIC assessor that flags qualification gaps from CRM data before deals stall."


def built(name, w, m, cols, ts, bs, lh):
    p = Panel(w, 18)
    room = (w - 2 * m - (cols - 1) * 56) / cols
    cells, tag = [], bs - 3.5
    for i, (title, where, body, gain, scene) in enumerate(BUILT):
        lines, gains = wrap(body, "r", bs, room), wrap(gain, "r", bs, room - 24)

        def draw(x, y, room, i=i, title=title, where=where, lines=lines, gains=gains, scene=scene):
            p.add(p.text(where, x, y + tag, tag, "m", MUTED, ls=.12))
            p.add(p.text(title, x, y + tag + ts + 9, ts, "E", PAPER))
            p.add(at(x + room - 78, y - 1, *scene(p, i * 3)))
            yy = y + tag + ts + 14
            for s in lines:
                yy += lh
                p.add(p.text(s, x, yy, bs, "r", BODY))
            yy += 9
            p.add(stroke(f"M{x + 1:.1f} {yy + lh - bs * .33:.1f}h13m-4.5 -4.5l4.5 4.5l-4.5 4.5", GOLD_L, 1.4))
            for s in gains:
                yy += lh
                p.add(p.text(s, x + 24, yy, bs, "r", GOLD_L))
        cells.append((tag + ts + 14 + lh * (len(lines) + len(gains)) + 14, draw))
    y = grid(p, w, m, cols, cells, m - 4, 32) + 32
    p.add(rect(m, y, w - 2 * m, 1, RULE))
    y += 12
    for s in wrap(EARLIER, "r", bs - 1, w - 2 * m):
        y += lh
        p.add(p.text(s, m, y, bs - 1, "r", MUTED))
    p.save(name, round(y + m - 8), "A few of the latest things I've built")


# ---------------------------------------------------------------- open source cards

def scene_glance(p, w):
    page, line = "#13263C", "#2C4260"
    out = [rect(28, 22, 214, 124, page), rect(28, 22, 214, 13, "#1A3049")] + [dot(36 + i * 8, 28.5, 2, line) for i in range(3)]
    out += [rect(44, 46, 70, 5, "#4A617F"), rect(44, 60, 78, 40, "#1C334E"), rect(132, 60, 78, 40, "#1C334E"),
            rect(52, 68, 30, 7, "#5D7594"), rect(140, 68, 34, 7, GOLD), rect(52, 82, 52, 3, line), rect(52, 89, 40, 3, line),
            rect(140, 82, 56, 3, line), rect(140, 89, 44, 3, line), rect(44, 109, 160, 3, line), rect(44, 117, 140, 3, line)]
    sel = p.cycle((.6, "transform:scale(0);opacity:1"), (1.7, "transform:scale(1);opacity:1"), (8.2, "transform:scale(1);opacity:1"),
                  (8.6, "transform:scale(1);opacity:0"), (8.61, "transform:scale(0);opacity:0"))
    out.append(f'<rect x="126" y="54" width="90" height="52" fill="{GOLD}" fill-opacity=".14" stroke="{GOLD_L}" stroke-width="1.6" stroke-dasharray="5 4" vector-effect="non-scaling-stroke" class="f z {sel}"/>')
    cur = p.cycle((0, "transform:translate(-120px,-34px)"), (.6, "transform:translate(-90px,-52px)"), (1.7, "transform:none"), (8, "transform:none"),
                  (8.9, "transform:translate(-120px,-34px)"))
    out.append(f'<path d="M216 106l0 15l3.8 -3.4l2.6 5.8l2.6 -1.2l-2.6 -5.7l5.2 -.3z" fill="{PAPER}" stroke="{BG}" class="{cur}"/>')
    pop = p.cycle((1.9, "opacity:0;transform:translateX(-10px)"), (2.3, "opacity:1;transform:none"), (8.2, "opacity:1;transform:none"), (8.6, "opacity:0;transform:none"))
    body = [rect(262, 26, 140, 106, "#F8F6F2"), rect(262, 26, 140, 19, "#FFFFFF"), rect(270, 30.5, 10, 10, "#16233F", 'rx="2"'), dot(275, 35.5, 2, GOLD),
            p.text("Glance", 285, 39, 10.5, "b", "#16233F")]
    ask = p.cycle((2.7, OFF), (3, ON), (8.6, ON), (8.7, OFF))
    body.append(g(ask, rect(308, 52, 86, 18, "#E9E5DC", 'rx="9"'), p.text("What’s the catch?", 351, 64.5, 9.4, "m", "#16233F", "middle")))
    for i, (wd, c) in enumerate(((112, "#16233F"), (120, "#A9B0BA"), (98, "#A9B0BA"), (116, "#A9B0BA"), (64, "#A9B0BA"))):
        a = 3.7 + i * .4
        ty = p.cycle((a, "transform:scaleX(0)"), (a + .4, "transform:scaleX(1)"), (8.7, "transform:scaleX(1)"), (8.71, "transform:scaleX(0)"), ease="linear")
        body.append(rect(270, 81 + i * 9, wd, 3.6 if i == 0 else 3, c, f'class="f l {ty}"'))
    out.append(g(pop, *body))
    return out


def scene_office(p, w):
    u = 3
    W = w / u

    def px(x, y, ww, hh, c, extra=""):
        return rect(x * u, y * u, ww * u, hh * u, c, extra)

    out = [px(0, 0, W, 15, "#1B2A4A"), px(0, 14, W, 1, "#B08A4A"), px(0, 15, W, 33, "#14233A")]
    out += [px(0, y, W, .34, "#1D304B") for y in (22, 30, 38)]
    out += [px(59, 2, 25, 10, "#0B1424"), px(60, 3, 11, 8, "#21365E"), px(72, 3, 11, 8, "#21365E"), px(58, 12, 27, 1, GOLD),
            px(77, 4, 3, 3, "#F1DFAE"), px(76, 4, 1, 2, "#F1DFAE")]
    for i, (x, y) in enumerate(((62, 5), (66, 8), (69, 4), (74, 9), (81, 8))):
        a = i * 1.5
        out.append(px(x, y, .67, .67, "#E8EDF6", f'class="{p.cycle((a, ON), (a + .4, "opacity:.2"), (a + .8, ON))}"'))
    out += [px(10, 3, 22, 9, "#DAD6CC"), px(12, 5, 9, 1, "#4FB3A5"), px(12, 7, 7, 1, "#D9694B"), px(12, 9, 11, 1, "#4668A8"), px(25, 5, 5, 3, "#4668A8")]
    code = ["#C792EA", "#82AAFF", "#F2C27B", "#89DDFF"]
    crew = [(8, "#2B2230", "#B9503C", "Amara"), (54, "#241F2A", "#6C7A3D", "Kenji"), (100, "#4A3328", "#2E8C86", "Petra")]
    for i, (x, hair, top, who) in enumerate(crew):
        late, y = i == 2, 13
        out += [px(x + 1, y + 29, 34, 1, "#0C1828"), px(x + 8, y, 20, 13, "#0A0E18"), px(x + 9, y + 1, 18, 11, "#151A2C"), px(x + 16, y + 13, 4, 2, "#0A0E18")]
        for j in range(4):
            a = 3.4 + j * .5 if late else .4 + j * .7 + i * .35
            c = p.cycle((a, OFF), (a + .01, ON), (8.3, ON), (8.31, OFF), ease="step-end")
            out.append(px(x + 10 + (j % 2) * 2, y + 2 + j * 2, (12, 8, 13, 6)[(j + i) % 4], 1, code[(j + i) % 4], f'class="{c}"'))
        out += [px(x, y + 15, 36, 1, "#EBBE78"), px(x, y + 16, 36, 3, "#D9A55E"), px(x, y + 19, 36, 5, "#B98548"), px(x + 1, y + 24, 2, 5, "#262A36"), px(x + 33, y + 24, 2, 5, "#262A36")]
        out.append(px(x + 30, y + 12, 3, 3, "#E9E5DC") if i == 1 else px(x + 3, y + 13, 5, 2, "#E9E5DC"))
        man = [px(x + 14, y + 7, 8, 1, hair), px(x + 13, y + 8, 10, 7, hair), px(x + 14, y + 15, 8, 2, hair), px(x + 16, y + 17, 4, 1, "#C98F6B"),
               px(x + 12, y + 18, 12, 4, top), px(x + 11, y + 19, 1, 3, top), px(x + 24, y + 19, 1, 3, top)]
        if i == 0:
            man += [px(x + 12, y + 9, 1, 4, GOLD), px(x + 23, y + 9, 1, 4, GOLD), px(x + 14, y + 6, 8, 1, GOLD)]
        bob = p.cycle(*[(round(s * .6, 1), f"transform:translateY({(s + i) % 2 * 1.5:g}px)") for s in range(1, 15)], ease="step-end")
        chair = [px(x + 13, y + 21, 10, 4, "#3B4560"), px(x + 12, y + 22, 12, 2, "#3B4560"), px(x + 17, y + 25, 2, 3, "#262A36"), px(x + 14, y + 28, 8, 1, "#262A36")]
        fig, tag = g(bob, *man), ""
        if late:  # a subagent arrives, works, leaves
            come = p.cycle((2.3, "opacity:0;transform:translateX(60px)"), (2.31, "opacity:1;transform:translateX(60px)"), (3.1, "opacity:1;transform:none"),
                           (8.2, "opacity:1;transform:none"), (8.9, "opacity:1;transform:translateX(75px)"), ease="linear")
            fig, tag = g(come, fig), p.cycle((3.1, OFF), (3.3, ON), (8.1, ON), (8.3, OFF))
        out += [fig, *chair]
        out.append(g(tag, rect((x + 6) * u, (y + 30) * u - 3, 24 * u, 14, "#0A1524"), rect((x + 6) * u, (y + 30) * u + 10, 24 * u, 1.5, GOLD),
                     p.text(who, (x + 18) * u, (y + 30) * u + 7.5, 10, "b", PAPER, "middle")))
    return out


def card(name, title, body, kind, scene):
    w, sh = 430, 146
    p = Panel(w, 9)
    p.add(f'<clipPath id="s"><rect x="1" y="1" width="428" height="{sh - 1}"/></clipPath>', '<g clip-path="url(#s)">', *scene(p, w), "</g>", rect(0, sh, w, 1, EDGE))
    p.add(p.text(title, 28, sh + 42, 27, "E", PAPER))
    y = sh + 48
    lines = wrap(body, "r", 15.5, w - 56)
    assert len(lines) <= 3, lines
    for s in lines:
        y += 23
        p.add(p.text(s, 28, y, 15.5, "r", BODY))
    y = sh + 48 + 69 + 32
    p.add(p.text(kind, 28, y, 12, "m", GOLD_L, ls=.12))
    p.add(stroke(f"M{28 + width(kind, 'm', 12, .12) + 8:.1f} {y - .5}l8 -8m-6 0h6v6", GOLD_L, 1.4))
    p.save(name, y + 28, title, 10)


# ---------------------------------------------------------------- the two wide open source cards

INK, SHEET, SEPIA = "#16233F", "#F4EEE1", "#E9DCBF"
FAMILY = ("#A07A33", "#94525C", "#3E63A8", "#2B7F7B")  # one colour per grandparent, as on the family website


def arc(cx, cy, r0, r1, a0, a1):
    """Ring segment of a half fan; angles run from 0 (left) to 1 (right)."""
    def pt(r, a):
        return f"{cx - r * cos(pi * a):.1f} {cy - r * sin(pi * a):.1f}"
    return f"M{pt(r0, a0)}L{pt(r1, a0)}A{r1} {r1} 0 0 1 {pt(r1, a1)}L{pt(r0, a1)}A{r0} {r0} 0 0 0 {pt(r0, a0)}Z"


def scribble(x, y, w, seed):
    """Words in old handwriting: slanted strokes and loops, never real letters."""
    letters = {"n": (4.6, "c1.2 -2 1.8 -4.6 2.6 -4.6c.9 0 -.6 4.4 .4 4.6c.6 .1 1.2 -.4 1.6 0"), "e": (4, "c2.6 -.6 3.8 -4.4 2.2 -4.6c-1.8 0 -2 4.6 0 4.6c.8 0 1.4 -.4 1.8 0"),
               "l": (4, "c3 -2.4 5.6 -11 3.6 -11.4c-1.8 0 -3.6 11.2 -1.6 11.4c.8 0 1.4 -.4 2 0"), "g": (4.4, "c1 -4.6 3.6 -5 3.8 -3.8c0 2 -2.6 8.6 -4.2 8.2c-1.4 -.8 2.4 -4 4.8 -4.4")}
    rnd, d, cur = Random(seed), "", x
    while cur < x + w - 8:
        word = rnd.choice(("lnen", "nel", "gnne", "enl", "nnelen", "lenng", "nen"))
        d += f"M{cur:.1f} {y:.1f}"
        for ch in word:
            if cur > x + w - 4:
                break
            d += letters[ch][1]
            cur += letters[ch][0]
        cur += 5
    return stroke(d, "#4A3420", .9, 'opacity=".85"')


def scene_fan(p, cx, cy, rings, r_you, x0, x1, bottom):
    """Each record read in the register at the bottom lights one more generation of the fan above it."""
    out = [f'<path d="M{x0} {cy + 1}H{x1}V{bottom}H{x0}Z" fill="{SEPIA}"/>', rect(x0, cy + 1, x1 - x0, 1.5, "#B79A63")]
    room = x1 - x0 - 36
    col = [x0 + 18 + room * k for k in (0, .13, .42, .74)]
    for c in col[1:]:
        out.append(rect(round(c - 9, 1), cy + 2, .8, bottom - cy - 2, "#B79A63", 'opacity=".6"'))
    lh = (bottom - cy - 6) / 2
    spots = []
    for row in range(2):
        y = cy + lh * (row + 1) - 7
        for c in range(4):
            wd = (col + [x1 - 9])[c + 1] - col[c] - 20
            if c:
                spots.append((col[c], y, wd))
            out.append(scribble(col[c], y, wd if c else 10, row * 7 + c))
        if row == 0:
            out.append(rect(x0, round(cy + lh + 1, 1), x1 - x0, .8, "#B79A63", 'opacity=".6"'))
    reads = (spots[0], spots[2], spots[4], spots[5])
    starts = (.5, 2.3, 4.1, 5.9)
    r0 = r_you
    for i, (r1, start, (sx, sy, wd)) in enumerate(zip(rings, starts, reads)):
        mark = p.cycle((start, "transform:scaleX(0);opacity:1"), (start + .6, "transform:scaleX(1);opacity:1"), (start + 1.5, "transform:scaleX(1);opacity:1"),
                       (start + 1.8, "transform:scaleX(1);opacity:0"))
        out.insert(2, rect(sx - 4, sy - 15, wd + 8, 20, "#D9A93F", f'opacity="0" class="f l {mark}"'))
        n = 2 ** (i + 1)
        out.append(f'<path d="{arc(cx, cy, r0 + 1.5, r1, 0, 1)}" fill="{PAPER}" fill-opacity=".05" stroke="{RULE}"/>')
        for wave in range(4):  # quarters light up left to right
            seg = [k for k in range(n) if k * 4 // n == wave]
            if not seg:
                continue
            a = start + .7 + wave * .14
            lit = p.cycle((0, ON), (.3, OFF), (a, OFF), (a + .3, ON))
            shapes = "".join(f'<path d="{arc(cx, cy, r0 + 1.5, r1, k / n, (k + 1) / n)}" fill="{FAMILY[k * 4 // n]}" '
                             f'fill-opacity="{1 - i * .13 - (k % 2) * .1:.2f}" stroke="{BG}" stroke-width="1.6"/>' for k in seg)
            out.append(g(lit, shapes))
        r0 = r1
    out.append(f'<path d="M{cx - r_you} {cy}A{r_you} {r_you} 0 0 1 {cx + r_you} {cy}Z" fill="{SHEET}"/>')
    out.append(p.text("You", cx, cy - r_you * .3, r_you * .42, "E", INK, "middle"))
    return out


def lines(p, items, x, y, size, lh, font, fill):
    for s in items:
        y += lh
        p.add(p.text(s, x, y, size, font, fill))
    return y


def footer(p, x, y, kind, size):
    p.add(p.text(kind, x, y, size, "m", GOLD_L, ls=.12))
    p.add(stroke(f"M{x + width(kind, 'm', size, .12) + 8:.1f} {y - .5:.1f}l8 -8m-6 0h6v6", GOLD_L, 1.4))


PREDCI = ("Po předcích", "Tell Claude what your family remembers. It reads the old Czech and Slovak parish registers, saves a clipping of the record behind each ancestor, "
          "and turns it all into a private family website and a printed book.", "CLAUDE CODE SKILL · IN CZECH")
RECORD = ("On The Record", "When someone’s AI asks about you, let it quote you. A template for your own small MCP server: your words, labelled with their source, and no model inside "
          "to make things up.", "MCP SERVER TEMPLATE")
ASKED = "Would Robin hire more drivers?"
QUOTE = "Not yet. Follow one order back from the customer and find where it sits still."


def ancestors(name, w, m):
    title, body, kind = PREDCI
    p = Panel(w, 12)
    if w > 600:
        h, x0 = 340, 440
        p.add(f'<clipPath id="s"><rect x="{x0}" y="1" width="{w - x0 - 1}" height="{h - 2}"/></clipPath>', '<g clip-path="url(#s)">',
              *scene_fan(p, (x0 + w) / 2, 272, (84, 126, 167, 204), 42, x0, w, h), "</g>")
        p.add(p.text(title, m, 90, 44, "E", PAPER))
        lines(p, wrap(body, "r", 16.5, x0 - m - 40), m, 104, 16.5, 25, "r", BODY)
        footer(p, m, h - 40, kind, 12.5)
    else:
        sh = 262
        p.add(f'<clipPath id="s"><rect x="1" y="1" width="{w - 2}" height="{sh - 1}"/></clipPath>', '<g clip-path="url(#s)">',
              *scene_fan(p, w / 2, 202, (74, 110, 146, 180), 36, 0, w, sh), "</g>")
        p.add(p.text(title, m, sh + 56, 40, "E", PAPER))
        y = lines(p, wrap(body, "r", 17.5, w - 2 * m), m, sh + 68, 17.5, 26, "r", BODY)
        footer(p, m, y + 40, kind, 13)
        h = y + 68
    p.save(name, h, title, 0 if w > 600 else 10)


def scene_quote(p, x, y, room, size):
    """A question, then the answer in the person's own words, then its label."""
    ask = p.cycle((0, ON), (.3, OFF), (.6, OFF), (.9, ON))
    out = [g(ask, p.text("SOMEONE ASKS THEIR AI", x, y, 11, "m", MUTED, ls=.12), p.text(ASKED, x, y + 24, size - 3, "r", BODY))]
    yy = y + 38
    for i, s in enumerate(wrap(QUOTE, "I", size + 4, room - 20)):
        yy += (size + 4) * 1.35
        a = 1.8 + i * .7
        say = p.cycle((0, "opacity:1;transform:none"), (.3, "opacity:0;transform:none"), (.31, "opacity:0;transform:translateY(6px)"),
                      (a, "opacity:0;transform:translateY(6px)"), (a + .5, "opacity:1;transform:none"))
        out.append(g(say, p.text(s, x + 18, yy, size + 4, "I", PAPER)))
    bar = p.cycle((0, "transform:none"), (.3, "transform:scaleY(0)"), (1.5, "transform:scaleY(0)"), (3.9, "transform:none"))
    out.append(rect(x, y + 45, 2.5, round(yy - y - 39, 1), GOLD, f'class="f t {bar}"'))
    tag = p.cycle((0, ON), (.3, OFF), (4.3, OFF), (4.7, ON))
    out.append(g(tag, p.text("ROBIN · VERBATIM · WRITTEN ANSWER", x + 18, yy + 30, 11, "m", GOLD_L, ls=.12)))
    return out, yy + 30


def record(name, w, m):
    title, body, kind = RECORD
    p = Panel(w, 11)
    if w > 600:
        h, x0 = 260, 476
        p.add(p.text(title, m, 76, 32, "E", PAPER))
        lines(p, wrap(body, "r", 15.5, x0 - m - 56), m, 90, 15.5, 23.5, "r", BODY)
        footer(p, m, h - 34, kind, 12)
        p.add(rect(x0 - 28, 40, 1, h - 80, RULE), *scene_quote(p, x0 + 4, 64, w - x0 - m, 18)[0])
    else:
        scene, y = scene_quote(p, m, 48, w - 2 * m, 20)
        p.add(*scene, rect(0, y + 28, w, 1, EDGE), p.text(title, m, y + 80, 34, "E", PAPER))
        y = lines(p, wrap(body, "r", 17.5, w - 2 * m), m, y + 91, 17.5, 26, "r", BODY)
        footer(p, m, y + 40, kind, 13)
        h = y + 68
    p.save(name, h, title, 0 if w > 600 else 10)


if __name__ == "__main__":
    hero("hero", 880, 48, ["I bring AI systems into how", "commercial teams work."], 42, 46,
         [("So people spend their time where", "only a person adds value.")], 18, 26, 4, (12, 17), 470, 56, 64)
    hero("hero-m", 440, 28, ["I bring AI systems", "into how commercial", "teams work."], 39, 45,
         [("So people spend their time where", ""), ("", "only a person adds value.")], 21, 29, 2, (13, 18), 60, 318, 146)
    principles("principles", 880, 44, 2, 22.5, 15, 22.5)
    principles("principles-m", 440, 28, 1, 23.5, 17.5, 26)
    built("built", 880, 44, 2, 24, 15, 22.5)
    built("built-m", 440, 28, 1, 27, 17.5, 26)
    ancestors("tool-po-predcich", 880, 44)
    ancestors("tool-po-predcich-m", 440, 28)
    record("tool-on-the-record", 880, 44)
    record("tool-on-the-record-m", 440, 28)
    card("tool-glance", "Glance", "Right-drag over any part of a web page to ask Claude about it: explain it, fill a form with Undo, copy a table, or send a note to Claude Code.", "CHROME + EDGE EXTENSION", scene_glance)
    card("tool-cli-mate", "cli-mate", "A pixel-art office beside your Claude Code chat, with your subagents at their desks and a plain-language log of what is happening.", "CLAUDE CODE PLUGIN", scene_office)
