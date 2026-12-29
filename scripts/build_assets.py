#!/usr/bin/env python3
"""Generate the profile README and its SVG cards.

Every card comes in four variants: desktop and mobile widths, each in light and dark.
The README picks one with <picture> media queries, so phones get a narrow card drawn
close to actual size instead of a shrunken desktop card. Both widths share one card
template (see content_card), so the mobile card is the same design reflowed.

Colours and type follow kmehul.github.io's Stripe design (css/stripe.css): Stripe's palette,
squircle pills and quote-block notes, with Hanken Grotesk embedded in each SVG (see below).

Safari notes that shape this file:
- Safari lays out SVG text at its on-screen size, so a heavily scaled-down card overflows.
  Hence the mobile layouts, and wrapping measured with the real font at bold weight.
- Safari rasterises gradient-filled text at low resolution, so it looks blurred. Gradient
  text is drawn instead as one solid colour per letter (grad_text), which stays sharp.
- dominant-baseline is not inherited by <tspan> in Safari, so it is set on each one.

Needs fontTools (pip install fonttools). Run from the repo root:
    python3 scripts/build_assets.py
Every figure below comes from the resume or from the linked project repos.
"""
import base64
import io
import json
import math
import re
from functools import lru_cache
from html import escape, unescape
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets"
FONT_FILE = ROOT / "fonts" / "HankenGrotesk[wght].ttf"
# Live numbers from the Apple Music tracker, refreshed hourly by .github/workflows/tracker-stats.yml
# (scripts/refresh_tracker_stats.py): artists in its artists.txt, releases in its caught.json.
TRACKER = json.loads((ROOT / "data" / "tracker.json").read_text())

SANS = "'HG', 'Hanken Grotesk', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif"
MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Roboto Mono', monospace"
MONO_EM = 0.62  # monospace advance, with headroom (sans text is measured with the real font)

DESKTOP_W, MOBILE_W = 840, 360
MOBILE_QUERY = "(max-width: 600px)"

# Colours: kmehul.github.io's Stripe palette (css/stripe.css, measured from stripe.com); dark
# cards follow stripe.com's own dark sections. Every text colour passes WCAG AA on the surface
# it sits on; "grad" is for gradient text (light stops all >= 4.6:1); "bars" is decorative only.
# Chart pairs pass the dataviz validator: light #533afd/#eb6834 (the site's), dark #7389ff/#e8632f.
RIBBON = ("#8b7bff", "#d36bff", "#ff5fae", "#ff8a3d", "#ffc233")  # the site's ribbon colours
THEMES = {
    "light": dict(card="#f6f9fc", stroke="none", text="#061b31", sub="#5b6b83", line="#e5edf5",
                  blue="#533afd", chip="#ffffff", chip2="#f2f0ff", chip2_fg="#533afd", tint="#f2f0ff",
                  term="#0d1738", term_stroke="none", grad=("#533afd", "#7a3cf0", "#a23be8"), bars=RIBBON,
                  member="#533afd", casual="#eb6834"),
    "dark": dict(card="#0d1738", stroke="#182659", text="#ffffff", sub="#839bc8", line="#24346f",
                 blue="#7389ff", chip="#122054", chip2="#182659", chip2_fg="#ffffff", tint="#2c2484",
                 term="#0a1330", term_stroke="#182659", grad=("#a9b8ff", "#d36bff", "#ff5fae"), bars=RIBBON,
                 member="#7389ff", casual="#e8632f"),
}
# Badge and fact-box fills carry white text, so they stay dark enough for 4.5:1.
VIBE_STOPS = ("#533afd", "#a23be8")
BOX_STOPS = ("#533afd", "#7a3cf0")

# Animations only ever move content *in*: every element's resting state is its final,
# visible state, and `both` fill applies the hidden start state during the delay.
# A renderer that skips CSS animation therefore shows the finished card, not a blank one.
BASE_CSS = """
text{font-family:%(sans)s}
.m{font-family:%(mono)s}
.a{animation:up .7s cubic-bezier(.2,.8,.2,1) both}
.f{animation:fade .35s ease both}
.gy{transform-box:fill-box;transform-origin:50%% 100%%;animation:gy .9s cubic-bezier(.2,.8,.2,1) both}
.gx{transform-box:fill-box;transform-origin:0 50%%;animation:gx 1.1s cubic-bezier(.2,.8,.2,1) both}
.d{animation:draw 1.4s ease both}
.pulse{transform-box:fill-box;transform-origin:center;animation:pulse 1.8s ease-out infinite}
@keyframes up{from{opacity:0;transform:translateY(10px)}}
@keyframes fade{from{opacity:0}}
@keyframes gy{from{transform:scaleY(0)}}
@keyframes gx{from{transform:scaleX(0)}}
@keyframes draw{from{stroke-dashoffset:var(--l)}}
@keyframes pulse{from{transform:scale(1);opacity:.55}to{transform:scale(3.2);opacity:0}}
@keyframes blink{0%%{opacity:1}50%%{opacity:0}}
@keyframes cv{0%%,99%%{opacity:1}100%%{opacity:0}}
@media (prefers-reduced-motion:reduce){*{animation:none!important}}
""" % {"sans": SANS, "mono": MONO}


# ---------------------------------------------------------------- font: measuring and embedding
# Hanken Grotesk is the site's type (its stand-in for Stripe's licensed Söhne). Images on
# GitHub can't load web fonts, so each SVG embeds a subset of fonts/HankenGrotesk[wght].ttf
# (SIL OFL, fonts/OFL.txt) holding only the characters it uses; the same file measures text.
@lru_cache(maxsize=None)
def _advances(weight):
    font = instancer.instantiateVariableFont(TTFont(FONT_FILE), {"wght": weight})
    cmap, hmtx, upm = font.getBestCmap(), font["hmtx"].metrics, font["head"].unitsPerEm
    return {cp: hmtx[g][0] * 1000 / upm for cp, g in cmap.items()}


