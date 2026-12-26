"""Page layout analysis of OCR results (standard library only).

PaddleOCR gives, for each page, text lines with their polygon and a
recognition score; ocr_pipeline adds the darkness of the ink of each box.
This module turns them into readable text:

1. **Clean-up of the boxes.**  Characters that cannot belong to a French or
   English document (CJK ideographs produced by the multilingual model on
   specks of a bad scan) are removed, full-width signs become ASCII, and
   boxes that are almost certainly noise (very low score, tiny boxes of one
   or two characters) are dropped.
2. **Skew.**  The angle of the page is the median angle of its long text
   lines, measured on the polygons; every box is rotated back by this angle,
   so that a scan tilted by 2 or 3 degrees is read line by line.
3. **Lines that are not text of the page** (drop_garbled_boxes, needs the
   dictionaries).  A box read with a low score, with few known words, is
   removed when its ink is pale next to the ink of the page (the back of a
   thin sheet seen through the paper, read in mirror), or, without an ink
   measure, when it is plainly no text (letters and digits mixed in most
   of its words, no number the page could hold).  An address, a line in
   German or a list of names stays.  The removed lines are kept, with their
   cause, for the journal.
4. **Running headers and footers.**  Lines in the top or bottom band of the
   page that are a page number (“- 3 -”, “Page 3 sur 8”, “3/8”, or
   “3” when the numbers follow the pages), a classification reference
   (“C2-Standard-C2-02”), a combination of both, or that repeat at the
   same place on most pages are removed.  On a one-page document, a line
   apart at the edge whose last (or first) cell is the page number and
   whose rest looks like a running title (a spaced dash or a year) is
   removed too.  A row of figures, a year alone, footnotes that differ by
   their numbers, or the last line of a form (“Annexes  1”) stay (see
   remove_furniture).
5. **Regions and columns** by recursive XY-cut: the page is cut along the
   widest blank band; a vertical cut is made only between two real text
   columns (side by side, each with long lines), so that a table stays row
   by row and a two-column page is read column after column.
6. **Lines, paragraphs, lists, tables.**  Within a region, boxes are grouped
   into lines; a speck read as a bullet at the start of a line that goes on
   from the line above is removed.  A new block starts after a larger
   vertical gap, before a list marker (•, –, a), 1., …), after a line that
   ended on purpose (the first word of the next line would have fitted),
   when a list whose items hang under their text gives way to a line at
   the margin of its markers, and around table rows (lines made of cells
   separated by wide blank spaces).  Indents are measured from the local
   left margin (the nearest lines), so that a page left slightly askew
   does not seem indented at its bottom.
7. **Joining.**  The lines of a paragraph are joined; a word cut at the end
   of a line (“collabo- / rateurs”) is glued back when the dictionaries
   know the whole word, a real compound keeps its hyphen (“week-end”).

The thresholds are named constants at the top of the module, each with the
unit it is measured in and, where it was set on the bench, the measure
behind it.  The result is a list of blocks per page, rendered as plain text
(tables with tab-separated cells) or Markdown.
"""

import difflib
import math
import inspect
import re
import statistics

from ocr_language import ENGLISH, FRENCH

# ---------------------------------------------------------------------------
# Tunable constants.  Units: “lines” are line heights (of the line
# concerned, or the median of the page), “chars” are character widths of
# the line, shares are of the text width or of the page.  Measured on the
# synthetic bench (bench/README.md) unless stated otherwise.
# ---------------------------------------------------------------------------

# Boxes (analyse_boxes)
MIN_SCORE = 0.30            # boxes below are dropped
SURE_SCORE = 1.0            # score of a box given without one (raw pages built by hand)
LOW_SCORE_SHORT = 0.50      # ... and short boxes (SHORT_BOX_CHARS or fewer) below this
SHORT_BOX_CHARS = 3
SPECK_MAX_CHARS = 2         # a speck read as signs: one or two characters
TINY_HEIGHT = 0.45          # lines: a speck box is lower than this × the median height...
TINY_MAX_SCORE = 0.95       # ... and read below this score (a real “1” or “a” is read at 0.99)
MIN_EXTENT = 1.0            # pixels: floor of a size, so that nothing is divided by zero

# Skew (page_skew)
MAX_SKEW_DEGREES = 15.0     # a larger angle is not a skew (a page turned by 90° is the classifier's)
MIN_SKEW_DEGREES = 0.1      # below, the boxes are used as read (no rotation)
NO_SKEW = 0.0
LONG_LINE_RATIO = 3         # a line longer than this × its height gives the angle
MIN_SKEW_LINES = 3          # fewer long lines: no angle measured

# Lines (group_lines)
SAME_LINE_TOLERANCE = 0.45  # lines: boxes whose centres are closer are on one line...
SAME_LINE_MAX_OVERLAP = 0.5  # ... unless they overlap by more than this share of the narrower one

# Running headers and footers (remove_furniture)
TOP_BAND = 0.10             # running headers: top 10 % of the page
BOTTOM_BAND = 0.12          # running footers: bottom 12 % of the page
MAX_FURNITURE_CHARS = 90    # a longer line is never a page number or a classification reference
EDGE_TOLERANCE = 0.5        # lines: two band lines this close in height are level with each other
RUNNING_SIMILARITY = 0.85   # difflib ratio of two lines, numbers aside, to be the same running line
RUNNING_MIN_CHARS = 4       # shorter band lines (numbers counted as one sign) are not compared
DISTINCT_MIN_CHARS = 6      # a line known by its text alone (no repetition needed) is at least this long
MIN_RUNNING_PAGES = 2       # a running line, or a numbering of bare numbers, is seen on 2 pages at least
MISREAD_NUMBER_MIN_PAGES = 3  # from this many pages, one number misread does not break a running line

# Regions and columns (xy_cut)
COLUMN_MIN_WIDTH = 0.25     # a text column has lines wider than this × text width
NARROW_COLUMN_MIN_WIDTH = 0.10  # ... or, for a side column whose lines run on as sentences, than this
NARROW_COLUMN_MIN_LINES = 3  # such a side column has this many lines at least...
NARROW_COLUMN_RUN_ONS = 2   # ... of which this many continue the sentence of the line above
COLUMN_MIN_GAP = 0.5        # lines: narrowest blank between two columns
COLUMN_MIN_OVERLAP = 0.5    # two columns share this share of the height of the shorter one
COLUMN_CUT_MIN_BOXES = 3    # a part with more boxes may be cut into columns (see _slices_columns)
SAME_CUT_TOLERANCE = 3      # lines: two vertical cuts this close are the same gutter
MAX_CUT_DEPTH = 60          # recursion limit of the XY-cut

# Blocks (split_blocks)
PARAGRAPH_PITCH = 1.30      # line pitch above this × median pitch: new paragraph
GAP_MAX_PITCHES = 2         # ... except a sentence that goes on across a gap under this many pitches
BODY_SIZE = 1.0             # lines: size of body text (a title in a larger font has wider gaps)
PITCH_MAX_LINES = 2.2       # lines: two lines further apart are not consecutive lines of a paragraph
DEFAULT_PITCH = 1.25        # lines: pitch of a page without two consecutive lines
TABLE_GAP = 1.2             # blank space between cells: at least this × line height
TABLE_MIN_ROWS = 2          # a table has two rows at least
FLOATING_INDENT = 0.25      # blocks indented more than this × region width (addresses, dates)
FULL_LINE_SLACK = 2         # chars: a line that ends closer to the right edge is a full line
INDENT_CHARS = 1.5          # chars: a line that starts further right is indented
WORD_ROOM_CHARS = 2         # chars: a word fits at the end of a line with this much room more (space, margin)
CONTINUATION_ROOM = 2.0     # a sentence that goes on is cut only if the next word fitted this many times
LOCAL_MARGIN_LINES = 6      # lines before and after a line that give its left margin

# Headings (_mark_headings)
HEADING_MAX_WORDS = 14      # a longer block is not a heading
HEADING_MAX_LINES = 2
NUMBERED_HEADING_MAX_WORDS = 12  # “1. Objet” longer than this is a list item
LONE_HEADING_MAX_WORDS = 8  # a short line alone before a list, a table or a paragraph
HEADING_SIZE = 1.25         # lines: text this much larger than the median is a heading...
TITLE_SIZE = 1.4            # ... and from this size a level 1 title

# Lost list numbers (lost_number_areas)
NUMBER_AREA_MIN_HEIGHT = 0.8  # lines: less room between two items holds no lost number
NUMBER_AREA_LEFT_CHARS = 3  # chars: the area to read again starts this far left of the numbers...
NUMBER_AREA_RIGHT_CHARS = 5  # ... and ends this far right of them
NUMBER_AREA_MARGIN = 0.2    # lines: margin above and below the area

# French spacing (french_spacing)
FRENCH_SPACING_MIN = 3      # spaced “; : ! ?” that make a French text...
FRENCH_PERCENT_MIN = 2      # ... spaced “%”...
FRENCH_SPACING_RATIO = 2    # ... and as many times more spaced signs than tight ones

# Page reliability
LOW_PAGE_SCORE = 0.85       # mean recognition score below: the page is reported

