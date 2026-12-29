#!/usr/bin/env python3
"""Generate the profile README and its SVG cards.

Every card comes in four variants: desktop and mobile widths, each in light and dark.
The README picks one with <picture> media queries, so phones get a narrow card drawn
close to actual size instead of a shrunken desktop card. Both widths are built from the
same parts (see Card), so the mobile card is the same design reflowed.

Colours, type and drawings follow kmehul.github.io's Editorial design (css/editorial.css
and tools/visuals.py there): warm paper, Newsreader with Libre Franklin, ruled tables, the
24-hour ride dial, the engraved station map and table diagrams with crow's feet.

Safari notes that shape this file:
- Safari lays out SVG text at its on-screen size, so a heavily scaled-down card overflows.
  Hence the mobile layouts, and wrapping measured with the fonts the cards embed.
- Safari's engine outlines text letter by letter, so each outline cuts into the letter
  before it. Map labels are drawn twice, first the outline and then the letters (outlined).
- An SVG image that is not valid XML shows nothing at all, so svg() parses every card.

Needs fontTools (pip install fonttools). Run from the repo root:
    python3 scripts/build_assets.py
Every figure below comes from the resume or from the linked project repos.
"""
import base64
import io
import json
import math
import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from html import escape
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets"
# Live numbers from the Apple Music tracker, refreshed hourly by .github/workflows/tracker-stats.yml
# (scripts/refresh_tracker_stats.py): artists in its artists.txt, releases in its caught.json.
TRACKER = json.loads((ROOT / "data" / "tracker.json").read_text())
# The CitiBike project's May 2026 results: rides by hour from its notebooks, and the 108 stations
# from its Tableau workbook as [x, y, average daily flow, or null for the lower-volume ones]. The
# shoreline is traced from Terrain Tiles on AWS (elevation data courtesy of the U.S. Geological Survey).
BIKES = json.loads((ROOT / "data" / "citibike.json").read_text())
assert sum(BIKES["member"] + BIKES["casual"]) == 94689, "ride counts must add up to the verified trips"

DESKTOP_W, MOBILE_W = 840, 360
MOBILE_QUERY = "(max-width: 600px)"

# The Editorial palette (css/editorial.css). Every text colour passes WCAG AA on its card.
THEMES = {
    "light": dict(bg="#faf6f0", panel="#f3ece2", text="#1d1b19", sub="#6b625a", line="#d9cfc4", rule="#1d1b19",
                  accent="#0f5e66", claret="#8e2c3a", member="#00869f", casual="#d0602c", drain="#c8413c", surplus="#2a6fb8",
                  grid="#e4dacd", water="#f1ebe1", wave="#6d92a3", land="#fdfaf5", shore="#57514a"),
    "dark": dict(bg="#171411", panel="#211d18", text="#f0e8dc", sub="#a99e90", line="#3b342c", rule="#cdc2b3",
                 accent="#74c0c3", claret="#e2929b", member="#1c9db4", casual="#d9713f", drain="#d95f57", surplus="#4a8fd0",
                 grid="#342e27", water="#14130f", wave="#4e7382", land="#211d18", shore="#a3978a"),
}

# Animations only ever move content *in*: every element's resting state is its final,
# visible state, and `both` fill applies the hidden start state during the delay.
# A renderer that skips CSS animation therefore shows the finished card, not a blank one.
MOTION = """
.a{animation:up .7s cubic-bezier(.2,.8,.2,1) both}
.f{animation:fade .35s ease both}
.gx{transform-box:fill-box;transform-origin:0 50%;animation:gx 1.1s cubic-bezier(.2,.8,.2,1) both}
@keyframes up{from{opacity:0;transform:translateY(10px)}}
@keyframes fade{from{opacity:0}}
@keyframes gx{from{transform:scaleX(0)}}
@media (prefers-reduced-motion:reduce){*{animation:none!important}}
"""


# ---------------------------------------------------------------- fonts: measuring and embedding
# Images on GitHub can't load web fonts, so each SVG embeds the letters it uses from the fonts in
# fonts/ (SIL OFL, fonts/OFL.txt). Newsreader and Libre Franklin are variable fonts; a card embeds
# only the static cuts it needs, one per weight and optical size, and text is measured with them.
FACES = {"nr": ("Newsreader[opsz,wght].ttf", "normal", "Georgia,serif"),
         "ni": ("Newsreader-Italic[opsz,wght].ttf", "italic", "Georgia,serif"),
         "lf": ("LibreFranklin[wght].ttf", "normal", "Arial,sans-serif")}
OPTICAL = (12, 18, 24, 34, 44, 72)  # Newsreader's optical sizes in use: table names, text, leads, titles (two widths), my name
CUT = re.compile(r"\b(nr|ni|lf)(\d+)(?:-(\d+))?\b")


def cut(face, size, weight=400):
    """Class name of the font cut for a piece of text: ("nr", 44, 600) gives nr600-44."""
    return f"{face}{weight}" + ("" if face == "lf" else f"-{min(OPTICAL, key=lambda o: abs(o - size))}")


@lru_cache(maxsize=None)
def static_font(name):
    """One weight and optical size of a variable font, as TrueType bytes."""
    face, weight, optical = CUT.fullmatch(name).groups()
    axes = {"wght": int(weight), **({"opsz": int(optical)} if optical else {})}
    # keep the file's timestamp so rebuilds are byte-identical
    font = instancer.instantiateVariableFont(TTFont(ROOT / "fonts" / FACES[face][0], recalcTimestamp=False), axes)
    buf = io.BytesIO()
    font.save(buf)
    return buf.getvalue()


@lru_cache(maxsize=None)
def _advances(name):
    font = TTFont(io.BytesIO(static_font(name)))
    hmtx, upm = font["hmtx"].metrics, font["head"].unitsPerEm
    return {chr(cp): hmtx[g][0] / upm for cp, g in font.getBestCmap().items()}


def width(s, size, face, weight=400, track=0.0):
    """Rendered width in px. Kerning is ignored, which only ever overestimates."""
    advances = _advances(cut(face, size, weight))
    return sum(advances[c] for c in s) * size + track * len(s)


@lru_cache(maxsize=None)
def _font_face(name, chars):
    face, weight, _ = CUT.fullmatch(name).groups()
    _, style, fallback = FACES[face]
    opts = subset.Options()
    opts.flavor = "woff"
    opts.layout_features = ["kern", "liga", "calt", "ccmp", "locl", "mark"]
    font = TTFont(io.BytesIO(static_font(name)), recalcTimestamp=False)
    sub = subset.Subsetter(opts)
    sub.populate(text=chars)
    sub.subset(font)
    font.flavor = "woff"
    buf = io.BytesIO()
    font.save(buf)
    look = f"font-weight:{weight};font-style:{style}"
    return (f'@font-face{{font-family:"{name}";{look};src:url(data:font/woff;base64,{base64.b64encode(buf.getvalue()).decode()}) '
            f'format("woff")}}.{name}{{font-family:"{name}",{fallback};{look}}}')