def tw(s, size, weight=400):
    """Rendered width in px. Kerning is ignored, which only ever overestimates."""
    adv = _advances(weight)
    return sum(adv.get(ord(c), adv.get(32, 250)) for c in s) * size / 1000


@lru_cache(maxsize=None)
def _font_face(chars):
    opts = subset.Options()
    opts.flavor = "woff"
    opts.layout_features = ["kern", "liga", "calt", "tnum", "lnum"]
    font = TTFont(FONT_FILE, recalcTimestamp=False)  # keep the file's timestamp so rebuilds are byte-identical
    sub = subset.Subsetter(opts)
    sub.populate(text=chars)
    sub.subset(font)
    buf = io.BytesIO()
    font.save(buf)
    return (f'@font-face{{font-family:"HG";src:url(data:font/woff;base64,{base64.b64encode(buf.getvalue()).decode()}) '
            f'format("woff");font-weight:100 900}}')


# ---------------------------------------------------------------- primitives
def svg(w, h, body, label, defs=""):
    chars = "".join(sorted(set(unescape("".join(re.findall(r">([^<>]+)<", body))) + " ")))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h:.0f}" viewBox="0 0 {w} {h:.0f}" '
            f'role="img" aria-label="{escape(label)}"><title>{escape(label)}</title>'
            f'<defs><style>{_font_face(chars)}{BASE_CSS}</style>{defs}</defs>{body}</svg>\n')


def grad_def(gid, x1, x2, stops):
    n = len(stops) - 1
    return (f'<linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="{x1}" y1="0" x2="{x2}" y2="0">'
            + "".join(f'<stop offset="{i / n:.2f}" stop-color="{c}"/>' for i, c in enumerate(stops))
            + '</linearGradient>')


def diag_grad(gid, stops):
    return (f'<linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{stops[0]}"/>'
            f'<stop offset="1" stop-color="{stops[1]}"/></linearGradient>')


def grad_color(p, stops):
    """Colour at position p (0..1) along a three-stop gradient."""
    p = min(max(p, 0.0), 1.0)
    a, b, f = (stops[0], stops[1], p * 2) if p <= 0.5 else (stops[1], stops[2], (p - 0.5) * 2)
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * f):02x}" for x, y in zip(ca, cb))


def card(t, w, h):
    sw = "" if t["stroke"] == "none" else f' stroke="{t["stroke"]}"'
    return f'<rect x=".5" y=".5" width="{w-1}" height="{h-1:.0f}" rx="20" fill="{t["card"]}"{sw}/>'


def est(s, size, mono=False):
    """Width for wrapping: real Hanken Grotesk advances at bold weight, the widest used."""
    return len(s) * size * MONO_EM if mono else tw(s, size, 700) * 1.02


def wrap(s, size, maxw, mono=False):
    words = list(filter(None, s.split(" ")))  # not split(): that also breaks at no-break spaces
    # A one-letter word ("I", "a") never ends a line: it travels with the word after it.
    i = 0
    while i < len(words) - 1:
        if len(words[i]) == 1 and words[i].isalpha():
            words[i:i + 2] = [words[i] + " " + words[i + 1]]
        i += 1
    lines, cur = [], ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if cur and est(trial, size, mono) > maxw:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    lines = lines + [cur] if cur else lines
    # No single-word last line: pull the previous line's last word down when it fits.
    if len(lines) > 1 and " " not in lines[-1] and lines[-2].count(" ") >= 2:
        head, moved = lines[-2].rsplit(" ", 1)
        if est(f"{moved} {lines[-1]}", size, mono) <= maxw:
            lines[-2], lines[-1] = head, f"{moved} {lines[-1]}"
    return lines


def anim(cls, delay):
    return f' class="{cls}" style="animation-delay:{delay:.2f}s"'


def txt(x, y, s, size, fill, weight=400, delay=0.0, anchor="start", extra="", cls="a"):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
            f'text-anchor="{anchor}"{anim(cls, delay)}{extra}>{escape(s)}</text>')


def grad_text(x, y, s, size, weight, p0, p1, delay, stops, extra=""):
    """Gradient-looking text that stays sharp in Safari: one solid colour per letter."""
    groups = []
    for ch in s:
        if ch == " " and groups:
            groups[-1] += ch
        else:
            groups.append(ch)
    n = max(len(groups) - 1, 1)
    spans = "".join(f'<tspan fill="{grad_color(p0 + (p1 - p0) * i / n, stops)}">{escape(g)}</tspan>'
                    for i, g in enumerate(groups))
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" xml:space="preserve"'
            f'{anim("a", delay)}{extra}>{spans}</text>')


def para(x, y, s, size, fill, maxw, lh, delay, weight=400, extra=""):
    """Wrapped paragraph. Returns (svg, baseline of the last line)."""
    out = []
    for i, line in enumerate(wrap(s, size, maxw)):
        out.append(txt(x, y + i * lh, line, size, fill, weight, delay + i * 0.04, extra=extra))
    return "".join(out), y + (len(out) - 1) * lh


def eyebrow(t, x, y, s, delay=0.0, anchor="start"):
    return txt(x, y, s.upper(), 12, t["blue"], 600, delay, anchor, ' letter-spacing="1.4"')


def title(t, x, y, s, size, maxw, delay):
    return para(x, y, s, size, t["text"], maxw, size * 1.18, delay, 700, f' letter-spacing="{-size/60:.2f}"')


def chips(t, x, y, names, delay, maxw, size=13):
    """Flowing pill chips that wrap onto new rows. Returns (svg, bottom edge)."""
    out, cx, cy, h = [], x, y, size + 15
    for i, n in enumerate(names):
        w = est(n, size) + 22
        if cx > x and cx + w > x + maxw:
            cx, cy = x, cy + h + 8
        out.append(f'<g{anim("a", delay + i*0.05)}><rect x="{cx:.1f}" y="{cy}" width="{w:.0f}" height="{h}" '
                   f'rx="6" fill="{t["chip"]}"/><text x="{cx + w/2:.1f}" y="{cy + h/2}" font-size="{size}" '
                   f'font-weight="500" fill="{t["text"]}" text-anchor="middle" dominant-baseline="central">{escape(n)}</text></g>')
        cx += w + 8
    return "".join(out), cy + h


