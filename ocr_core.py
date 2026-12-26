"""Pure text processing for the OCR pipeline (standard library only).

Everything here is deterministic and free of I/O so that it can be unit
tested with the system Python, without PaddleOCR, Ollama or GTK.

The page layout is done by ``ocr_layout``.  ``clean_page`` and the
classification footer pattern are still those of the original
``ocr_script.sh`` (V5), byte for byte; the V5 layout algorithm was replaced
in 1.1.0 (it lost the reading order of skewed or two-column pages).
"""

import difflib
import itertools
import json
import re
import unicodedata
from pathlib import Path

import ocr_layout
from ocr_language import ENGLISH, FRENCH

MAX_CORRECTIONS = 10
MAX_FIELD_LENGTH = 100

# ---------------------------------------------------------------------------
# Layout (PaddleOCR boxes -> blocks -> text), see ocr_layout
# ---------------------------------------------------------------------------

PAGE_MARKERS = ("line", "formfeed", "none")


def build_pages(raw_pages, known_words=None, markdown=False, french_spacing=True, language=FRENCH):
    """Analysed pages and their texts (plain text or Markdown).

    ``raw_pages``: PaddleOCR results as given by ``ocr_pipeline.raw_result``
    (texts, scores, boxes, polygons, image size).  ``known_words(words)``
    returns the words known to the dictionaries, for the words cut at a line
    end and the misread words (``repair_words``); None when no dictionary is
    available.  ``language``: language of the document (``ocr_language``),
    whose rules are applied.  Returns ``(pages, texts)``; ``page.word_fixes`` lists the
    words corrected on each page.
    """
    pages = ocr_layout.analyse_document(raw_pages, known_words, language)
    texts = [ocr_layout.render_markdown(p) if markdown else ocr_layout.render_text(p) for p in pages]
    texts = [_SPACE_RUNS.sub(" ", t) for t in texts]
    if french_spacing:
        texts = ocr_layout.french_spacing(texts)
    texts = [t.strip() + "\n" if t.strip() else "" for t in texts]
    # Only on the pages read by the OCR, not on the exact text of a digital PDF.
    scanned = [n for n, raw in enumerate(raw_pages) if raw.get("source") != "pdf"]
    for n in scanned:
        texts[n], pages[n].speck_dots = drop_speck_dots(texts[n], known_words, language)
        ordinals = []
        if language is ENGLISH:  # before the numbers: the “s” of “196os” is no 5
            texts[n], ordinals = repair_ordinals(texts[n])
        texts[n], pages[n].number_fixes = repair_numbers(texts[n])
        pages[n].number_fixes += ordinals
    sure = {word for n in scanned for item in pages[n].items if item.score >= CERTAIN_SCORE
            for word in words_of(item.text)}
    repaired, fixes = repair_words([texts[n] for n in scanned], known_words, sure, language)
    for n, text in zip(scanned, repaired):
        pages[n].word_fixes = [(w, r) for w, r in fixes.items() if _whole_word(w).search(texts[n])]
        texts[n] = text
    return pages, texts


_SPACE_RUNS = re.compile(r"(?<=\S) {2,}(?=\S)")

# Specks of a very damaged page read as full stops between two words: see
# ``dot_abbreviations`` and ``glue_words`` in ocr_language.
_ADDRESS_ENDINGS = frozenset("""
    ch com org net fr de it eu info io be li at uk us gov edu int tv fm app dev ai swiss admin pdf doc docx odt xls xlsx
    ods csv txt rtf jpg jpeg png tif tiff gif svg html htm xml json yml yaml zip gz tar deb rpm py sh bat
    exe js css md log ini cfg conf odp ppt pptx mp3 mp4 wav
    """.split())
_GLUED_DOT = re.compile(r"(?<![\w.@/:-])([^\W\d_]{2,})\.([^\W\d_]{2,})(?![\w@/-]|\.\w)")
_SPACED_DOT = re.compile(r"(?<![\w.@/:-])([^\W\d_]{2,})\. (?=((?:[^\W\d_]{1,2}['’])?[^\W\d_]{2,})(?![\w@/-]|\.\w))")
_LONE_DOTS = re.compile(r"(?<=[^\W\d_]) \.(?: \.)* (?=[^\W\d_])")
_WORD_BEFORE = re.compile(r"(?<![\w'’-])([^\W\d_]+)(?:\s+|['’])$")


# Letters read for digits in a number, typically with old-style figures
# (Garamond, Georgia: “2o25”, “53o”, “I402”, “384l2”, “212 ooo”).
_NUMBER_CHUNK = re.compile(r"(?<![\w'’.,/:-])[0-9oOIilsS]+(?:[.,'’/:][0-9oOIilsS]+)*(?![\w'’/-]|[.,:][\w])")
_NUMBER_PARTS = re.compile(r"([.,'’/:])")
# A number in groups of three digits separated by spaces (“4 850 000”),
# whose zeros may be read as o: “212 ooo”, “75o ooo”, “2 6oo”.
_SPACED_NUMBER = re.compile(r"(?<![\w'’.,/:-])[0-9oO]{1,3}(?: [0-9oO]{3})+(?![\w'’/-]|[.,:][\w])")
_PERCENT_AFTER = re.compile(r" ?[%‰]")
# A group of a number written with spaces: digits before (“384 I20”) or a
# group of three digits after (“I01 210”).
_GROUP_BEFORE = re.compile(r"(?<![\w'’.,/:-])\d{1,3} $")
_GROUP_AFTER = re.compile(r" \d{3}(?![\w'’/-]|[.,:]\w)")
# A letter first is a digit only in a number of this many characters at least
# (“I402” → “1402”, a year or a count in thousands); shorter, it is a
# code (“I1”, “O12”, “i10”).
NUMBER_WITH_LETTER_FIRST = 4


def _repair_number_part(part, digits_in_chunk, numeric, first=True):
    """``part`` of a number with its letters read for digits replaced, or None.

    ``numeric``: the context says it is a number (“… %”); ``first``: the
    part starts the token (not after “.”, “/”… inside a number).
    """
    digits = sum(c.isdigit() for c in part)
    letters = len(part) - digits
    zeros_only = len(part) >= 3 and all(c.isdigit() or c in "oO" for c in part) and (
        part[0].isdigit() or all(c in "0oO" for c in part))  # “6oo”, “oo0”; not “O12”
    if not letters or not digits or (letters > digits and not zeros_only and not numeric):
        return None
    head = len(part) - len(part.lstrip("oOIilsS"))  # letters before the first digit
    if first and not numeric and not zeros_only and (head > 1 or (head == 1 and len(part) < NUMBER_WITH_LETTER_FIRST)):
        return None  # a code: “ISO9001”, “I1”, “O12”, “i10”, “S10”
    chars = list(part)
    changed = False
    sure = digits_in_chunk >= 2 or zeros_only or numeric
    for i, char in enumerate(chars):
        if char in "oOIi" and sure:
            chars[i] = "0" if char in "oO" else "1"
            changed = True
    for i, char in enumerate(chars):  # inside the number only (“12l” may be 12 litres)
        inside = 0 < i < len(chars) - 1 and chars[i - 1].isdigit() and chars[i + 1].isdigit()
        if char in "lsS" and inside:
            chars[i] = "1" if char == "l" else "5"
            changed = True
    if changed:  # a number misread elsewhere: its last or first “s” is a 5 too (“2o2s”)
        for i in (0, len(chars) - 1):
            if chars[i] in "sS":
                chars[i] = "5"
    result = "".join(chars)
    return result if result.isdigit() else None


# English ordinals whose digits were read as letters (“the Sth of each month”,
# “the lst quarter”, “2lst May”, “May ist”).  Without any digit left, the token is an
# ordinal only next to an article, a month or “of” (“Sth”, “Ist” alone may be
# a name or a German word).
_MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|december|"
           "jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec")
_ORDINAL = re.compile(r"(?<![\w'’.,/:-])([0-9lIiSOo]{1,3})(st|nd|rd|th)(?![\w'’-])")
_ORDINAL_BEFORE = re.compile(rf"(?<![\w'’-])(?:the|{_MONTHS})\.? $", re.IGNORECASE)
_ORDINAL_AFTER = re.compile(rf" (?:of|{_MONTHS})(?![\w'’-])", re.IGNORECASE)
_LETTERS_TO_DIGITS = str.maketrans("lIiSsOo", "1115500")
# English decades (“the 196os”, “the I990s”, “the 19sos”): their last “s” is no digit.
_DECADE = re.compile(r"(?<![\w'’.,/:-])([1lIi][5-9]|2[0oO])([0-9oOsS])[0oO]s(?![\w'’-])")


