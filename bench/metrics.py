"""Text metrics for the OCR bench (standard library only).

Written for the audit of OCR 1.0.6; 1.1.0 adds ``strip_page_markers`` (the
« === Page n/m === » lines of the tool are not part of the documents).

CER / WER: Levenshtein distance (bit-parallel, Myers/Hyyrö) on normalised text,
divided by the reference length.  Normalisation is lenient on typography only:
apostrophes ’ → ', dashes −–— → -, NBSP → space, bullet glyphs and stand-alone
dashes removed, whitespace collapsed.  Case, accents, digits and punctuation
are kept (they matter to the user).

Other measures:
  bow_f1       order-free word F1 (multiset) – recognition quality alone
  order        LCS(ref words, hyp words) / |ref ∩ hyp| – 1.0 = reading order kept
  brk_recall   fraction of reference unit boundaries (heading / paragraph / list item /
               table row) where the output has a line break
  brk_prec     fraction of output line breaks that fall on a reference unit boundary
               (1.1.1: a break is judged next to an aligned word, so a lost « ; » or
               « : » at the end of a line no longer makes a right break count as wrong;
               see ``breaks_found``)
  cut_words    « obli- gatoire »-like residues (letter, hyphen, space, lowercase letter)
  hyphens_kept (1.1.2) words of the output with a hyphen whose joined form is a word of the
               reference and whose hyphenated form is not (« seule-ment » for « seulement »):
               a line-end hyphen kept by mistake
  footers      footer / page-number lines left in the output
"""

import collections
import difflib
import re
import unicodedata

_APOS = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "`": "'", "−": "-", "–": "-", "—": "-", "‐": "-",
                       "\u00a0": " ", "\u202f": " ", "\u2009": " ", "\u00ad": ""})
_BULLETS = re.compile(r"(?<!\S)[•·▪◦●■\-]+(?!\S)")


_PAGE_MARKER = re.compile(r"^=== Page \d+/\d+ ===$", re.MULTILINE)


def strip_page_markers(text):
    """The text without the tool's page markers (lines and form feeds)."""
    return _PAGE_MARKER.sub("", text.replace("\f", "\n"))


def normalise(text):
    text = unicodedata.normalize("NFC", text or "").translate(_APOS)
    text = _BULLETS.sub(" ", text)
    return text


def flat(text):
    return " ".join(normalise(text).split())


def words(text):
    return normalise(text).split()


def levenshtein(a, b):
    """Edit distance between two sequences (bit-parallel, any length)."""
    if len(a) < len(b):
        a, b = b, a
    m = len(b)
    if m == 0:
        return len(a)
    # pattern = b (shorter), text = a
    peq = {}
    for i, c in enumerate(b):
        peq[c] = peq.get(c, 0) | (1 << i)
    mask = (1 << m) - 1
    last = 1 << (m - 1)
    pv, mv, score = mask, 0, m
    for c in a:
        eq = peq.get(c, 0)
        xv = eq | mv
        xh = (((eq & pv) + pv) ^ pv) | eq
        ph = mv | (~(xh | pv) & mask)
        mh = pv & xh
        if ph & last:
            score += 1
        elif mh & last:
            score -= 1
        ph = ((ph << 1) | 1) & mask
        mh = (mh << 1) & mask
        pv = mh | (~(xv | ph) & mask)
        mv = ph & xv
    return score


def lcs_length(a, b):
    """Length of the longest common subsequence (bit-parallel)."""
    if not a or not b:
        return 0
    m = len(a)
    s = {}
    for i, c in enumerate(a):
        s[c] = s.get(c, 0) | (1 << i)
    mask = (1 << m) - 1
    v = mask
    for c in b:
        u = v & s.get(c, 0)
        v = ((v + u) | (v - u)) & mask
    return m - bin(v).count("1")


def _ids(seq_a, seq_b):
    table = {}
    return [table.setdefault(w, len(table)) for w in seq_a], [table.setdefault(w, len(table)) for w in seq_b]


def unit_words(units):
    """Reference words with a flag 'unit boundary after this word'."""
    out = []
    for unit in units:
        ws = words(unit)
        for k, w in enumerate(ws):
            out.append((w, k == len(ws) - 1))
    return out


def hyp_words(text):
    """Output words with a flag 'line break after this word'."""
    out = []
    for line in normalise(text).split("\n"):
        ws = line.split()
        for k, w in enumerate(ws):
            out.append((w, k == len(ws) - 1))
    return out


BREAK_WINDOW = 3