def band(i, n):
    """Slice of the gradient for the i-th of n side-by-side stats."""
    return i / n, (i + 1) / n


def draw_attrs(length, delay, dur=1.4):
    return (f'stroke-dasharray="{length:.0f}" style="--l:{length:.0f};animation-delay:{delay:.2f}s;'
            f'animation-duration:{dur}s" class="d"')


# ---------------------------------------------------------------- header
def header(t, mobile):
    heights = [46, 70, 58, 96, 82, 118, 104, 146, 130, 176]
    if mobile:
        W, H = MOBILE_W, 372
        x0, step, bw, base, k = 26, 31, 20, 344, 0.55
        b = [card(t, W, H)]
        b.append(eyebrow(t, 24, 46, "Hello, I'm", 0.1))
        b.append(txt(22, 94, "Kumar Mehul", 40, t["text"], 700, 0.2, extra=' letter-spacing="-1"'))
        b.append(grad_text(23, 132, "Data Analyst", 30, 700, 0, 1, 0.3, t["grad"], ' letter-spacing="-0.5"'))
        s, last = para(24, 166, "I turn messy data into decisions people trust.", 15, t["sub"], 312, 21, 0.4)
        b.append(s)
        b.append(txt(24, last + 28, "SQL · Python · Tableau · Power BI", 13, t["sub"], 500, 0.5))
        grid = (16, 236, 328, 116)
    else:
        W, H = DESKTOP_W, 330
        x0, step, bw, base, k = 524, 28, 20, 282, 1.0
        b = [card(t, W, H)]
        b.append(eyebrow(t, 56, 104, "Hello, I'm", 0.1))
        b.append(txt(54, 164, "Kumar Mehul", 60, t["text"], 700, 0.2, extra=' letter-spacing="-1.5"'))
        b.append(grad_text(55, 216, "Data Analyst", 42, 700, 0, 1, 0.32, t["grad"], ' letter-spacing="-0.8"'))
        b.append(txt(56, 256, "I turn messy data into decisions people trust.", 16, t["sub"], 400, 0.45))
        b.append(txt(56, 284, "SQL  ·  Python  ·  Tableau  ·  Power BI", 15, t["sub"], 500, 0.55))
        grid = (500, 30, 320, 270)
    gx, gy, gw, gh = grid
    b.append(f'<rect x="{gx}" y="{gy}" width="{gw}" height="{gh}" fill="url(#dots)"/>')
    x_end = x0 + 9 * step + bw
    for i in range(4):
        y = base - 45 * k * (i + 1)
        b.append(f'<line x1="{x0-10}" x2="{x_end+10}" y1="{y:.0f}" y2="{y:.0f}" stroke="{t["line"]}" stroke-dasharray="3 5"{anim("f", 0.2)}/>')
    b.append(f'<line x1="{x0-10}" x2="{x_end+10}" y1="{base}" y2="{base}" stroke="{t["line"]}"/>')
    pts = []
    for i, h0 in enumerate(heights):
        h = h0 * k
        x = x0 + i * step
        b.append(f'<rect x="{x}" y="{base-h:.1f}" width="{bw}" height="{h:.1f}" rx="5" fill="url(#bg)"{anim("gy", 0.35 + i*0.07)}/>')
        pts.append((x + bw / 2, base - h - 16 * max(k, 0.8)))
    d = "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in pts)
    length = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    b.append(f'<path d="{d}" fill="none" stroke="{t["text"]}" stroke-width="2.5" stroke-linejoin="round" '
             f'stroke-linecap="round" {draw_attrs(length, 1.2)}/>')
    ex, ey = pts[-1]
    b.append(f'<g{anim("f", 2.5)}><circle cx="{ex}" cy="{ey:.1f}" r="5" fill="{t["bars"][2]}" class="pulse"/>'
             f'<circle cx="{ex}" cy="{ey:.1f}" r="5.5" fill="{t["bars"][2]}" stroke="{t["card"]}" stroke-width="2"/></g>')
    defs = (grad_def("bg", x0, x_end, t["bars"]) +
            f'<pattern id="dots" width="18" height="18" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1.1" fill="{t["line"]}"/></pattern>')
    return svg(W, H, "".join(b), "Kumar Mehul, Data Analyst. SQL, Python, Tableau, Power BI.", defs=defs)


# ---------------------------------------------------------------- buttons (fixed size, fine on any screen)
def button(t, label, primary):
    size, h = 15, 40
    w = round(est(label, size) + 44)
    fill = t["blue"] if primary else t["chip2"]
    fg = "#ffffff" if primary else t["chip2_fg"]
    body = (f'<rect width="{w}" height="{h}" rx="9" fill="{fill}"/>'
            f'<text x="{w/2}" y="{h/2}" font-size="{size}" font-weight="600" fill="{fg}" text-anchor="middle" dominant-baseline="central">{escape(label)}</text>')
    return svg(w, h, body, label)


# ---------------------------------------------------------------- terminal
KW, ID, STR, PUN, PROMPT, KEY, VAL, DIM = "#ff8ac2", "#a9b8ff", "#ffc233", "#ffffff", "#7389ff", "#a9b8ff", "#ffffff", "#839bc8"
RECORD = [
    ("name", "Kumar Mehul"),
    ("role", "Data Analyst"),
    ("based_in", "India, open to relocation"),
    ("education", "MS Information Systems, Northeastern University"),
    ("stack", "SQL, Python, Tableau, Power\u00a0BI"),
    ("strengths", "data quality, ETL, dimensional modeling, dashboards"),
    ("latest", "Jersey City last-mile mobility analysis"),
]