def wrap(s, size, maxw, face, weight=400):
    words = list(filter(None, s.split(" ")))  # not split(): that also breaks at no-break spaces
    # A one-letter word ("I", "a") never ends a line: it travels with the word after it.
    i = 0
    while i < len(words) - 1:
        if len(words[i]) == 1 and words[i].isalpha():
            words[i:i + 2] = [words[i] + " " + words[i + 1]]
        i += 1
    lines, cur = [], ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if cur and width(trial, size, face, weight) * 1.01 > maxw:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    lines.append(cur)
    # No single-word last line: pull the previous line's last word down when it fits.
    if len(lines) > 1 and " " not in lines[-1] and lines[-2].count(" ") >= 2:
        head, moved = lines[-2].rsplit(" ", 1)
        if width(f"{moved} {lines[-1]}", size, face, weight) <= maxw:
            lines[-2:] = [head, f"{moved} {lines[-1]}"]
    return lines


# ---------------------------------------------------------------- primitives
def svg(w, h, body, label, defs=""):
    doc = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h:.0f}" viewBox="0 0 {w} {h:.0f}" role="img" '
           f'aria-label="{escape(label)}"><title>{escape(label)}</title><defs><style>@fonts@{MOTION}</style>{defs}</defs>{body}</svg>\n')
    letters = {}
    for el in ET.fromstring(doc).iter():
        for name in CUT.finditer(el.get("class", "")):
            letters.setdefault(name.group(), set()).update(el.text or "")
    return doc.replace("@fonts@", "".join(_font_face(k, "".join(sorted(v))) for k, v in sorted(letters.items())))


def num(v):
    return f"{v:.1f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


def anim(cls, delay):
    return f' class="{cls}" style="animation-delay:{delay:.2f}s"'


def txt(x, y, s, size, fill, face, weight=400, delay=None, cls="a", anchor="", track=0.0, extra=""):
    """One line of text. Without a delay it moves with the group it sits in."""
    name = cut(face, size, weight)
    attrs = f' class="{name}"' if delay is None else anim(f"{name} {cls}", delay)
    return (f'<text x="{num(x)}" y="{num(y)}" font-size="{num(size)}" fill="{fill}"' + (f' text-anchor="{anchor}"' if anchor else "")
            + (f' letter-spacing="{track:.2f}"' if track else "") + f"{attrs}{extra}>{escape(s)}</text>")


def outlined(x, y, s, size, fill, halo, outline, face, weight, **kw):
    """Text over a drawing, as two copies: the outline, then the letters."""
    return (txt(x, y, s, size, halo, face, weight, extra=f' stroke="{halo}" stroke-width="{outline}" stroke-linejoin="round"', **kw)
            + txt(x, y, s, size, fill, face, weight, **kw))


def para(x, y, s, size, fill, face, maxw, lh, weight=400, delay=0.2, track=0.0):
    """Wrapped paragraph. Returns (svg, baseline of the last line)."""
    lines = wrap(s, size, maxw, face, weight)
    return ("".join(txt(x, y + i * lh, line, size, fill, face, weight, delay + i * 0.04, track=track) for i, line in enumerate(lines)),
            y + (len(lines) - 1) * lh)


def rect(x, y, w, h, fill="none", stroke="", extra=""):
    return (f'<rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" fill="{fill}"'
            + (f' stroke="{stroke}"' if stroke else "") + f"{extra}/>")


def line(x1, y1, x2, y2, stroke, w=1.0, extra=""):
    return f'<line x1="{num(x1)}" y1="{num(y1)}" x2="{num(x2)}" y2="{num(y2)}" stroke="{stroke}" stroke-width="{num(w)}"{extra}/>'


def group(cls, delay, body):
    return f"<g{anim(cls, delay)}>{body}</g>"


# ---------------------------------------------------------------- drawings, as on the site
def ride_dial(t, x, y, w, mobile):
    """A month of rides on a 24-hour dial. Wedge area, not radius, is proportional to rides. Returns (svg, height)."""
    member, casual = BIKES["member"], BIKES["casual"]
    top = max(m + c for m, c in zip(member, casual))
    hours, rings = (15, 13) if mobile else (12.5, 10.5)

    def radius(rides):
        return 196 * math.sqrt(rides / top)

    def at(r, deg):
        a = math.radians(deg - 90)
        return f"{r * math.cos(a):.1f} {r * math.sin(a):.1f}"
    b = [f'<circle r="{radius(v):.1f}" fill="none" stroke="{t["grid"]}"/>' for v in (2000, 4000, 6000, 8000)]
    for h, (m, c) in enumerate(zip(member, casual)):
        a0, a1, r1, r2 = h * 15 + 0.9, h * 15 + 14.1, radius(m), radius(m + c)
        b.append(f'<path fill="{t["member"]}" d="M0 0L{at(r1, a0)}A{r1:.1f} {r1:.1f} 0 0 1 {at(r1, a1)}Z"/>'
                 f'<path fill="{t["casual"]}" d="M{at(r1 + 1.2, a0)}L{at(r2, a0)}A{r2:.1f} {r2:.1f} 0 0 1 {at(r2, a1)}'
                 f'L{at(r1 + 1.2, a1)}A{r1 + 1.2:.1f} {r1 + 1.2:.1f} 0 0 0 {at(r1 + 1.2, a0)}Z"/>')
    b += [outlined(4, -radius(v) - 3, f"{v:,}", rings, t["sub"], t["bg"], 4, "lf", 400) for v in (4000, 8000)]
    for h in range(0, 24, 3):
        a = math.radians(h * 15 - 90)
        hx, hy = 216 * math.cos(a), 216 * math.sin(a)
        b.append(txt(hx, hy + 4.5, f"{h % 12 or 12}{'am' if h < 12 else 'pm'}", hours, t["text"], "lf", 600,
                     anchor="middle" if abs(hx) < 20 else "start" if hx > 0 else "end"))
    h = w * 464 / 524
    return f'<svg x="{num(float(x))}" y="{num(float(y))}" width="{w}" height="{h:.1f}" viewBox="-262 -232 524 464">{"".join(b)}</svg>', h


MAP_KEEP = (330, 46, 1268, 1044)  # left, top, right and bottom that every crop keeps: all stations and names
MAP_NAMES = [("Oakland Ave", "end", 833, 285), ("McGinley Square", "end", 629, 503),
             ("River St & Newark St", "middle", 1104, 428), ("City Hall", "middle", 943, 722)]


def station_map(t, x, y, w, h):
    """All 108 stations: red drains, blue gains, size is how many bikes a day, open circles are lower volume."""
    left, top, right, bottom = MAP_KEEP
    vw = max(right - left, (bottom - top) * w / h)
    vh = vw * h / w
    if vh > BIKES["height"] - 6:
        vh = BIKES["height"] - 6
        vw = vh * w / h
    x0 = left + (right - left - vw) / 2
    y0 = min(max(3, top + (bottom - top - vh) / 2), BIKES["height"] - 3 - vh)
    b = [rect(0, -80, BIKES["width"], 1240, t["water"])]
    b += [f'<path d="{d}" fill="none" stroke="{t["wave"]}" stroke-width="2" opacity="{o}"/>'
          for d, o in zip(BIKES["waterlines"], (0.6, 0.46, 0.34, 0.24, 0.16))]
    b.append(f'<path d="{BIKES["land"]}" fill="{t["land"]}" stroke="{t["shore"]}" stroke-width="3"/>')
    b += [f'<circle cx="{sx}" cy="{sy}" r="7" fill="none" stroke="{t["sub"]}" stroke-width="2.6"/>'
          for sx, sy, flow in BIKES["stations"] if flow is None]
    ranked = sorted((s for s in BIKES["stations"] if s[2] is not None), key=lambda s: -abs(s[2]))
    b += [f'<circle cx="{sx}" cy="{sy}" r="{max(8.5, 13.4 * math.sqrt(abs(flow))):.1f}" fill="{t["drain" if flow > 0 else "surplus"]}" '
          f'fill-opacity=".86" stroke="{t["land"]}" stroke-width="3.4"{anim("f", 0.5 + min(i, 24) * 0.03)}/>'
          for i, (sx, sy, flow) in enumerate(ranked)]
    b += [outlined(nx, ny, name, 30, t["text"], t["land"], 9, "lf", 700, delay=1.1, cls="f", anchor=a) for name, a, nx, ny in MAP_NAMES]
    return (f'<svg x="{num(float(x))}" y="{num(float(y))}" width="{num(float(w))}" height="{num(float(h))}" '
            f'viewBox="{x0:.0f} {y0:.0f} {vw:.0f} {vh:.0f}">{"".join(b)}</svg>{rect(x + 0.5, y + 0.5, w - 1, h - 1, "none", t["rule"])}')