def breaks_found(source, other, mapping):
    """Count the breaks of ``source`` and how many of them ``other`` also has.

    ``source`` and ``other`` are lists of (word, break after) and ``mapping``
    aligns source word indexes to other word indexes.  A break after source
    word i is judged when word i or word i + 1 is aligned: it is found when
    ``other`` breaks between the aligned neighbours (at most BREAK_WINDOW words
    apart).  A word lost or misread at the end of a line (« 2026 : » read
    « 2026 », « 1) » read « 1). ») therefore does not turn a right break into a
    wrong one, as it did up to 1.1.0, where only breaks on two equal words
    were judged.
    """
    previous, last = [], None
    for i in range(len(source)):
        last = mapping.get(i, last)
        previous.append(last)
    following, nxt = [None] * len(source), None
    for i in range(len(source) - 1, -1, -1):
        nxt = mapping.get(i, nxt)
        following[i] = nxt
    total = found = 0
    for i in range(len(source) - 1):
        if not source[i][1] or (i not in mapping and i + 1 not in mapping):
            continue
        low, high = previous[i], following[i + 1]
        if low is None or high is None or high <= low:
            continue
        total += 1
        if high - low > BREAK_WINDOW:
            low, high = (low, low + 1) if i in mapping else (high - 1, high)
        found += any(other[t][1] for t in range(low, high))
    return total, found


def page_scores(units, hyp, footers=()):
    ref_text = " ".join(units)
    r_chars, h_chars = flat(ref_text), flat(hyp)
    r_w, h_w = words(ref_text), words(hyp)
    a, b = _ids(r_w, h_w)
    char_errors = levenshtein(r_chars, h_chars)
    word_errors = levenshtein(a, b)
    rc, hc = collections.Counter(r_w), collections.Counter(h_w)
    common = sum((rc & hc).values())
    lcs = lcs_length(a, b)
    # structure: align words, compare break flags on matched words
    rw, hw = unit_words(units), hyp_words(hyp)
    sm = difflib.SequenceMatcher(None, [w for w, _ in rw], [w for w, _ in hw], autojunk=False)
    to_hyp, to_ref = {}, {}
    for block in sm.get_matching_blocks():
        for k in range(block.size):
            to_hyp[block.a + k] = block.b + k
            to_ref[block.b + k] = block.a + k
    ref_breaks, hit = breaks_found(rw, hw, to_hyp)
    hyp_breaks, good = breaks_found(hw, rw, to_ref)
    cut = len(re.findall(r"[^\W\d_]- [a-zà-ÿ]", normalise(hyp)))
    bare = lambda w: w.strip(".,;:!?()[]«»\"'")
    ref_set = {bare(w) for w in r_w}
    kept = sum(1 for w in map(bare, h_w)
               if "-" in w.strip("-") and w not in ref_set and w.replace("-", "") in ref_set)
    lines = [l.strip() for l in hyp.splitlines() if l.strip()]
    foot = 0
    for f in footers:
        nf = flat(f)
        if not nf:
            continue
        pattern = re.compile(r"(?<!\S)" + re.escape(nf) + r"(?!\S)")
        short = len(nf) <= 12  # page numbers: only count short lines (not body text)
        if any(pattern.search(flat(l)) and (not short or len(flat(l)) <= 40) for l in lines):
            foot += 1
    return {
        "ref_chars": len(r_chars), "char_errors": char_errors,
        "ref_words": len(r_w), "hyp_words": len(h_w), "word_errors": word_errors,
        "common": common, "lcs": lcs,
        "ref_breaks": ref_breaks, "hit_breaks": hit, "hyp_breaks": hyp_breaks, "good_breaks": good,
        "cut_words": cut, "hyphens_kept": kept, "footers_left": foot,
    }


def aggregate(rows):
    tot = collections.Counter()
    for r in rows:
        tot.update(r)
    def ratio(a, b):
        return a / b if b else float("nan")
    prec = ratio(tot["common"], tot["hyp_words"])
    rec = ratio(tot["common"], tot["ref_words"])
    return {
        "CER": ratio(tot["char_errors"], tot["ref_chars"]),
        "WER": ratio(tot["word_errors"], tot["ref_words"]),
        "BoW_F1": 2 * prec * rec / (prec + rec) if prec + rec else 0.0,
        "order": ratio(tot["lcs"], tot["common"]),
        "brk_recall": ratio(tot["hit_breaks"], tot["ref_breaks"]),
        "brk_prec": ratio(tot["good_breaks"], tot["hyp_breaks"]),
        "cut_words": tot["cut_words"],
        "hyphens_kept": tot["hyphens_kept"],
        "footers_left": tot["footers_left"],
        "pages": len(rows),
    }


if __name__ == "__main__":
    import random
    def dp(a, b):
        prev = list(range(len(b) + 1))
        for i, x in enumerate(a, 1):
            cur = [i]
            for j, y in enumerate(b, 1):
                cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
            prev = cur
        return prev[-1]
    def lcs_dp(a, b):
        prev = [0] * (len(b) + 1)
        for x in a:
            cur = [0]
            for j, y in enumerate(b, 1):
                cur.append(prev[j - 1] + 1 if x == y else max(prev[j], cur[j - 1]))
            prev = cur
        return prev[-1]
    rnd = random.Random(1)
    for _ in range(500):
        a = "".join(rnd.choice("abcde") for _ in range(rnd.randint(0, 90)))
        b = "".join(rnd.choice("abcdef") for _ in range(rnd.randint(0, 90)))
        assert levenshtein(a, b) == dp(a, b), (a, b, levenshtein(a, b), dp(a, b))
        assert lcs_length(a, b) == lcs_dp(a, b)
    print("metrics self-test OK")