# Lines that are not text of the page (drop_garbled_boxes)
GARBLED_SCORE = 0.80        # only boxes read below this score are candidates...
GARBLED_KNOWN_SHARE = 0.25  # ... whose words known to the dictionaries make less than this share of the letters
WELL_READ_SCORE = 0.90      # the boxes read from this score give the ink of the text of the page
LIGHT_INK = 0.5             # a box whose ink is lighter than this × that of the page: the back of the sheet
                            # (measured: 0.15 to 0.37 for the back; 0.61 and more for the front, 0.92 but for one box)...
PRINTED_NAME_SHARE = 0.5    # ... unless this share of its words are words with a capital (“Obere Gasse”,
                            # “Sehr geehrte Damen”), or it holds a plausible number and no word mixing letters
                            # and digits: a line printed in grey (a letterhead), not the back seen in mirror
GARBLED_MIN_WORDS = 2       # without ink measure: a box of fewer words stays (a name read with difficulty)
GARBLED_MIXED_SHARE = 0.5   # ... and at least this share of its words mix letters and digits (“29nnoz19q”)

_CJK = re.compile(r"[\u2e80-\u2fff\u3000-\u303f\u3040-\u30ff\u3100-\u31ff\u3400-\u4dbf\u4e00-\u9fff"
                  r"\ua000-\ua4cf\uac00-\ud7af\uf900-\ufaff]")
_FULLWIDTH = re.compile(r"[\uff01-\uff5e]")
_SPACES = re.compile(r"[ \t\u00a0\u2000-\u200b\u202f\u205f\u3000]+")

# List markers at the start of a line: bullets, dashes, “a)”, “(b)”, “1)”, “1.”, “iv)”.
MARKER = re.compile(
    r"^(?:[•·▪◦●■□○‣⁃►▶➢✓✔\-–—*+]"
    r"|\(?[a-zA-Z]\)|\(?\d{1,2}\)|\d{1,2}\.(?!\d)|\(?[ivxIVX]{1,4}\))(?=\s|$)")
_BULLET_GLYPHS = "•·▪◦●■□○‣⁃►▶➢✓✔*+"
# Numbered headings: “1. Objet”, “3.1 Envoi”, “2.4.1 Délais”, “A. Annexe”.
_NUMBERED_HEADING = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2}){0,3}\.?|[A-Z]\.)\s+\S")
# A line of an English address looks like one: “14 Quay Street”.
_STREET_ADDRESS = re.compile(
    r"^\d{1,2}[a-zA-Z]? (?:[^\W\d_][\w'’.-]* ){1,4}(?:Street|St|Road|Rd|Lane|Ln|Avenue|Ave|Close|Drive|Dr|Way|Court|Ct"
    r"|Place|Pl|Square|Sq|Boulevard|Blvd|Terrace|Crescent|Gardens|Grove|Row|Hill|Park|Quay|Highway|Parkway|Walk|Mews)"
    r"\.?(?:,|$)")
_NUMBERED_ITEM = re.compile(r"^\d{1,2}\.(?!\d)")
_KEY_VALUE = re.compile(r"^[^\W\d_][^:]{0,30}\s?:\s")

# Running headers and footers
PAGE_NUMBER = re.compile(
    r"(?:(?:page|p\.|pag\.|seite|s\.)\s*)?[-–—(\[]?\s*\d{1,4}\s*"
    r"(?:(?:/|sur|of|de|von|\|)\s*\d{1,4})?\s*[-–—)\]]?",
    re.IGNORECASE)