def _ordinal_suffix(number):
    if number % 100 in (11, 12, 13):
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")


def repair_ordinals(text):
    """``(text, fixes)``: English ordinals and decades read with letters
    repaired (“Sth” → “5th”, “lst” → “1st”, “2lst” → “21st”, when the
    number agrees with its ending; “196os” → “1960s”)."""
    fixes = []

    def decade(match):
        new = (match.group(1) + match.group(2)).translate(_LETTERS_TO_DIGITS) + "0s"
        if new != match.group():
            fixes.append((match.group(), new))
        return new

    def replace(match):
        body, suffix = match.groups()
        digits = body.translate(_LETTERS_TO_DIGITS)
        if body == digits or digits[0] == "0" or _ordinal_suffix(int(digits)) != suffix:
            return match.group()
        if not any(c.isdigit() for c in body) and not (_ORDINAL_BEFORE.search(match.string[:match.start()])
                                                       or _ORDINAL_AFTER.match(match.string, match.end())):
            return match.group()
        fixes.append((match.group(), digits + suffix))
        return digits + suffix

    return _ORDINAL.sub(replace, _DECADE.sub(decade, text)), fixes


def repair_numbers(text):
    """``(text, fixes)``: numbers whose digits were read as letters repaired.

    A number made of digits and of letters that look like them (o, O → 0;
    I, i → 1; l, s, S → 1, 5 inside the number), with no more letters than
    digits: “2o25” → “2025”, “53o” → “530”, “I402” → “1402”,
    “384l2” → “38412”.  “o”, “O”, “I” and “i” need two digits
    in the number (“O2”, “1I” and “i7” stay), or a number made of
    digits and o only (“6oo” → “600”), or a percentage (“1i %” →
    “11 %”).  A letter before the first digit makes a code (“I1”,
    “O12”, “i10”, “ISO9001”), unless the number has
    NUMBER_WITH_LETTER_FIRST characters or more (“I402”) and a single
    such letter, is a percentage, or is a group of three of a number
    written with spaces (“384 I20”, “I01 210”).  The groups of three digits of a
    number written with spaces, apostrophes, commas or dots may be all o
    (“212 ooo” → “212 000”, “385,ooo” → “385,000”).
    A word with any other letter is not a number and stays (“1er”,
    “10h30”, “A4”, “CO2”, “MP3”, “2CV”), and so does a part left
    with a letter (“12l”, “1990s”).
    """
    fixes = []

    def spaced(match):
        chunk = match.group()
        groups = chunk.split(" ")
        if not any(c.isdigit() for c in groups[0]) or chunk.replace(" ", "").isdigit():
            return chunk
        if any(not g.isdigit() and not g[0].isdigit() and g.strip("oO0") for g in groups):
            return chunk  # “12O O12”: a group that starts with a letter is all zeros (“212 ooo”)
        new = " ".join(g.replace("o", "0").replace("O", "0") for g in groups)
        fixes.append((chunk, new))
        return new

    def replace(match):
        chunk = match.group()
        parts = _NUMBER_PARTS.split(chunk)
        digits_in_chunk = sum(c.isdigit() for c in chunk)
        if not digits_in_chunk or not any(c.isalpha() for c in chunk):
            return chunk
        numeric = _PERCENT_AFTER.match(match.string, match.end()) is not None or (
            len(parts) == 1 and len(chunk) <= 3 and (_GROUP_AFTER.match(match.string, match.end()) is not None or (
                len(chunk) == 3 and _GROUP_BEFORE.search(match.string, 0, match.start()) is not None)))
        out = []
        for k, part in enumerate(parts):
            if k % 2 or part.isdigit():
                out.append(part)
                continue
            if k and len(part) == 3 and not part.strip("oO") and parts[k - 1] in "'’,." and 1 <= len(parts[k - 2]) <= 3:
                repaired = "000"  # “385,ooo”
            else:
                repaired = _repair_number_part(part, digits_in_chunk, numeric, first=k == 0)
            if repaired is None:
                return chunk
            out.append(repaired)
        new = "".join(out)
        if new != chunk:
            fixes.append((chunk, new))
        return new

    text = _SPACED_NUMBER.sub(spaced, text)
    return _NUMBER_CHUNK.sub(replace, text), fixes


def _elided(word):
    return re.sub(r"^[^\W\d_]{1,2}['’]", "", word)


def _in_a_sentence(text, glued, language):
    """A word glued to the next by a dot (``glued``, _GLUED_DOT) is in a
    sentence: one of the two words, or the word before them, is a function
    word (“qui.suit”, “la terrasse.couverte”), not a name or a file name
    after a noun (“le fichier budget.final”, “le site ville.sion”)."""
    before = _WORD_BEFORE.search(text, 0, glued.start())
    words = [glued.group(1), glued.group(2)] + ([before.group(1)] if before else [])
    return any(_elided(word).casefold() in language.glue_words for word in words)


def drop_speck_dots(text, known_words, language=FRENCH):
    """``(text, count)``: full stops read on specks between two words removed.

    A dot glued between two words known to the dictionaries, in a sentence:
    one of them, or the word before them, is a function word (“qui.suit”,
    “l'état.des”, “sur la terrasse.couverte”), or followed by a space and
    a word that starts in lower case (“saison. d'estivage”), or standing
    alone between two words (“pour . la”), is a speck: not after an
    abbreviation (``dot_abbreviations``: “etc.”, “sept.”, “max.”; “p.
    ex.”: a single letter), nor in an address, a file name or a name
    (“vs.ch”, “rapport.pdf”, “budget.final”, a mail, “www…”), nor
    between numbers.  Needs the
    dictionaries (``known_words``); without them the text is unchanged.
    """
    if known_words is None:
        return text, 0
    glued = [m for m in _GLUED_DOT.finditer(text)
             if m.group(2)[0].islower() and m.group(2).casefold() not in _ADDRESS_ENDINGS
             and m.group(1).casefold() not in language.dot_abbreviations and _in_a_sentence(text, m, language)]
    spaced = [m for m in _SPACED_DOT.finditer(text)
              if m.group(2)[0].islower() and m.group(1).casefold() not in language.dot_abbreviations]
    asked = {w for m in glued for w in (m.group(1), m.group(2))}
    asked |= {w for m in spaced for w in (m.group(1), _elided(m.group(2)))}
    known = (known_words(sorted(asked)) or set()) if asked else set()
    cuts = [(m.end(1), " ") for m in glued if m.group(1) in known and m.group(2) in known]
    cuts += [(m.end(1), "") for m in spaced if m.group(1) in known and _elided(m.group(2)) in known]
    count = len(cuts)
    for position, replacement in sorted(cuts, reverse=True):
        # the dot (and, glued, nothing else) is replaced: “qui.suit” → “qui suit”
        text = text[:position] + replacement + text[position + 1:]
    text, lone = _LONE_DOTS.subn(" ", text)
    return text, count + lone


# A word with letters whose sign its language never uses (``letters`` in
# ocr_language: “ę” in French, any accent in English) is misread, or a name.
# A word of at most this many letters with signs foreign to its language is
# repaired only to its base form or an accent of the language (“nę” → “ne”);
# longer words may also have a letter next to the sign spoilt by the same
# stain (“ębviron” → “environ”, “prodlíts” → “produits”).  In a
# capitalised word, only next to a sign below the letter: next to a sign
# above, a name becomes a French word too easily (“Martínez” →
# “Marginez”, “Käslin” → “Kaolin”).
FOREIGN_STAIN_MIN_LETTERS = 5
# A capitalised word is a name (“Bašić”, “Bär”, “Kaya”): beyond an
# accent changed (“Élle” → “Elle”), it is changed (signs foreign to
# its language, OCR confusion) only from this many letters, or into a word of
# ``sentence_words`` (ocr_language), besides the other conditions (_may_be_changed,
# _name_may_become).  Measured on 240 foreign names with signs:
# losing them, 14 become a French word (“Bär” → “Bar”, “Marín” →
# “Marin”, “Țara” → “Tara”, “Siniša” → “Sinisa”, a past tense
# of “siniser”), all of 6 letters or fewer.
NAME_CHANGE_MIN_LETTERS = 7
# Canonical combining classes (Unicode) of the signs set above a letter.
_ABOVE_CLASSES = {214, 216, 228, 230, 232, 234}