# Tables, keys and joins as in each project's E/R Studio model. Phones get narrower boxes drawn
# close to full size instead of a shrunken copy. Boxes are (kind, x, y, width, columns); joins go
# from the one side to the many side.
IMDB_GRID = [("Profession", "dimension", 0, 0), ("Genre", "dimension", 1, 0), ("Region", "dimension", 2, 0),
             ("PersonProfession", "bridge", 0, 1), ("MovieGenre", "bridge", 1, 1), ("MovieRegion", "bridge", 2, 1),
             ("Person", "dimension", 0, 2), ("Movies", "dimension", 1, 2), ("Ratings", "fact", 2, 2),
             ("TitlePrincipal", "bridge", 0, 3), ("MovieRevenue", "fact", 1, 3), ("Date", "dimension", 2, 3)]
IMDB_JOINS = [("Profession", "PersonProfession"), ("Person", "PersonProfession"), ("Person", "TitlePrincipal"),
              ("Movies", "TitlePrincipal"), ("Genre", "MovieGenre"), ("Movies", "MovieGenre"), ("Region", "MovieRegion"),
              ("Movies", "MovieRegion"), ("Movies", "Ratings"), ("Movies", "MovieRevenue"), ("Date", "MovieRevenue")]
FOOD_COLUMNS = {"Business": ["Business_SK", "Name", "City", "ZipCode"], "Date": ["Date_SK", "Date", "Month", "Quarter"],
                "InspectionViolation": ["Business_SK", "Date_SK", "Violation_SK", "Inspection_SK"],
                "Inspection": ["Inspection_SK", "InspectionType", "TotalScore", "InspectionResult"],
                "Violation": ["Violation_SK", "ViolationCodes", "ViolationCategory", "ViolationScore"]}
FOOD_JOINS = [(name, "InspectionViolation") for name in ("Business", "Date", "Inspection", "Violation")]


def _imdb_boxes(w, h, bw, bh=46):
    gx, gy = (w - 16 - 3 * bw) / 2, (h - 20 - 4 * bh) / 3
    return {name: (kind, 8 + c * (bw + gx), 10 + r * (bh + gy), bw, bh, []) for name, kind, c, r in IMDB_GRID}


def _food_boxes(places):
    return {name: (kind, x, y, w, 46 + 15.5 * 4, FOOD_COLUMNS[name]) for name, (kind, x, y, w) in places.items()}


MODELS = {  # (size, boxes) at desktop and mobile widths, then the joins
    "imdb": ((420, 292, _imdb_boxes(420, 292, 120)), (336, 286, _imdb_boxes(336, 286, 100)), IMDB_JOINS),
    "food": ((420, 292, _food_boxes({"Business": ("dimension", 6, 8, 114), "Date": ("dimension", 6, 176, 114),
                                     "InspectionViolation": ("fact", 141, 92, 138), "Inspection": ("fact", 300, 8, 114),
                                     "Violation": ("dimension", 300, 176, 114)})),
             (336, 286, _food_boxes({"Business": ("dimension", 4, 8, 92), "Date": ("dimension", 4, 172, 92),
                                     "InspectionViolation": ("fact", 113, 90, 110), "Inspection": ("fact", 240, 8, 92),
                                     "Violation": ("dimension", 240, 172, 92)})), FOOD_JOINS)}


def _join(key, one, many, a, b):
    """Path of a join from box a (one) to box b (many), ending in a crow's foot."""
    (_, ax, ay, aw, ah, _), (_, bx, by, bw, bh, _) = a, b
    if abs((ax + aw / 2) - (bx + bw / 2)) < 2:  # stacked in one column
        x, s = ax + aw / 2, 1 if by > ay else -1
        y1, y2 = (ay + ah, by) if s > 0 else (ay, by + bh)
        return f"M{x:.0f} {y1:.0f}V{y2:.0f}M{x - 5:.0f} {y2:.0f}L{x:.0f} {y2 - 8 * s:.0f}L{x + 5:.0f} {y2:.0f}"
    s = 1 if bx > ax else -1
    x1, x2 = (ax + aw, bx) if s > 0 else (ax, bx + bw)
    y1, y2 = ay + ah / 2, by + bh / 2
    if key == "food":
        y2 += -30 if ay < by else 30
    elif one == "Movies" and many in ("TitlePrincipal", "MovieRegion"):
        y1 += 10 if many == "TitlePrincipal" else -10
    mid = f"H{(x1 + x2) / 2:.0f}V{y2:.0f}" if abs(y1 - y2) > 1 else ""
    return f"M{x1:.0f} {y1:.0f}{mid}H{x2:.0f}M{x2:.0f} {y2 - 5:.0f}L{x2 - 8 * s:.0f} {y2:.0f}L{x2:.0f} {y2 + 5:.0f}"


def table_diagram(t, key, x, y, w, mobile):
    """A project's data model: a box per table, crow's feet at the many side of each join. Returns (svg, height)."""
    W, H, boxes = MODELS[key][mobile]
    joins, k = MODELS[key][2], w / W
    name_size, kind_size, col_size, tight = (10.7, 10.2, 8.8, -0.01) if mobile else (13, 11, 9.4, 0)
    b = [f'<path d="{"".join(_join(key, one, many, boxes[one], boxes[many]) for one, many in joins)}" fill="none" stroke="{t["sub"]}"/>']
    for name, (kind, bx, by, bw, bh, columns) in boxes.items():
        fact = kind == "fact"
        edge, ink, soft = (t["accent"], t["bg"], t["bg"]) if fact else (t["text"], t["text"], t["sub"])
        dim = ' opacity=".86"' if fact else ""
        dash = ' stroke-dasharray="2 2.4"' if kind == "bridge" else ""
        cx = bx + bw / 2
        b.append(rect(bx + 0.5, by + 0.5, bw - 1, bh - 1, t["accent"] if fact else "none", edge, dash)
                 + line(bx, by + 1, bx + bw, by + 1, edge, 1 if kind == "bridge" else 3, dash)
                 + txt(cx, by + 16, kind, kind_size, soft, "ni", anchor="middle", extra=dim)
                 + txt(cx, by + 33, name, name_size, ink, "nr", 600, anchor="middle", track=tight * name_size))
        if columns:
            b.append(line(bx + 10, by + 41.5, bx + bw - 10, by + 41.5, t["bg"] if fact else t["line"], extra=' opacity=".4"' if fact else ""))
        for i, col in enumerate(columns):
            is_key = col.endswith("_SK")
            b.append(txt(cx, by + 54.5 + i * 13.6, col, col_size, ink if is_key else soft, "lf", 600 if is_key else 400,
                         anchor="middle", track=tight * col_size, extra="" if is_key else dim))
    return f'<g transform="translate({num(float(x))} {num(float(y))}) scale({k:.4f})">{"".join(b)}</g>', H * k


