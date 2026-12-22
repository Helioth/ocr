"""Page layout analysis of OCR results (standard library only).

PaddleOCR gives, for each page, text lines with their polygon and a
recognition score.  This module turns them into readable text:

1. **Clean-up of the boxes.**  Characters that cannot belong to a French or
   English document (CJK ideographs produced by the multilingual model on
   specks of a bad scan) are removed, full-width signs become ASCII, and
   boxes that are almost certainly noise (very low score, tiny boxes of one
   or two characters) are dropped.
2. **Skew.**  The angle of the page is the median angle of its long text
   lines, measured on the polygons; every box is rotated back by this angle,
   so that a scan tilted by 2 or 3 degrees is read line by line.
3. **Running headers and footers.**  Lines in the top or bottom band of the
   page that are a page number (« 3 », « - 3 - », « Page 3 sur 8 », « 3/8 »),
   a classification reference (« C2-Standard-C2-02 »), a combination of both,
   or that repeat at the same place on most pages are removed.
4. **Regions and columns** by recursive XY-cut: the page is cut along the
   widest blank band; a vertical cut is made only between two real text
   columns (side by side, each with long lines), so that a table stays row
   by row and a two-column page is read column after column.
5. **Lines, paragraphs, lists, tables.**  Within a region, boxes are grouped
   into lines; a new block starts after a larger vertical gap, before a list
   marker (•, –, a), 1., …), after a line that ended on purpose (the first
   word of the next line would have fitted), and around table rows (lines
   made of cells separated by wide blank spaces).
6. **Joining.**  The lines of a paragraph are joined; a word cut at the end
   of a line (« collabo- / rateurs ») is glued back when the dictionaries
   know the whole word, a real compound keeps its hyphen (« week-end »).

The result is a list of blocks per page, rendered as plain text (tables with
tab-separated cells) or Markdown.
"""

import difflib
import math
import re
import statistics

# ---------------------------------------------------------------------------
# Tunable constants (all distances are relative to the median line height)
# ---------------------------------------------------------------------------

MIN_SCORE = 0.30            # boxes below are dropped
LOW_SCORE_SHORT = 0.50      # ... and short boxes (≤ 3 characters) below this
TINY_HEIGHT = 0.45          # one or two characters smaller than this × median height: specks
MAX_SKEW_DEGREES = 15.0
TOP_BAND = 0.10             # running headers: top 10 % of the page
BOTTOM_BAND = 0.12          # running footers: bottom 12 % of the page
PARAGRAPH_PITCH = 1.30      # line pitch above this × median pitch: new paragraph
TABLE_GAP = 1.2             # blank space between cells: at least this × line height
COLUMN_MIN_WIDTH = 0.25     # a text column has lines wider than this × text width
FLOATING_INDENT = 0.25      # blocks indented more than this × text width (addresses, dates)

# Page orientation and reliability
LOW_PAGE_SCORE = 0.85       # mean recognition score below: the page is reported

_CJK = re.compile(r"[\u2e80-\u2fff\u3000-\u303f\u3040-\u30ff\u3100-\u31ff\u3400-\u4dbf\u4e00-\u9fff"
                  r"\ua000-\ua4cf\uac00-\ud7af\uf900-\ufaff]")
_FULLWIDTH = re.compile(r"[\uff01-\uff5e]")
_SPACES = re.compile(r"[ \t\u00a0\u2000-\u200b\u202f\u205f\u3000]+")

# List markers at the start of a line: bullets, dashes, « a) », « (b) », « 1) », « 1. », « iv) ».
MARKER = re.compile(
    r"^(?:[•·▪◦●■□○‣⁃►▶➢✓✔\-–—*+]"
    r"|\(?[a-zA-Z]\)|\(?\d{1,2}\)|\d{1,2}\.(?!\d)|\(?[ivxIVX]{1,4}\))(?=\s|$)")
_BULLET_GLYPHS = "•·▪◦●■□○‣⁃►▶➢✓✔*+"
# Numbered headings: « 1. Objet », « 3.1 Envoi », « 2.4.1 Délais », « A. Annexe ».
_NUMBERED_HEADING = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2}){0,3}\.?|[A-Z]\.)\s+\S")
_NUMBERED_ITEM = re.compile(r"^\d{1,2}\.(?!\d)")
_KEY_VALUE = re.compile(r"^[^\W\d_][^:]{0,30}\s?:\s")

# Running headers and footers
PAGE_NUMBER = re.compile(
    r"(?:(?:page|p\.|pag\.|seite|s\.)\s*)?[-–—(\[]?\s*\d{1,4}\s*"
    r"(?:(?:/|sur|of|de|von|\|)\s*\d{1,4})?\s*[-–—)\]]?",
    re.IGNORECASE)