def foreign_base(letter, language=FRENCH):
    """Base letter of a Latin letter whose sign the language never uses
    (“ș”, “ř”, “ę”, “ó”, “ļ” in French: the stain of a scan read as a
    sign), or None (a letter of the language, or a letter without a base:
    “ł”, “đ”)."""
    lower = letter.lower()
    if lower in language.letters:
        return None
    base = unicodedata.normalize("NFD", lower)[:1]
    if base == lower or not "a" <= base <= "z":
        return None
    return base.upper() if letter.isupper() else base


def _sign_above(letter):
    """The foreign sign of ``letter`` is above it (“ú”, “ó”, “ř”), not
    below (“ę”, “ș”, “ļ”)."""
    return any(unicodedata.combining(mark) in _ABOVE_CLASSES for mark in unicodedata.normalize("NFD", letter)[1:])


def has_foreign_sign(word, language=FRENCH):
    """``word`` has a letter whose sign the language never uses (foreign_base)."""
    return any(foreign_base(letter, language) for letter in word)


def foreign_variants(word, language=FRENCH):
    """``(base, forms, accented)`` for a word with letters whose sign the
    language never uses, or ``(None, set(), set())``:

    - ``base``: each such letter replaced by its base letter (“prófęssionnel”
      → “professionnel”);
    - ``forms``: each such letter replaced by its base or, when its sign is
      above it, by an accent of the language (“clótures” → “clôtures”); a
      sign below a letter is a stain under it (“votrę” → “votre”).  In
      words of FOREIGN_STAIN_MIN_LETTERS letters or more, a lower-case
      letter next to the sign may also be another one (“ębviron” →
      “environ”), in a capitalised word only next to a sign below;
    - ``accented``: the forms where every letter with a sign above it that
      the language can accent has such an accent (“oú” → “où”): an accent
      read in the wrong direction is the usual misreading (none in English)."""
    spots = [i for i, letter in enumerate(word) if foreign_base(letter, language)]
    if not spots:
        return None, set(), set()
    choices, accentable = [], []
    for i, letter in enumerate(word):
        base = foreign_base(letter, language)
        if base is None:
            choices.append((letter,))
            continue
        group = next((g for g in language.accent_groups if base.lower() in g), base.lower())
        if not _sign_above(letter):
            group = group[0]
        elif len(group) > 1:
            accentable.append(i)
        choices.append(tuple(c.upper() if letter.isupper() else c for c in group))
    forms = {"".join(combo) for combo in itertools.product(*choices)}
    base_form = "".join(choice[0] for choice in choices)
    accented = {form for form in forms if accentable and all(form[i] != base_form[i] for i in accentable)}
    if sum(c.isalpha() for c in word) >= FOREIGN_STAIN_MIN_LETTERS:
        capital = word[:1].isupper()
        near = {j for i in spots if not (capital and _sign_above(word[i])) for j in (i - 1, i + 1)
                if 0 <= j < len(word) and word[j].islower() and not foreign_base(word[j], language)}
        forms |= {base_form[:j] + other + base_form[j + 1:] for j in near for other in language.stain_letters
                  if other != base_form[j]}
    forms.discard(word)
    return base_form, forms, accented


# Letters the OCR takes for one another on a photocopy (“informatlon”,
# “accuell”, “rendez-yous”, “elassé”, “suppiéante”, “concermées”).
_CONFUSIONS = (("l", "i"), ("i", "l"), ("I", "l"), ("l", "I"), ("rn", "m"), ("m", "rn"), ("cl", "d"),
               ("d", "cl"), ("c", "e"), ("e", "c"), ("v", "y"), ("y", "v"), ("m", "n"), ("n", "m"))
_DIGIT_CONFUSIONS = (("0", "o"), ("1", "l"), ("1", "i"))
# Shorter words are too often pieces of a word cut by the scan (“nce”, “io”)
# that a confusion turns into another short word.
CONFUSION_MIN_LETTERS = 4
# A line read with this recognition score holds no misread letter: a letter
# read with a doubt lowers the score of its line below it.  Every word
# corrected on the bench comes from a line scored 0.998 or less.
CERTAIN_SCORE = 0.999


def _whole_word(word):
    return re.compile(rf"(?<![\w'’-]){re.escape(word)}(?![\w'’-])")


def accent_variants(word, language=FRENCH):
    """Forms of ``word`` with one letter changed for another accent of it."""
    variants = set()
    for i, letter in enumerate(word):
        group = next((g for g in language.accent_groups if letter.lower() in g), "")
        for other in group.replace(letter.lower(), ""):
            variants.add(word[:i] + (other.upper() if letter.isupper() else other) + word[i + 1:])
    return variants


def _letters(word):
    """Letters of ``word`` after an elided article or pronoun (“d'informatlon”: 11)."""
    return sum(c.isalpha() for c in re.sub(r"^[^\W\d_]{1,3}['’]", "", word))


def confusion_variants(word, language=FRENCH):
    """Forms of ``word`` with one usual OCR confusion undone (“informatlon” → “information”)."""
    variants = set()
    for wrong, right in _CONFUSIONS + _DIGIT_CONFUSIONS + language.confusions:
        start = word.find(wrong)
        while start != -1:
            variants.add(word[:start] + right + word[start + len(wrong):])
            start = word.find(wrong, start + 1)
    variants.discard(word)
    return variants


_MIXED = re.compile(r"(?<![\w'’])[^\W_]*[^\W\d_][^\W_]*(?![\w'’])")
_COMPOUND = re.compile(r"(?<![\w'’-])[^\W\d_]+(?:['’][^\W\d_]+)*(?:-[^\W\d_]+(?:['’][^\W\d_]+)*)+(?![\w'’-])")


def _with_digit(text):
    """Words of three letters or more with one digit inside (“c0mpte”, “fi1iale”)."""
    return {w for w in _MIXED.findall(text)
            if sum(c.isdigit() for c in w) == 1 and sum(c.isalpha() for c in w) >= 3 and not w[0].isdigit()
            and not w[-1].isdigit()}


def _may_be_changed(word, text):
    """A word with a capital is a name, left as it is, unless each of its
    occurrences may change (_capital_may_change: “Élle est”, “Auçune
    place”); what it may become is then limited (_name_may_become).
    “Le Châble”, “de Sâles”, “Zürich”, “Bašić Amra”, “Mme Bašić”
    stay."""
    if not word[:1].isupper():
        return True
    starts = [m.start() for m in _whole_word(word).finditer(text)]
    return bool(starts) and all(_capital_may_change(text, start, word) for start in starts)


def _name_may_become(word, fix, language):
    """A capitalised ``word`` starting sentences may become ``fix``: it has
    NAME_CHANGE_MIN_LETTERS letters or more, or ``fix`` is a grammatical
    word of ``sentence_words`` (“Mals” → “Mais”, “Puls” → “Puis”), or
    only an accent changes (“Élle” → “Elle”, “Auçune” → “Aucune”;
    not a sign foreign to the language: “Bär”, “Šala”, “Kaya” stay)."""
    if not word[:1].isupper() or _letters(word) >= NAME_CHANGE_MIN_LETTERS or fix.lower() in language.sentence_words:
        return True
    return not has_foreign_sign(word, language) and fix in accent_variants(word, language)


def _own_accents(word, language):
    """For a capitalised word of NAME_CHANGE_MIN_LETTERS letters or more
    whose only signs foreign to its language are accents above a letter that
    the language accents too (“Bátiments”): its forms with French accents in
    their place (“Bâtiments”, “Bàtiments”), else an empty set.  Such a
    word is a common noun in a title wherever it stands when one of these
    forms is a French word; a name keeps its accent (“Martínez”,
    “Sánchez”, “Ibáñez”: no French word)."""
    if not word[:1].isupper() or _letters(word) < NAME_CHANGE_MIN_LETTERS:
        return set()
    spots = [letter for letter in word if foreign_base(letter, language)]
    if not spots or not all(_sign_above(letter) and any(foreign_base(letter, language).lower() in group
                                                        for group in language.accent_groups) for letter in spots):
        return set()
    return foreign_variants(word, language)[2]


def _capital_may_change(text, start, word):
    """The occurrence of the capitalised ``word`` at ``start`` may become an
    ordinary word: it starts a sentence, and the sentence goes on, after a
    space, with a lower-case word or a number (“Auçune place”, “Ębviron
    300 personnes”), not with a name, a punctuation mark, a column or the
    end of the line (“Présents : Kaya Ana”, “Bär, Sion”, “Mušić<tab>
    Amra”): a name in a list, a heading, a signature."""
    if not _starts_sentence(text[:start]):
        return False
    after = re.match(r" +(\S)", text[start + len(word):])
    return bool(after) and (after.group(1).isdigit() or after.group(1).islower())


