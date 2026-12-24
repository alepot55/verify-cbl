#!/usr/bin/env python3
"""Draw the two figures of the README.

    pip install fonttools brotli
    python .github/readme/draw.py Archivo-Variable.woff2

`amounts` is computed here: 10,000 amounts times 0.22, in whole cents. `pairs` reads the recorded
runs in benchmarks/results. A README cannot load a font, so the text is set as outlines of Archivo
(SIL Open Font License, https://github.com/Omnibus-Type/Archivo). Each figure comes in light and
dark, for a wide and for a narrow column.
"""
import json
import pathlib
import sys

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

HERE = pathlib.Path(__file__).resolve().parent
RESULTS = HERE.parents[1] / "benchmarks/results"
ALONE = json.loads((RESULTS / "benchmark_results.json").read_text())
BOTH = json.loads((RESULTS / "optimized_benchmark_results.json").read_text())
AMOUNT, RATE = 6312, 22  # cents, percent
THEMES = {
    "light": dict(ink="#000000", mute="#59636e", field="#ececec", rest="#949494", out="#00854a", out2="#5fb084"),
    "dark": dict(ink="#f0f6fc", mute="#9198a1", field="#21262d", rest="#6e7681", out="#2ea56a", out2="#1b6040"),
}


class Face:
    def __init__(self, weight):
        self.font = instantiateVariableFont(TTFont(sys.argv[1]), dict(wght=weight, wdth=88))
        self.cmap, self.glyphs = self.font.getBestCmap(), self.font.getGlyphSet()
        self.upm = self.font["head"].unitsPerEm

    def set(self, s, x, y, size, fill, align=0.0):
        """one line of text; align 0 starts at x, 1 ends at it"""
        k = size / self.upm
        x -= align * k * sum(self.glyphs[self.cmap[ord(c)]].width for c in s)
        pen = SVGPathPen(self.glyphs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
        for c in s:
            glyph = self.glyphs[self.cmap[ord(c)]]
            glyph.draw(TransformPen(pen, (k, 0, 0, -k, x, y)))
            x += glyph.width * k
        return f'<path fill="{fill}" d="{pen.getCommands()}"/>'


def box(x, y, w, h):
    return f"M{x:.2f} {y:.2f}h{w:.2f}v{h:.2f}h-{w:.2f}z"


def amounts(c, narrow):
    """one square for each amount from 0.01 to 100.00, green where the two cents differ"""
    cols, rows = 125, 80
    down, up = AMOUNT * RATE // 100, (AMOUNT * RATE + 50) // 100
    w, cell, left, top = (400, 3.2, 0, 150) if narrow else (846, 4.4, 296, 0)
    out = SANS.set(f"{AMOUNT / 100:.2f} x {RATE / 100:.2f} = {AMOUNT * RATE / 10000}", 0, 20 if narrow else 17, 24, c["ink"])
    for i, (label, cents, ink) in enumerate((("COBOL, rounded", up, c["ink"]), ("Java, truncated", down, c["out"]))):
        x, y = (i * 208, 56) if narrow else (0, 136 + i * 142)
        out += SANS.set(label, x, y, 18, c["mute"])
        out += BOLD.set(f"{cents / 100:.2f}", x - 2, y + (56 if narrow else 74), 66 if narrow else 92, ink)
    apart = [(a * RATE) % 100 >= 50 for a in range(1, cols * rows + 1)]
    d, start = "", None
    for i, green in enumerate(apart + [False]):
        if start is not None and (not green or i % cols == 0):
            d += box(left + start % cols * cell, top + start // cols * cell, (i - start) * cell, cell)
            start = None
        if green and start is None:
            start = i
    out += f'<path fill="{c["field"]}" d="{box(left, top, cols * cell, rows * cell)}"/><path fill="{c["out"]}" d="{d}"/>'
    row, col = divmod(AMOUNT - 1, cols)
    x, y, r = left + (col + 0.5) * cell, top + (row + 0.5) * cell, 9
    out += f'<path fill="none" stroke="{c["ink"]}" stroke-width="3.5" d="{box(x - r, y - r, 2 * r, 2 * r)}"/>'
    y = top + rows * cell + 22
    out += SANS.set(f"Green: a cent apart, {sum(apart):,} amounts of {len(apart):,}", left, y, 18, c["ink"])
    return w, y + 7, out


def pairs(c, narrow):
    """the 42 pairs, 14 to a row: what Z3 settled alone, and what it settled before the sampling"""
    seen, total = ALONE["confusion_matrix"], ALONE["total_cases"]
    found, equal = seen["true_positives"], seen["true_negatives"]
    sampled = BOTH["optimized"]["fuzzing_fallback"]
    blocks = (
        ("Z3 alone, 5 seconds a pair", ((found, "out", "shown to differ"), (equal, "out2", "proved equal"), (total - found - equal, "field", "out of time"))),
        ("Z3 for 2 seconds, then random inputs", ((total - sampled, "out", "settled by Z3"), (sampled, "rest", "settled by random inputs"))),
    )
    w, width, gap = (400, 400, 4) if narrow else (846, 403, 4)
    step = (width + gap) / 14
    out, y, low = "", 0, 0
    for b, (title, parts) in enumerate(blocks):
        x, y = (0, low + (34 if b else 0)) if narrow else (b * (width + 40), 0)
        out += BOLD.set(title, x, y + 16, 19 if narrow else 17, c["ink"])
        y, i = y + 30, 0
        for n, fill, _ in parts:
            d = "".join(box(x + (i + j) % 14 * step, y + (i + j) // 14 * step, step - gap, step - gap) for j in range(n))
            out += f'<path fill="{c[fill]}" d="{d}"/>'
            i += n
        y += 3 * step + 14
        for n, fill, label in parts:
            out += f'<path fill="{c[fill]}" d="{box(x, y - 8, 13, 13)}"/>'
            out += SANS.set(f"{n} {label}", x + 21, y + 4, 18 if narrow else 16, c["ink"])
            y += 26 if narrow else 24
        low = max(low, y - 12)
    return w, low, out


if __name__ == "__main__":
    SANS, BOLD = Face(500), Face(600)
    for draw in (amounts, pairs):
        for theme, colours in THEMES.items():
            for size in ("wide", "narrow"):
                w, h, body = draw(colours, size == "narrow")
                (HERE / f"{draw.__name__}-{size}-{theme}.svg").write_text(
                    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h:.0f}" '
                    f'width="{w}" height="{h:.0f}">{body}</svg>\n'
                )