def terminal(t, mobile):
    W = MOBILE_W if mobile else DESKTOP_W
    size, lh, x0, bar = (13, 21, 16, 38) if mobile else (15, 25, 30, 44)
    cw = size * 0.6  # nominal monospace advance, used to place the prompt and cursor
    max_chars = int((W - 2 * x0) / (size * MONO_EM))
    query = [
        ("kmehul=# ", [("SELECT", KW), (" *", PUN)]),
        ("kmehul-# ", [("FROM", KW), ("   analysts", ID)]),
        ("kmehul-# ", [("WHERE", KW), ("  github ", ID), ("=", PUN), (" 'kmehul'", STR), (";", PUN)]),
    ]
    kw = max(len(k) for k, _ in RECORD)
    rows = []  # (key or "", value) after wrapping long values onto continuation lines
    for k, v in RECORD:
        for i, part in enumerate(wrap(v, size, (max_chars - kw - 3) * size * MONO_EM, mono=True)):
            rows.append((k if i == 0 else "", part))
    top = bar + 34
    n_lines = len(query) + 1 + 1 + len(rows) + 1 + 1 + 1
    H = top + (n_lines - 1) * lh + 22
    sw = "" if t["term_stroke"] == "none" else f' stroke="{t["term_stroke"]}"'
    b = [f'<rect x=".5" y=".5" width="{W-1}" height="{H-1:.0f}" rx="16" fill="{t["term"]}"{sw}/>',
         f'<line x1="0" x2="{W}" y1="{bar}" y2="{bar}" stroke="#ffffff" stroke-opacity=".08"/>']
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        b.append(f'<circle cx="{20 + i*19}" cy="{bar/2}" r="5.5" fill="{c}"/>')
    b.append(f'<text x="{W/2}" y="{bar/2 + 4.5}" font-size="12.5" fill="#8b949e" text-anchor="middle" font-weight="500">psql  ·  about_me</text>')

    y, clock, per_char = top, 0.5, 0.055
    for n, (prompt, parts) in enumerate(query):
        line = "".join(s for s, _ in parts)
        spans = "".join(f'<tspan fill="{c}">{escape(s)}</tspan>' for s, c in parts)
        px = x0 + len(prompt) * cw
        dur = len(line) * per_char
        mw = len(line) * size * MONO_EM + 10
        b.append(f'<text x="{x0}" y="{y}" font-size="{size}" class="m f" fill="{PROMPT}" '
                 f'style="animation-delay:{clock:.2f}s;animation-duration:.01s">{escape(prompt)}</text>')
        b.append(f'<text x="{px:.1f}" y="{y}" font-size="{size}" class="m" xml:space="preserve">{spans}</text>')
        # Typing mask: rests outside the card (text visible); the animation starts it over the
        # text, steps it right one character at a time, then parks it off the card again.
        b.append(f'<style>@keyframes tm{n}{{from{{transform:translateX(0);animation-timing-function:steps({len(line)},end)}}'
                 f'99%{{transform:translateX({mw:.1f}px);animation-timing-function:step-end}}to{{transform:translateX({W}px)}}}}</style>'
                 f'<g transform="translate({W} 0)" style="animation:tm{n} {dur:.2f}s linear {clock:.2f}s both">'
                 f'<rect x="{px-1:.1f}" y="{y-size-3}" width="{mw:.1f}" height="{size+9}" fill="{t["term"]}"/>'
                 f'<rect x="{px:.1f}" y="{y-size+1}" width="{cw:.1f}" height="{size+3}" fill="{PROMPT}" opacity="0" '
                 f'style="animation:cv {dur:.2f}s linear {clock:.2f}s forwards"/></g>')
        clock += dur + 0.3
        y += lh
    y += lh
    clock += 0.2
    sep = "-[ RECORD 1 ]" + "-" * max(0, min(max_chars, kw + 3 + 46) - 13)
    b.append(f'<text x="{x0}" y="{y}" font-size="{size}" class="m f" fill="{DIM}" style="animation-delay:{clock:.2f}s">{sep}</text>')
    y += lh
    for k, v in rows:
        clock += 0.08
        b.append(f'<text x="{x0}" y="{y}" font-size="{size}" class="m f" xml:space="preserve" style="animation-delay:{clock:.2f}s">'
                 f'<tspan fill="{KEY}">{escape(k.ljust(kw))}</tspan><tspan fill="{DIM}"> | </tspan><tspan fill="{VAL}">{escape(v)}</tspan></text>')
        y += lh
    clock += 0.15
    b.append(f'<text x="{x0}" y="{y}" font-size="{size}" class="m f" fill="{DIM}" style="animation-delay:{clock:.2f}s">(1 row)</text>')
    y += lh * 2
    clock += 0.3
    b.append(f'<text x="{x0}" y="{y}" font-size="{size}" class="m f" fill="{PROMPT}" style="animation-delay:{clock:.2f}s">kmehul=# </text>')
    b.append(f'<rect x="{x0 + 9*cw:.1f}" y="{y-size+1}" width="{cw:.1f}" height="{size+3}" fill="{PROMPT}" '
             f'style="animation:fade .01s {clock:.2f}s both, blink 1.1s step-end {clock:.2f}s infinite"/>')
    label = ("psql query: SELECT * FROM analysts WHERE github = 'kmehul'. Result: " +
             "; ".join(f"{k}: {v}" for k, v in RECORD))
    return svg(W, H, "".join(b), label)


# ---------------------------------------------------------------- shared card template
# Every content card is built from the same parts in the same order, at both widths:
#   label row (category left, date or badge right) / title / subtitle /
#   body text, with the card's visual beside it on desktop and directly below it on mobile /
#   stats strip / optional note / tags.
# Type sizes and spacing are identical at both widths: the mobile card is the desktop
# card reflowed into one column, not a different design.

TITLE, SUB, BODY, BODY_LH = 28, 16, 15, 23
VISUAL_W = 340  # desktop width of the visual column


def pad(mobile):
    return 22 if mobile else 44