# ---------------------------------------------------------------- the card
class Card:
    """One card: its colours and width, and the parts the cards are built from.

    Every part takes a left edge, a top edge and a width, and returns (svg, bottom edge).
    Desktop cards put a drawing beside the text; mobile cards are one column.
    """
    VISUAL_W, GUTTER = 372, 38

    def __init__(self, theme, mobile):
        self.t, self.mobile = THEMES[theme], mobile
        self.W, self.P = (MOBILE_W, 24) if mobile else (DESKTOP_W, 48)
        self.inner = self.W - 2 * self.P

    def finish(self, body, h, label, defs=""):
        """The sheet itself: a double rule on top, a single one at the foot."""
        t, w = self.t, self.W
        sheet = rect(0, 0, w, h, t["bg"]) + rect(0, 0, w, 2.5, t["rule"]) + rect(0, 5, w, 1, t["rule"]) + rect(0, h - 1, w, 1, t["rule"])
        return svg(w, h, sheet + body, label, defs)

    # ---- lettering
    def rule(self, x, y, w, c="rule"):
        return rect(x, y, w, 1, self.t[c])

    def kicker(self, x, y, s, c="claret", size=12, delay=0.05):
        return txt(x, y, s.upper(), size, self.t[c], "lf", 700, delay, "f", track=0.12 * size)

    def sans(self, x, y, s, size=13, c="sub", weight=400, anchor="", delay=0.2, track=0.0, cls="f"):
        return txt(x, y, s, size, self.t[c], "lf", weight, delay, cls, anchor, track)

    def italic(self, x, y, s, size, c="text", delay=0.2, cls="a", anchor="", weight=400):
        return txt(x, y, s, size, self.t[c], "ni", weight, delay, cls, anchor)

    def title(self, y, s):
        size = 34 if self.mobile else 44
        return para(self.P, y, s, size, self.t["text"], "nr", self.inner, size * 1.05, 600, 0.1, -0.02 * size)

    def label_row(self, left, right="", badge=""):
        """Category on the left, date or badge on the right. Returns (svg, baseline of the title)."""
        y, end = 42 if self.mobile else 50, self.W - self.P
        b = self.kicker(self.P, y, left)
        if badge:
            w = width(badge, 11, "lf", 700, 1.1) + 18
            b += group("f", 0.1, rect(end - w + 0.75, y - 16.25, w - 1.5, 22.5, "none", self.t["claret"], ' stroke-width="1.5"')
                       + txt(end - w / 2 + 0.5, y - 0.8, badge, 11, self.t["claret"], "lf", 700, anchor="middle", track=1.1))
        elif right:
            b += self.sans(end, y, right, 13, "sub", 600, "end", 0.05)
        return b, y + (44 if self.mobile else 56)

    # ---- parts
    def stats_row(self, x, y, w, stats):
        """Three numbers side by side, between two rules."""
        size, small, pad = (24, 12, 11) if self.mobile else (40, 13.5, 22)
        cw, b = w / 3, []
        labels = [wrap(s, small, cw - (pad + 5 if self.mobile else 2 * pad - 12), "lf") for _, s in stats]
        h = 20 + size * 0.74 + 12 + max(map(len, labels)) * (small + 4.5) + 14
        b.append(self.rule(x, y, w) + self.rule(x, y + h, w))
        for i, ((figure, _), lines) in enumerate(zip(stats, labels)):
            cx, d, base = x + i * cw, 0.3 + i * 0.07, y + 20 + size * 0.74
            if i:
                b.append(rect(cx, y + 14, 1, h - 28, self.t["line"]))
                cx += pad
            b.append(self.sans(cx, base, figure, size, "text", 600, "", d, -0.03 * size, "a"))
            b += [self.sans(cx, base + 12 + small * 0.8 + j * (small + 4.5), s, small, delay=d) for j, s in enumerate(lines)]
        return "".join(b), y + h + 1

    def stats_list(self, x, y, w, stats):
        """Numbers as a ruled list, for the text column beside a drawing."""
        row, b = 46, [self.rule(x, y, w)]
        for i, (figure, label) in enumerate(stats):
            yy, d = y + i * row, 0.3 + i * 0.07
            if i:
                b.append(self.rule(x, yy, w, "line"))
            b.append(self.italic(x, yy + 30, label, 17.5, delay=d) + self.sans(x + w, yy + 32, figure, 26, "text", 600, "end", d, -0.8, "a"))
        y += row * len(stats)
        return "".join(b) + self.rule(x, y, w), y + 1

    def note(self, x, y, w, s):
        lines = wrap(s, 18.5, w - 22, "ni")
        h = 27 * len(lines)
        return group("a", 0.5, rect(x, y, 3, h, self.t["accent"])
                     + "".join(txt(x + 20, y + 19.5 + i * 27, s, 18.5, self.t["text"], "ni") for i, s in enumerate(lines))), y + h

    def tags(self, x, y, w, names):
        """Underlined words that wrap onto new rows."""
        b, cx, size = [], x, 13
        for i, s in enumerate(names):
            tw = width(s, size, "lf", 600)
            if cx > x and cx + tw > x + w:
                cx, y = x, y + 32
            b.append(group("a", 0.55 + i * 0.04, txt(cx, y + 13, s, size, self.t["text"], "lf", 600) + rect(cx, y + 19, tw, 2, self.t["accent"])))
            cx += tw + 20
        return "".join(b), y + 21

    def chart_head(self, x, y, w, s, delay=0.3):
        """Head of a chart: a rule, a claret tab and a bold title."""
        return self.rule(x, y, w) + rect(x, y, 44, 6, self.t["claret"]) + self.sans(x, y + 32, s, 16.5, "text", 700, "", delay, -0.15)

    # ---- drawings with their headings; min_h lets a drawing match the text beside it
    def bike_map(self, x, y, w, min_h):
        t, b = self.t, [self.chart_head(x, y, w, "Net bike flow per day")]
        lx, ly = x, y + 55
        for label, c in (("Draining (more departures)", "drain"), ("Surplus (more arrivals)", "surplus"), ("Lower volume", "")):
            lw = width(label, 12.5, "lf") + 16
            if lx > x and (lx + lw > x + w or not self.mobile):  # one per line on desktop, so the map keeps its shape
                lx, ly = x, ly + 19
            dot = f'r="4.5" fill="{t[c]}"' if c else f'r="3.4" fill="none" stroke="{t["sub"]}" stroke-width="1.3"'
            b.append(f'<circle cx="{num(lx + 4.5)}" cy="{num(ly - 4.3)}" {dot}/>' + self.sans(lx + 15, ly, label, 12.5))
            lx += lw + 14
        top = ly + 14
        h = max(min_h - (top - y), w * 1.02)
        return "".join(b) + group("f", 0.35, station_map(t, x, top, w, h)), top + h

    def ride_length(self, x, y, w):
        """Average ride length, from the project's Findings: members 8 min, casual 15 min."""
        t = self.t
        b = [self.chart_head(x, y, w, "Average ride length", 0.4),
             self.italic(x, y + 55, "Members commute; casual riders linger.", 16.5, "sub", 0.42)]
        x0, full, y0, row = x + 64, w - 120, y + 74, 30
        b += [rect(x0 + full * k / 3, y0, 1, row * 2 + 2, t["grid" if k else "rule"]) for k in range(4)]
        for i, (who, mins, c) in enumerate((("Member", 8, "member"), ("Casual", 15, "casual"))):
            yy, bar = y0 + 2 + i * row, full * mins / 15
            b.append(self.sans(x, yy + 18.5, who, 13.5, "text", 600, delay=0.45)
                     + rect(x0, yy + 4, bar, 20, t[c], extra=anim("gx", 0.5 + i * 0.15))
                     + self.sans(x0 + bar + 8, yy + 19, f"{mins} min", 13.5, "text", 700, delay=1.1 + i * 0.15))
        yb = y0 + 2 * row + 14
        b.append(self.rule(x, yb, w, "line") + self.italic(x, yb + 28, "Busiest station", 17.5, delay=0.6)
                 + self.sans(x + w, yb + 28, "Grove St PATH", 15, "text", 700, "end", 0.6))
        return "".join(b), yb + 40

    def tables(self, key, x, y, w, min_h):
        pad = 0 if self.mobile else 6
        _, dh = table_diagram(self.t, key, 0, 0, w - 2 * pad, self.mobile)
        h = max(min_h, dh + 14)
        drawing, _ = table_diagram(self.t, key, x + pad, y + (h - dh) / 2, w - 2 * pad, self.mobile)
        return group("f", 0.3, rect(x, y, w, h, self.t["panel"]) + self.rule(x, y, w) + self.rule(x, y + h - 1, w) + drawing), y + h

    def clock(self, cx, cy, r, hhmm, delay):
        """A clock face at the given time; the face is dark at night."""
        t, h, m = self.t, int(hhmm[:2]), int(hhmm[3:])
        face, ink = (t["text"], t["bg"]) if h < 5 else (t["bg"], t["text"])

        def ray(deg, r0, r1, w, cap=""):
            s, c = math.sin(math.radians(deg)), math.cos(math.radians(deg))
            return line(cx + r0 * s, cy - r0 * c, cx + r1 * s, cy - r1 * c, ink, w, cap)
        ticks = "".join(ray(k * 30, r - 3.5, r - (6.5 if k % 3 else 9), 1 if k % 3 else 1.6) for k in range(12))
        cap = ' stroke-linecap="round"'
        return group("f", delay, f'<circle cx="{num(cx)}" cy="{num(cy)}" r="{r}" fill="{face}" stroke="{t["text"]}" stroke-width="1.6"/>{ticks}'
                     + ray((h % 12) * 30 + m / 2, 0, r * 0.48, 2.8, cap) + ray(m * 6, 0, r * 0.7, 1.7, cap)
                     + f'<circle cx="{num(cx)}" cy="{num(cy)}" r="2.6" fill="{t["claret"]}"/>')

    def email_alert(self, x, y, w, min_h):
        """The email a release triggers, as an airmail envelope, above the four daily check times."""
        t, h = self.t, 116
        sx, sy, sw, sh = x + w - 78, y + 20, 54, 64  # the stamp
        holes = [(sx + 4.5 + i * 9, yy) for i in range(6) for yy in (sy, sy + sh)] + [(xx, sy + 5 + i * 9) for i in range(7) for xx in (sx, sx + sw)]
        stamp = (rect(sx, sy, sw, sh, t["claret"]) + "".join(f'<circle cx="{num(hx)}" cy="{num(hy)}" r="2.6" fill="{t["bg"]}"/>' for hx, hy in holes)
                 + rect(sx + 7.5, sy + 7.5, sw - 15, sh - 15, "none", t["bg"], ' opacity=".55"')
                 + f'<g transform="translate({num(sx + 9)} {num(sy + 13)})"><path d="M14 25V11l10-2.6v14" fill="none" stroke="{t["bg"]}" stroke-width="2"/>'
                 f'<ellipse cx="11.4" cy="25" rx="3" ry="2.5" fill="{t["bg"]}"/><ellipse cx="21.4" cy="22.6" rx="3" ry="2.5" fill="{t["bg"]}"/></g>')
        postmark = "" if self.mobile else "".join(
            f'<path d="M{num(sx - 46)} {num(sy + 16 + i * 8)}q5 -5 10 0t10 0t10 0t10 0t10 0t10 0" fill="none" stroke="{t["sub"]}" stroke-width="1.3" opacity=".65"/>'
            for i in range(4))
        b = [group("a", 0.3, rect(x, y, w, h, t["panel"]) + rect(x, y, w, h, "url(#airmail)") + rect(x + 6, y + 6, w - 12, h - 12, t["bg"])
                   + rect(x + 0.5, y + 0.5, w - 1, h - 1, "none", t["line"])
                   + txt(x + 24, y + 34, "Gmail · now", 12, t["sub"], "lf", 600)
                   + txt(x + 24, y + 66, "New release", 26, t["text"], "nr", 600, track=-0.3)
                   + txt(x + 24, y + 91, "Out now on Apple Music", 17.5, t["sub"], "ni") + stamp + postmark)]
        top = y + h + 24
        h = max(min_h - h - 24, 146)
        b.append(self.chart_head(x, top, w, "Checks daily, IST", 0.45))
        r = 28 if self.mobile else 31
        cy = top + 46 + (h - 46 - 2 * r - 24) / 2 + r
        for i, hhmm in enumerate(CHECK_TIMES):
            cx = x + w * (i + 0.5) / 4
            b.append(self.clock(cx, cy, r, hhmm, 0.55 + i * 0.12) + self.sans(cx, cy + r + 21, hhmm, 14, "text", 600, "middle", 0.6 + i * 0.12))
        return "".join(b), top + h


