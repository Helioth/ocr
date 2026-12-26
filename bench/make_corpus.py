#!/usr/bin/env python3
"""Render the synthetic documents at 300 DPI, degrade them, pack image-only PDFs.

Run with the PaddleOCR venv Python (Pillow + OpenCV + numpy), from the bench folder:
    ~/paddleocr/.venv/bin/python bench/make_corpus.py [--out bench/corpus]

Written for the audit of OCR 1.0.6 (documents A, B, C, levels propre to fort);
OCR 1.1.0 added document D (letter: address block, table without rules, running
header “n/m”) and the level “tourne” (document A scanned sideways, 90° and
270°, with a 4° skew); OCR 1.1.1 added documents K (ragged right text, narrow
side column, photocopy), L (typewriter font, hanging numbered list) and M
(footnotes, a year alone at the top, figures at the bottom of a page), at the
levels propre, moyen and fort.  OCR 1.1.2 added documents N (annual report in EB
Garamond: old-style figures, automatic hyphenation of justified text, a list
whose lines hang under its labels) and O (newsletter: narrow ragged column on
the right, a list whose dashes the scan loses), and the levels “extreme”
(150 DPI, faded ink, 1 500 specks, JPEG 30) and “transparence” (show-through
of the back side, JPEG 40).  The PDFs of A, B, C at the four original levels are
made of page images byte-identical to the audit's
(only the PDF dates differ).

Outputs (in --out):
    clean/<doc>_p<N>.png          300 DPI renders (ground-truth images)
    truth/<doc>.json              {"pages": [[unit, ...], ...], "footers": [[line, ...], ...]}
    img/<doc>_<level>_p<N>.<ext>  degraded scans (JPEG or 1-bit PNG, real scan DPI in the header)
    pdf/<doc>_<level>.pdf         image-only PDFs (img2pdf: images embedded unchanged)
A "unit" is one logical line of the ideal output: heading, paragraph, list item,
table row (cells separated by one space), meta line.  Footers and page numbers
are NOT in the units (the tool is supposed to remove them).
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corpus_content  # noqa: E402
import corpus_content_en  # noqa: E402

DOCUMENTS = {"fr": corpus_content.DOCUMENTS, "en": corpus_content_en.DOCUMENTS}
HYPHENATION = {"fr": "hyph_fr_CH.dic", "en": "hyph_en_US.dic"}

DPI = 300
W, H = 2480, 3508
MARGIN_L, MARGIN_R, MARGIN_T, MARGIN_B = 280, 280, 300, 380
FONTS = {
    "carlito": ("/usr/share/fonts/truetype/crosextra/Carlito-Regular.ttf",
                "/usr/share/fonts/truetype/crosextra/Carlito-Bold.ttf"),
    "liberation_serif": ("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
                         "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"),
    "liberation_sans": ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
                        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
    "dejavu_sans": ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    # OCR 1.1.1
    "lato": ("/usr/share/fonts/truetype/lato/Lato-Regular.ttf", "/usr/share/fonts/truetype/lato/Lato-Bold.ttf"),
    "nimbus_mono": ("/usr/share/fonts/opentype/urw-base35/NimbusMonoPS-Regular.otf",
                    "/usr/share/fonts/opentype/urw-base35/NimbusMonoPS-Bold.otf"),
    "garamond": ("/usr/share/fonts/truetype/ebgaramond/EBGaramond12-Regular.ttf",
                 "/usr/share/fonts/truetype/ebgaramond/EBGaramond12-Bold.ttf"),
    "bookman": ("/usr/share/fonts/opentype/urw-base35/URWBookman-Light.otf",
                "/usr/share/fonts/opentype/urw-base35/URWBookman-Demi.otf"),
}
NBSP = "\u00a0"
INK = 25


def px(pt):
    return pt * DPI / 72.0


def french_nbsp(text):
    for a, b in ((" ;", NBSP + ";"), (" :", NBSP + ":"), (" %", NBSP + "%"), (" »", NBSP + "»"),
                 ("« ", "«" + NBSP), (" ?", NBSP + "?"), (" !", NBSP + "!"), (" h ", NBSP + "h" + NBSP)):
        text = text.replace(a, b)
    return text


def reference_text(text):
    return text.replace("=", "").replace(NBSP, " ")


class Fonts:
    def __init__(self, family, size_pt):
        regular, bold = FONTS[family]
        self.cache = {}
        self.paths = {"r": regular, "b": bold}
        self.size_pt = size_pt

    def get(self, weight="r", scale=1.0):
        key = (weight, round(scale, 3))
        if key not in self.cache:
            self.cache[key] = ImageFont.truetype(self.paths[weight], int(round(px(self.size_pt * scale))))
        return self.cache[key]


def measure(font, text):
    return font.getlength(text.replace(NBSP, " "))


_PATTERNS = None
language = "fr"  # of the documents being drawn (main)


def liang_points(word, left=2, right=3):
    """Hyphenation points of ``word`` (Liang patterns of HYPHENATION):
    indices where it may be cut, at least ``left`` letters from its start and
    ``right`` from its end.  Words with digits, capitals inside or a hyphen
    are not cut."""
    global _PATTERNS
    if _PATTERNS is None:
        _PATTERNS = {}
        lines = Path("/usr/share/hyphen", HYPHENATION[language]).read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines[lines.index("NEXTLEVEL") + 1:] if "NEXTLEVEL" in lines else lines[1:]:
            line = line.strip()
            if not line or line.startswith("%") or "-" in line or line.isupper():
                continue
            letters = "".join(c for c in line if not c.isdigit())
            values, pending = [], 0
            for c in line:
                if c.isdigit():
                    pending = int(c)
                else:
                    values.append(pending)
                    pending = 0
            values.append(pending)
            _PATTERNS[letters] = values
    core = word.rstrip(".,;:!?)»")
    if len(core) < left + right or not core.isalpha() or any(c.isupper() for c in core[1:]):
        return []
    work = "." + core.lower() + "."
    points = [0] * (len(work) + 1)
    for i in range(len(work)):
        for j in range(i + 1, len(work) + 1):
            values = _PATTERNS.get(work[i:j])
            if values:
                for k, v in enumerate(values):
                    points[i + k] = max(points[i + k], v)
    return [k for k in range(left, len(core) - right + 1) if points[k + 1] % 2]


def wrap(text, font, width, hyphenate):
    """Greedy line breaking; returns list of (words, hyphen_added).  With
    ``hyphenate`` == "auto", words are cut at their Liang points; otherwise
    at the “=” marks of the text and at their own hyphens."""
    words = french_nbsp(text).split(" ")
    space = measure(font, " ")
    lines, current, current_w = [], [], 0.0
    queue = list(words)
    while queue:
        word = queue.pop(0)
        shown = word.replace("=", "")
        w = measure(font, shown)
        need = w if not current else current_w + space + w
        if need <= width:
            current.append(shown)
            current_w = need
            continue
        # try to hyphenate
        split_done = False
        if hyphenate and current is not None:
            points = [i for i, c in enumerate(word) if c == "="]
            if hyphenate == "auto" and not points:
                points = liang_points(word)
            points += [i + 1 for i, c in enumerate(word) if c == "-" and 0 < i < len(word) - 1]
            for p in sorted(set(points), reverse=True):
                head = word[:p].replace("=", "")
                tail = word[p:].lstrip("=")
                head_shown = head if head.endswith("-") else head + "-"
                hw = measure(font, head_shown)
                need = hw if not current else current_w + space + hw
                if need <= width and len(head.replace("-", "")) >= 2 and len(tail.replace("=", "")) >= 2:
                    current.append(head_shown)
                    lines.append(current)
                    current, current_w = [], 0.0
                    queue.insert(0, tail)
                    split_done = True
                    break
        if split_done:
            continue
        if current:
            lines.append(current)
        current, current_w = [shown], w
    if current:
        lines.append(current)
    return lines


class Page:
    def __init__(self):
        self.image = Image.new("L", (W, H), 255)
        self.draw = ImageDraw.Draw(self.image)
        self.units = []
        self.notes = []


def draw_line(draw, words, font, x, y, width, justify):
    if not words:
        return
    if justify and len(words) > 1:
        total = sum(measure(font, w) for w in words)
        gap = (width - total) / (len(words) - 1)
        cx = x
        for w in words:
            draw.text((cx, y), w.replace(NBSP, " "), font=font, fill=INK)
            cx += measure(font, w) + gap
    else:
        draw.text((x, y), " ".join(words).replace(NBSP, " "), font=font, fill=INK)


class Layout:
    def __init__(self, doc):
        self.doc = doc
        self.fonts = Fonts(doc["font"], doc["size_pt"])
        self.size = px(doc["size_pt"])
        self.line_h = self.size * doc["line"]
        self.pages = [Page()]
        self.y = MARGIN_T
        self.width = W - MARGIN_L - MARGIN_R
        self.last_kind = None
        self.justify = doc.get("justify", True)
        self.margin_b = doc.get("margin_b", MARGIN_B)

    @property
    def page(self):
        return self.pages[-1]

    def new_page(self):
        self.pages.append(Page())
        self.y = MARGIN_T
        self.last_kind = None

    def ensure(self, height):
        if self.y + height > H - self.margin_b:
            self.new_page()

    def paragraph(self, text, font, x, width, justify=True, line_h=None, unit_prefix=None,
                  hyphenate=None, draw_on=None, y=None):
        """Lay out a paragraph; returns lines as (words, x, y) without drawing if draw_on is None."""
        hyph = self.doc["hyphenate"] if hyphenate is None else hyphenate
        lines = wrap(text, font, width, hyph)
        line_h = line_h or self.line_h
        return lines, line_h

    def text_block(self, text, weight="r", scale=1.0, justify=True, indent=0, before=0.0, after=0.0,
                   label=None, label_indent=None, align="left"):
        font = self.fonts.get(weight, scale)
        line_h = self.line_h * scale
        x = MARGIN_L + indent
        width = self.width - indent
        lines = wrap(text, font, width, self.doc["hyphenate"] if weight == "r" else False)
        if self.y > MARGIN_T:
            self.y += before
        self.ensure(line_h * min(2, len(lines)))
        for k, words in enumerate(lines):
            self.ensure(line_h)
            if k == 0 and label is not None:
                self.page.draw.text((MARGIN_L + label_indent, self.y), label, font=font, fill=INK)
            if align == "right":
                lw = measure(font, " ".join(words))
                self.page.draw.text((MARGIN_L + self.width - lw, self.y), " ".join(words).replace(NBSP, " "),
                                    font=font, fill=INK)
            elif align == "center":
                lw = measure(font, " ".join(words))
                self.page.draw.text((MARGIN_L + (self.width - lw) / 2, self.y),
                                    " ".join(words).replace(NBSP, " "), font=font, fill=INK)
            else:
                draw_line(self.page.draw, words, font, x, self.y, width, justify and k < len(lines) - 1)
            self.y += line_h
        self.y += after
        unit = reference_text(text)
        if label is not None:
            unit = f"{label} {unit}"
        self.page.units.append(unit)

    def table(self, rows, fracs, options=None):
        grid = (options or {}).get("grid", True)
        font_r, font_b = self.fonts.get("r", 0.95), self.fonts.get("b", 0.95)
        pad = 18
        widths = [self.width * f for f in fracs]
        row_h = self.line_h * 0.95 + 2 * pad
        self.y += px(4)
        if (options or {}).get("bottom"):
            # the table ends at the bottom margin (its last rows in the footer band)
            self.y = max(self.y, H - self.margin_b - row_h * len(rows) - 1)
        self.ensure(row_h * len(rows))
        top = self.y
        for r, row in enumerate(rows):
            font = font_b if r == 0 else font_r
            x = MARGIN_L
            for c, cell in enumerate(row):
                tw = measure(font, cell)
                if c > 0 and r > 0:
                    tx = x + widths[c] - pad - tw  # numbers right-aligned
                else:
                    tx = x + pad
                self.page.draw.text((tx, self.y + pad), cell, font=font, fill=INK)
                x += widths[c]
            self.page.units.append(" ".join(row))
            self.y += row_h
        if not grid:
            self.y += px(self.doc["after_pt"]) + px(4)
            return
        # grid
        d = self.page.draw
        x = MARGIN_L
        xs = [x]
        for wdt in widths:
            x += wdt
            xs.append(x)
        for k in range(len(rows) + 1):
            yy = top + k * row_h
            d.line([(MARGIN_L, yy), (MARGIN_L + self.width, yy)], fill=INK, width=4 if k in (0, 1) else 2)
        for xx in xs:
            d.line([(xx, top), (xx, top + len(rows) * row_h)], fill=INK, width=2)
        self.y += px(self.doc["after_pt"]) + px(4)

    def columns(self, blocks):
        gutter = 80
        col_w = (self.width - gutter) / 2
        items = []  # (kind, font, lines, line_h, before, after, unit)
        for block in blocks:
            if block[0] == "h2":
                font = self.fonts.get("b", 1.0)
                lines = wrap(block[1], font, col_w, False)
                items.append(("h2", font, lines, self.line_h, px(6), px(2), reference_text(block[1])))
            else:
                font = self.fonts.get("r", 1.0)
                lines = wrap(block[1], font, col_w, self.doc["hyphenate"])
                items.append(("p", font, lines, self.line_h, 0, px(self.doc["after_pt"]), reference_text(block[1])))
        # flatten into line records to balance the two columns
        records = []
        for idx, (kind, font, lines, lh, before, after, unit) in enumerate(items):
            for k, words in enumerate(lines):
                records.append({"idx": idx, "kind": kind, "font": font, "words": words, "lh": lh,
                                "before": before if k == 0 else 0, "after": after if k == len(lines) - 1 else 0,
                                "last": k == len(lines) - 1})
        total = sum(r["lh"] + r["before"] + r["after"] for r in records)
        half, acc, split = total / 2, 0.0, len(records)
        for i, r in enumerate(records):
            acc += r["lh"] + r["before"] + r["after"]
            if acc >= half and r["last"]:
                split = i + 1
                break
        top = self.y + px(4)
        bottom = top
        for col, part in enumerate((records[:split], records[split:])):
            x = MARGIN_L + col * (col_w + gutter)
            y = top
            for r in part:
                if y > top:
                    y += r["before"]
                draw_line(self.page.draw, r["words"], r["font"], x, y, col_w,
                          r["kind"] == "p" and not r["last"])
                y += r["lh"] + r["after"]
            bottom = max(bottom, y)
        for item in items:
            self.page.units.append(item[6])
        self.y = bottom + px(6)

    def side(self, side_blocks, main_blocks, frac, where="left"):
        """A narrow column (frac of the text width) on the left (or on the right),
        beside the main column; the narrow column is always ragged right.  The
        truth reads the left column first."""
        gutter = 70
        side_w = self.width * frac
        top = self.y
        bottom = top
        side = (side_blocks, MARGIN_L, side_w, True)
        main = (main_blocks, MARGIN_L + side_w + gutter, self.width - side_w - gutter, False)
        if where == "right":
            main = (main_blocks, MARGIN_L, self.width - side_w - gutter, False)
            side = (side_blocks, MARGIN_L + self.width - side_w, side_w, True)
        for blocks, x, width, narrow in ((side, main) if where == "left" else (main, side)):
            y = top
            for kind, text in blocks:
                font = self.fonts.get("b" if kind == "h2" else "r", 1.0)
                lines = wrap(text, font, width, False)
                for k, words in enumerate(lines):
                    draw_line(self.page.draw, words, font, x, y, width,
                              self.justify and not narrow and kind == "p" and k < len(lines) - 1)
                    y += self.line_h
                y += px(3) if kind == "h2" else px(self.doc["after_pt"])
                self.page.units.append(reference_text(text))
            bottom = max(bottom, y)
        self.y = bottom + px(6)

    def render(self):
        doc = self.doc
        after = px(doc["after_pt"])
        list_after = px(doc["list_after_pt"])
        blocks = doc["blocks"]
        for i, block in enumerate(blocks):
            kind = block[0]
            nxt = blocks[i + 1][0] if i + 1 < len(blocks) else None
            if kind == "page":
                self.new_page()
            elif kind == "title":
                self.text_block(block[1], "b", 1.55, justify=False, after=px(8))
            elif kind == "subtitle":
                self.text_block(block[1], "b", 1.2, justify=False, after=px(10))
            elif kind == "meta":
                self.text_block(block[1], "r", 1.0, justify=False,
                                after=px(2) if nxt == "meta" else px(14))
            elif kind == "h1":
                self.text_block(block[1], "b", 1.12, justify=False, before=px(10), after=px(5))
            elif kind == "h2":
                self.text_block(block[1], "b", 1.0, justify=False, before=px(6), after=px(3))
            elif kind == "p":
                self.text_block(block[1], "r", 1.0, justify=self.justify, after=after)
            elif kind == "bullet":
                self.text_block(block[1], "r", 1.0, justify=self.justify, indent=95,
                                after=list_after if nxt == "bullet" else after,
                                label=doc["bullet"], label_indent=40)
            elif kind == "item":
                self.text_block(block[2], "r", 1.0, justify=self.justify, indent=110,
                                after=list_after if nxt == "item" else after,
                                label=block[1], label_indent=40)
            elif kind == "hang":
                self.text_block(block[2], "r", 1.0, justify=self.justify, indent=240,
                                after=list_after if nxt == "hang" else after,
                                label=block[1], label_indent=0)
            elif kind == "side":
                self.side(*block[1:])
            elif kind == "note":
                self.page.notes.append(block[1])
            elif kind == "vspace":
                self.y += px(block[1])
            elif kind == "table":
                self.table(block[1], block[2], block[3] if len(block) > 3 else None)
            elif kind == "addr":
                self.text_block(block[1], "r", 1.0, justify=False, indent=int(self.width * 0.55),
                                after=px(14) if nxt != "addr" else 0)
            elif kind == "right":
                self.text_block(block[1], "r", 1.0, justify=False, align="right", after=px(14))
            elif kind == "cols":
                self.columns(block[1])
            elif kind == "sign":
                self.y += px(14)
                self.text_block(block[1], "r", 1.0, justify=False, align="right")
        # footnotes (part of the text) at the bottom of their page, below a short rule
        note_font = self.fonts.get("r", 0.8)
        for page in self.pages:
            ny = H - 330
            if page.notes:
                page.draw.line([(MARGIN_L, ny - 20), (MARGIN_L + 500, ny - 20)], fill=INK, width=2)
            for note in page.notes:
                page.draw.text((MARGIN_L, ny), note, font=note_font, fill=INK)
                ny += px(doc["size_pt"] * 0.8 * 1.25)
                page.units.append(reference_text(note))
        # footers
        total = len(self.pages)
        footers = []
        small = self.fonts.get("r", 0.75)
        fy = doc.get("footer_y", H - 250)
        for n, page in enumerate(self.pages, 1):
            spec = doc["footer"]
            lines = []
            head = doc.get("header", {})
            if "center_from2" in head and n >= 2:
                t = head["center_from2"].format(n=n, total=total)
                page.draw.text(((W - measure(small, t)) / 2, 150), t, font=small, fill=INK)
                lines.append(t)
            if "left" in head:
                page.draw.text((MARGIN_L, 150), head["left"], font=small, fill=INK)
                lines.append(head["left"])
            if "right" in head:
                t = head["right"].format(n=n, total=total)
                page.draw.text((W - MARGIN_R - measure(small, t), 150), t, font=small, fill=INK)
                lines.append(t)
            if "left" in spec:
                page.draw.text((MARGIN_L, fy), spec["left"], font=small, fill=INK)
                lines.append(spec["left"])
            if "right" in spec:
                t = spec["right"].format(n=n, total=total)
                page.draw.text((W - MARGIN_R - measure(small, t), fy), t, font=small, fill=INK)
                lines.append(t)
            if "center_below" in spec:
                t = spec["center_below"].format(n=n, total=total)
                page.draw.text(((W - measure(small, t)) / 2, fy + 75), t, font=small, fill=INK)
                lines.append(t)
            footers.append(lines)
        return self.pages, footers


# ---------------------------------------------------------------------------
# Degradation
# ---------------------------------------------------------------------------

LEVELS = {
    "leger": dict(dpi=300, skew=0.6, blur=0.5, bg=238, contrast=0.92, gradient=0.06, noise=4.0,
                  sp=0.0, bleed=0.0, jpeg=80, binarize=None),
    "moyen": dict(dpi=200, skew=1.5, blur=0.8, bg=226, contrast=0.78, gradient=0.22, noise=8.0,
                  sp=0.0015, bleed=0.12, jpeg=45, binarize=None),
    "fort": dict(dpi=150, skew=2.8, blur=1.0, bg=215, contrast=0.66, gradient=0.33, noise=12.0,
                 sp=0.004, bleed=0.18, jpeg=30, binarize=None),
    # pages fed sideways into the scanner (OCR 1.1.0): “moyen” quality, 4° skew, 90° / 270°
    "tourne": dict(dpi=200, skew=4.0, blur=0.8, bg=226, contrast=0.78, gradient=0.22, noise=8.0,
                   sp=0.0015, bleed=0.12, jpeg=45, binarize=None, rotate_pages={1: 90, 2: 270}),
    # OCR 1.1.2: worse than “fort” (faded ink, specks of a few pixels), and a
    # show-through of the back side through thin paper, JPEG 40
    "extreme": dict(dpi=150, skew=1.5, blur=1.2, bg=222, contrast=0.52, gradient=0.30, noise=14.0,
                    sp=0.004, bleed=0.15, jpeg=30, binarize=None, spots=1500),
    "transparence": dict(dpi=200, skew=1.0, blur=0.8, bg=232, contrast=0.80, gradient=0.20, noise=6.0,
                         sp=0.0, bleed=0.25, jpeg=40, binarize=None),
}
# Levels produced for some documents only (the documents of OCR 1.1.1 have no “léger” level).
LEVEL_DOCS = {"tourne": {"A_directive"},  # and of the English documents (E…): extreme and show-through once each
              "leger": {"A_directive", "B_proces_verbal", "C_note_interne", "D_lettre"},
              "extreme": {"A_directive", "D_lettre", "L_reglement", "N_rapport", "O_journal", "EA_policy"},
              "transparence": {"C_note_interne", "M_rapport", "N_rapport", "EC_letter"}}
# Per-document overrides at the strong level: B and K are binarised photocopies,
# C has its second page scanned upside down.
OVERRIDES = {
    ("B_proces_verbal", "fort"): dict(binarize=0.74, jpeg=None),
    ("C_note_interne", "fort"): dict(rotate_pages={2: 180}),
    ("K_bulletin", "fort"): dict(binarize=0.70, jpeg=None, dpi=200),
    ("EB_minutes", "fort"): dict(binarize=0.74, jpeg=None),
}


def degrade(gray, other, params, rng):
    img = gray.astype(np.float32)
    h, w = img.shape
    # bleed-through of the mirrored other side
    if params["bleed"] and other is not None:
        back = cv2.GaussianBlur(np.fliplr(other).astype(np.float32), (0, 0), 3.0)
        img = np.minimum(img, 255 - params["bleed"] * (255 - back))
    # contrast and paper tone
    bg = params["bg"]
    ink = 255 - img
    img = bg - ink * params["contrast"] * (bg / 255.0)
    # uneven illumination: horizontal + radial gradient
    if params["gradient"]:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        gx = xx / w
        r = np.sqrt(((xx - w * 0.8) / w) ** 2 + ((yy - h * 0.15) / h) ** 2)
        field = 1.0 - params["gradient"] * (0.6 * gx + 0.4 * np.clip(r, 0, 1))
        img = img * field
    # specks of dust or toner, a few pixels wide
    if params.get("spots"):
        for _ in range(params["spots"]):
            cy, cx = int(rng.integers(0, h)), int(rng.integers(0, w))
            r = int(rng.integers(1, 4))
            img[max(0, cy - r):cy + r, max(0, cx - r):cx + r] = np.minimum(
                img[max(0, cy - r):cy + r, max(0, cx - r):cx + r], 40.0)
    # skew (scanner)
    angle = params["skew"] * (1 if rng.random() < 0.5 else -1)
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    img = cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                         borderValue=float(bg))
    # optics
    if params["blur"]:
        img = cv2.GaussianBlur(img, (0, 0), params["blur"])
    # resample to the scan resolution
    dpi = params["dpi"]
    if dpi != DPI:
        img = cv2.resize(img, (int(w * dpi / DPI), int(h * dpi / DPI)), interpolation=cv2.INTER_AREA)
    # sensor noise
    if params["noise"]:
        img = img + rng.normal(0, params["noise"], img.shape)
    img = np.clip(img, 0, 255)
    if params.get("binarize"):
        # photocopier with automatic exposure: threshold relative to the local paper tone
        paper = cv2.GaussianBlur(cv2.dilate(img.astype(np.float32), np.ones((9, 9), np.uint8)), (0, 0), 15)
        img = np.where(img < paper * params["binarize"], 0, 255).astype(np.uint8)
    else:
        img = img.astype(np.uint8)
    if params["sp"]:
        mask = rng.random(img.shape)
        img[mask < params["sp"] / 2] = 0
        img[mask > 1 - params["sp"] / 2] = 255
    return img


def main():
    global language
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent / "corpus"))
    parser.add_argument("--language", choices=sorted(DOCUMENTS), default="fr", help="language of the documents")
    args = parser.parse_args()
    language = args.language
    out = Path(args.out)
    for sub in ("clean", "truth", "img", "pdf"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    for d_index, doc in enumerate(DOCUMENTS[language]):
        pages, footers = Layout(doc).render()
        name = doc["name"]
        truth = {"name": name, "pages": [p.units for p in pages], "footers": footers}
        (out / "truth" / f"{name}.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1),
                                                    encoding="utf-8")
        arrays = []
        for n, page in enumerate(pages, 1):
            page.image.save(out / "clean" / f"{name}_p{n}.png", dpi=(DPI, DPI))
            arrays.append(np.array(page.image))
        # clean PDF (control level)
        subprocess.run(["img2pdf", *[str(out / "clean" / f"{name}_p{n}.png") for n in range(1, len(pages) + 1)],
                        "-o", str(out / "pdf" / f"{name}_propre.pdf")], check=True)
        for l_index, (level, base) in enumerate(LEVELS.items()):
            if level in LEVEL_DOCS and name not in LEVEL_DOCS[level]:
                continue
            params = dict(base)
            params.update(OVERRIDES.get((name, level), {}))
            files = []
            for n, arr in enumerate(arrays, 1):
                rng = np.random.default_rng(1000 * d_index + 100 * l_index + n)
                other = arrays[n % len(arrays)] if len(arrays) > 1 else None
                img = degrade(arr, other, params, rng)
                rot = params.get("rotate_pages", {}).get(n)
                if rot == 180:
                    img = np.ascontiguousarray(img[::-1, ::-1])
                elif rot == 90:
                    img = np.ascontiguousarray(np.rot90(img))
                elif rot == 270:
                    img = np.ascontiguousarray(np.rot90(img, 3))
                pil = Image.fromarray(img)
                if params.get("binarize"):
                    path = out / "img" / f"{name}_{level}_p{n}.png"
                    pil.convert("1").save(path, dpi=(params["dpi"], params["dpi"]))
                else:
                    path = out / "img" / f"{name}_{level}_p{n}.jpg"
                    pil.save(path, quality=params["jpeg"], dpi=(params["dpi"], params["dpi"]))
                files.append(str(path))
            subprocess.run(["img2pdf", *files, "-o", str(out / "pdf" / f"{name}_{level}.pdf")], check=True)
        print(f"{name}: {len(pages)} page(s), {sum(len(p.units) for p in pages)} units")


if __name__ == "__main__":
    main()