def stat_strip(t, x, y, w, stats, delay):
    """Three numbers in one panel, separated by hairlines. Returns (svg, bottom edge)."""
    n = len(stats)
    colw = w / n
    inset = 16
    # Number size fits a six-character figure ("94,689") in the column, so every strip at a
    # given width uses the same size.
    num = min(24, round((colw - inset - 10) / (6 * 0.64)))
    labels = [wrap(l, 12.5, colw - inset - 8) for _, l in stats]
    h = 62 + 16 * (max(len(l) for l in labels) - 1) + 18
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{t["chip"]}"{anim("a", delay)}/>']
    for i, ((figure, _), lab) in enumerate(zip(stats, labels)):
        cx = x + i * colw
        if i:
            out.append(f'<line x1="{cx:.1f}" x2="{cx:.1f}" y1="{y+16}" y2="{y+h-16}" stroke="{t["line"]}"{anim("f", delay)}/>')
        out.append(grad_text(cx + inset, y + 38, figure, num, 700, *band(i, n), delay + 0.05 + i * 0.06, t["grad"], ' letter-spacing="-0.5"'))
        out += [txt(cx + inset, y + 60 + j * 16, s, 12.5, t["sub"], 400, delay + 0.05 + i * 0.06) for j, s in enumerate(lab)]
    return "".join(out), y + h


def callout(t, x, y, w, s, delay):
    """A quote block: tinted panel with a 3px blurple rule on the left. Returns (svg, bottom edge)."""
    lines = wrap(s, 13.5, w - 44)
    h = 30 + 20 * (len(lines) - 1) + 14
    path = f'M{x} {y}H{x + w - 10}a10 10 0 0 1 10 10V{y + h - 10}a10 10 0 0 1 -10 10H{x}Z'
    out = [f'<g{anim("a", delay)}><path d="{path}" fill="{t["tint"]}"/>',
           f'<rect x="{x}" y="{y}" width="3" height="{h}" fill="{t["blue"]}"/>']
    out += [f'<text x="{x + 22}" y="{y + 26 + i * 20}" font-size="13.5" fill="{t["text"]}">{escape(l)}</text>'
            for i, l in enumerate(lines)]
    return "".join(out) + "</g>", y + h


def vibe_badge(x, y, delay):
    return (f'<g{anim("a", delay)}><rect x="{x}" y="{y}" width="140" height="24" rx="6" fill="url(#vg)"/>'
            f'<text x="{x+70}" y="{y+12}" font-size="11" font-weight="700" fill="#fff" text-anchor="middle" '
            f'letter-spacing="0.6" dominant-baseline="central">100% VIBE CODED</text></g>')


VIBE_GRAD = diag_grad("vg", VIBE_STOPS)


def label_row(t, W, P, y, left, right=None, badge=False):
    out = [eyebrow(t, P, y, left, 0.05)]
    if badge:
        out.append(vibe_badge(W - P - 140, y - 16, 0.1))
    elif right:
        out.append(txt(W - P, y, right, 13, t["sub"], 500, 0.05, "end"))
    return "".join(out)


def content_card(t, mobile, spec, label, defs=""):
    W, P = (MOBILE_W if mobile else DESKTOP_W), pad(mobile)
    inner = W - 2 * P
    b = [label_row(t, W, P, 50, spec["eyebrow"], spec.get("date"), spec.get("badge", False))]
    s, y = title(t, P, 92, spec["title"], TITLE, inner, 0.1); b.append(s)
    s, y = para(P, y + 28, spec["subtitle"], SUB, t["sub"], inner, 22, 0.15, 500); b.append(s)
    top = y + 36
    visual = spec.get("visual")
    if visual and not mobile:
        colw = inner - VISUAL_W - 32
        s, yl = para(P, top, spec["body"], BODY, t["text"], colw, BODY_LH, 0.2); b.append(s)
        vs, vh = visual(t, W - P - VISUAL_W, top - 18, VISUAL_W, 0.3); b.append(vs)
        y = max(yl + 8, top - 18 + vh)
    else:
        s, yl = para(P, top, spec["body"], BODY, t["text"], inner, BODY_LH, 0.2); b.append(s)
        y = yl + 8
        if visual:
            vs, vh = visual(t, P, y + 22, inner, 0.3); b.append(vs)
            y += 22 + vh
    s, y = stat_strip(t, P, y + 24, inner, spec["stats"], 0.45); b.append(s)
    if spec.get("note"):
        s, y = callout(t, P, y + 14, inner, spec["note"], 0.6); b.append(s)
    if spec.get("tags"):
        s, y = chips(t, P, y + 20, spec["tags"], 0.7, inner); b.append(s)
    H = y + (24 if mobile else 36)
    return svg(W, H, card(t, W, H) + "".join(b), label, defs=defs)


# ---------------------------------------------------------------- visuals (each takes a width)
def ride_panel(t, px, py, pw, delay):
    """Average ride length, from the project's Findings: members 8 min, casual 15 min."""
    ph = 226
    b = [None, txt(px + 20, py + 34, "Average ride length", 14, t["text"], 600, delay + 0.05)]
    s, sub_end = para(px + 20, py + 54, "Members commute; casual riders linger.", 12.5, t["sub"], pw - 40, 16, delay + 0.08)
    b.append(s)
    extra = sub_end - (py + 54)  # 0 when the subtitle fits on one line
    ph += extra
    b[0] = f'<rect x="{px}" y="{py}" width="{pw}" height="{ph}" rx="16" fill="{t["chip"]}"{anim("a", delay)}/>'
    oy = py + extra
    scale = (pw - 40 - 64) / 15
    for i, (who, mins, col) in enumerate((("Member", 8, t["member"]), ("Casual", 15, t["casual"]))):
        ly = oy + 90 + i * 50
        b.append(txt(px + 20, ly, who, 13, t["sub"], 500, delay + 0.15))
        b.append(f'<rect x="{px+20}" y="{ly+8}" width="{mins*scale:.0f}" height="22" rx="6" fill="{col}"{anim("gx", delay + 0.3 + i*0.15)}/>')
        b.append(txt(px + 28 + mins * scale, ly + 25, f"{mins} min", 14, t["text"], 700, delay + 0.9 + i * 0.15))
    b.append(f'<line x1="{px+20}" x2="{px+pw-20}" y1="{oy+180}" y2="{oy+180}" stroke="{t["line"]}"/>')
    b.append(txt(px + 20, oy + 206, "Busiest station", 13, t["sub"], 500, delay + 0.3))
    b.append(txt(px + pw - 20, oy + 206, "Grove St PATH", 14, t["text"], 700, delay + 0.3, "end"))
    return "".join(b), ph