def _foreign_fix(base, accented, hits, known_words):
    """The known form of a word with signs foreign to its language
    (foreign_variants), among the ``hits`` that the main dictionary knows
    (in lower case): the only one with French accents in place of the signs
    above its letters (“oú” → “où”, not “ou”; “clótures” →
    “clôtures”), else the base form (“prófęssionnel” →
    “professionnel”), else the only one (“ębviron” → “environ”),
    else None (two accents possible, or no French word: never a word of
    another dictionary, “Bašić” → “Basic”).  A ``known_words`` that
    cannot tell the main dictionary apart (no ``main_only`` option: one word
    list) is taken as such."""
    main = ocr_layout.known_in_main(known_words, sorted({h.lower() for h in hits})) if hits else set()
    pool = hits if main is None else [h for h in hits if h.lower() in main]
    with_accents = [h for h in pool if h in accented]
    if with_accents:
        return with_accents[0] if len(with_accents) == 1 else None
    if base in pool:
        return base
    return pool[0] if len(pool) == 1 else None


# Determiners, the second of two English words that the OCR glues (“ofthe”).
_GLUED_SECOND = {"the", "a", "this", "that", "these", "those", "his", "her", "their", "our", "your"}


def _two_glued_words(word, language):
    """“of the” for “ofthe”: an unknown word made of a function word and a
    determiner, whose space the OCR dropped; else None.  Never a capitalised
    word (a name), nor two other words (“paywall”, “todo”, “init”)."""
    if not word.islower():
        return None
    for k in range(2, len(word)):
        if word[:k] in language.glue_words and word[k:] in _GLUED_SECOND:
            return f"{word[:k]} {word[k:]}"
    return None


def repair_words(texts, known_words, sure_words=(), language=FRENCH):
    """Words misread by the OCR, corrected with the dictionaries alone.

    A word unknown to the dictionaries (selected like the words sent to the
    LLM: no acronym, no name introduced by a title), not read with certainty
    (``sure_words``: the words of lines scored CERTAIN_SCORE or more), is
    replaced at all its occurrences when exactly one form at one change is
    known: one accent changed (“survéillance” → “surveillance”, “n'à”
    → “n'a”, “Auçune” → “Aucune”) or one usual OCR confusion undone
    (“informatlon” → “information”, “rendez-yous” → “rendez-vous”,
    “elassé” → “classé”, “c0mpte” → “compte”).  Nothing is done when
    two forms are possible (“dü”: “du” or “dû”).  A word with letters
    whose sign its language never uses (“penșion”, “přivé”, “clótures”)
    takes the word of the language with these letters plain or with one of its
    accents (foreign_variants, _foreign_fix), never a word of another
    dictionary.
    A capitalised word is a name and stays (“Le Châble”, “Sâles”,
    “Zürich”, “Nadla”, “Bašić”) unless each of its occurrences starts
    a sentence that goes on in lower case (_may_be_changed); beyond an
    accent, a capitalised word (foreign signs, OCR confusion) must have
    NAME_CHANGE_MIN_LETTERS letters or more, or become a grammatical word
    of ``sentence_words`` (“Volci” → “Voici”, _name_may_become).  It then
    only becomes an ordinary word (known in lower case to the main
    dictionary), and only where it starts such a sentence: each occurrence
    is checked again.  Wherever it stands, a long capitalised word whose
    foreign signs are accents above a letter French accents too takes the
    French accent when that gives a French word (“Programme Hópitaux” →
    “Hôpitaux”, _own_accents).  The rules are those of ``language``
    (ocr_language); the examples are French.
    Returns ``(texts, {wrong: right})``.
    """
    if known_words is None:
        return texts, {}
    whole = "\n".join(texts)
    words = set(words_of(whole))
    compounds = set(_COMPOUND.findall(whole))   # “rendez-yous”: hunspell checks the whole
    known = known_words(words | compounds)
    if known is None:
        return texts, {}
    suspicious = suspicious_words(whole, words - set(known))
    candidates = [w for w in suspicious if _may_be_changed(w, whole)]
    candidates += sorted(w for w in (compounds - set(known)) | _with_digit(whole)
                         if _may_be_changed(w, whole) and not _is_protected(w))
    # a word of a title with a foreign accent (“Programme Bátiments”), wherever it stands
    anywhere = {w: _own_accents(w, language) for w in suspicious if w not in candidates and w not in sure_words}
    anywhere = {w: forms for w, forms in anywhere.items() if forms}
    foreign = {word: foreign_variants(word, language) for word in candidates if word not in sure_words}
    foreign = {word: pair for word, pair in foreign.items() if pair[0]}
    foreign.update({word: (None, forms, forms) for word, forms in anywhere.items()})

    def usual_variants(word):
        confused = confusion_variants(word, language) if _letters(word) >= CONFUSION_MIN_LETTERS else set()
        return accent_variants(word, language) | confused

    variants = {word: foreign[word][1] if word in foreign else usual_variants(word)
                for word in list(candidates) + list(anywhere) if word not in sure_words}
    asked = set().union(*variants.values()) if variants else set()
    asked |= {form.lower() for form in asked if form[:1].isupper()}
    found = (known_words(asked) or set()) if asked else set()
    # A capitalised word becomes a word of the main dictionary, never of
    # another one (“Pécs” → “Pecs”, English).
    capitals = sorted({f.lower() for word, forms in variants.items() if word[:1].isupper() for f in forms
                       if f in found})
    main = ocr_layout.known_in_main(known_words, capitals) if capitals else set()
    fixes = {}
    for word, forms in variants.items():
        hits = [f for f in forms if f in found and (not f[:1].isupper() or f.lower() in found)
                and (not f[:1].isupper() or main is None or f.lower() in main)]
        fix = _foreign_fix(foreign[word][0], foreign[word][2], hits, known_words) if word in foreign else (
            hits[0] if len(hits) == 1 else None)
        if fix and (word in anywhere or _name_may_become(word, fix, language)):
            fixes[word] = fix
    if language is ENGLISH:
        fixes.update((word, pair) for word in candidates if word not in fixes and word not in sure_words
                     for pair in [_two_glued_words(word, language)] if pair)
    if not fixes:
        return texts, {}
    pattern = re.compile(r"(?<![\w'’-])(" + "|".join(re.escape(w) for w in sorted(fixes, key=len, reverse=True))
                         + r")(?![\w'’-])")

    def fixed(text):  # occurrence by occurrence: a capitalised word only where it may change
        def replace(match):
            word = match.group(1)
            if word[:1].isupper() and word not in anywhere and not _capital_may_change(text, match.start(1), word):
                return word
            return fixes[word]
        return pattern.sub(replace, text)

    return [fixed(text) for text in texts], fixes


repair_accents = repair_words  # name of 1.1.0


def reconstruct_layout(texts, boxes, scores, polys=None, width=0, height=0):
    """Text of one page from its PaddleOCR boxes (compatibility helper).

    The V5 algorithm (grouping by height over the whole page width, a single
    paragraph rule) is replaced by ``ocr_layout``: skew, columns, lists,
    tables, running headers and footers.  Without dictionaries, a word cut
    at a line end is glued back.
    """
    raw = {"texts": texts, "boxes": boxes, "scores": scores, "polys": polys, "width": width, "height": height}
    _pages, page_texts = build_pages([raw])
    return page_texts[0].rstrip("\n")


# ---------------------------------------------------------------------------
# Mechanical cleaning: classification footers and page numbers
# ---------------------------------------------------------------------------

# Footer reference: Cn + any textual label + Cn + 02, e.g.
# "C2-Standard-C2-02", "C1 Confidential C1 02", "C3-Confidentiel-C3-02".
# The label must contain a letter and the WHOLE line must match, so a
# sentence that merely quotes such a reference is never removed.
FOOTER_PATTERN = re.compile(
    r"^\s*C\s*([1-9])[\s\-–—:|]*"
    r"(?=[A-Za-zÀ-ÖØ-öø-ÿ])"
    r"[A-Za-zÀ-ÖØ-öø-ÿ0-9 .,'’()/&_\-–—:|]{1,60}?"
    r"[\s\-–—:|]*C\s*\1[\s\-–—:|]*0?2"
    r"(?:\s+\d{1,3})?\s*$",
    re.IGNORECASE,
)


def is_footer(line):
    return FOOTER_PATTERN.fullmatch(line.strip()) is not None


def _collapse_blank_lines(lines):
    result = []
    previous_blank = False
    for line in lines:
        if not line.strip():
            if not previous_blank:
                result.append("")
            previous_blank = True
        else:
            previous_blank = False
            result.append(line.rstrip())
    return "\n".join(result).strip()