def airmail(t):
    """The striped border of the envelope."""
    return (f'<pattern id="airmail" width="28" height="28" patternUnits="userSpaceOnUse" patternTransform="skewX(-45)">'
            f'{rect(0, 0, 7, 28, t["claret"])}{rect(14, 0, 7, 28, t["accent"])}</pattern>')


# ---------------------------------------------------------------- project and job cards
CHECK_TIMES = ["00:17", "06:23", "12:11", "18:07"]  # the tracker's cron, in IST
CONTENT = {
    "experience": dict(
        kicker="Experience", date="Oct 2024 – May 2025", title="Data Analyst",
        subtitle="Rebecca Everlene Trust Company (Nonprofit)\u00a0· Chicago, USA (Remote)",
        body=("Built structured Google Sheets profiles for ~2,000 grant-making foundations tracked as prospective "
              "funders, extracting data from IRS 990 filings and foundation websites. Ran a missing-data gap "
              "analysis across the full foundation dataset."),
        stats=[("~8,000", "records audited"), ("~6,300", "foundations segmented"), ("~80%", "of assigned packages ready early")],
        tags=["Data extraction", "Data quality", "Gap analysis", "Segmentation"],
        label=("Experience: Data Analyst at Rebecca Everlene Trust Company, a nonprofit, Oct 2024 to May 2025. "
               "About 2,000 foundation profiles built, about 8,000 records audited, about 6,300 foundations "
               "segmented into a 12-month grant pipeline, and grant packages for about 80% of assigned "
               "foundations submission-ready before the project deadline.")),
    "citibike": dict(
        kicker="Featured project", date="Jun – Jul 2026", title="Jersey City Last-Mile Mobility",
        subtitle="A CitiBike demand and rebalancing analysis",
        body=("Which stations run out of bikes, and when? Cleaned 95,350 trips in pandas, modeled station flow "
              "and imbalance in PostgreSQL, mapped all 108 stations in Tableau, and recommended two rebalancing "
              "routes, one each for Jersey City and Hoboken."),
        visual=Card.bike_map, extra=Card.ride_length,
        stats=[("94,689", "trips after cleaning"), ("10", "priority stations"), ("17.8%", "peak daily imbalance")],
        note=("The station flow, imbalance, and coordinate views are defined once in PostgreSQL and shared by "
              "the SQL analysis and the Tableau map export."),
        tags=["PostgreSQL", "Python (pandas)", "Tableau"],
        label=("Featured project: Jersey City Last-Mile Mobility, a CitiBike analysis. 94,689 trips after cleaning, "
               "10 priority stations, 17.8% peak daily imbalance. Members average 8 minute rides, casual "
               "riders 15. Busiest station: Grove St PATH.")),
    "imdb": dict(
        kicker="Project", date="Dec 2023 – Apr 2024", title="IMDB Movie Data Analysis",
        subtitle="A 12-table dimensional warehouse for movie analytics",
        body=("Loaded ~1M records from 17 heterogeneous sources (SQL tables, JSON and TSV files) with Talend "
              "into a dimensional warehouse on Azure SQL, then built Tableau dashboards on ratings, revenue, "
              "genres and release seasons."),
        visual=lambda card, *box: card.tables("imdb", *box),
        stats=[("12", "warehouse tables"), ("~8.9M", "warehouse rows"), ("17", "source files")],
        tags=["E/R Studio", "Talend", "Alteryx", "Azure SQL", "Tableau"],
        label=("IMDB Movie Data Analysis: about 1 million source records from 17 sources loaded with Talend into "
               "a 12-table dimensional warehouse of about 8.9 million rows on Azure SQL.")),
    "food": dict(
        kicker="Project", date="Oct – Nov 2023", title="California Food Inspections",
        subtitle="A star schema for food safety inspection analytics",
        body=("Modeled Sonoma County food facility inspections as a star schema: profiled in Alteryx, loaded "
              "into Azure SQL with Talend, and visualized in Tableau down to a geographic risk map."),
        visual=lambda card, *box: card.tables("food", *box),
        stats=[("5", "tables in star schema"), ("2", "fact tables"), ("3", "dimensions")],
        tags=["E/R Studio", "Talend", "Alteryx", "Azure SQL", "Tableau"],
        label=("California Food Inspection Analysis: a 5-table star schema of Sonoma County food facility "
               "inspections, profiled in Alteryx, loaded into Azure SQL with Talend, visualized in Tableau.")),
    "tracker": dict(
        kicker="Side project", badge="100% VIBE CODED", title="Apple Music Release Tracker",
        subtitle="Catching the releases Apple's own API hides",
        body=("Apple Music's release alerts kept missing drops, and the culprit turned out to be Apple's own API: "
              "a 200-result cap was quietly hiding the newest releases from prolific artists. This checks four "
              "times a day, catches them anyway, and emails me."),
        visual=Card.email_alert, defs=airmail,
        stats=[(str(TRACKER["artists"]), "artists watched"), (f'{TRACKER["caught"]:,}', "releases caught"), ("0", "external packages")],
        note="Built entirely by prompting AI: I directed and tested it.",
        tags=["Python", "GitHub Actions", "iTunes API", "Gmail SMTP"],
        label=("Side project, 100% vibe coded: Apple Music Release Tracker, catching the releases Apple's own "
               f"API hides. Checks four times a day for {TRACKER['artists']} artists and emails new releases; "
               f"{TRACKER['caught']:,} releases caught so far. No external packages.")),
}