def schema_visual(facts, left, right):
    def draw(t, x, y, w, delay):
        h = 168
        out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{t["chip"]}"{anim("a", delay)}/>']
        cx, cy = x + w / 2, y + h / 2
        p, ph, fs = 14, 24, 10
        dw = max(len(n) for n in left + right) * fs * MONO_EM + 14
        fw = max(len(n) for n in facts) * fs * MONO_EM + 18
        if 2 * dw + fw + 2 * p + 16 > w:  # too wide: shrink the type to fit
            k = (w - 2 * p - 16) / (2 * dw + fw)
            dw, fw, fs = dw * k, fw * k, round(fs * k, 1)
        fy0 = cy - (len(facts) * ph + (len(facts) - 1) * 10) / 2

        def col(names, side):
            n, span = len(names), h - 2 * p - ph
            return [((x + p) if side == "l" else (x + w - p - dw),
                     y + p + (span * i / (n - 1) if n > 1 else span / 2), nm) for i, nm in enumerate(names)]
        dims = col(left, "l") + col(right, "r")
        for i, (xx, yy, nm) in enumerate(dims):
            left_side = xx < cx
            sx = xx + dw if left_side else xx
            tx = cx - fw / 2 if left_side else cx + fw / 2
            ln = abs(tx - sx) + abs(cy - (yy + ph / 2)) * 1.1
            out.append(f'<path d="M{sx:.1f} {yy+ph/2:.1f} C{(sx+tx)/2:.1f} {yy+ph/2:.1f} {(sx+tx)/2:.1f} {cy:.1f} {tx:.1f} {cy:.1f}" '
                       f'fill="none" stroke="{t["line"]}" stroke-width="1.5" {draw_attrs(ln, delay + 0.4 + i*0.06, 0.8)}/>')
        for i, (xx, yy, nm) in enumerate(dims):
            out.append(f'<g{anim("a", delay + 0.2 + i*0.06)}><rect x="{xx:.1f}" y="{yy:.1f}" width="{dw:.1f}" height="{ph}" rx="7" '
                       f'fill="{t["card"]}" stroke="{t["line"]}"/><text x="{xx+dw/2:.1f}" y="{yy+ph/2:.1f}" dominant-baseline="central" '
                       f'font-size="{fs}" class="m" fill="{t["sub"]}" text-anchor="middle">{nm}</text></g>')
        for i, nm in enumerate(facts):
            yy = fy0 + i * (ph + 10)
            out.append(f'<g{anim("a", delay + 0.1 + i*0.08)}><rect x="{cx-fw/2:.1f}" y="{yy:.1f}" width="{fw:.1f}" height="{ph}" rx="7" '
                       f'fill="url(#sg)"/><text x="{cx:.1f}" y="{yy+ph/2:.1f}" dominant-baseline="central" font-size="{fs}" class="m" '
                       f'font-weight="600" fill="#ffffff" text-anchor="middle">{nm}</text></g>')
        return "".join(out), h
    return draw


def notification(t, x, y, w, app, head, body, delay):
    return (f'<g{anim("a", delay)}><rect x="{x}" y="{y}" width="{w}" height="68" rx="16" fill="{t["chip"]}" stroke="{t["line"]}"/>'
            f'<rect x="{x+14}" y="{y+16}" width="36" height="36" rx="9" fill="url(#vg)"/>'
            f'<path d="M{x+28} {y+41} V{y+25} L{x+38} {y+23} V{y+39}" fill="none" stroke="#fff" stroke-width="2" stroke-linejoin="round"/>'
            f'<circle cx="{x+25.5}" cy="{y+41}" r="2.8" fill="#fff"/><circle cx="{x+35.5}" cy="{y+39}" r="2.8" fill="#fff"/>'
            f'<text x="{x+62}" y="{y+29}" font-size="13" font-weight="600" fill="{t["text"]}">{escape(head)}</text>'
            f'<text x="{x+w-14}" y="{y+29}" font-size="11" fill="{t["sub"]}" text-anchor="end">{app} · now</text>'
            f'<text x="{x+62}" y="{y+49}" font-size="12" fill="{t["sub"]}">{escape(body)}</text></g>')


CHECK_TIMES = ["00:17", "06:23", "12:11", "18:07"]  # the tracker's cron, in IST


def email_alert(t, x, y, w, delay):
    """The email a release triggers, above the four daily check times."""
    out = [notification(t, x, y, w, "Gmail", "New release", "Out now on Apple Music", delay)]
    py, ph = y + 80, 84
    out.append(f'<rect x="{x}" y="{py}" width="{w}" height="{ph}" rx="16" fill="{t["chip"]}"{anim("a", delay + 0.2)}/>')
    out.append(txt(x + 16, py + 26, "Checks daily, IST", 12.5, t["sub"], 500, delay + 0.25))
    gap = 8
    pw = (w - 32 - gap * (len(CHECK_TIMES) - 1)) / len(CHECK_TIMES)
    for i, hhmm in enumerate(CHECK_TIMES):
        px = x + 16 + i * (pw + gap)
        out.append(f'<g{anim("a", delay + 0.3 + i * 0.06)}><rect x="{px:.1f}" y="{py+40}" width="{pw:.1f}" height="28" rx="6" '
                   f'fill="{t["card"]}" stroke="{t["line"]}"/><text x="{px + pw/2:.1f}" y="{py+54}" font-size="12.5" '
                   f'font-weight="600" class="m" fill="{t["text"]}" text-anchor="middle" dominant-baseline="central">{hhmm}</text></g>')
    return "".join(out), 80 + ph