# Classification reference: Cn + any textual label + Cn + 02 (“C2-Standard-C2-02”,
# “C1 Confidential C1 02”).  Same pattern as the script V5.
CLASSIFICATION = re.compile(
    r"^\s*C\s*([1-9])[\s\-–—:|]*"
    r"(?=[A-Za-zÀ-ÖØ-öø-ÿ])"
    r"[A-Za-zÀ-ÖØ-öø-ÿ0-9 .,'’()/&_\-–—:|]{1,60}?"
    r"[\s\-–—:|]*C\s*\1[\s\-–—:|]*0?2"
    r"(?:\s+\d{1,3})?\s*$",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Boxes
# ---------------------------------------------------------------------------


class Item:
    """One recognised box, in the de-skewed page frame."""

    __slots__ = ("text", "score", "x1", "y1", "x2", "y2", "ink")

    def __init__(self, text, score, x1, y1, x2, y2, ink=None):
        self.text, self.score = text, score
        self.x1, self.y1, self.x2, self.y2 = x1, y1, x2, y2
        self.ink = ink  # darkness of the ink of the box (ocr_pipeline.box_inks), None if not measured

    @property
    def h(self):
        return max(MIN_EXTENT, self.y2 - self.y1)

    @property
    def w(self):
        return max(MIN_EXTENT, self.x2 - self.x1)

    @property
    def cy(self):
        return (self.y1 + self.y2) / 2

    def __repr__(self):
        return f"Item({self.text!r}, {self.x1:.0f},{self.y1:.0f},{self.x2:.0f},{self.y2:.0f})"


_DOUBLED_DOT = re.compile(r"^(\d{1,3})\.\.(?=\s|$)")
_ADDRESS = re.compile(r"[@/]|\.[a-z]{2,}")


def _drop_speck_dot(match):
    word, space, following = match.groups()
    if not space and following and _ADDRESS.search(following):
        return match.group(0)
    return word + (space or (" " if following else ""))


def clean_box_text(text, language=FRENCH):
    """Text of a box without impossible characters and with single spaces.

    Full-width signs become ASCII; “一” (CJK “one”, the shape of a dash)
    becomes “–”; other CJK characters are removed: the recogniser is
    multilingual and reads specks of a bad scan as ideographs.  A list
    number read with a speck as a second dot (“7..”) gets one dot, and a
    speck read as a full stop just after an article or a preposition
    (“de.M.”, “la. liste”: ``speck_after_word`` of the language) is
    removed.
    """
    text = _FULLWIDTH.sub(lambda m: chr(ord(m.group()) - 0xFEE0), str(text))
    text = text.replace("一", "–").replace("\u3000", " ")
    text = _CJK.sub("", text)
    text = _DOUBLED_DOT.sub(r"\1.", text.strip())
    text = language.speck_after_word.sub(_drop_speck_dot, text)
    return _SPACES.sub(" ", text).strip()


def _weighted_median(pairs):
    pairs = sorted(pairs)
    total = sum(w for _, w in pairs)
    acc = 0
    for value, weight in pairs:
        acc += weight
        if acc >= total / 2:
            return value
    return NO_SKEW


def page_skew(polys):
    """Skew of the page in degrees (positive: lines go down to the right).

    Weighted median of the angle of the long text lines (length at least 3
    times the height), measured on the top and bottom edges of their
    polygons; 0 when fewer than 3 long lines.
    """
    pairs = []
    for poly in polys or ():
        if len(poly) != 4:
            continue
        (x0, y0), (x1, y1), (x2, y2), (x3, y3) = poly
        dx, dy = ((x1 - x0) + (x2 - x3)) / 2, ((y1 - y0) + (y2 - y3)) / 2
        length = math.hypot(dx, dy)
        height = (math.hypot(x3 - x0, y3 - y0) + math.hypot(x2 - x1, y2 - y1)) / 2
        if dx > 0 and length > LONG_LINE_RATIO * max(MIN_EXTENT, height):
            pairs.append((math.degrees(math.atan2(dy, dx)), length))
    if len(pairs) < MIN_SKEW_LINES:
        return NO_SKEW
    angle = _weighted_median(pairs)
    return angle if abs(angle) <= MAX_SKEW_DEGREES else NO_SKEW


def _rotate(points, angle, centre):
    """Points rotated by -angle (degrees) around centre: de-skewed frame."""
    theta = math.radians(angle)
    c, s = math.cos(theta), math.sin(theta)
    cx, cy = centre
    return [(cx + (x - cx) * c + (y - cy) * s, cy - (x - cx) * s + (y - cy) * c) for x, y in points]


class PageAnalysis:
    """Boxes of one page after clean-up and de-skewing."""

    def __init__(self, items, width, height, skew, dropped, mean_score, angle):
        self.items = items
        self.width, self.height = width, height
        self.skew = skew
        self.dropped = dropped          # boxes removed as noise
        self.mean_score = mean_score    # mean recognition score, weighted by length
        self.angle = angle              # page orientation found by PaddleOCR (0, 90, 180, 270)
        self.rejected_angle = None      # orientation found but not kept (ocr_pipeline.read_page)
        self.furniture = []             # lines removed as running headers / footers
        self.furniture_lines = []       # the same, as (text, "number" or "running")
        self.blocks = []
        self.word_fixes = []            # (wrong, right): misread words corrected (ocr_core.repair_words)
        self.speck_dots = 0             # full stops read on specks, removed (ocr_core.drop_speck_dots)
        self.number_fixes = []          # (wrong, right): letters read for digits (ocr_core.repair_numbers)
        self.garbled = []               # (text, cause): boxes dropped as not text of the page (drop_garbled_boxes)

    @property
    def characters(self):
        return sum(len(i.text) for i in self.items)


def analyse_boxes(raw, language=FRENCH):
    """``PageAnalysis`` of one raw page (see ``ocr_pipeline.raw_result``).

    ``raw``: ``texts``, ``scores``, ``boxes`` ([x1, y1, x2, y2]) and, when
    available, ``polys`` (4 points each), ``width``, ``height``, ``angle``.
    """
    texts = list(raw.get("texts") or [])
    scores = list(raw.get("scores") or [SURE_SCORE] * len(texts))
    boxes = list(raw.get("boxes") or [])
    polys = raw.get("polys") or None
    if polys is not None and len(polys) != len(texts):
        polys = None
    inks = raw.get("ink") or []
    if len(inks) != len(texts):
        inks = [None] * len(texts)
    width, height = float(raw.get("width") or 0), float(raw.get("height") or 0)
    skew = page_skew(polys) if polys else NO_SKEW
    if not width or not height:
        xs = [p[2] for p in boxes] + [p[0] for p in boxes]
        ys = [p[3] for p in boxes] + [p[1] for p in boxes]
        width, height = (max(xs) if xs else MIN_EXTENT), (max(ys) if ys else MIN_EXTENT)
    centre = (width / 2, height / 2)

    candidates = []
    for k, text in enumerate(texts):
        if polys:
            points = [(float(x), float(y)) for x, y in polys[k]]
        else:
            x1, y1, x2, y2 = (float(v) for v in boxes[k])
            points = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        if abs(skew) >= MIN_SKEW_DEGREES:
            points = _rotate(points, skew, centre)
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        candidates.append((str(text), float(scores[k]), min(xs), min(ys), max(xs), max(ys), inks[k]))

    heights = [c[5] - c[3] for c in candidates if clean_box_text(c[0], language)]
    median_height = statistics.median(heights) if heights else MIN_EXTENT
    items, dropped = [], 0
    weighted = total = 0
    for text, score, x1, y1, x2, y2, ink in candidates:
        cleaned = clean_box_text(text, language)
        if text.strip():
            weighted += score * len(text.strip())
            total += len(text.strip())
        if not cleaned:
            dropped += bool(text.strip())
            continue
        short = len(cleaned) <= SHORT_BOX_CHARS
        tiny = len(cleaned) <= SPECK_MAX_CHARS and (y2 - y1) < TINY_HEIGHT * median_height and score < TINY_MAX_SCORE
        if score < MIN_SCORE or (short and score < LOW_SCORE_SHORT) or tiny:
            dropped += 1
            continue
        items.append(Item(cleaned, score, x1, y1, x2, y2, ink))
    mean_score = weighted / total if total else 0
    page = PageAnalysis(items, width, height, skew, dropped, mean_score, raw.get("angle"))
    page.rejected_angle = raw.get("rejected_angle")
    return page


def reading_weight(raw):
    """Letters read with confidence in a raw page: the sum, over the boxes
    read with a score of at least MIN_SCORE, of their letters times their
    score.  Digits do not count: “2026” or “344” are read the same way
    up or down.  A page read upside down gives few letters, with low scores."""
    weight = 0
    for text, score in zip(raw.get("texts") or [], raw.get("scores") or []):
        if score >= MIN_SCORE:
            weight += score * sum(c.isalpha() for c in str(text))
    return weight


# ---------------------------------------------------------------------------
# Lines
# ---------------------------------------------------------------------------


class Line:
    """Boxes on one text line, left to right."""

    def __init__(self, items):
        self.items = sorted(items, key=lambda i: i.x1)
        self.x1 = min(i.x1 for i in items)
        self.x2 = max(i.x2 for i in items)
        self.y1 = min(i.y1 for i in items)
        self.y2 = max(i.y2 for i in items)
        self.cy = statistics.mean(i.cy for i in items)
        self.h = statistics.median(i.h for i in items)
        self.cells = self._cells()
        self.text = " ".join(" ".join(i.text for i in cell) for cell in self.cells)

    def _cells(self):
        """Boxes grouped into cells: a cell ends at a blank wider than TABLE_GAP line heights."""
        cells = [[self.items[0]]]
        for previous, item in zip(self.items, self.items[1:]):
            if item.x1 - previous.x2 > TABLE_GAP * self.h:
                cells.append([item])
            else:
                cells[-1].append(item)
        return cells

    @property
    def char_width(self):
        letters = sum(len(i.text) for i in self.items)
        return sum(i.w for i in self.items) / max(1, letters)

    def cell_texts(self):
        return [" ".join(i.text for i in cell) for cell in self.cells]


def group_lines(items):
    """Boxes grouped into lines (top to bottom)."""
    if not items:
        return []
    median_height = statistics.median(i.h for i in items)
    lines = []  # [cy sum, count, items]
    for item in sorted(items, key=lambda i: (i.cy, i.x1)):
        tolerance = SAME_LINE_TOLERANCE * max(median_height, item.h)
        best = None
        for line in lines:
            distance = abs(item.cy - line[0] / line[1])
            if distance <= tolerance and not any(_h_overlap(item, other) > SAME_LINE_MAX_OVERLAP * min(item.w, other.w)
                                                 for other in line[2]):
                if best is None or distance < best[0]:
                    best = (distance, line)
        if best is None:
            lines.append([item.cy, 1, [item]])
        else:
            best[1][0] += item.cy
            best[1][1] += 1
            best[1][2].append(item)
    result = [Line(line[2]) for line in lines]
    result.sort(key=lambda line: line.cy)
    return result


def _h_overlap(a, b):
    return min(a.x2, b.x2) - max(a.x1, b.x1)


# ---------------------------------------------------------------------------
# Running headers and footers
# ---------------------------------------------------------------------------


def is_page_number(text):
    return PAGE_NUMBER.fullmatch(text.strip()) is not None


def is_classification(text):
    return CLASSIFICATION.fullmatch(text.strip()) is not None


def is_furniture_text(text):
    """A page number, a classification reference, or both (“C2-Standard-C2-02 Page 1 sur 2”).

    Two numbers side by side (“2024 352”) are not: a row of figures.
    """
    text = text.strip()
    if not text or len(text) > MAX_FURNITURE_CHARS:
        return False
    if is_page_number(text) or is_classification(text):
        return True
    words = text.split(" ")
    for k in range(1, len(words)):
        left, right = " ".join(words[:k]), " ".join(words[k:])
        if (is_classification(left) and (is_page_number(right) or is_classification(right))
                or is_page_number(left) and is_classification(right)):
            return True
    return False


_BARE_NUMBER = re.compile(r"\d{1,4}")
_DIGITS = re.compile(r"\d+")
_NUMBERS = re.compile(r"(?<![^\W_])\d+(?![^\W_])")   # numbers alone, not “C1” or “2O25”
MAX_BARE_PAGE_NUMBER = 999   # a bare number above (“2026”) is a page number only if it follows the pages


def _furniture_key(text):
    return _DIGITS.sub("#", text.casefold()).strip()


def _band_lines(page):
    """Lines in the top and bottom bands of the page, with the band name."""
    top = page.height * TOP_BAND
    bottom = page.height * (1 - BOTTOM_BAND)
    candidates = [i for i in page.items if i.y2 <= top or i.y1 >= bottom]
    lines = group_lines(candidates)
    return [(line, "top" if line.y2 <= top else "bottom") for line in lines]


def _outermost(line, band, lines):
    """No other line of the same band is closer to the page edge."""
    margin = EDGE_TOLERANCE * line.h
    if band == "top":
        return all(other.y1 >= line.y1 - margin for other, b in lines if b == band)
    return all(other.y2 <= line.y2 + margin for other, b in lines if b == band)


def _detached(line, band, page, band_lines):
    """The line is apart from the body text: closest to the page edge, or
    separated from the body by a blank of at least a line height."""
    return _outermost(line, band, band_lines) or _blank_before(line, band, page, band_lines)


def _blank_before(line, band, page, band_lines):
    """A blank of at least a line height separates the line from the body text."""
    in_band = {id(i) for other, _ in band_lines for i in other.items}
    body = [i for i in page.items if id(i) not in in_band]
    if band == "top":
        below = [i.y1 for i in body if i.y1 >= line.y2 - EDGE_TOLERANCE * line.h]
        return not below or min(below) - line.y2 >= line.h
    above = [i.y2 for i in body if i.y2 <= line.y1 + EDGE_TOLERANCE * line.h]
    return not above or line.y1 - max(above) >= line.h


def _same_running_line(a, b, page_gap, page_count):
    """Two band lines of different pages are the same running header or footer.

    Their texts must be alike (numbers aside) and their numbers equal, but
    one: a number that follows the pages (“Rapport 2025 – 3” / “– 4”),
    a number more or less (the OCR glued “Page1”), or, on documents of 3
    pages or more, any one number misread.  Two numbers that change
    (“1 Voir l'annexe 2” / “2 Voir l'annexe 3”, footnotes) make
    different lines.  Returns None (different), "same" or "numbered".
    """
    if difflib.SequenceMatcher(None, _furniture_key(a), _furniture_key(b)).ratio() < RUNNING_SIMILARITY:
        return None
    numbers_a, numbers_b = _NUMBERS.findall(a), _NUMBERS.findall(b)
    if len(numbers_a) == len(numbers_b):  # compared in place
        changes = [([x], [y]) for x, y in zip(numbers_a, numbers_b) if x != y]
    else:
        changes = [(numbers_a[i1:i2], numbers_b[j1:j2]) for tag, i1, i2, j1, j2
                   in difflib.SequenceMatcher(None, numbers_a, numbers_b, autojunk=False).get_opcodes()
                   if tag != "equal"]
    if not changes:
        return "same"
    if len(changes) > 1:
        return None
    old, new = changes[0]
    if len(old) == len(new) == 1 and int(new[0]) - int(old[0]) == page_gap:
        return "numbered"
    return "same" if len(old) + len(new) == 1 or page_count >= MISREAD_NUMBER_MIN_PAGES else None


# A page number “n/m” (“2/2”, “Page 2 sur 3”) at either end of a line,
# and what the OCR may make of it on another page (“172”, “1l2”, “1|2”).
_PAGE_OF_END = re.compile(r"(?:^\s*(?:(?:page|p\.|seite|s\.)\s*)?\d{1,4}\s*(?:/|sur|of|de|von)\s*\d{1,4}\s+"
                          r"|\s+(?:(?:page|p\.|seite|s\.)\s*)?\d{1,4}\s*(?:/|sur|of|de|von)\s*\d{1,4}\s*$)",
                          re.IGNORECASE)
_NUMBER_LIKE_END = re.compile(r"(?:^\s*(?:(?:page|p\.|seite|s\.)\s*)?[\dIl|/]{1,9}\s+"
                              r"|\s+(?:(?:page|p\.|seite|s\.)\s*)?[\dIl|/]{1,9}\s*$)", re.IGNORECASE)


def _same_but_page_number(a, b):
    """Two band lines that are the same running text with a page number
    “n/m” at the same end, misread on one of the pages (“… 2025 2/2” /
    “… 2025 172”, the slash read as a 7): the texts without that end must
    be the same, numbers included."""
    for page_of, other in ((a, b), (b, a)):
        for found in _PAGE_OF_END.finditer(page_of):
            at_start = found.start() == 0
            for misread in _NUMBER_LIKE_END.finditer(other):
                if (misread.start() == 0) != at_start:
                    continue
                head = page_of[:found.start()] + page_of[found.end():]
                other_head = other[:misread.start()] + other[misread.end():]
                if len(_furniture_key(head)) >= DISTINCT_MIN_CHARS and _same_running_line(head, other_head, 0, 2) == "same":
                    return True
    return False


# What a running title holds and a line of data does not: a spaced dash or
# bar between its parts (“Journal – janvier”), or a year.
_RUNNING_TITLE_MARK = re.compile(r"\s[–—|·•-]\s|(?<!\d)(?:19|20)\d\d(?!\d)")
_FIGURES_ONLY = re.compile(r"[\d\s.,'’%-]+")


def _numbered_edge_line(line, band, index, band_lines, page):
    """A line apart at the edge of the page whose first or last cell, set
    apart, is the number of the page (``index`` + 1): a running header or
    footer even on a single page (“L'Écho de la Vallée – janvier 2027   1”).

    The rest of the line must look like a running title: a spaced dash or a
    year (_RUNNING_TITLE_MARK), no “:” and no cell of figures.  The last
    line of a form or a table whose last cell is 1 stays (“Annexes  1”,
    “Total  12  1”, “Signature :  1”)."""
    cells = [c.strip() for c in line.cell_texts()]
    if len(cells) < 2 or len(_furniture_key(line.text)) < DISTINCT_MIN_CHARS:
        return False
    for number, rest in ((cells[0], cells[1:]), (cells[-1], cells[:-1])):
        if _BARE_NUMBER.fullmatch(number) and int(number) == index + 1:
            break
    else:
        return False
    title = " ".join(rest)
    if ":" in title or any(_FIGURES_ONLY.fullmatch(c) for c in rest) or not _RUNNING_TITLE_MARK.search(title):
        return False
    return _outermost(line, band, band_lines) and _blank_before(line, band, page, band_lines)


def remove_furniture(pages):
    """Remove running headers and footers from every page (in place).

    Only lines of the top and bottom bands are candidates.  A line is removed
    when it is:

    - a page number in an explicit form (“- 3 -”, “Page 3 sur 8”,
      “3/8”, “p. 3”), a classification reference, or both (with, next
      to the reference, at most one number and specks of 1 or 2 signs);
    - a bare number (“3”) that follows the page index (its difference with
      the page index is the same on at least two pages), or, when no page
      confirms a numbering, a number up to MAX_BARE_PAGE_NUMBER alone on the
      line closest to the page edge (one-page document);
    - a line apart from the body text (_detached) found in the same band on
      at least two pages and on at least half of the pages
      (_same_running_line); a line whose only change is a number that
      follows the pages must also be the closest to the page edge on both
      pages (a footnote “1 Ibid.” above the footer stays); a page number
      “n/m” misread on one page (“172” for “1/2”) does not prevent
      the match (_same_but_page_number);
    - a line apart at the edge of the page whose first or last cell is the
      number of the page and whose rest looks like a running title (a
      spaced dash or a year), even on a one-page document
      (_numbered_edge_line).

    A row of figures (“2024  352  298”) or a year alone (“2026”) is never
    taken for a page number.  Removed lines are kept, as ``(text, kind)``
    with kind "number" or "running", in ``page.furniture_lines`` and their
    texts in ``page.furniture``.
    """
    finder = _FurnitureFinder(pages)
    for p, page in enumerate(pages):
        doomed = [(line, kind) for k, (line, band) in enumerate(finder.bands[p])
                  if (kind := finder.kind(p, k, line, band))]
        if doomed:
            removed = {id(i) for line, _ in doomed for i in line.items}
            page.items = [i for i in page.items if id(i) not in removed]
            page.furniture.extend(line.text for line, _ in doomed)
            page.furniture_lines.extend((line.text, kind) for line, kind in doomed)


def _marked_furniture(line):
    """A page number in an explicit form, a classification reference, or
    both, with at most one number and specks of SPECK_MAX_CHARS signs next
    to the reference."""
    cells = line.cell_texts()
    return is_furniture_text(line.text) or (
        any(is_classification(c) for c in cells)
        and all(is_classification(c) or is_page_number(c) or len(c) <= SPECK_MAX_CHARS for c in cells)
        and sum(1 for c in cells if is_page_number(c)) <= 1)


class _FurnitureFinder:
    """The rules of remove_furniture over the band lines of all the pages:
    ``kind(p, k, line, band)`` is "number", "running" or None for line ``k``
    of the bands of page index ``p``."""

    def __init__(self, pages):
        self.pages = pages
        self.bands = [_band_lines(page) for page in pages]
        self.bare, self.confirmed = self._bare_numbers()

    def kind(self, p, k, line, band):
        if (p, k) in self.bare:
            return "number" if self._bare_page_number(p, k, line, band) else None
        if _marked_furniture(line):
            return "number" if is_page_number(line.text) else "running"
        if (len(self.pages) >= MIN_RUNNING_PAGES and len(_furniture_key(line.text)) >= RUNNING_MIN_CHARS
                and self._repeats(p, line, band)):
            return "running"
        if _numbered_edge_line(line, band, p, self.bands[p], self.pages[p]):
            return "running"
        return None

    def _bare_numbers(self):
        """Lines made of a bare number, ``{(p, k): value}``, and the numberings
        that follow the pages: ``(band, value - page index)`` seen on
        MIN_RUNNING_PAGES pages at least."""
        offsets, bare = {}, {}
        for p, lines in enumerate(self.bands):
            seen = set()
            for k, (line, band) in enumerate(lines):
                cells = line.cell_texts()
                if len(cells) == 1 and _BARE_NUMBER.fullmatch(cells[0]):
                    value = int(cells[0])
                    bare[(p, k)] = value
                    if (band, value - p) not in seen:
                        seen.add((band, value - p))
                        offsets[(band, value - p)] = offsets.get((band, value - p), 0) + 1
        return bare, {key for key, count in offsets.items() if count >= MIN_RUNNING_PAGES}

    def _bare_page_number(self, p, k, line, band):
        value = self.bare[(p, k)]
        if (band, value - p) in self.confirmed:
            return True
        if any((band, v - p) in self.confirmed for (q, j), v in self.bare.items() if q == p and j != k):
            return False  # the page has its confirmed number elsewhere
        return value <= MAX_BARE_PAGE_NUMBER and _outermost(line, band, self.bands[p])

    def _repeats(self, p, line, band):
        """The line, apart from the body, repeats in the same band on
        MIN_RUNNING_PAGES pages at least and on half of the pages."""
        if not _detached(line, band, self.pages[p], self.bands[p]):
            return False
        found = 1
        for q, other_lines in enumerate(self.bands):
            if q != p and any(self._same_line(p, line, q, other, band) for other, other_band in other_lines
                              if other_band == band and len(_furniture_key(other.text)) >= RUNNING_MIN_CHARS):
                found += 1
        return found >= MIN_RUNNING_PAGES and found * 2 >= len(self.pages)

    def _same_line(self, p, line, q, other, band):
        match = _same_running_line(line.text, other.text, q - p, len(self.pages))
        return (match == "same"
                or (match == "numbered" and _outermost(line, band, self.bands[p])
                    and _outermost(other, band, self.bands[q]))
                or _same_but_page_number(line.text, other.text))


# ---------------------------------------------------------------------------
# Regions (recursive XY-cut)
# ---------------------------------------------------------------------------


def _horizontal_gaps(items):
    """Blank horizontal bands: (gap, index) with items sorted by top."""
    ordered = sorted(items, key=lambda i: i.y1)
    gaps, bottom = [], ordered[0].y2
    for k in range(1, len(ordered)):
        gap = ordered[k].y1 - bottom
        if gap > 0:
            gaps.append((gap, k))
        bottom = max(bottom, ordered[k].y2)
    return ordered, gaps


def _vertical_cut(items, text_width, median_height):
    """Best vertical cut between two text columns, or None: (gap, index, x) with items sorted by left."""
    ordered = sorted(items, key=lambda i: i.x1)
    best, right = None, ordered[0].x2
    for k in range(1, len(ordered)):
        gap = ordered[k].x1 - right
        if gap >= COLUMN_MIN_GAP * median_height:
            left_part, right_part = ordered[:k], ordered[k:]
            if _side_by_side(left_part, right_part, text_width):
                top = max(min(i.y1 for i in left_part), min(i.y1 for i in right_part))
                bottom = min(max(i.y2 for i in left_part), max(i.y2 for i in right_part))
                shorter = min(max(i.y2 for i in part) - min(i.y1 for i in part) for part in (left_part, right_part))
                if bottom - top >= COLUMN_MIN_OVERLAP * shorter and (best is None or gap > best[0]):
                    best = (gap, k, (right + ordered[k].x1) / 2)
        right = max(right, ordered[k].x2)
    return ordered, best


def _is_column(items, text_width):
    return len(items) >= 2 and max(i.w for i in items) > COLUMN_MIN_WIDTH * text_width


def _side_by_side(left, right, text_width):
    """Two text columns, or a narrow side column (NARROW_COLUMN_MIN_WIDTH to
    COLUMN_MIN_WIDTH of the text width) beside a column, whose lines run on
    as sentences (at least two lines continue the one above: lower-case
    start, no final punctuation above).  A table “Clé ⇥ valeur”, whose
    labels do not run on, stays a table."""
    wide_left, wide_right = _is_column(left, text_width), _is_column(right, text_width)
    if wide_left and wide_right:
        return True
    narrow = right if wide_left else left if wide_right else None
    if narrow is None or max(i.w for i in narrow) < NARROW_COLUMN_MIN_WIDTH * text_width:
        return False
    lines = group_lines(narrow)
    return len(lines) >= NARROW_COLUMN_MIN_LINES and sum(1 for a, b in zip(lines, lines[1:]) if _goes_on(a, b)
                                                         and b.text[:1].islower()) >= NARROW_COLUMN_RUN_ONS


def xy_cut(items, text_width, median_height, key="", depth=0):
    """Leaves ``(column key, items)`` in reading order.

    A vertical cut (between two text columns, side by side) is preferred;
    otherwise the widest horizontal blank band is cut, unless it would slice
    a two-column block in two (the parts above and below would each be cut
    into columns at the same place): the next widest band is tried then.
    """
    if len(items) <= 1 or depth > MAX_CUT_DEPTH:
        return [(key, items)]
    by_x, vertical = _vertical_cut(items, text_width, median_height)
    if vertical is not None:
        k = vertical[1]
        return (xy_cut(by_x[:k], text_width, median_height, key + "L", depth + 1)
                + xy_cut(by_x[k:], text_width, median_height, key + "R", depth + 1))
    by_y, gaps = _horizontal_gaps(items)
    for _gap, k in sorted(gaps, reverse=True):
        upper, lower = by_y[:k], by_y[k:]
        if len(gaps) > 1 and _slices_columns(upper, lower, text_width, median_height):
            continue
        return (xy_cut(upper, text_width, median_height, key, depth + 1)
                + xy_cut(lower, text_width, median_height, key, depth + 1))
    return [(key, items)]


def _slices_columns(upper, lower, text_width, median_height):
    up = _vertical_cut(upper, text_width, median_height)[1] if len(upper) > COLUMN_CUT_MIN_BOXES else None
    if up is None:
        return False
    down = _vertical_cut(lower, text_width, median_height)[1] if len(lower) > COLUMN_CUT_MIN_BOXES else None
    return down is not None and abs(up[2] - down[2]) < SAME_CUT_TOLERANCE * median_height


def regions(items, text_width, median_height):
    """Consecutive leaves of the same column merged: ``(key, items)`` in reading order."""
    out = []
    for key, leaf in xy_cut(items, text_width, median_height):
        if out and out[-1][0] == key:
            out[-1][1].extend(leaf)
        else:
            out.append((key, list(leaf)))
    return out


# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------


class Block:
    """A heading, a paragraph, a list item or a table, in reading order."""

    def __init__(self, kind, lines, gap_before):
        self.kind = kind              # "para", "item", "table"
        self.lines = lines
        self.gap_before = gap_before  # a blank space (or a region start) precedes the block
        self.heading = False
        self.heading_level = 0
        self.text = ""
        self.rows = []                # table: list of cell lists

    def __repr__(self):
        return f"Block({self.kind}, {self.text[:40]!r})"


def _is_table_row(line):
    """Two cells or more, unless the line is a list item whose marker stands
    apart from its text (“1.      Le locataire…”: a hanging list)."""
    if len(line.cells) == 2:
        first = " ".join(i.text for i in line.cells[0]).strip()
        marker = MARKER.match(first)
        if marker and marker.end() == len(first):
            return False
    return len(line.cells) >= 2


def _table_runs(lines):
    """Indices of the lines that belong to a table: runs of at least two
    consecutive lines made of cells separated by wide blank spaces."""
    rows, run = set(), []
    for k, line in enumerate(lines + [None]):
        if line is not None and _is_table_row(line):
            run.append(k)
            continue
        if len(run) >= TABLE_MIN_ROWS:
            rows.update(run)
        run = []
    return rows


def _first_word(text):
    match = re.match(r"\S+", text)
    return match.group() if match else ""


# Words after which a sentence cannot end: a line that ends with one of them
# goes on in the next line (“… une installation datant de / 1974 et …”).
_CONTINUING_WORDS = frozenset("""
    à au aux avec chez contre dans de des du dès en entre et la le les leur leurs mais ni ou par parmi
    pour sans selon sous sur vers un une ce cet cette ces son sa ses mon ma mes notre nos votre vos que
    qui dont où ne se il ils elle elles on nous vous
    the an of and or to in on at by for with from that
""".split())
_SENTENCE_END = ".!?…»\")]"


def _goes_on(line, following):
    """The sentence obviously goes on from ``line`` to ``following``.

    Never after a punctuation that may end a sentence or a list item
    (“. ! ? …” ) : ;”).  Otherwise true when ``following`` starts with a
    lower-case letter, or when ``line`` ends with an apostrophe or a word
    after which a sentence cannot end (“de”, “et”, “la”…).
    """
    end = line.text.rstrip()
    if not end or end[-1] in _SENTENCE_END + ":;":
        return False
    if following.text[:1].islower() or end[-1] in "'’":
        return True
    last = re.search(r"([^\W\d_]+)$", end)
    return last is not None and last.group(1) in _CONTINUING_WORDS


def _ended_on_purpose(line, following, right_edge, margins=None):
    """Did ``line`` end a paragraph?

    Not when it ends with a word cut at the line end.  Otherwise, yes when
    the first word of ``following`` would have fitted at the end of
    ``line``: the line was ended on purpose.  When the sentence obviously
    goes on (_goes_on), the word must have fitted CONTINUATION_ROOM times:
    the width test alone cuts ragged text (aligned on the left only) in the
    middle of sentences, where a short word or a number seems to fit.

    ``margins`` are the left margins near ``line`` and ``following``
    (_local_margins).  Two lines that both start right of their margin are
    list items whose “–” or “•” the scan lost, or the lines of one such
    item: the plain test separates the items even when a lost “;” makes
    the sentence seem to go on, and an item that ends with “;” ends there.
    A line that ends with “:” and an indented line start such a list.
    """
    if re.search(r"[^\W\d_][-‐\u00ad]$", line.text):
        return False  # a word cut at the line end
    in_list = margins is not None and all(
        one.x1 - margin > INDENT_CHARS * one.char_width for one, margin in zip((line, following), margins))
    if in_list and line.text.rstrip().endswith(";"):
        return True  # “;” ends the items of a list
    if line.text.rstrip().endswith(":") and _indented(following, line):
        return True  # “… les points suivants :” and an indented list
    if _goes_on(line, following) and not _indented(following, line) and not in_list:
        # The estimated width of a word may be off by a third (“1974”,
        # “Montagnier”); a list whose markers the scan lost (short lines
        # starting with a lower-case letter) leaves far more room.  A line
        # indented from the previous one starts such a list, or a
        # paragraph: plain test.
        return _first_word_fits(line, following, right_edge, factor=CONTINUATION_ROOM)
    return _first_word_fits(line, following, right_edge)


def _sentence_ended(line):
    return line.text.rstrip()[-1:] in tuple(".!?…:;")


def _opens_indented_lines(line, following):
    """A sentence ends at the end of ``line`` and ``following`` starts further
    right: a paragraph indented on its first line, or the first item of a
    list whose “–” the scan lost (“… notre travail.” / “l'attestation
    du troisième pilier ;”).  Not inside an item that starts with its marker
    (“1. Le locataire… 8 h.” / “Il rend…”, under the text of the item)."""
    return _sentence_ended(line) and _indented(following, line) and MARKER.match(line.text) is None


def _closes_hanging_item(before, line, following):
    """``line`` ends a sentence of an item whose lines hang under its text
    (“c) une solution mixte,” / “… de chauffage.”), and ``following``
    is back at the margin (“La variante a) présente…”): the item ends.
    ``before``, the line above ``line``, is the marker line of the item or
    hangs like ``line``: the first line of a paragraph indented on its first
    line is not an item."""
    if before is None or not _sentence_ended(line) or not _indented(line, following):
        return False
    return (MARKER.match(before.text) is not None and _indented(line, before)) or (
        abs(before.x1 - line.x1) <= INDENT_CHARS * line.char_width and _indented(before, following))


def _leaves_hanging_list(hanging, previous, line):
    """``previous`` is a one-line item (its marker starts it) of a list whose
    items hang under their text (``hanging``: seen on an item above), and
    ``line``, back at the margin of the markers, is no item: the list ends
    (“c) une solution mixte… de chauffage.” / “La variante a) présente…”).
    The sentence of the item must end, or ``line`` start with a capital."""
    return (hanging and MARKER.match(previous.text) is not None and MARKER.match(line.text) is None
            and abs(line.x1 - previous.x1) <= INDENT_CHARS * line.char_width
            and (_sentence_ended(previous) or line.text[:1].isupper()))


def _hangs(block):
    """An item block whose second line hangs under its text."""
    return block.kind == "item" and len(block.lines) > 1 and _indented(block.lines[1], block.lines[0])


def _local_margins(lines):
    """Left margin near each line: the leftmost start among the
    LOCAL_MARGIN_LINES lines before and after it.  Local, so that a page
    left slightly skewed does not make the lines of its lower part seem
    indented."""
    return [min(other.x1 for other in lines[max(0, k - LOCAL_MARGIN_LINES):k + LOCAL_MARGIN_LINES + 1])
            for k in range(len(lines))]


def _indented(following, line):
    """``following`` starts further right than ``line`` (by INDENT_CHARS characters)."""
    return following.x1 - line.x1 > INDENT_CHARS * following.char_width


def _first_word_fits(line, following, right_edge, factor=1):
    """Would the first word of ``following`` have fitted at the end of ``line``
    (with ``factor`` times the room it needs)?"""
    needed = (len(_first_word(following.text)) + WORD_ROOM_CHARS) * following.char_width
    return line.x2 + factor * needed < right_edge


def split_blocks(lines, pitch, left_edge, right_edge, text_left, text_width, median_height=None):
    """Blocks of one region (lines top to bottom).

    A larger vertical gap starts a new block, unless the sentence obviously
    goes on (_goes_on) from a full line (the next word did not fit) to a
    line that is not indented from it, across a gap under 2 line pitches, scaled by
    the size of the text: the lines of a title in a larger font are further
    apart.
    """
    if not lines:
        return []
    table_rows = _table_runs(lines)
    margins = _local_margins(lines)
    region_width = max(right_edge - left_edge, MIN_EXTENT)
    blocks = []
    current, gap_before, start = [lines[0]], True, 0
    hanging = False  # the items of the current list hang under their text (_leaves_hanging_list)

    def kind_of(index):
        if index in table_rows:
            return "table"
        return "item" if MARKER.match(lines[index].text) else "para"

    for k in range(1, len(lines)):
        previous, line = lines[k - 1], lines[k]
        distance = line.cy - previous.cy
        gap = distance > PARAGRAPH_PITCH * pitch
        if gap and median_height:
            size = max(BODY_SIZE, (previous.h + line.h) / 2 / median_height)
            gap = (distance >= GAP_MAX_PITCHES * pitch * size or not _goes_on(previous, line)
                   or _first_word_fits(previous, line, right_edge)
                   or _indented(line, previous))
        in_table, was_table = k in table_rows, (k - 1) in table_rows
        if in_table and was_table:  # rows of the same table, whatever their spacing
            current.append(line)
            continue
        # Indented far into its own region (column), not into the page: the
        # lines of a narrow column on the right are not “floating”.
        floating = (previous.x1 - left_edge > FLOATING_INDENT * region_width
                    and line.x1 - left_edge > FLOATING_INDENT * region_width
                    and previous.x2 < right_edge - FULL_LINE_SLACK * line.char_width)
        before = lines[k - 2] if k >= 2 else None
        if not (gap or in_table or was_table or MARKER.match(line.text) is not None
                or _ended_on_purpose(previous, line, right_edge, margins[k - 1:k + 1]) or floating
                or _opens_indented_lines(previous, line) or _closes_hanging_item(before, previous, line)
                or _leaves_hanging_list(hanging, previous, line)):
            current.append(line)
            continue
        blocks.append(Block(kind_of(start), current, gap_before))
        hanging = _hangs(blocks[-1]) or (hanging and blocks[-1].kind == "item")
        current, gap_before, start = [line], gap, k
    blocks.append(Block(kind_of(start), current, gap_before))
    return blocks


_LINE_END_WORD = re.compile(r"([^\W\d_]+)([-‐\u00ad]?)$")
_LINE_START_WORD = re.compile(r"([^\W\d_]+)")
_HYPHEN_BEFORE_CAPITAL = re.compile(r"[^\W\d_][-‐]$")


def _line_end_pair(text, following):
    """``(head, tail, hyphenated)`` when ``text`` ends with a word that may
    continue on the next line (“collabo-” / “rateurs”, or “exté” /
    “rieurs” when the scan lost the hyphen), else None."""
    end = _LINE_END_WORD.search(text)
    start = _LINE_START_WORD.match(following)
    if not end or not start or not following[0].islower() or text.endswith(" -"):
        return None
    return end.group(1), start.group(1), bool(end.group(2))


def _join_lines(lines, known):
    """Text of a paragraph: lines joined, words cut at a line end glued back.

    ``known(head, tail, hyphenated)`` gives the verdict of the dictionaries:
    "joined" (“collaborateurs”), "compound" (“week-end”, the hyphen
    stays) or None (unknown either way).  A hyphenated cut is glued without
    its hyphen when the dictionaries are unavailable (``known`` is None),
    and keeps its hyphen, without the space, when neither form is known.
    A cut whose hyphen the scan lost (“exté” / “rieurs”) is glued only
    when the dictionaries know the joined word but not its first piece.
    Before a capital (“Jean-” / “Pierre”), the hyphen stays, without
    the space: compound names are not glued.
    """
    text = lines[0].text
    for line in lines[1:]:
        following = line.text
        pair = _line_end_pair(text, following)
        verdict = known(*pair) if pair and known else None
        if pair and pair[2]:
            if verdict == "compound" or (known is not None and verdict is None):
                text = text[:-1] + "-" + following
            else:
                text = text[:-1] + following
        elif pair and verdict == "joined":
            text = text + following
        elif not pair and _HYPHEN_BEFORE_CAPITAL.search(text) and following[:1].isupper():
            text = text + following  # “Jean-/Pierre”, “Saint-/Gall”: hyphen kept, no space
        else:
            text = text + " " + following
    return text


def hyphen_candidates(blocks):
    """Words that may be cut at a line end in these blocks: [(head, tail, hyphenated)]."""
    pairs = []
    for block in blocks:
        if block.kind == "table":
            continue
        for line, following in zip(block.lines, block.lines[1:]):
            pair = _line_end_pair(line.text, following.text)
            if pair:
                pairs.append(pair)
    return pairs


def known_in_main(known_words, words):
    """Subset of ``words`` known to the dictionary of the language of the
    document alone, or None when ``known_words`` cannot tell (it has no
    ``main_only`` option)."""
    try:
        parameters = inspect.signature(known_words).parameters
    except (TypeError, ValueError):
        return None
    if "main_only" not in parameters or not words:
        return None if "main_only" not in parameters else set()
    return known_words(sorted(words), main_only=True)


def line_end_verdicts(pairs, known_words, language=FRENCH):
    """Verdicts of the dictionaries for the words cut at a line end.

    ``known_words(words)`` returns the subset of ``words`` that the
    dictionaries know, or None when the check failed; with a ``main_only``
    option, it can also tell the words of the language of the document alone.

    A hyphenated cut (“seule-” / “ment”) is glued when the joined word
    belongs to the language: the dictionaries accept any two words joined by a hyphen
    (“seule-ment”, “forte-ment”), so the hyphenated form proves nothing
    then.  It keeps its hyphen when only the hyphenated form is known
    (“porte-parole”, “rendez-vous”: “rendezvous” is English), and is
    glued when only the joined form is known.  In English, a compound that
    ends with a short word (“follow-” / “up”, “check-” / “in”:
    ``hyphen_tails``) keeps its hyphen, although the joined form is also in
    the dictionaries: a word is never cut before its last two letters.
    """
    words = set()
    for head, tail, hyphenated in pairs:
        words.update((head + tail, f"{head}-{tail}") if hyphenated else (head, tail, head + tail))
    known = known_words(sorted(words)) if words else set()
    if known is None:
        return None
    main = known_in_main(known_words, {h + t for h, t, hyphenated in pairs if hyphenated and h + t in known})
    if main is None:
        main = known
    verdicts = {}
    for head, tail, hyphenated in pairs:
        joined = head + tail
        if hyphenated and tail in language.hyphen_tails and f"{head}-{tail}" in known:
            verdict = "compound"
        elif hyphenated:
            verdict = ("joined" if joined in main else "compound" if f"{head}-{tail}" in known
                       else "joined" if joined in known else None)
        else:
            # In English a first piece is often a word (“neigh” / “bouring”): an unknown second piece tells too.
            cut = head not in known or (language is ENGLISH and tail not in known)
            verdict = "joined" if joined in known and cut else None
        verdicts[(head, tail, hyphenated)] = verdict
    return verdicts


def _mark_headings(blocks, median_height):
    for k, block in enumerate(blocks):
        following = blocks[k + 1] if k + 1 < len(blocks) else None
        if block.kind == "item":
            # “1. Objet” is a numbered heading, not a list item, when it is
            # followed by something else than the next item of the same list.
            words = block.text.split()
            previous = blocks[k - 1] if k else None
            in_list = previous is not None and previous.kind == "item" and not block.gap_before
            if (len(block.lines) == 1 and _NUMBERED_HEADING.match(block.text) and len(words) <= NUMBERED_HEADING_MAX_WORDS
                    and block.text[-1] not in ".,;:" and following is not None and not in_list
                    and (following.kind in ("para", "table")
                         or (following.kind == "item" and not _NUMBERED_ITEM.match(following.text)))):
                block.heading = True
                block.heading_level = 3 if re.match(r"^\d{1,2}\.\d", block.text) else 2
            continue
        if block.kind != "para" or len(block.lines) > HEADING_MAX_LINES:
            continue
        text = block.text
        words = text.split()
        if not words or len(words) > HEADING_MAX_WORDS or text[-1] in ".,;:" or not (text[0].isupper() or text[0].isdigit()):
            continue
        if _KEY_VALUE.match(text):
            continue
        ratio = statistics.median(line.h for line in block.lines) / max(MIN_EXTENT, median_height)
        numbered = (_NUMBERED_HEADING.match(text) is not None and len(block.lines) == 1
                    and not _STREET_ADDRESS.match(text))
        alone = (len(block.lines) == 1 and block.gap_before and len(words) <= LONE_HEADING_MAX_WORDS and following is not None
                 and (following.kind in ("table", "item") or len(following.lines) >= 2))
        if ratio >= HEADING_SIZE or numbered or alone:
            block.heading = True
            if ratio >= TITLE_SIZE:
                block.heading_level = 1
            elif numbered and re.match(r"^\d{1,2}\.\d", text):
                block.heading_level = 3
            else:
                block.heading_level = 2


_LEADING_BULLET = re.compile(r"^[" + re.escape(_BULLET_GLYPHS) + r"](?:\s+|$)")
_CUT_AT_END = re.compile(r"[^\W\d_][-‐\u00ad]$")


def _drop_speck_bullets(page, lines, right_edge):
    """Lines without the specks read as a bullet at the start of a line
    that goes on from the line above (“Plusieurs instal-” / “• lations
    arrivent…”): a bullet followed by a lower-case letter, after a line
    that ends with a word cut at the line end, or after a full line of
    text (no marker, no final sign, the next word would not have fitted)
    when the next line is no item either (a list has several).  A bullet
    alone in its box is removed with its box (``page.dropped``)."""
    result = lines[:1]
    for k, line in enumerate(lines[1:], 1):
        previous, first = result[-1], line.items[0]
        last = k + 1 == len(lines) or MARKER.match(lines[k + 1].text) is None
        found = _LEADING_BULLET.match(first.text)
        if found and (found.end() < len(first.text) or len(line.items) > 1):
            if found.end() < len(first.text):  # “• lations”: the box without its bullet
                kept = Item(first.text[found.end():], first.score, first.x1, first.y1, first.x2, first.y2, first.ink)
                stripped = Line([kept] + line.items[1:])
            else:  # “•” alone in its box
                kept, stripped = None, Line(line.items[1:])
            goes_on = stripped.text[:1].islower() and (
                _CUT_AT_END.search(previous.text) is not None
                or (last and MARKER.match(previous.text) is None and previous.text.rstrip()[-1:].isalpha()
                    and not _first_word_fits(previous, stripped, right_edge)))
            if goes_on:
                at = page.items.index(first)
                page.items[at:at + 1] = [kept] if kept else []
                page.dropped += kept is None
                line = stripped
        result.append(line)
    return result


def layout_page(page, known=None):
    """Blocks of one page (``page.blocks``), in reading order."""
    items = page.items
    if not items:
        page.blocks = []
        return page.blocks
    median_height = statistics.median(i.h for i in items)
    text_left = min(i.x1 for i in items)
    text_width = max(i.x2 for i in items) - text_left
    parts = regions(items, text_width, median_height)
    region_lines = [(key, group_lines(part)) for key, part in parts]
    pitches = [b.cy - a.cy for _, lines in region_lines for a, b in zip(lines, lines[1:])
               if 0 < b.cy - a.cy < PITCH_MAX_LINES * max(a.h, b.h)]
    pitch = statistics.median(pitches) if pitches else DEFAULT_PITCH * median_height
    edges = {}
    for key, lines in region_lines:
        for line in lines:
            low, high = edges.get(key, (line.x1, line.x2))
            edges[key] = (min(low, line.x1), max(high, line.x2))
    blocks = []
    for key, lines in region_lines:
        left, right = edges[key]
        lines = _drop_speck_bullets(page, lines, right)
        blocks.extend(split_blocks(lines, pitch, left, right, text_left, text_width, median_height))
    page.blocks = blocks
    page.pitch = pitch
    page.median_height = median_height
    return blocks


def finish_blocks(page, known=None):
    """Texts of the blocks (lines joined, cut words glued) and headings."""
    for block in page.blocks:
        if block.kind == "table":
            block.rows = [line.cell_texts() for line in block.lines]
            block.text = "\n".join("\t".join(row) for row in block.rows)
        else:
            block.text = _join_lines(block.lines, known)
    _mark_headings(page.blocks, getattr(page, "median_height", MIN_EXTENT))


# ---------------------------------------------------------------------------
# Document
# ---------------------------------------------------------------------------


_WORD_TOKEN = re.compile(r"[^\s]+")
_LETTERS_ONLY = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
_MIXED_TOKEN = re.compile(r"[^\W\d_]\d|\d[^\W\d_]")
# A number that a line of the page would hold: a year, a postal code, a
# date, an amount with its thousands separator (“3960”, “2023”, “14.03.2026”,
# “4'850”, “4,850”).
_PLAUSIBLE_NUMBER = re.compile(r"(?<![\w.,'’/-])(?:\d{4}|\d{1,2}[./]\d{1,2}[./]\d{2,4}|\d{1,3}(?:['’ ,]\d{3})+)"
                               r"(?![\w'’/-]|[.,]\d)")


def _page_ink(page):
    """Ink of the text of the page: the median ink of its well-read boxes,
    or None when the boxes carry no ink measure."""
    inks = [item.ink for item in page.items if item.ink is not None and item.score >= WELL_READ_SCORE]
    return statistics.median(inks) if inks else None


def _name_shaped(word):
    """A word written with a capital and then small letters (“Gasse”,
    “Saas-Fee”): text read the right way round.  The back of a sheet,
    read in mirror, gives small letters, capitals or digits in disorder
    (“auolllad”, “NONETNE”, “29nnoz19q”)."""
    letters = word.replace("-", "")
    return len(letters) >= 2 and letters.isalpha() and word[0].isupper() and word[1:] == word[1:].lower()


def _looks_printed(text, words):
    """A pale line that is printed text all the same, in grey or in colour
    (a letterhead, a stamp): PRINTED_NAME_SHARE of its words have a capital
    (“Gemeindeverwaltung Saas-Fee, Obere Gasse 9”), or it holds a
    plausible number and no word mixing letters and digits (“Route du
    Simplon 12 · 3900 Brig · Tél. 027 923 45 67”)."""
    if sum(1 for w in words if _name_shaped(w)) >= max(1, PRINTED_NAME_SHARE * len(words)):
        return True
    return bool(_PLAUSIBLE_NUMBER.search(text)) and not any(_MIXED_TOKEN.search(w) for w in words)


def _garbled_cause(item, words, page_ink):
    """Why the box may not be text of the page, or None (it stays):

    - "show-through": its ink is pale (below LIGHT_INK × the ink of the page) and
      it does not look like printed text (_looks_printed: a line in grey):
      the back of the sheet seen through the paper;
    - "unreadable": without an ink measure, only a box that is plainly no
      text: GARBLED_MIN_WORDS words at least, GARBLED_MIXED_SHARE of them
      mixing letters and digits (“a505 1uo9 e9tmo19.2”), no number the
      page could hold (a postal code, a year, a date).
    A line in German, an address or a list of names, in black or in grey,
    has neither pale ink with mirrored words nor such a mixture.
    """
    if item.ink is not None and page_ink:
        if item.ink >= LIGHT_INK * page_ink or _looks_printed(item.text, words):
            return None
        return "show-through"
    if len(words) < GARBLED_MIN_WORDS or _PLAUSIBLE_NUMBER.search(item.text):
        return None
    mixed = sum(1 for w in words if _MIXED_TOKEN.search(w))
    return "unreadable" if mixed >= GARBLED_MIXED_SHARE * len(words) else None


def drop_garbled_boxes(pages, known_words):
    """Remove the boxes that are not text of the page (in place).

    A candidate is read below GARBLED_SCORE, has a cause (_garbled_cause:
    pale ink, or plainly no text), and its words known to the dictionaries
    make less than GARBLED_KNOWN_SHARE of its letters (a word with a digit
    inside, “5b”, is unknown; numbers alone do not count).  Such boxes are
    the back of the sheet seen through thin paper, read in mirror
    (“29nnoz19q 29b 39vs”), or specks read as signs.  A line of the page
    in ordinary ink always stays, even badly read: dropped, it would lose
    the letters read right.  The removed boxes are kept in ``page.garbled``
    as ``(text, cause)``.  Needs the dictionaries."""
    candidates = []
    for page in pages:
        page_ink = _page_ink(page)
        for item in page.items:
            if item.score >= GARBLED_SCORE:
                continue
            tokens = [t.strip(".,;:!?()[]«»\"'’") for t in _WORD_TOKEN.findall(item.text)]
            words = [t for t in tokens if any(c.isalpha() for c in t)]
            cause = _garbled_cause(item, words, page_ink) if words else None
            if cause:
                candidates.append((page, item, words, cause))
    if not candidates:
        return
    asked = sorted({w for _, _, words, _ in candidates for w in words if _LETTERS_ONLY.fullmatch(w)})
    known = set(known_words(asked) or ()) if asked else set()
    for page, item, words, cause in candidates:  # share of the letters, two-letter words being often known by chance
        share = sum(len(w) for w in words if w in known) / sum(len(w) for w in words)
        if share < GARBLED_KNOWN_SHARE:
            page.items.remove(item)
            page.garbled.append((item.text, cause))


def analyse_document(raw_pages, known_words=None, language=FRENCH):
    """Pages analysed and laid out.

    ``known_words(words)`` returns the subset of ``words`` known to the
    dictionaries (None: no dictionary).  It is called once for the whole
    document for the boxes that may not be text (drop_garbled_boxes), once
    for the words cut at a line end.
    """
    pages = [analyse_boxes(raw, language) for raw in raw_pages]
    if known_words is not None:
        drop_garbled_boxes(pages, known_words)
    remove_furniture(pages)
    for page in pages:
        layout_page(page)
    verdicts = None
    if known_words is not None:
        verdicts = line_end_verdicts([p for page in pages for p in hyphen_candidates(page.blocks)], known_words,
                                     language)
    known = None if verdicts is None else (lambda head, tail, hyphenated: verdicts.get((head, tail, hyphenated)))
    for page in pages:
        finish_blocks(page, known)
    return pages


_LIST_NUMBER = re.compile(r"^(\d{1,2})([.)])\s")


def _numbering_jumps(pages):
    """``[(before, after, style, missing)]``: the numbered blocks around each
    jump of a numbered list, ``before`` and ``after`` being ``(page index,
    block)`` (see numbering_gaps)."""
    found = []  # (page index, block, number, style)
    for index, page in enumerate(pages):
        for block in page.blocks:
            match = _LIST_NUMBER.match(block.text) if block.kind != "table" else None
            if match:
                found.append((index, block, int(match.group(1)), match.group(2)))
    present = {(number, style) for _page, _block, number, style in found}
    jumps = []
    for (p1, b1, previous, style), (p2, b2, number, other) in zip(found, found[1:]):
        if other == style and 2 <= number - previous <= 3:
            missing = [n for n in range(previous + 1, number) if (n, style) not in present]
            if missing:
                jumps.append(((p1, b1), (p2, b2), style, missing))
    return jumps


def numbering_gaps(pages):
    """Numbers missing from a numbered list: ``[(page, [numbers])]``.

    The numbers that start blocks (“1.”, “2)”), in reading order over the
    whole document: a jump of 2 or 3 (“1. 2. 4.”) where the missing
    numbers start no block anywhere is a number the OCR probably lost (a
    small isolated mark).  A list that starts again at 1 is a new list.
    """
    gaps = {}
    for _before, (page, _block), _style, missing in _numbering_jumps(pages):
        gaps.setdefault(page, []).extend(missing)
    return sorted(gaps.items())


def lost_number_areas(pages):
    """Where the numbers that numbering_gaps finds missing should be:
    ``[(page index, style, [numbers], (x1, y1, x2, y2))]``, a box in the
    frame of the page image (before de-skewing), to read again.

    Between the line of the number before and the line of the number after
    (from the top of the text when the number before is on another page),
    and across the left edge of the numbers of the list (“7.” is about
    three characters wide).
    """
    areas = []
    for (p1, before), (page_index, after), style, missing in _numbering_jumps(pages):
        page = pages[page_index]
        if not page.items:
            continue
        first = after.lines[0]
        lefts = [b.lines[0].x1 for b in page.blocks
                 if b.kind != "table" and (m := _LIST_NUMBER.match(b.text)) and m.group(2) == style]
        width = first.char_width
        top = before.lines[0].y2 if p1 == page_index else min(i.y1 for i in page.items)
        bottom = first.y1
        if bottom - top < NUMBER_AREA_MIN_HEIGHT * first.h:
            continue
        x1, x2 = min(lefts) - NUMBER_AREA_LEFT_CHARS * width, min(lefts) + NUMBER_AREA_RIGHT_CHARS * width
        y1, y2 = top - NUMBER_AREA_MARGIN * first.h, bottom + NUMBER_AREA_MARGIN * first.h
        corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        if abs(page.skew) >= MIN_SKEW_DEGREES:
            corners = _rotate(corners, -page.skew, (page.width / 2, page.height / 2))
        xs, ys = [c[0] for c in corners], [c[1] for c in corners]
        box = (max(0, int(min(xs))), max(0, int(min(ys))),
               min(int(page.width), int(max(xs)) + 1), min(int(page.height), int(max(ys)) + 1))
        if box[2] > box[0] and box[3] > box[1]:
            areas.append((page_index, style, missing, box))
    return areas


# ---------------------------------------------------------------------------
# Typography
# ---------------------------------------------------------------------------

_TIGHT_PUNCT = re.compile(r"(?<=[^\W\d_])([;!?]|:(?!//))(?=\s|$)")
_SPACED_PUNCT = re.compile(r"(?<=[^\W_]) [;:!?](?=\s|$)")
_TIGHT_AFTER = re.compile(r"(?<= )([;:])(?=[^\W_])")
_TIGHT_PERCENT = re.compile(r"(?<=\d)%")
_SPACED_PERCENT = re.compile(r"\d %")


def french_spacing(texts):
    """Spaces before “; : ! ? %” restored where the OCR dropped them.

    Only for documents that put a space there themselves (French
    typography): at least 3 spaced signs and twice as many spaced as tight
    ones.  An English text (“Note:”) is left alone.
    """
    whole = "\n".join(texts)
    spaced, tight = len(_SPACED_PUNCT.findall(whole)), len(_TIGHT_PUNCT.findall(whole))
    fix_punct = spaced >= FRENCH_SPACING_MIN and spaced >= FRENCH_SPACING_RATIO * tight
    spaced_pc, tight_pc = len(_SPACED_PERCENT.findall(whole)), len(_TIGHT_PERCENT.findall(whole))
    fix_percent = spaced_pc >= FRENCH_PERCENT_MIN and spaced_pc >= FRENCH_SPACING_RATIO * tight_pc
    result = []
    for text in texts:
        if fix_punct:
            text = _TIGHT_PUNCT.sub(r" \1", text)
            text = _TIGHT_AFTER.sub(r"\1 ", text)
        if fix_percent:
            text = _TIGHT_PERCENT.sub(" %", text)
        result.append(text)
    return result


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _separator(previous, block):
    if not block.gap_before and not block.heading and not previous.heading:
        if previous.kind == block.kind == "item":
            return "\n"
        if previous.kind != "table" and block.kind != "table" and len(previous.lines) == 1 \
                and len(block.lines) == 1:
            return "\n"
    return "\n\n"


def render_text(page):
    """Plain text of a page: blocks separated by a blank line (a single line
    break inside a list or between consecutive short lines), table cells
    separated by tabs."""
    parts = []
    for k, block in enumerate(page.blocks):
        if k:
            parts.append(_separator(page.blocks[k - 1], block))
        parts.append(block.text)
    return "".join(parts)


_MD_ESCAPE = re.compile(r"^([#>+*\-=|]|\d+[.)](?=\s))")


def _md_cell(text):
    return text.replace("|", "\\|").strip()


def render_markdown(page):
    """Markdown of a page: ``#`` headings, ``-`` lists, ``|`` tables."""
    parts = []
    for block in page.blocks:
        text = block.text
        if block.kind == "table":
            width = max(len(row) for row in block.rows)
            rows = [row + [""] * (width - len(row)) for row in block.rows]
            lines = ["| " + " | ".join(_md_cell(c) for c in rows[0]) + " |",
                     "|" + "---|" * width]
            lines += ["| " + " | ".join(_md_cell(c) for c in row) + " |" for row in rows[1:]]
            parts.append(("table", "\n".join(lines)))
        elif block.heading:
            parts.append(("heading", "#" * max(1, block.heading_level) + " " + text))
        elif block.kind == "item":
            marker = MARKER.match(text).group()
            rest = text[len(marker):].strip()
            if marker in _BULLET_GLYPHS or marker in "-–—":
                parts.append(("item", "- " + rest))
            elif re.fullmatch(r"\d{1,2}[.)]", marker):
                parts.append(("item", f"{marker} {rest}"))
            else:
                parts.append(("item", f"- {marker} {rest}"))
        else:
            parts.append(("para", _MD_ESCAPE.sub(r"\\\1", text)))
    out = []
    for k, (kind, text) in enumerate(parts):
        if k:
            out.append("\n" if kind == "item" and parts[k - 1][0] == "item" else "\n\n")
        out.append(text)
    return "".join(out)