def clean_page(text):
    """Remove footer references and a page number at the top/bottom of a page.

    Returns ``(clean_text, footers_removed, page_numbers_removed)``.
    ``clean_text`` ends with a newline, or is "" if nothing is left.
    """
    lines = text.splitlines()
    footer_indices = {i for i, line in enumerate(lines) if is_footer(line)}

    # Page edges are computed after the footers are excluded, so that a page
    # number printed just above a footer is also recognised.
    remaining = [i for i, line in enumerate(lines) if i not in footer_indices and line.strip()]
    boundary = {remaining[0], remaining[-1]} if remaining else set()

    kept = []
    page_numbers = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if i in footer_indices:
            continue
        if not stripped:
            kept.append("")
            continue
        if i in boundary and re.fullmatch(r"\d{1,3}", stripped):
            page_numbers += 1
            continue
        kept.append(line)

    result = _collapse_blank_lines(kept)
    return (result + "\n" if result else ""), len(footer_indices), page_numbers


def remove_footer_lines(text):
    """Drop whole-line footer references (final safety pass).

    Returns ``(text, removed_lines)`` where ``removed_lines`` lists the
    removed lines.  The text is otherwise unchanged.
    """
    kept, removed = [], []
    for line in text.split("\n"):
        (removed if is_footer(line) else kept).append(line)
    return "\n".join(kept), removed


# ---------------------------------------------------------------------------
# LLM corrections
# ---------------------------------------------------------------------------

CORRECTIONS_SCHEMA = {
    "type": "object",
    "properties": {
        "corrections": {
            "type": "array",
            "maxItems": MAX_CORRECTIONS,
            "items": {
                "type": "object",
                "properties": {
                    "find": {"type": "string", "maxLength": MAX_FIELD_LENGTH},
                    "replace": {"type": "string", "maxLength": MAX_FIELD_LENGTH},
                },
                "required": ["find", "replace"],
            },
        },
    },
    "required": ["corrections"],
}

# The prompt is written in the language of the document.  The figures of
# bench/README.md were measured with these very texts: do not change them
# without measuring again (bench/run_llm.py).
PROMPT_HEADER = """\
Tu es un correcteur OCR extrêmement conservateur.
Le texte ci-dessous provient de la reconnaissance optique (OCR) d'un document numérisé.
Il peut contenir du français, de l'anglais ou d'autres langues.
Ne traduis jamais et ne reformule jamais le texte.

Les mots listés sont inconnus des dictionnaires. Chacun est soit une erreur
de reconnaissance, soit un mot correct : nom propre, sigle, terme technique,
mot étranger. Propose une correction uniquement si l'erreur OCR est manifeste
et la correction pratiquement certaine (lettres confondues, accent faux, mots
collés). Dans le doute, ne propose rien.

Exemples acceptables :
"intclligence" → "intelligence"
"altérerles" → "altérer les"
"l'lA" → "l'IA"

Ne modifie jamais les noms de personnes ou d'entreprises, les sigles, les
nombres, les dates, les montants, les références ni la ponctuation.

Réponds UNIQUEMENT avec un objet JSON valide :
{"corrections": [{"find": "texte exact présent", "replace": "correction locale"}]}
Si aucune correction n'est nécessaire, réponds exactement : {"corrections": []}

Règles impératives :
- "find" est recopié exactement depuis un extrait et contient le mot examiné ;
- aucune nouvelle ligne dans "find" ou "replace" ;
- correction locale uniquement, jamais une phrase entière ;
- maximum 100 caractères dans chaque champ ;
- maximum 10 corrections au total ;
- ne retourne aucune explication ni Markdown.
"""

PROMPT_HEADER_ENGLISH = """\
You are an extremely conservative OCR proofreader.
The text below comes from the optical character recognition (OCR) of a scanned document.
It may contain English, French or other languages.
Never translate and never rephrase the text.

The listed words are unknown to the dictionaries. Each one is either a
recognition error or a correct word: proper name, acronym, technical term,
foreign word. Suggest a correction only if the OCR error is obvious and the
correction practically certain (confused letters, stray accent, words run
together). When in doubt, suggest nothing.

Acceptable examples:
"intclligence" → "intelligence"
"changethe" → "change the"
"ernployee's" → "employee's"

Never change the names of people or companies, acronyms, numbers, dates,
amounts, references or punctuation.

Answer ONLY with a valid JSON object:
{"corrections": [{"find": "exact text present", "replace": "local correction"}]}
If no correction is needed, answer exactly: {"corrections": []}

Mandatory rules:
- "find" is copied exactly from an excerpt and contains the word examined;
- no new line in "find" or "replace";
- local correction only, never a whole sentence;
- at most 100 characters in each field;
- at most 10 corrections in total;
- return no explanation and no Markdown.
"""
# Header and titles of the parts of the prompt, by language.
_PROMPTS = {
    "fr": (PROMPT_HEADER, "Texte à analyser :", "Mots à examiner :", "Extraits du document :", "« {} »"),
    "en": (PROMPT_HEADER_ENGLISH, "Text to analyse:", "Words to examine:", "Excerpts of the document:", "“{}”"),
}

# Characters of context around a suspicious word in the excerpts sent to the model.
EXCERPT_CONTEXT = 70


def suspicious_words(text, unknown_words):
    """Words of ``text`` that the model should look at: unknown to the
    dictionaries, at least two letters, not an acronym or a brand name (two
    capitals or more: FINMA, SaaS), not a name introduced by a title at each
    of its occurrences (“M. Rochat”: apply_corrections would refuse any
    change), in order of appearance, without repeats."""
    seen, result = set(), []
    for word in words_of(text):
        if word in unknown_words and word not in seen and len(word) >= 2 and not _is_protected(word):
            seen.add(word)
            if word[0].isupper() and _always_after_title(text, word):
                continue
            result.append(word)
    return result


def _always_after_title(text, word):
    starts = [m.start() for m in re.finditer(rf"(?<![\w'’-]){re.escape(word)}(?![\w'’])", text)]
    return bool(starts) and all(_after_title(text[:start]) for start in starts)


def excerpts_for(text, words, context=EXCERPT_CONTEXT):
    """Short passages of ``text`` around each occurrence of ``words``
    (overlapping passages merged, cut at word boundaries, one line each)."""
    spans = []
    for word in words:
        for match in re.finditer(rf"(?<![\w'’-]){re.escape(word)}(?![\w'’-])", text):
            spans.append((max(0, match.start() - context), min(len(text), match.end() + context)))
    spans.sort()
    merged = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    result = []
    for start, end in merged:
        while start > 0 and not text[start - 1].isspace():
            start -= 1
        while end < len(text) and not text[end].isspace():
            end += 1
        result.append(" ".join(text[start:end].split()))
    return result


def build_prompt(text, words=None, language=FRENCH):
    """Prompt for one page: the suspicious ``words`` and the excerpts of
    ``text`` that contain them (the whole text when ``words`` is None),
    written in the ``language`` of the document."""
    header, whole_title, words_title, excerpts_title, quoted = _PROMPTS[language.code]
    if words is None:
        return f"{header}\n{whole_title}\n{text}"
    listed = ", ".join(quoted.format(w) for w in words)
    passages = "\n".join(f"{n}. {excerpt}" for n, excerpt in enumerate(excerpts_for(text, words), 1))
    return f"{header}\n{words_title} {listed}\n\n{excerpts_title}\n{passages}\n"