# ---------------------------------------------------------------- the cards
def experience(t, mobile):
    spec = dict(
        eyebrow="Experience", date="Oct 2024 – May 2025", title="Data Analyst",
        subtitle="Rebecca Everlene Trust Company (Nonprofit)\u00a0· Chicago, USA (Remote)",
        body=("Built structured Google Sheets profiles for ~2,000 grant-making foundations tracked as prospective "
              "funders, extracting data from IRS 990 filings and foundation websites. Ran a missing-data gap "
              "analysis across the full foundation dataset."),
        stats=[("~8,000", "records audited"), ("~6,300", "foundations segmented"), ("~80%", "of assigned packages ready early")],
        tags=["Data extraction", "Data quality", "Gap analysis", "Segmentation"])
    return content_card(t, mobile, spec,
                        "Experience: Data Analyst at Rebecca Everlene Trust Company, a nonprofit, Oct 2024 to May 2025. "
                        "About 2,000 foundation profiles built, about 8,000 records audited, about 6,300 foundations "
                        "segmented into a 12-month grant pipeline, and grant packages for about 80% of assigned "
                        "foundations submission-ready before the project deadline.")


def citibike(t, mobile):
    spec = dict(
        eyebrow="Featured project", date="Jun – Jul 2026", title="Jersey City Last-Mile Mobility",
        subtitle="A CitiBike demand and rebalancing analysis",
        body=("Which stations run out of bikes, and when? Cleaned 95,350 trips in pandas, modeled station flow "
              "and imbalance in PostgreSQL, mapped all 108 stations in Tableau, and recommended two rebalancing "
              "routes, one each for Jersey City and Hoboken."),
        visual=ride_panel,
        stats=[("94,689", "trips after cleaning"), ("10", "priority stations"), ("17.8%", "peak daily imbalance")],
        note=("The station flow, imbalance, and coordinate views are defined once in PostgreSQL and shared by "
              "the SQL analysis and the Tableau map export."),
        tags=["PostgreSQL", "Python (pandas)", "Tableau"])
    return content_card(t, mobile, spec,
                        "Featured project: Jersey City Last-Mile Mobility, a CitiBike analysis. 94,689 trips after cleaning, "
                        "10 priority stations, 17.8% peak daily imbalance. Members average 8 minute rides, casual "
                        "riders 15. Busiest station: Grove St PATH.")


PROJECTS = {
    "imdb": dict(
        eyebrow="Project", date="Dec 2023 – Apr 2024", title="IMDB Movie Data Analysis",
        subtitle="A 12-table dimensional warehouse for movie analytics",
        body=("Loaded ~1M records from 17 heterogeneous sources (SQL tables, JSON and TSV files) with Talend "
              "into a dimensional warehouse on Azure SQL, then built Tableau dashboards on ratings, revenue, "
              "genres and release seasons."),
        visual=schema_visual(["fct_ratings", "fct_movierevenue"],
                             ["dim_movies", "dim_person", "dim_genre"], ["dim_region", "dim_date", "dim_profession"]),
        stats=[("12", "warehouse tables"), ("~8.9M", "warehouse rows"), ("17", "source files")],
        tags=["E/R Studio", "Talend", "Alteryx", "Azure SQL", "Tableau"],
        label=("IMDB Movie Data Analysis: about 1 million source records from 17 sources loaded with Talend into "
               "a 12-table dimensional warehouse of about 8.9 million rows on Azure SQL.")),
    "food": dict(
        eyebrow="Project", date="Oct – Nov 2023", title="California Food Inspections",
        subtitle="A star schema for food safety inspection analytics",
        body=("Modeled Sonoma County food facility inspections as a star schema: profiled in Alteryx, loaded "
              "into Azure SQL with Talend, and visualized in Tableau down to a geographic risk map."),
        visual=schema_visual(["fct_inspection", "fct_insp_violation"], ["dim_business", "dim_date"], ["dim_violation"]),
        stats=[("5", "tables in star schema"), ("2", "fact tables"), ("3", "dimensions")],
        tags=["E/R Studio", "Talend", "Alteryx", "Azure SQL", "Tableau"],
        label=("California Food Inspection Analysis: a 5-table star schema of Sonoma County food facility "
               "inspections, profiled in Alteryx, loaded into Azure SQL with Talend, visualized in Tableau.")),
}


# Gradient mapped to each box rather than the card, so fact tables look the same at both widths.
BOX_GRAD = (f'<linearGradient id="sg" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{BOX_STOPS[0]}"/>'
            f'<stop offset="1" stop-color="{BOX_STOPS[1]}"/></linearGradient>')


def project(t, key, mobile):
    p = PROJECTS[key]
    return content_card(t, mobile, p, p["label"], defs=BOX_GRAD)


def tracker(t, mobile):
    spec = dict(
        eyebrow="Side project", badge=True, title="Apple Music Release Tracker",
        subtitle="Catching the releases Apple's own API hides",
        body=("Apple Music's release alerts kept missing drops, and the culprit turned out to be Apple's own API: "
              "a 200-result cap was quietly hiding the newest releases from prolific artists. This checks four "
              "times a day, catches them anyway, and emails me."),
        visual=email_alert,
        stats=[(str(TRACKER["artists"]), "artists watched"), (f'{TRACKER["caught"]:,}', "releases caught"),
               ("0", "external packages")],
        note="Built entirely by prompting AI: I directed and tested it.",
        tags=["Python", "GitHub Actions", "iTunes API", "Gmail SMTP"])
    return content_card(t, mobile, spec,
                        "Side project, 100% vibe coded: Apple Music Release Tracker, catching the releases Apple's own "
                        f"API hides. Checks four times a day for {TRACKER['artists']} artists and emails new releases; "
                        f"{TRACKER['caught']:,} releases caught so far. No external packages.",
                        defs=VIBE_GRAD)


# ---------------------------------------------------------------- toolkit
# Ordered the way data moves: query it, store it, prepare it, present it.
TOOLS = [("Query & code", ["SQL", "Python", "pandas", "matplotlib", "seaborn"]),
         ("Databases", ["PostgreSQL", "SQL Server", "Azure SQL", "MySQL"]),
         ("Prep & modeling", ["Alteryx", "Talend", "E/R Studio"]),
         ("BI & visualization", ["Tableau", "Power BI", "Google Sheets"])]