def content(c, key):
    """Label row, title, subtitle, then text and numbers beside the drawing (desktop) or stacked (mobile)."""
    spec, x, w, b = CONTENT[key], c.P, c.inner, []
    s, y = c.label_row(spec["kicker"], spec.get("date", ""), spec.get("badge", "")); b.append(s)
    s, y = c.title(y, spec["title"]); b.append(s)
    size, lh, drop = (19, 26, 30) if c.mobile else (21.5, 28, 34)
    s, y = para(x, y + drop, spec["subtitle"], size, c.t["sub"], "ni", w, lh, 400, 0.15); b.append(s)
    top = y + (31 if c.mobile else 37)
    visual, extra = spec.get("visual"), spec.get("extra")
    beside = visual and not c.mobile
    column = w - c.VISUAL_W - c.GUTTER if beside else w
    s, y = para(x, top + 14, spec["body"], 17.5, c.t["text"], "nr", column, 26.5); b.append(s)
    y += 7
    if visual and not beside:
        s, y = visual(c, x, y + 24, w, 0); b.append(s)
    s, y = (c.stats_list if beside else c.stats_row)(x, y + 24, column, spec["stats"]); b.append(s)
    if extra:
        s, y = extra(c, x, y + 26, column); b.append(s)
    if beside:
        s, bottom = visual(c, x + column + c.GUTTER, top, c.VISUAL_W, y - top); b.append(s)
        y = max(y, bottom)
    if "note" in spec:
        s, y = c.note(x, y + 26, w, spec["note"]); b.append(s)
    s, y = c.tags(x, y + 24, w, spec["tags"]); b.append(s)
    return c.finish("".join(b), y + (30 if c.mobile else 40), spec["label"], spec["defs"](c.t) if "defs" in spec else "")


# ---------------------------------------------------------------- header
def header(c):
    t, m, x, b = c.t, c.mobile, c.P, []
    size, y = (84, 40) if m else (116, 52)
    b.append(c.kicker(x, y, "Hello, I'm", "accent"))
    y += size * (0.86 if m else 0.88)
    b.append(txt(x - size * 0.03, y, "Kumar", size, t["text"], "nr", 500, 0.12, track=-0.035 * size))
    y += size * 0.86
    b.append(txt(x - size * 0.03, y, "Mehul", size, t["text"], "nr", 500, 0.2, track=-0.035 * size))
    y += 38 if m else 44
    b.append(rect(x, y - 11, 34, 6, t["claret"]) + c.kicker(x + 46, y, "Data Analyst", "text", 14, 0.3))
    s, y = para(x, y + (34 if m else 38), "I turn messy data into decisions people trust.", 22 if m else 25, t["text"], "ni",
                c.inner if m else 330, 28 if m else 31, 400, 0.36); b.append(s)
    y += 30 if m else 34
    b.append(c.sans(x, y, "SQL · Python · Tableau · Power BI", 14, "sub", 600, delay=0.45))
    dw = c.inner + 20 if m else 420
    dx, dy = (x - 10, y + 24) if m else (c.W - x - dw + 26, 34)
    s, dh = ride_dial(t, dx, dy, dw, m); b.append(group("f", 0.3, s))
    mid, ky = dx + dw / 2, dy + dh + (24 if m else 22)
    keys = [(s, c_, width(s, 12.5, "lf", 600)) for s, c_ in (("Members", "member"), ("Casual riders", "casual"))]
    kx = mid - (sum(k[2] for k in keys) + 46) / 2
    for s, colour, kw in keys:
        b.append(rect(kx, ky - 9.5, 10, 10, t[colour]) + c.sans(kx + 15, ky, s, 12.5, "text", 600))
        kx += kw + 33
    b.append(c.italic(mid, ky + 24, "A month of bike trips around the clock.", 16.5, "sub", 0.4, "f", "middle")
             + c.sans(mid, ky + 44, "The area of each wedge is that hour's rides.", 12.5, anchor="middle"))
    return c.finish("".join(b), max(ky + 44, y) + (30 if m else 34), ALT["header"])