_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def parse_llm_response(response_text):
    """Extract the list of corrections from a model answer.

    Accepts ``{"corrections": [...]}`` (the requested format) or a bare JSON
    array, optionally wrapped in a Markdown code fence and/or preceded by a
    ``<think>...</think>`` block.  Returns ``(corrections, problem)``:
    a list (possibly empty) and ``None``, or ``None`` and a short
    description of why the answer could not be used.
    """
    text = _THINK_BLOCK.sub("", response_text or "").strip()
    if not text:
        return None, "empty answer"
    if text.startswith("```"):
        lines = text.splitlines()[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"invalid or truncated JSON ({exc.msg}, position {exc.pos})"
    if isinstance(parsed, dict):
        parsed = parsed.get("corrections")
    if not isinstance(parsed, list):
        return None, "the JSON holds no list of corrections"
    return parsed, None


def numeric_signature(value):
    """Sequence of numbers in ``value`` (digits, with . or , separators)."""
    return re.findall(r"\d+(?:[.,]\d+)*", value)


_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
# A token is a word (letters, with inner apostrophes: “l'IA”, “d’un”),
# a run of digits, or any other single visible character.
_TOKEN = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*|\d+|\S")
# A space may be inserted after these characters when a word or a number
# follows (“art.12” → “art. 12”, “fin.Début”)...
_SPACE_AFTER = set(".,;:!?)]")
# ...and before these ones, after a word or a number (“tiers(parking)”).
_SPACE_BEFORE = set("([")
# Stray marks that the OCR may produce inside a word (“intelli|gence”):
# the only signs a correction may remove.
_NOISE = set("|¦~^`\\")
# Hyphens that may end a line in a hyphenated word (“obli- gatoire”).
_HYPHENS = {"-", "‐", "\u00ad"}
_APOSTROPHES = "'’"
_SENTENCE_END = ".!?…"
# The tables below hold the words of both languages: a French letter names
# “Mr Smith”, an English one “Mme Rochat”.
# Abbreviations after which a capital does not start a sentence (“M. Piguet”).
_TITLE_ABBREVIATIONS = {"mm", "mme", "mmes", "mlle", "mlles", "me", "dr", "pr", "prof", "st", "ste", "cf", "art",
                        "al", "ch", "ex", "no", "env", "réf", "ref", "vol", "chap", "resp", "dir", "mgr",
                        "mr", "mrs", "ms", "rev", "hon", "gen", "col", "capt", "lt", "sgt", "nos", "fig", "jr", "sr"}
# After these, a capital starts a sentence or an item (“Domaine : Compliance”,
# “• Chaque”, ““Les”).
_ITEM_START = set(":•·▪◦*«“\"–—")
# Function words: a proper noun is never "corrected" into one of them, so a
# capitalised OCR error may become one anywhere (“niveau 1a Chaquc” → “Chaque”,
# “Section 2 Thc” → “The”).
_FUNCTION_WORDS = {
    "le", "la", "les", "un", "une", "des", "du", "de", "ce", "cet", "cette", "ces", "chaque",
    "il", "ils", "elle", "elles", "on", "nous", "vous", "en", "dans", "pour", "par", "au", "aux", "sur",
    "sous", "selon", "lors", "si", "tout", "tous", "toute", "toutes", "afin", "avant", "après", "entre",
    "avec", "sans", "pendant", "notamment", "son", "sa", "ses", "leur", "leurs", "cela", "ceci", "aucun",
    "aucune", "dès", "depuis", "mais", "ou", "et",
    "the", "this", "that", "these", "those", "each", "every", "all", "and", "but", "for", "from", "with", "without",
    "when", "where", "which", "while", "after", "before", "during", "between", "under", "within", "their", "there",
    "they", "you", "your", "our", "its", "his", "her", "she", "not", "any", "such",
}
# Titles before a person's name: the names after them are never changed.
# Abbreviations must be written exactly so (“Ms”, not “MS”); written-out
# titles count in any case (“selon madame Piguet”).
_SHORT_TITLES = {"M", "MM", "Mme", "Mmes", "Mlle", "Mlles", "Me", "Dr", "Pr", "Prof", "Mgr", "Mr", "Mrs", "Ms",
                 "Mx", "Miss", "Messrs", "Rev", "Hon", "Capt", "Lt", "Col", "Gen", "Sgt", "Sir"}
_LONG_TITLES = {"monsieur", "madame", "mademoiselle", "messieurs", "mesdames", "mesdemoiselles", "maître",
                "maitre", "docteur", "professeur", "doctor", "professor", "madam"}
# Name particles (“M. de Piguet”, “Mme von Allmen”) and the links of a
# list of names (“MM. Galland et Piguet”), stepped over towards the title.
_NAME_PARTICLES = {"de", "d'", "d’", "du", "des", "la", "von", "van", "der", "den", "di", "da", "del", "della",
                   "et", "and", "&", ","}
# One-letter words that are not parts of identifiers (“à10 jours”, “a10 mm gap”).
_ONE_LETTER_WORDS = {"à", "a", "y"}


def words_of(text):
    """Words of ``text`` (letters, with inner apostrophes: “l'IA”, “d’un”)."""
    return _WORD.findall(text)


def _tokens(value):
    """``(tokens, trailing)``: tokens as ``(text, kind, whitespace_before, start)``."""
    tokens, position = [], 0
    for match in _TOKEN.finditer(value):
        text = match.group()
        kind = "word" if text[0].isalpha() else "number" if text[0].isdigit() else "sign"
        tokens.append((text, kind, value[position:match.start()], match.start()))
        position = match.end()
    return tokens, value[position:]


def _starts_sentence(before):
    """Does a word preceded by the text ``before`` start a sentence or a line?"""
    stripped = before.rstrip(" \t")
    if not stripped or stripped.endswith("\n"):
        return True
    line = stripped.rsplit("\n", 1)[-1]
    if re.fullmatch(r"[\d\s.()-]*\d[\d\s.()-]*", line):  # after a heading number: “1.1 Fondamentaux”
        return True
    last = stripped[-1]
    if last in _ITEM_START or (last == "-" and (len(stripped) == 1 or stripped[-2].isspace())):
        return True
    if last == ")" and re.search(r"(?:^|\s)\(?(?:\d{1,3}|[a-zA-Z]|[ivxlc]{1,5}|[IVXLC]{1,5})\)$", stripped):  # a) 1) (iv) II)
        return True
    if any(char.isdigit() for char in stripped.split()[-1]):  # after a number: “niveau 1b Les”
        return True
    if last not in _SENTENCE_END:
        return False
    previous = re.search(r"([^\W\d_]+)$", stripped[:-1])
    return not (previous and (len(previous.group(1)) == 1 or previous.group(1).casefold() in _TITLE_ABBREVIATIONS))


def _is_protected(word):
    """Acronyms and brand names (two capitals or more: FINMA, SaaS) are never changed."""
    return sum(1 for char in word if char.isupper()) >= 2


def _is_identifier_part(token):
    """A single letter or an acronym next to a number: IPv6, B2B, ISO27001, A4."""
    if token[1] != "word":
        return False
    return (len(token[0]) == 1 and token[0] not in _ONE_LETTER_WORDS) or _is_protected(token[0])


def _space_may_be_inserted(tokens, index):
    """May a space be inserted before ``tokens[index]``?  Only where the OCR
    typically drops it, never inside identifiers (“ISO27001”) or before an
    inclusive-writing suffix (“collaborateur(s)”)."""
    left, right = tokens[index - 1], tokens[index]
    if {left[1], right[1]} == {"word", "number"}:
        return not (_is_identifier_part(left) or _is_identifier_part(right))
    if left[0] in _SPACE_AFTER and right[1] in ("word", "number"):
        return True
    if left[1] in ("word", "number") and right[0] in _SPACE_BEFORE:
        suffix = tokens[index + 1:index + 3]
        return not (len(suffix) == 2 and suffix[0][1] == "word" and len(suffix[0][0]) <= 2
                    and suffix[1][0] in ")]")
    return False


def _edit_distance(first, second):
    previous = list(range(len(second) + 1))
    for i, a in enumerate(first, 1):
        current = [i]
        for j, b in enumerate(second, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1]


def _letter_budget(letters):
    """Letters an OCR repair may change: 2, plus 1 per 8 letters."""
    return 2 + len(letters) // 8


_NAME_CHAIN_ITEM = re.compile(r"([^\W\d_]+(?:[-'’][^\W\d_]+)*['’]?|[,&])(\.?)\s*$")


def _after_title(before):
    """Is a word preceded by ``before`` part of a name introduced by a title
    or an initial?

    Walking back word by word, first names, other names, particles and the
    links of a list are stepped over until a title or an initial is found:
    “M. Piguet”, “M.Piguet”, “selon madame Piguet”, “Mme Anne
    Piguet”, “Dr Jean-Marc Piguet”, “M. de Piguet”, “MM. Galland et
    Piguet”, “J. Piguet”.  An ordinary word or the end of a sentence
    stops the walk: “le Comité de Direction et Lcs chefs” has no title.
    """
    text = before[-300:]
    for _ in range(8):
        match = _NAME_CHAIN_ITEM.search(text)
        if not match:
            return False
        word, dot = match.groups()
        if word in _SHORT_TITLES or word.casefold() in _LONG_TITLES:
            return True
        if dot and len(word) == 1 and word.isupper():  # an initial: “J. Piguet”
            return True
        if dot:  # “Lausanne. Piguet”: a sentence ended there
            return False
        if word.casefold() not in _NAME_PARTICLES and not word[0].isupper():
            return False
        text = text[:match.start(1)]
        if text and not (text[-1].isspace() or word in ",&"):
            return False
    return False


def _looks_like_name(word):
    """Capitalised, possibly after an elided particle: “Piguet”, “d'Arcy”."""
    return word[0].isupper() or bool(re.match(r"[dD]['’][^\W\d_]", word) and word[2].isupper())


def _word_count(page, word):
    """Occurrences of ``word`` as a whole word in ``page``."""
    return len(re.findall(rf"(?<![\w'’-]){re.escape(word)}(?![\w'’-])", page))


def _name_repair_allowed(names, new_tokens, page):
    """May capitalised words that look like proper nouns be corrected?

    Never after a title (checked before).  Yes into a French function word
    by one substituted letter (“Lcs” → “Les”), or when every word of the
    correction already appears in the page while the words it replaces
    appear only once (“Cornité” → “Comité”): an OCR error is unique, a
    real name repeats and its "correction" (Galland → Galant) is not in the
    page.
    """
    new_words = [t[0] for t in new_tokens if t[1] == "word"]
    if not new_words:
        return False
    if len(names) == len(new_words) == 1 and new_words[0].casefold() in _FUNCTION_WORDS:
        # One letter substituted, length kept: “Lcs” → “Les”, not “Ott” → “Ou”.
        old, new = names[0].casefold(), new_words[0].casefold()
        return len(old) == len(new) and sum(a != b for a, b in zip(old, new)) == 1
    return all(_word_count(page, w) >= 1 for w in new_words) and all(_word_count(page, n) == 1 for n in names)


def _ocr_repair_problem(find, replace, unknown_words, page=None):
    """Why ``find`` → ``replace`` is not a plausible OCR repair, or None.

    The two strings are compared token by token (words, numbers, signs).
    Each changed group of tokens must replace OCR errors by correct words:

    * nothing may be only added or only removed (a word, a sign), and the
      signs of the group stay the same, apostrophes included: punctuation is
      never changed.  Only stray marks such as “|” may disappear, and the
      hyphen of a word cut at a line end (“obli- gatoire” → “obligatoire”,
      letters unchanged);
    * a capitalised word that does not start a sentence, an item or a line
      is taken for a proper noun and only changed as ``_name_repair_allowed``
      permits (“M. Piguet”, “Mme Galland” stay); ``page`` is the page
      text that contains ``find``;
    * with dictionaries (``unknown_words`` is the set of words they do not
      know): every changed word of ``find`` must be unknown - a correct word
      is never modified - and not an acronym; every word of the replacement
      must be known;  without dictionaries, only changes of letters are
      accepted (case, punctuation, gluing or splitting words are refused);
    * the letters stay almost the same: when the group keeps its number of
      words, at most 2 letters (plus 1 per 8 letters) are changed, of which
      at most one added or removed (“rnarché” → “marché”); when words are
      glued or split, letters may only be replaced, never added or removed -
      so no word can be slipped in or dropped;
    * the spacing may only change inside a changed group (glued or split
      words) and by inserting one space where the OCR typically drops it
      (“1.1Fondamentaux”, “art.12”, “tiers(parking)”).
    """
    page = find if page is None else page
    context = page[:page.find(find)]
    find_tokens, find_trailing = _tokens(find)
    replace_tokens, replace_trailing = _tokens(replace)
    if not find_tokens or not replace_tokens:
        return "empty text"
    if find_tokens[0][2] != replace_tokens[0][2] or find_trailing != replace_trailing:
        return "changes the spaces at the edge of the text"
    matcher = difflib.SequenceMatcher(None, [t[0] for t in find_tokens], [t[0] for t in replace_tokens],
                                      autojunk=False)
    # For each replacement token: ("equal", index in find) or ("changed", first find index of its group).
    origin = {}
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            origin.update({j: ("equal", i1 + (j - j1)) for j in range(j1, j2)})
            continue
        if tag == "insert":
            return "adds text"
        if tag == "delete":
            return "removes text"
        origin.update({j: ("changed", i1) for j in range(j1, j2)})
        names = [t[0] for t in find_tokens[i1:i2]
                 if t[1] == "word" and _looks_like_name(t[0]) and not _is_protected(t[0])
                 and not _starts_sentence(context + find[:t[3]])]
        titled = [t[0] for t in find_tokens[i1:i2]
                  if t[1] == "word" and _looks_like_name(t[0]) and _after_title(context + find[:t[3]])]
        if titled:
            return f"would change a proper name ({titled[0]}, after a title)"
        if names and not _name_repair_allowed(names, replace_tokens[j1:j2], page):
            return f"would change a proper name ({names[0]})"
        problem = _group_problem(find_tokens[i1:i2], replace_tokens[j1:j2], unknown_words)
        if problem:
            return problem
    for j in range(1, len(replace_tokens)):
        (left_kind, left_index), (right_kind, right_index) = origin[j - 1], origin[j]
        gap = replace_tokens[j][2]
        if left_kind == right_kind == "equal" and right_index == left_index + 1:
            original_gap = find_tokens[right_index][2]
            if gap == original_gap or (original_gap == "" and gap == " "
                                       and _space_may_be_inserted(replace_tokens, j)):
                continue
            compound = _line_end_compound(replace_tokens, j)
            if original_gap == " " and gap == "" and compound and unknown_words is not None \
                    and compound not in unknown_words:
                continue  # “week- end” → “week-end”: a known compound cut at a line end
            return "changes the spacing or the typography"
        if left_kind == right_kind == "changed" and left_index == right_index:
            if gap not in ("", " "):  # inside a group: words glued or split
                return "several spaces or a tab"
            continue
        # Edge of a changed group: the spacing with its neighbour is kept,
        # except for the usual missing space (“1.1Fondamcntaux”).
        original_gap = find_tokens[right_index][2]
        if gap != original_gap and not (original_gap == "" and gap == " "
                                        and _space_may_be_inserted(replace_tokens, j)):
            return "changes the spaces around the correction"
    return None


def _line_end_compound(tokens, index):
    """“week-end” if ``tokens[index]`` is the word after “week-” (a hyphen
    glued to a word, as left by a line break), else None."""
    if index < 2:
        return None
    word, hyphen, after = tokens[index - 2], tokens[index - 1], tokens[index]
    if word[1] == "word" and hyphen[0] in _HYPHENS and hyphen[2] == "" and after[1] == "word" \
            and after[0][0].islower():
        return f"{word[0]}-{after[0]}"
    return None


def _case_problem(old, new):
    """A letter kept by the correction may only lose a wrong inner capital
    (“dIrective”): no capital is added and the first letter of a word keeps
    its case (“donnces” → “DONNÉES”, “Obli- gatoire” → “obligatoire”)."""
    old_text = "".join(t[0] for t in old if t[1] != "sign")
    new_text = "".join(t[0] for t in new if t[1] != "sign")
    starts, position = set(), 0
    for token in old:
        if token[1] != "sign":
            starts.add(position)
            position += len(token[0])
    matcher = difflib.SequenceMatcher(None, old_text.casefold(), new_text.casefold(), autojunk=False)
    for a, b, size in matcher.get_matching_blocks():
        for k in range(size):
            before, after = old_text[a + k], new_text[b + k]
            if before != after and (before.islower() or a + k in starts):
                return "changes the case of a letter"
    return None


def _group_problem(old, new, unknown_words):
    """Why one changed group of tokens is not a plausible OCR repair, or None."""
    old_words = [t[0] for t in old if t[1] == "word"]
    new_words = [t[0] for t in new if t[1] == "word"]
    if not old_words:
        return "changes signs or digits only"
    if any(_is_protected(w) for w in old_words):
        return "would change an acronym, a word in capitals or a brand name"
    line_end_hyphens = {
        k for k, t in enumerate(old)
        if t[0] in _HYPHENS and t[2] == "" and 0 < k < len(old) - 1 and old[k - 1][1] == "word"
        and old[k + 1][1] == "word" and old[k + 1][2] == " " and old[k + 1][0][0].islower()
    }
    old_signs = [t[0] for k, t in enumerate(old)
                 if t[1] == "sign" and t[0] not in _NOISE and k not in line_end_hyphens]
    new_signs = [t[0] for t in new if t[1] == "sign"]
    if old_signs != new_signs:
        return "adds, removes or changes punctuation"
    if [c for w in old_words for c in w if c in _APOSTROPHES] != \
            [c for w in new_words for c in w if c in _APOSTROPHES]:
        return "changes an apostrophe"
    old_letters = "".join(t[0] for t in old if t[1] != "sign").casefold()
    new_letters = "".join(t[0] for t in new if t[1] != "sign").casefold()
    case = _case_problem(old, new)
    if case:
        return case
    if line_end_hyphens:
        # A word cut at a line end: only the hyphen and the space go, the
        # letters stay, and the dictionaries must know the joined word (the
        # pieces may be words too: “collabo- rateurs”).  A real compound
        # (“porte- parole”) stays, “porteparole” being unknown.
        if old_letters != new_letters:
            return "line-end hyphen removed together with other changes"
        if unknown_words is None:
            return "changes only case, punctuation or spaces (cannot be checked without a dictionary)"
        if any(w in unknown_words for w in new_words):
            return "the correction holds a word unknown to the dictionaries"
        if any(f"{old[k - 1][0]}-{old[k + 1][0]}" not in unknown_words for k in line_end_hyphens):
            return "compound word: the hyphen must stay (as in “week-end”)"
        return None
    if unknown_words is not None:
        if any(w not in unknown_words for w in old_words):
            return "would change a correct word"
        if any(w in unknown_words for w in new_words):
            return "the correction holds a word unknown to the dictionaries"
    elif old_letters == new_letters:
        return "changes only case, punctuation or spaces (cannot be checked without a dictionary)"
    budget = _letter_budget(old_letters)
    if len(old_words) == len(new_words):
        # “rn” read for “m” is the classic OCR confusion, possibly twice.
        candidates = [c for c in {old_letters, old_letters.replace("rn", "m")}
                      if abs(len(c) - len(new_letters)) <= 1]
        if not candidates:
            return "adds or removes more than one letter"
        if min(_edit_distance(c, new_letters) for c in candidates) > budget:
            return "correction too far from the recognised text"
    elif len(old_letters) != len(new_letters) or \
            sum(a != b for a, b in zip(old_letters, new_letters)) > budget:
        return "words glued or split with letters added or removed"
    return None


def _at_word_boundaries(text, find):
    """``find`` (unique in ``text``) neither starts nor ends inside a word."""
    position = text.find(find)
    before = text[position - 1] if position > 0 else " "
    after = text[position + len(find)] if position + len(find) < len(text) else " "
    return not (find[0].isalnum() and before.isalnum()) and not (find[-1].isalnum() and after.isalnum())


def _rejection_reason(correction, text, corrected, seen_find, unknown_words):
    """Why a proposed correction must not be applied, or None if it is safe."""
    if not isinstance(correction, dict):
        return "not a {find, replace} object"
    find, replace = correction.get("find"), correction.get("replace")
    if not isinstance(find, str) or not isinstance(replace, str) or not find or not replace:
        return "find or replace field missing or empty"
    if find == replace:
        return "find and replace are identical"
    if any(c in s for s in (find, replace) for c in "\r\n"):
        return "line break"
    if len(find) > MAX_FIELD_LENGTH or len(replace) > MAX_FIELD_LENGTH:
        return f"more than {MAX_FIELD_LENGTH} characters"
    if find in seen_find:
        return "find already used"
    occurrences = text.count(find)
    if occurrences == 0:
        return "find not in the text"
    if occurrences > 1 or corrected.count(find) != 1:
        return "find not unique in the page"
    if not _at_word_boundaries(corrected, find):
        return "find starts or ends inside a word"
    if numeric_signature(find) != numeric_signature(replace):
        return "changes numbers"
    return _ocr_repair_problem(find, replace, unknown_words, corrected)


def apply_corrections(text, corrections, limit=MAX_CORRECTIONS, unknown_words=None):
    """Apply the safe subset of LLM corrections to ``text``.

    A correction is applied only if all of the following hold:

    * ``find`` and ``replace`` are non-empty strings, different, without
      line breaks and at most 100 characters; ``find`` was not already used;
    * ``find`` occurs exactly once both in the original text and in the text
      corrected so far (a correction never acts on text produced by another);
    * no number is added, removed or changed;
    * it is a plausible OCR repair and not an edit (see
      ``_ocr_repair_problem``): only words unknown to the dictionaries
      (``unknown_words``, the manifest OCR errors such as “intclligence”)
      are replaced, by correct words spelt alike.  ``unknown_words=None``
      means that no dictionary is available: the structural rules still
      apply, but a correct word may then be replaced.

    At most ``limit`` corrections are applied.  Returns
    ``(corrected_text, applied, rejected)``: ``applied`` lists the
    ``{"find", "replace"}`` dicts applied, ``rejected`` the other proposals
    as ``{"find", "replace", "reason"}`` (find/replace as received).
    """
    corrected = text
    applied, rejected = [], []
    seen_find = set()
    for correction in corrections:
        reason = (f"more than {limit} corrections" if len(applied) >= limit
                  else _rejection_reason(correction, text, corrected, seen_find, unknown_words))
        if reason:
            item = correction if isinstance(correction, dict) else {}
            rejected.append({"find": item.get("find"), "replace": item.get("replace"), "reason": reason})
            continue
        find, replace = correction["find"], correction["replace"]
        corrected = corrected.replace(find, replace, 1)
        applied.append({"find": find, "replace": replace})
        seen_find.add(find)
    return corrected, applied, rejected


_LINE_END_COMPOUND = re.compile(r"([^\W\d_]+)[-‐\u00ad] ([^\W\d_]+)")


def words_to_check(corrections):
    """Words of every proposal (find and replace), for one dictionary lookup
    per page, with the compounds a line-end hyphen may hide (“week-end”)."""
    words = set()
    for correction in corrections:
        if isinstance(correction, dict):
            for key in ("find", "replace"):
                if isinstance(correction.get(key), str):
                    words.update(words_of(correction[key]))
                    words.update(f"{a}-{b}" for a, b in _LINE_END_COMPOUND.findall(correction[key]))
    return sorted(words)


def context_size_for(prompts, num_predict):
    """Ollama ``num_ctx`` large enough for the longest page prompt.

    French text is about 3-4 characters per token; 2.5 is used as a safe
    upper bound.  The result is rounded up to a multiple of 2048 and kept
    within [4096, 32768].  One value is used for the whole document because
    Ollama reloads the model whenever ``num_ctx`` changes.
    """
    longest = max((len(p) for p in prompts), default=len(PROMPT_HEADER))
    needed = int(longest / 2.5) + num_predict + 256
    rounded = -(-needed // 2048) * 2048
    return max(4096, min(32768, rounded))


# ---------------------------------------------------------------------------
# Document assembly and paths
# ---------------------------------------------------------------------------


def page_marker(number, total, markdown=False):
    """Line that announces a page in a document of several pages."""
    return f"*Page {number}/{total}*" if markdown else f"=== Page {number}/{total} ==="


def join_pages(pages, marker="line", markdown=False):
    """The document: page texts in order, ending with one newline.

    ``marker``: "line" puts a line “=== Page 2/5 ===” (Markdown:
    “*Page 2/5*” after a rule) before each page of a document of several
    pages; "formfeed" separates the pages by a form feed (\\f), as
    pdftotext does; "none" by two blank lines, as the script V5 did.  Empty
    pages are kept with their marker so that page numbers stay right.
    """
    total = len(pages)
    texts = [page.strip("\n") for page in pages]
    if not any(t.strip() for t in texts):
        return ""
    if total <= 1 or marker == "none":
        text = "\n\n\n".join(t for t in texts if t.strip())
    elif marker == "formfeed":
        text = "\n\f".join(texts)
    else:
        parts = []
        for number, page in enumerate(texts, 1):
            head = page_marker(number, total, markdown)
            if markdown and number > 1:
                head = "---\n\n" + head
            parts.append(head + ("\n\n" + page if page.strip() else ""))
        text = "\n\n".join(parts)
    return text.rstrip() + "\n" if text.strip() else ""


def output_path_for(pdf_path, markdown=False, folder=None):
    """Same folder (or ``folder``) and name as the document, with the
    extension ``.txt`` (``.md`` for Markdown).

    Only a ``.pdf`` or image extension is replaced: “Rapport v2.0 final”
    gives “Rapport v2.0 final.txt”, never “Rapport v2.txt”.
    """
    path = Path(pdf_path)
    extension = ".md" if markdown else ".txt"
    name = path.stem + extension if path.suffix.lower() in INPUT_SUFFIXES else path.name + extension
    return (Path(folder) if folder is not None else path.parent) / name


INPUT_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


def format_number(value, decimals=1):
    """3.94 -> "3.9"."""
    return f"{value:.{decimals}f}"


def plural(count, singular, plural_form=None):
    """"1 page", "2 pages", "0 pages"."""
    word = singular if abs(count) == 1 else (plural_form or singular + "s")
    return f"{count} {word}"