# Classification reference: Cn + any textual label + Cn + 02 (« C2-Standard-C2-02 »,
# « C1 Confidential C1 02 »).  Same pattern as the script V5.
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

    __slots__ = ("text", "score", "x1", "y1", "x2", "y2")

    def __init__(self, text, score, x1, y1, x2, y2):
        self.text, self.score = text, score
        self.x1, self.y1, self.x2, self.y2 = x1, y1, x2, y2

    @property
    def h(self):
        return max(1.0, self.y2 - self.y1)

    @property
    def w(self):
        return max(1.0, self.x2 - self.x1)

    @property
    def cy(self):
        return (self.y1 + self.y2) / 2

    def __repr__(self):
        return f"Item({self.text!r}, {self.x1:.0f},{self.y1:.0f},{self.x2:.0f},{self.y2:.0f})"


def clean_box_text(text):
    """Text of a box without impossible characters and with single spaces.

    Full-width signs become ASCII; « 一 » (CJK « one », the shape of a dash)
    becomes « – »; other CJK characters are removed: the recogniser is
    multilingual and reads specks of a bad scan as ideographs.
    """
    text = _FULLWIDTH.sub(lambda m: chr(ord(m.group()) - 0xFEE0), str(text))
    text = text.replace("一", "–").replace("\u3000", " ")
    text = _CJK.sub("", text)
    return _SPACES.sub(" ", text).strip()


def _weighted_median(pairs):
    pairs = sorted(pairs)
    total = sum(w for _, w in pairs)
    acc = 0.0
    for value, weight in pairs:
        acc += weight
        if acc >= total / 2:
            return value
    return 0.0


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
        if dx > 0 and length > 3 * max(1.0, height):
            pairs.append((math.degrees(math.atan2(dy, dx)), length))
    if len(pairs) < 3:
        return 0.0
    angle = _weighted_median(pairs)
    return angle if abs(angle) <= MAX_SKEW_DEGREES else 0.0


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
        self.furniture = []             # lines removed as running headers / footers
        self.blocks = []
        self.accent_fixes = []          # (wrong, right): accents corrected (ocr_core.repair_accents)

    @property
    def characters(self):
        return sum(len(i.text) for i in self.items)