TOOLS = [(head, [(name, RIBBON[i]) for name in items]) for i, (head, items) in enumerate(TOOLS)]


def tool_chip(t, x, y, w, name, colr, delay):
    """Pill with a coloured dot and a label, centred together as one line of text.

    dominant-baseline is repeated on each tspan: Safari follows SVG 1.1, where it is not
    inherited, so without this the tspans fall back to the alphabetic baseline and sit high.
    """
    c = 'dominant-baseline="central"'
    return (f'<g{anim("a", delay)}><rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="34" rx="8" fill="{t["chip"]}"/>'
            f'<text x="{x + w/2:.1f}" y="{y+17}" font-size="13.5" font-weight="500" fill="{t["text"]}" '
            f'text-anchor="middle" {c}><tspan fill="{colr}" font-size="15" {c}>●</tspan>'
            f'<tspan dx="7" {c}>{escape(name)}</tspan></text></g>')


def toolkit(t, mobile):
    W, P = (MOBILE_W if mobile else DESKTOP_W), pad(mobile)
    inner = W - 2 * P
    b = [label_row(t, W, P, 50, "Toolkit", "Built with, shipped with")]
    s, y = title(t, P, 92, "From raw data to dashboards", TITLE, inner, 0.1); b.append(s)
    y += 20
    head_w = 0 if mobile else 190  # desktop: group name in its own column
    k = 0
    for i, (head, items) in enumerate(TOOLS):
        y += 22 if i == 0 else 34
        b.append(txt(P, y + (0 if mobile else 26), head, 13, t["sub"], 600, 0.15 + k * 0.03))
        cx0 = P + head_w
        cx, cy = cx0, y + (12 if mobile else 4)
        for name, colr in items:
            w = est(name, 13.5) + 46
            if cx > cx0 and cx + w > P + inner:
                cx, cy = cx0, cy + 42
            b.append(tool_chip(t, cx, cy, w, name, colr, 0.2 + k * 0.04))
            cx += w + 8
            k += 1
        y = cy + 34
    H = y + (24 if mobile else 36)
    return svg(W, H, card(t, W, H) + "".join(b),
               "Toolkit. " + ". ".join(f"{h}: " + ", ".join(n for n, _ in it) for h, it in TOOLS) + ".")


# ---------------------------------------------------------------- education
EDU = [("Sep 2022 – May 2024", "MS, Information Systems", "Northeastern University", "Boston, USA"),
       ("Jul 2016 – May 2020", "B.Tech, Information Technology", "SRM Institute of Science and Technology", "Chennai, India")]


def education(t, mobile):
    W, P = (MOBILE_W if mobile else DESKTOP_W), pad(mobile)
    inner = W - 2 * P
    b = [label_row(t, W, P, 50, "Education")]
    s, y = title(t, P, 92, "Information systems and IT", TITLE, inner, 0.1); b.append(s)
    lx, tx = P + 6, P + 30
    y += 44
    ys = []
    for i, (when, deg, school, place) in enumerate(EDU):
        d = 0.3 + i * 0.25
        ys.append(y - 4)
        b.append(eyebrow(t, tx, y, when, d))
        s, yy = para(tx, y + 30, deg, 20, t["text"], W - tx - P, 24, d + 0.05, 700); b.append(s)
        s, yy = para(tx, yy + 25, school, SUB, t["text"], W - tx - P, 21, d + 0.1, 500); b.append(s)
        b.append(txt(tx, yy + 22, place, 13, t["sub"], 400, d + 0.15))
        y = yy + 22 + 44
    H = y - 44 + (24 if mobile else 36)
    ln = ys[-1] - ys[0]
    b.insert(1, f'<line x1="{lx}" x2="{lx}" y1="{ys[0]}" y2="{ys[-1]}" stroke="url(#vline)" stroke-width="2" {draw_attrs(ln, 0.2)}/>')
    for i, yy in enumerate(ys):
        b.append(f'<circle cx="{lx}" cy="{yy}" r="6" fill="{t["grad"][i*2]}" stroke="{t["card"]}" stroke-width="3"{anim("f", 0.3 + i*0.25)}/>')
    defs = (f'<linearGradient id="vline" gradientUnits="userSpaceOnUse" x1="0" y1="{ys[0]}" x2="0" y2="{ys[-1]}">'
            f'<stop offset="0" stop-color="{t["grad"][0]}"/><stop offset="1" stop-color="{t["grad"][2]}"/></linearGradient>')
    return svg(W, H, card(t, W, H) + "".join(b),
               "Education: MS Information Systems, Northeastern University, 2022 to 2024. "
               "B.Tech Information Technology, SRM Institute of Science and Technology, 2016 to 2020.",
               defs=defs)


# ---------------------------------------------------------------- README
CARDS = {"header": header, "about": terminal, "experience": experience, "citibike": citibike,
         "imdb": lambda t, m: project(t, "imdb", m), "food": lambda t, m: project(t, "food", m),
         "tracker": tracker, "toolkit": toolkit, "education": education}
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
    "imdb": PROJECTS["imdb"]["label"], "food": PROJECTS["food"]["label"],
    "tracker": "Side project, 100% vibe coded: Apple Music Release Tracker, catching the releases Apple's own API "
               f"hides. Checks four times a day for {TRACKER['artists']} artists and emails new releases.",
    "toolkit": "Toolkit: " + ", ".join(n for _, it in TOOLS for n, _ in it) + ".",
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
    for theme, t in THEMES.items():
        for name, fn in CARDS.items():
            (OUT / f"{name}-{theme}.svg").write_text(fn(t, False))
            (OUT / "m" / f"{name}-{theme}.svg").write_text(fn(t, True))
        for slug, (label, primary) in BUTTONS.items():
            (OUT / f"btn-{slug}-{theme}.svg").write_text(button(t, label, primary))
    (ROOT / "README.md").write_text(readme())
    print("wrote", len(list(OUT.rglob("*.svg"))), "SVGs and README.md")


if __name__ == "__main__":
    main()