# ---------------------------------------------------------------- buttons (fixed size, fine on any screen)
def button(theme, label, primary):
    t, s = THEMES[theme], label.upper()
    w = round(width(s, 12.5, "lf", 700, 0.7) + 26)  # two of these and GitHub's gap fit one line on a phone
    shape = rect(0, 0, w, 40, t["text"]) if primary else rect(0.75, 0.75, w - 1.5, 38.5, t["bg"], t["text"], ' stroke-width="1.5"')
    return svg(w, 40, shape + txt(w / 2 + 0.35, 24.6, s, 12.5, t["bg"] if primary else t["text"], "lf", 700, anchor="middle", track=0.7), label)


# ---------------------------------------------------------------- about: a SQL query that types itself
QUERY = [[("SELECT", "claret"), (" *", "text")], [("FROM", "claret"), (" analysts", "text")],
         [("WHERE", "claret"), (" github = ", "text"), ("'kmehul'", "accent"), (";", "text")]]
RECORD = [
    ("name", "Kumar Mehul"),
    ("role", "Data Analyst"),
    ("based_in", "India, open to relocation"),
    ("education", "MS Information Systems, Northeastern University"),
    ("stack", "SQL, Python, Tableau, Power\u00a0BI"),
    ("strengths", "data quality, ETL, dimensional modeling, dashboards"),
    ("latest", "Jersey City last-mile mobility analysis"),
]


def typed_query(c, x, y, lh, size, right):
    """A cover slides right over each line, one letter at a time, then rests off the card.

    The resting state is the finished query; the clip keeps a moving cover inside the text column.
    Returns (svg, the time the last line is done).
    """
    b, clock = [], 0.5
    for i, parts in enumerate(QUERY):
        n = sum(len(s) for s, _ in parts)
        weight = lambda colour: 600 if colour == "claret" else 400
        w = sum(width(s, size, "ni", weight(colour)) for s, colour in parts) + 8
        spans = "".join(f'<tspan class="{cut("ni", size, weight(colour))}" fill="{c.t[colour]}">{escape(s)}</tspan>' for s, colour in parts)
        yy, dur = y + i * lh, n * 0.05
        b.append(f'<text x="{num(x)}" y="{num(yy)}" font-size="{num(size)}" xml:space="preserve">{spans}</text>'
                 f'<style>@keyframes type{i}{{from{{transform:translateX(0);animation-timing-function:steps({n},end)}}'
                 f'99%{{transform:translateX({w:.1f}px);animation-timing-function:step-end}}to{{transform:translateX({c.W}px)}}}}</style>'
                 f'<g transform="translate({c.W} 0)" style="animation:type{i} {dur:.2f}s linear {clock:.2f}s both">'
                 f'{rect(x - 1, yy - size - 2, w, size + 9, c.t["bg"])}</g>')
        clock += dur + 0.15
    clip = rect(x - 2, y - size - 4, right - x + 2, lh * len(QUERY) + 12)
    return f'<clipPath id="column">{clip}</clipPath><g clip-path="url(#column)">{"".join(b)}</g>', clock


def about(c):
    t, m, x, b = c.t, c.mobile, c.P, []
    y = 42 if m else 50
    b.append(c.kicker(x, y, "psql · about_me"))
    size, lh, first = (27, 35, y + 46) if m else (27.5, 38, y + 58)
    s, clock = typed_query(c, x, first, lh, size, c.W if m else x + 330); b.append(s)
    x, y = (x, first + 2 * lh + 28) if m else (x + 330, y + 22)
    w, key_w, size = c.W - c.P - x, 92 if m else 104, 18 if m else 18.5
    b.append(c.rule(x, y, w))
    y += 1
    for i, (k, v) in enumerate(RECORD):
        lines = wrap(v, size, w - key_w, "nr", 500)
        if i:
            b.append(c.rule(x, y, w, "line"))
        b.append(group("f", clock + 0.1 + i * 0.07, txt(x, y + 27, k, 13, t["sub"], "lf", 600)
                       + "".join(txt(x + key_w, y + 28 + j * 23, s, size, t["text"], "nr", 500) for j, s in enumerate(lines))))
        y += 43 + 23 * (len(lines) - 1)
    b.append(c.rule(x, y, w) + c.italic(x, y + 25, "(1 row)", 16, "sub", clock + 0.7, "f"))
    label = ("psql query: SELECT * FROM analysts WHERE github = 'kmehul'. Result: " +
             "; ".join(f"{k}: {v}" for k, v in RECORD))
    return c.finish("".join(b), y + 25 + (28 if m else 34), label)


# ---------------------------------------------------------------- toolkit
# Ordered the way data moves: query it, store it, prepare it, present it.
TOOLS = [("Query & code", ["SQL", "Python", "pandas", "matplotlib", "seaborn"]),
         ("Databases", ["PostgreSQL", "SQL Server", "Azure SQL", "MySQL"]),
         ("Prep & modeling", ["Alteryx", "Talend", "E/R Studio"]),
         ("BI & visualization", ["Tableau", "Power BI", "Google Sheets"])]


def toolkit(c):
    s, y = c.label_row("Toolkit", "Built with, shipped with")
    b = [s]
    s, y = c.title(y, "From raw data to dashboards"); b.append(s)
    y += 30
    cols = 2 if c.mobile else 4
    cw = c.inner / cols
    for r in range(0, len(TOOLS), cols):
        row = TOOLS[r:r + cols]
        h = 44 + max(len(names) for _, names in row) * 30 + 16
        b.append(c.rule(c.P, y, c.inner))
        for i, (head, names) in enumerate(row):
            x, d = c.P + i * cw, 0.2 + (r + i) * 0.08
            if i:
                b.append(rect(x, y + 16, 1, h - 26, c.t["line"]))
                x += 16
            b.append(c.sans(x, y + 31, head, 13.5, "accent", 700, delay=d))
            b += [txt(x, y + 62 + j * 30, s, 21, c.t["text"], "nr", 500, d + 0.05 + j * 0.03, track=-0.1) for j, s in enumerate(names)]
        y += h
    return c.finish("".join(b), y + (16 if c.mobile else 26),
                    "Toolkit. " + ". ".join(f"{h}: " + ", ".join(names) for h, names in TOOLS) + ".")


# ---------------------------------------------------------------- education
EDU = [("Sep 2022 – May 2024", "MS, Information Systems", "Northeastern University", "Boston, USA"),
       ("Jul 2016 – May 2020", "B.Tech, Information Technology", "SRM Institute of Science and Technology", "Chennai, India")]