def analyse_boxes(raw):
    """``PageAnalysis`` of one raw page (see ``ocr_pipeline.raw_result``).

    ``raw``: ``texts``, ``scores``, ``boxes`` ([x1, y1, x2, y2]) and, when
    available, ``polys`` (4 points each), ``width``, ``height``, ``angle``.
    """
    texts = list(raw.get("texts") or [])
    scores = list(raw.get("scores") or [1.0] * len(texts))
    boxes = list(raw.get("boxes") or [])
    polys = raw.get("polys") or None
    if polys is not None and len(polys) != len(texts):
        polys = None
    width, height = float(raw.get("width") or 0), float(raw.get("height") or 0)
    skew = page_skew(polys) if polys else 0.0
    if not width or not height:
        xs = [p[2] for p in boxes] + [p[0] for p in boxes]
        ys = [p[3] for p in boxes] + [p[1] for p in boxes]
        width, height = (max(xs) if xs else 1.0), (max(ys) if ys else 1.0)
    centre = (width / 2, height / 2)

    candidates = []
    for k, text in enumerate(texts):
        if polys:
            points = [(float(x), float(y)) for x, y in polys[k]]
        else:
            x1, y1, x2, y2 = (float(v) for v in boxes[k])
            points = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        if abs(skew) >= 0.1:
            points = _rotate(points, skew, centre)
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        candidates.append((str(text), float(scores[k]), min(xs), min(ys), max(xs), max(ys)))

    heights = [c[5] - c[3] for c in candidates if clean_box_text(c[0])]
    median_height = statistics.median(heights) if heights else 1.0
    items, dropped = [], 0
    weighted = total = 0.0
    for text, score, x1, y1, x2, y2 in candidates:
        cleaned = clean_box_text(text)
        if text.strip():
            weighted += score * len(text.strip())
            total += len(text.strip())
        if not cleaned:
            dropped += bool(text.strip())
            continue
        short = len(cleaned) <= 3
        tiny = len(cleaned) <= 2 and (y2 - y1) < TINY_HEIGHT * median_height and score < 0.95
        if score < MIN_SCORE or (short and score < LOW_SCORE_SHORT) or tiny:
            dropped += 1
            continue
        items.append(Item(cleaned, score, x1, y1, x2, y2))
    mean_score = weighted / total if total else 0.0
    angle = raw.get("angle")
    return PageAnalysis(items, width, height, skew, dropped, mean_score, angle)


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
        tolerance = 0.45 * max(median_height, item.h)
        best = None
        for line in lines:
            distance = abs(item.cy - line[0] / line[1])
            if distance <= tolerance and not any(_h_overlap(item, other) > 0.5 * min(item.w, other.w)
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
    """A page number, a classification reference, or both (« C2-Standard-C2-02 Page 1 sur 2 »)."""
    text = text.strip()
    if not text or len(text) > 90:
        return False
    if is_page_number(text) or is_classification(text):
        return True
    words = text.split(" ")
    for k in range(1, len(words)):
        left, right = " ".join(words[:k]), " ".join(words[k:])
        if (is_page_number(left) or is_classification(left)) and (is_page_number(right) or is_classification(right)):
            return True
    return False


def _furniture_key(text):
    return re.sub(r"\d+", "#", text.casefold()).strip()


def _band_lines(page):
    """Lines in the top and bottom bands of the page, with the band name."""
    top = page.height * TOP_BAND
    bottom = page.height * (1 - BOTTOM_BAND)
    candidates = [i for i in page.items if i.y2 <= top or i.y1 >= bottom]
    lines = group_lines(candidates)
    return [(line, "top" if line.y2 <= top else "bottom") for line in lines]


def remove_furniture(pages):
    """Remove running headers and footers from every page (in place).

    A line of the top or bottom band is removed when it is a page number, a
    classification reference or both, or when the same text (numbers
    aside) is found in the same band on at least two pages and on at least
    half of the pages.  Removed lines are kept in ``page.furniture``.
    """
    bands = [_band_lines(page) for page in pages]
    keys = [[(_furniture_key(line.text), band) for line, band in lines] for lines in bands]
    repeated = set()
    if len(pages) >= 2:
        for p, page_keys in enumerate(keys):
            for key, band in page_keys:
                if len(key) < 4 or (key, band) in repeated:
                    continue
                found = 1
                for q, other_keys in enumerate(keys):
                    if q != p and any(b == band and difflib.SequenceMatcher(None, key, k).ratio() >= 0.85
                                      for k, b in other_keys):
                        found += 1
                if found >= 2 and found * 2 >= len(pages):
                    repeated.add((key, band))
    for page, lines, page_keys in zip(pages, bands, keys):
        doomed = []
        for (line, band), (key, _) in zip(lines, page_keys):
            furniture = is_furniture_text(line.text) or all(is_furniture_text(c) for c in line.cell_texts())
            if not furniture and len(pages) >= 2:
                furniture = any(b == band and difflib.SequenceMatcher(None, key, k).ratio() >= 0.85
                                for k, b in repeated)
            if furniture:
                doomed.append(line)
        if doomed:
            removed = {id(i) for line in doomed for i in line.items}
            page.items = [i for i in page.items if id(i) not in removed]
            page.furniture.extend(line.text for line in doomed)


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
        if gap >= 0.5 * median_height:
            left_part, right_part = ordered[:k], ordered[k:]
            if _is_column(left_part, text_width) and _is_column(right_part, text_width):
                top = max(min(i.y1 for i in left_part), min(i.y1 for i in right_part))
                bottom = min(max(i.y2 for i in left_part), max(i.y2 for i in right_part))
                shorter = min(max(i.y2 for i in part) - min(i.y1 for i in part) for part in (left_part, right_part))
                if bottom - top >= 0.5 * shorter and (best is None or gap > best[0]):
                    best = (gap, k, (right + ordered[k].x1) / 2)
        right = max(right, ordered[k].x2)
    return ordered, best


def _is_column(items, text_width):
    return len(items) >= 2 and max(i.w for i in items) > COLUMN_MIN_WIDTH * text_width


def xy_cut(items, text_width, median_height, key="", depth=0):
    """Leaves ``(column key, items)`` in reading order.

    A vertical cut (between two text columns, side by side) is preferred;
    otherwise the widest horizontal blank band is cut, unless it would slice
    a two-column block in two (the parts above and below would each be cut
    into columns at the same place): the next widest band is tried then.
    """
    if len(items) <= 1 or depth > 60:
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
    up = _vertical_cut(upper, text_width, median_height)[1] if len(upper) > 3 else None
    if up is None:
        return False
    down = _vertical_cut(lower, text_width, median_height)[1] if len(lower) > 3 else None
    return down is not None and abs(up[2] - down[2]) < 3 * median_height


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
    return len(line.cells) >= 2


def _table_runs(lines):
    """Indices of the lines that belong to a table: runs of at least two
    consecutive lines made of cells separated by wide blank spaces."""
    rows, run = set(), []
    for k, line in enumerate(lines + [None]):
        if line is not None and _is_table_row(line):
            run.append(k)
            continue
        if len(run) >= 2:
            rows.update(run)
        run = []
    return rows


def _first_word(text):
    match = re.match(r"\S+", text)
    return match.group() if match else ""


def _ended_on_purpose(line, following, right_edge):
    """Would the first word of ``following`` have fitted at the end of ``line``?"""
    if re.search(r"[^\W\d_][-‐\u00ad]$", line.text):
        return False  # a word cut at the line end
    width = following.char_width
    needed = (len(_first_word(following.text)) + 2) * width
    return line.x2 + needed < right_edge


def split_blocks(lines, pitch, left_edge, right_edge, text_left, text_width):
    """Blocks of one region (lines top to bottom)."""
    if not lines:
        return []
    table_rows = _table_runs(lines)
    blocks = []
    current, gap_before, start = [lines[0]], True, 0

    def kind_of(index):
        if index in table_rows:
            return "table"
        return "item" if MARKER.match(lines[index].text) else "para"

    for k in range(1, len(lines)):
        previous, line = lines[k - 1], lines[k]
        gap = line.cy - previous.cy > PARAGRAPH_PITCH * pitch
        in_table, was_table = k in table_rows, (k - 1) in table_rows
        if in_table and was_table:  # rows of the same table, whatever their spacing
            current.append(line)
            continue
        floating = (previous.x1 - text_left > FLOATING_INDENT * text_width
                    and line.x1 - text_left > FLOATING_INDENT * text_width
                    and previous.x2 < right_edge - 2 * line.char_width)
        if not (gap or in_table or was_table or MARKER.match(line.text) is not None
                or _ended_on_purpose(previous, line, right_edge) or floating):
            current.append(line)
            continue
        blocks.append(Block(kind_of(start), current, gap_before))
        current, gap_before, start = [line], gap, k
    blocks.append(Block(kind_of(start), current, gap_before))
    return blocks


_LINE_END_WORD = re.compile(r"([^\W\d_]+)([-‐\u00ad]?)$")
_LINE_START_WORD = re.compile(r"([^\W\d_]+)")
_HYPHEN_BEFORE_CAPITAL = re.compile(r"[^\W\d_][-‐]$")


def _line_end_pair(text, following):
    """``(head, tail, hyphenated)`` when ``text`` ends with a word that may
    continue on the next line (« collabo- » / « rateurs », or « exté » /
    « rieurs » when the scan lost the hyphen), else None."""
    end = _LINE_END_WORD.search(text)
    start = _LINE_START_WORD.match(following)
    if not end or not start or not following[0].islower() or text.endswith(" -"):
        return None
    return end.group(1), start.group(1), bool(end.group(2))


def _join_lines(lines, known):
    """Text of a paragraph: lines joined, words cut at a line end glued back.

    ``known(head, tail, hyphenated)`` gives the verdict of the dictionaries:
    "joined" (« collaborateurs »), "compound" (« week-end », the hyphen
    stays) or None (unknown either way).  A hyphenated cut is glued without
    its hyphen when the dictionaries are unavailable (``known`` is None),
    and keeps its hyphen, without the space, when neither form is known.
    A cut whose hyphen the scan lost (« exté » / « rieurs ») is glued only
    when the dictionaries know the joined word but not its first piece.
    Before a capital (« Jean- » / « Pierre »), the hyphen stays, without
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
            text = text + following  # « Jean-/Pierre », « Saint-/Gall »: hyphen kept, no space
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


def line_end_verdicts(pairs, known_words):
    """Verdicts of the dictionaries for the words cut at a line end.

    ``known_words(words)`` returns the subset of ``words`` that the
    dictionaries know, or None when the check failed.
    """
    words = set()
    for head, tail, hyphenated in pairs:
        words.update((head + tail, f"{head}-{tail}") if hyphenated else (head, tail, head + tail))
    known = known_words(sorted(words)) if words else set()
    if known is None:
        return None
    verdicts = {}
    for head, tail, hyphenated in pairs:
        joined = head + tail
        if hyphenated:
            verdict = "compound" if f"{head}-{tail}" in known else "joined" if joined in known else None
        else:
            verdict = "joined" if joined in known and head not in known else None
        verdicts[(head, tail, hyphenated)] = verdict
    return verdicts


def _mark_headings(blocks, median_height):
    for k, block in enumerate(blocks):
        following = blocks[k + 1] if k + 1 < len(blocks) else None
        if block.kind == "item":
            # « 1. Objet » is a numbered heading, not a list item, when it is
            # followed by something else than the next item of the same list.
            words = block.text.split()
            previous = blocks[k - 1] if k else None
            in_list = previous is not None and previous.kind == "item" and not block.gap_before
            if (len(block.lines) == 1 and _NUMBERED_HEADING.match(block.text) and len(words) <= 12
                    and block.text[-1] not in ".,;:" and following is not None and not in_list
                    and (following.kind in ("para", "table")
                         or (following.kind == "item" and not _NUMBERED_ITEM.match(following.text)))):
                block.heading = True
                block.heading_level = 3 if re.match(r"^\d{1,2}\.\d", block.text) else 2
            continue
        if block.kind != "para" or len(block.lines) > 2:
            continue
        text = block.text
        words = text.split()
        if not words or len(words) > 14 or text[-1] in ".,;:" or not (text[0].isupper() or text[0].isdigit()):
            continue
        if _KEY_VALUE.match(text):
            continue
        ratio = statistics.median(line.h for line in block.lines) / max(1.0, median_height)
        numbered = _NUMBERED_HEADING.match(text) is not None and len(block.lines) == 1
        alone = (len(block.lines) == 1 and block.gap_before and len(words) <= 8 and following is not None
                 and (following.kind in ("table", "item") or len(following.lines) >= 2))
        if ratio >= 1.25 or numbered or alone:
            block.heading = True
            if ratio >= 1.4:
                block.heading_level = 1
            elif numbered and re.match(r"^\d{1,2}\.\d", text):
                block.heading_level = 3
            else:
                block.heading_level = 2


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
               if 0 < b.cy - a.cy < 2.2 * max(a.h, b.h)]
    pitch = statistics.median(pitches) if pitches else 1.25 * median_height
    edges = {}
    for key, lines in region_lines:
        for line in lines:
            low, high = edges.get(key, (line.x1, line.x2))
            edges[key] = (min(low, line.x1), max(high, line.x2))
    blocks = []
    for key, lines in region_lines:
        left, right = edges[key]
        blocks.extend(split_blocks(lines, pitch, left, right, text_left, text_width))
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
    _mark_headings(page.blocks, getattr(page, "median_height", 1.0))


# ---------------------------------------------------------------------------
# Document
# ---------------------------------------------------------------------------


def analyse_document(raw_pages, known_words=None):
    """Pages analysed and laid out.

    ``known_words(words)`` returns the subset of ``words`` known to the
    dictionaries (None: no dictionary).  It is called once for the whole
    document, for the words cut at a line end.
    """
    pages = [analyse_boxes(raw) for raw in raw_pages]
    remove_furniture(pages)
    for page in pages:
        layout_page(page)
    verdicts = None
    if known_words is not None:
        verdicts = line_end_verdicts([p for page in pages for p in hyphen_candidates(page.blocks)], known_words)
    known = None if verdicts is None else (lambda head, tail, hyphenated: verdicts.get((head, tail, hyphenated)))
    for page in pages:
        finish_blocks(page, known)
    return pages


# ---------------------------------------------------------------------------
# Typography
# ---------------------------------------------------------------------------

_TIGHT_PUNCT = re.compile(r"(?<=[^\W\d_])([;!?]|:(?!//))(?=\s|$)")
_SPACED_PUNCT = re.compile(r"(?<=[^\W_]) [;:!?](?=\s|$)")
_TIGHT_AFTER = re.compile(r"(?<= )([;:])(?=[^\W_])")
_TIGHT_PERCENT = re.compile(r"(?<=\d)%")
_SPACED_PERCENT = re.compile(r"\d %")


def french_spacing(texts):
    """Spaces before « ; : ! ? % » restored where the OCR dropped them.

    Only for documents that put a space there themselves (French
    typography): at least 3 spaced signs and twice as many spaced as tight
    ones.  An English text (« Note: ») is left alone.
    """
    whole = "\n".join(texts)
    spaced, tight = len(_SPACED_PUNCT.findall(whole)), len(_TIGHT_PUNCT.findall(whole))
    fix_punct = spaced >= 3 and spaced >= 2 * tight
    spaced_pc, tight_pc = len(_SPACED_PERCENT.findall(whole)), len(_TIGHT_PERCENT.findall(whole))
    fix_percent = spaced_pc >= 2 and spaced_pc >= 2 * tight_pc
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