STUDY = [("B.Tech", "accent", 2016 + 6 / 12, 2020 + 5 / 12), ("MS", "claret", 2022 + 8 / 12, 2024 + 5 / 12)]  # the same dates, as years


def education(c):
    t, m, x, w = c.t, c.mobile, c.P, c.inner
    s, y = c.label_row("Education")
    b = [s]
    s, y = c.title(y, "Information systems and IT"); b.append(s)
    y += 62  # a ruled line of years; each degree sits on it as a heavy bar

    def at(year):
        return x + w * (year - 2016) / 9
    for i, (degree, colour, start, end) in enumerate(STUDY):
        b.append(c.italic(at(start), y - 20, degree, 19, delay=0.4 + i * 0.25, cls="f", weight=500)
                 + rect(at(start), y - 12, at(end) - at(start), 12, t[colour], extra=anim("gx", 0.35 + i * 0.25)))
    b.append(c.rule(x, y, w))
    for year in range(2016, 2026):
        b.append(rect(at(year) - (year == 2025), y, 1, 7, t["rule"]))
        if year < 2025:
            b.append(c.sans(at(year + 0.5), y + 21, f"\u2019{year % 100}" if m else str(year), 12 if m else 12.5, anchor="middle", delay=0.3))
    y += 44
    top = y
    for i, (when, degree, school, place) in enumerate(EDU):
        d, cx, cw = 0.5 + i * 0.1, x, w
        if not m:
            cx, cw = x + i * (w / 2 + 24), w / 2 - 24
        b.append(c.rule(x, top, w) if m or not i else rect(x + w / 2, top + 18, 1, 118, t["line"]))
        b.append(c.sans(cx, top + 33, when, 13, "claret", 700, delay=d, track=0.2))
        s, z = para(cx, top + 65, degree, 25 if m else 23.5, t["text"], "nr", cw, 29, 600, d + 0.04, -0.3); b.append(s)
        s, z = para(cx, z + 28, school, 18.5, t["text"], "ni", cw, 24, 400, d + 0.08); b.append(s)
        b.append(c.sans(cx, z + 25, place, 13.5, delay=d + 0.1))
        y = max(y, z + 25)
        if m:
            top = y + 26
    return c.finish("".join(b), y + (32 if m else 42), ALT["education"])


# ---------------------------------------------------------------- README
CARDS = {"header": header, "about": about, **{key: lambda c, key=key: content(c, key) for key in CONTENT},
         "toolkit": toolkit, "education": education}
BUTTONS = {"linkedin": ("LinkedIn", True), "portfolio": ("Portfolio", False), "email": ("Email", False),
           "dashboard": ("Live dashboard", True), "repo": ("View repository", False)}
LINKS = {"linkedin": "https://linkedin.com/in/kmehul992", "portfolio": "https://kmehul.github.io",
         "email": "mailto:kumar-mehul_1@outlook.com",
         "dashboard": "https://public.tableau.com/shared/WW7ZSRM8C?:display_count=n&:origin=viz_share_link",
         "citibike": "https://github.com/kmehul/citibike-jc-mobility-analysis",
         "imdb": "https://github.com/kmehul/IMDB-Movie-Data-Analysis",
         "food": "https://github.com/kmehul/California-Food-Inspection-Analysis",
         "tracker": "https://github.com/kmehul/apple-music-release-tracker"}
ALT = {
    "header": "Kumar Mehul, Data Analyst. SQL, Python, Tableau, Power BI.",
    "about": "About me, as a SQL query result: Kumar Mehul, Data Analyst, based in India and open to relocation. "
             "MS Information Systems, Northeastern University. Stack: SQL, Python, Tableau, Power BI.",
    "experience": "Experience: Data Analyst at Rebecca Everlene Trust Company, a nonprofit, Oct 2024 to May 2025. "
                  "About 2,000 foundation profiles built, about 8,000 records audited, about 6,300 foundations "
                  "segmented into a 12-month grant pipeline, and grant packages for about 80% of assigned "
                  "foundations submission-ready before the project deadline.",
    "citibike": "Featured project: Jersey City Last-Mile Mobility, a CitiBike analysis. 94,689 trips after cleaning, "
                "10 priority stations, 17.8% peak daily imbalance.",
    "imdb": CONTENT["imdb"]["label"], "food": CONTENT["food"]["label"],
    "tracker": "Side project, 100% vibe coded: Apple Music Release Tracker, catching the releases Apple's own API "
               f"hides. Checks four times a day for {TRACKER['artists']} artists and emails new releases.",
    "toolkit": "Toolkit: " + ", ".join(name for _, names in TOOLS for name in names) + ".",
    "education": "Education: MS Information Systems, Northeastern University, 2022 to 2024. B.Tech Information "
                 "Technology, SRM Institute of Science and Technology, 2016 to 2020.",
}


def pic_card(name):
    return ("<p>\n<picture>\n"
            f'  <source media="{MOBILE_QUERY} and (prefers-color-scheme: dark)" srcset="assets/m/{name}-dark.svg">\n'
            f'  <source media="{MOBILE_QUERY}" srcset="assets/m/{name}-light.svg">\n'
            f'  <source media="(prefers-color-scheme: dark)" srcset="assets/{name}-dark.svg">\n'
            f'  <img alt="{escape(ALT[name])}" src="assets/{name}-light.svg" width="100%">\n'
            "</picture>\n</p>")


def btn(slug, href):
    label = BUTTONS[slug][0]
    return (f'<a href="{escape(href)}"><picture><source media="(prefers-color-scheme: dark)" srcset="assets/btn-{slug}-dark.svg">'
            f'<img alt="{label}" src="assets/btn-{slug}-light.svg" height="40"></picture></a>')


def btn_row(*pairs):
    return '<p align="center">\n  ' + "\n  &nbsp;\n  ".join(btn(s, h) for s, h in pairs) + "\n</p>"


def readme():
    contact = btn_row(*((s, LINKS[s]) for s in ("linkedin", "portfolio", "email")))
    parts = [pic_card("header"), contact, pic_card("about"), pic_card("experience"),
             pic_card("citibike"), btn_row(("dashboard", LINKS["dashboard"]), ("repo", LINKS["citibike"])),
             pic_card("imdb"), btn_row(("repo", LINKS["imdb"])),
             pic_card("food"), btn_row(("repo", LINKS["food"])),
             pic_card("tracker"), btn_row(("repo", LINKS["tracker"])),
             pic_card("toolkit"), pic_card("education"), contact]
    return "<!-- Generated by scripts/build_assets.py. Edit the script, not this file. -->\n\n" + "\n\n".join(parts) + "\n"


def main():
    for old in list(OUT.glob("*.svg")) + list((OUT / "m").glob("*.svg")):
        old.unlink()
    (OUT / "m").mkdir(parents=True, exist_ok=True)
    for theme in THEMES:
        for name, draw in CARDS.items():
            (OUT / f"{name}-{theme}.svg").write_text(draw(Card(theme, False)))
            (OUT / "m" / f"{name}-{theme}.svg").write_text(draw(Card(theme, True)))
        for slug, (label, primary) in BUTTONS.items():
            (OUT / f"btn-{slug}-{theme}.svg").write_text(button(theme, label, primary))
    (ROOT / "README.md").write_text(readme())
    print("wrote", len(list(OUT.rglob("*.svg"))), "SVGs and README.md")


if __name__ == "__main__":
    main()
