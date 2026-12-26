"""Unit tests of the layout (ocr_layout) on synthetic PaddleOCR boxes.

A page is described line by line: ``(x, y, text)`` with the top-left corner
of the box in pixels of a 300 DPI A4 page (2480 × 3508), 20 px per
character and 40 px high, like the 10–11 pt text of the bench.
"""

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ocr_core  # noqa: E402
import ocr_layout  # noqa: E402

WIDTH, HEIGHT = 2480, 3508
CHAR, LINE = 20, 40


def raw_page(lines, skew=0.0, width=WIDTH, height=HEIGHT, angle=0):
    """Raw PaddleOCR result for ``lines``: [(x, y, text[, score[, width]])].

    ``skew`` (degrees) turns the whole page around its centre, as a page
    put askew on the scanner.
    """
    page = {"texts": [], "scores": [], "boxes": [], "polys": [], "width": width, "height": height,
            "angle": angle}
    theta = math.radians(skew)
    cx, cy = width / 2, height / 2
    for entry in lines:
        x, y, text = entry[:3]
        score = entry[3] if len(entry) > 3 else 0.98
        right = x + (entry[4] if len(entry) > 4 else CHAR * len(text))
        corners = [(x, y), (right, y), (right, y + LINE), (x, y + LINE)]
        turned = [(cx + (px - cx) * math.cos(theta) - (py - cy) * math.sin(theta),
                   cy + (px - cx) * math.sin(theta) + (py - cy) * math.cos(theta)) for px, py in corners]
        page["texts"].append(text)
        page["scores"].append(score)
        page["polys"].append([[round(px), round(py)] for px, py in turned])
        xs, ys = [p[0] for p in turned], [p[1] for p in turned]
        page["boxes"].append([round(min(xs)), round(min(ys)), round(max(xs)), round(max(ys))])
    return page


def paragraph(x, y, lines, pitch=60):
    """Justified paragraph: every line but the last one as wide as the longest."""
    width = CHAR * max(len(text) for text in lines)
    return [(x, y + k * pitch, text, 0.98, width if k < len(lines) - 1 else CHAR * len(text))
            for k, text in enumerate(lines)]


def text_of(*pages, known=None, markdown=False):
    _analysed, texts = ocr_core.build_pages(list(pages), known, markdown=markdown)
    return texts


DICTIONARY = {"collaborateurs", "porte-parole", "week-end", "extérieurs", "rieurs", "la", "maison",
              "rapport", "annuel", "contrat"}


def known_words(words):
    return {w for w in words if w in DICTIONARY}


LONG = [  # lines of a justified paragraph: about 1900 px wide
    "Le présent rapport décrit les activités de la société durant l'exercice écoulé,",
    "les résultats obtenus par chacun des services et les perspectives pour l'année",
    "à venir. Il a été approuvé par le conseil d'administration lors de sa séance de",
    "décembre et sera présenté aux actionnaires lors de la prochaine assemblée générale.",
]


class CleanBoxTextTest(unittest.TestCase):
    def test_impossible_characters(self):
        self.assertEqual(ocr_layout.clean_box_text("ｆｕｌｌ　ｗｉｄｔｈ"), "full width")
        self.assertEqual(ocr_layout.clean_box_text("Article 3 一 suite"), "Article 3 – suite")
        self.assertEqual(ocr_layout.clean_box_text("Ensemble  des 帐 règles"), "Ensemble des règles")
        self.assertEqual(ocr_layout.clean_box_text("口"), "")


class SkewTest(unittest.TestCase):
    def test_skew_is_measured_on_long_lines(self):
        for angle in (-3.0, -0.8, 1.5, 2.6):
            page = raw_page(paragraph(300, 600, LONG), skew=angle)
            self.assertAlmostEqual(ocr_layout.page_skew(page["polys"]), angle, delta=0.15)

    def test_no_skew_without_enough_long_lines(self):
        page = raw_page([(300, 600, "Titre"), (300, 700, "Court"), (300, 800, "Bref")], skew=3)
        self.assertEqual(ocr_layout.page_skew(page["polys"]), 0.0)
        self.assertEqual(ocr_layout.page_skew([]), 0.0)

    def test_a_skewed_two_column_page_is_read_in_order(self):
        # 2.5°: the left column ends 40 px lower on its right edge than it
        # starts; without de-skewing, lines of the two columns mix.
        left = [f"gauche ligne {k} du texte de la colonne" for k in range(12)]
        right = [f"droite ligne {k} du texte de la colonne" for k in range(12)]
        lines = paragraph(200, 800, left, pitch=56) + paragraph(1300, 800, right, pitch=56)
        for skew in (0.0, 2.5, -2.5):
            text = text_of(raw_page(lines, skew=skew))[0]
            words = text.split()
            self.assertEqual([w for w in words if w in ("gauche", "droite")], ["gauche"] * 12 + ["droite"] * 12,
                             f"skew {skew}")
            self.assertIn("gauche ligne 0 du texte de la colonne gauche ligne 1", text)


class NoiseTest(unittest.TestCase):
    def test_low_confidence_specks_are_dropped(self):
        lines = paragraph(300, 600, LONG) + [
            (1500, 1200, "x", 0.31),       # short and unsure
            (900, 1300, "Ll", 0.62),       # short, fairly sure, normal height: kept
            (400, 1500, "garbage", 0.12),  # very unsure
            (2000, 1700, "口", 0.99),       # an ideograph: a stain read as text
        ]
        page = ocr_layout.analyse_boxes(raw_page(lines))
        texts = [i.text for i in page.items]
        self.assertNotIn("x", texts)
        self.assertNotIn("garbage", texts)
        self.assertIn("Ll", texts)
        self.assertEqual(page.dropped, 3)

    def test_tiny_marks_are_dropped(self):
        page = raw_page(paragraph(300, 600, LONG))
        page["texts"].append(".")
        page["scores"].append(0.80)
        page["boxes"].append([1000, 1000, 1008, 1010])
        page["polys"].append([[1000, 1000], [1008, 1000], [1008, 1010], [1000, 1010]])
        analysed = ocr_layout.analyse_boxes(page)
        self.assertEqual(analysed.dropped, 1)

    def test_mean_score(self):
        page = ocr_layout.analyse_boxes(raw_page([(300, 600, "abcd", 0.5), (300, 700, "abcdefgh", 0.8)]))
        self.assertAlmostEqual(page.mean_score, 0.7)


class FurnitureTest(unittest.TestCase):
    BODY = paragraph(300, 800, LONG)

    def test_page_number_formats(self):
        for number in ("3", "- 3 -", "– 3 –", "Page 3", "page 3 sur 12", "3/12", "3 / 12", "p. 3", "(3)",
                       "Page 3 of 12", "[3]"):
            self.assertTrue(ocr_layout.is_page_number(number), number)
        for text in ("2026", "Article 3", "3 mars", "12.5"):
            self.assertFalse(ocr_layout.is_furniture_text(text) and text != "2026", text)

    def test_numbers_and_classification_in_the_bands_are_removed(self):
        page = raw_page(self.BODY + [(1200, 3380, "- 4 -"), (300, 3300, "C2-Standard-C2-02"),
                                     (1200, 120, "Page 4 sur 9")])
        analysed, texts = ocr_core.build_pages([page])
        self.assertNotIn("4", texts[0])
        self.assertNotIn("C2", texts[0])
        self.assertEqual(sorted(analysed[0].furniture), ["- 4 -", "C2-Standard-C2-02", "Page 4 sur 9"])

    def test_classification_and_number_on_one_line(self):
        page = raw_page(self.BODY + [(300, 3350, "C1 Confidential C1 02"), (2100, 3350, "7")])
        self.assertNotIn("Confidential", text_of(page)[0])

    def test_a_number_inside_the_text_stays(self):
        page = raw_page(self.BODY + [(300, 1300, "12")])
        self.assertIn("12", text_of(page)[0])

    def test_running_header_repeated_on_the_pages(self):
        header = "Fiduciaire Romande SA – Rapport de révision 2025"
        pages = [raw_page([(300, 150, header), (2000, 150, f"{n}/3")] + self.BODY) for n in (1, 2, 3)]
        texts = text_of(*pages)
        for text in texts:
            self.assertNotIn("Fiduciaire", text)
            self.assertNotIn("/3", text)
            self.assertTrue(text.startswith("Le présent rapport"))

    def test_running_header_whose_page_number_is_misread(self):
        # « 1/2 » read « 172 » on the first page (the slash taken for a 7),
        # and a letter misread in the header of the second page.
        pages = [raw_page([(300, 150, "Fiduciaire Romande SA – Rapport de révision 2025"), (2000, 150, "172")]
                          + self.BODY),
                 raw_page([(300, 150, "Fiduciaire Romande SA – Rappact de révision 2025"), (2000, 150, "2/2")]
                          + self.BODY)]
        for text in text_of(*pages):
            self.assertTrue(text.startswith("Le présent rapport"), text)
        # Other numbers that change are not page numbers: the lines stay.
        pages = [raw_page(self.BODY + [(300, 3380, "Rapport annuel 2024"), (2000, 3380, "1/2")]),
                 raw_page(self.BODY + [(300, 3380, "Rapport annuel 2025"), (2000, 3380, "172")])]
        texts = text_of(*pages)
        self.assertIn("Rapport annuel 2025 172", texts[1])

    def test_footer_with_the_page_number_on_a_single_page(self):
        # One page: no repetition to compare, but the line at the edge, apart
        # from the text, ends with the number of the page.
        page = raw_page(self.BODY + [(300, 3380, "L'Écho de la Vallée – janvier 2027"), (2100, 3380, "1")])
        analysed, texts = ocr_core.build_pages([page])
        self.assertNotIn("Écho", texts[0])
        self.assertEqual(analysed[0].furniture_lines, [("L'Écho de la Vallée – janvier 2027 1", "running")])
        # Another number, or a line that follows the text without a blank, stays.
        page = raw_page(self.BODY + [(300, 3380, "L'Écho de la Vallée – janvier 2027"), (2100, 3380, "7")])
        self.assertIn("Écho", text_of(page)[0])
        page = raw_page(paragraph(300, 2900, LONG) + [(300, 3140, "Total des dossiers traités"), (2100, 3140, "1")])
        self.assertIn("Total des dossiers traités", text_of(page)[0])

    def test_the_last_line_of_a_form_ending_with_1_stays(self):
        # Apart at the bottom, ending with the number of the page, but no
        # running title: no dash, no year, a « : » or a cell of figures.
        for cells in ([(300, "Nombre d'exemplaires remis"), (2100, "1")], [(300, "Annexes"), (2100, "1")],
                      [(300, "Total des dossiers traités"), (2100, "1")],
                      [(300, "Total"), (1200, "12"), (2100, "1")], [(300, "Signature :"), (2100, "1")]):
            page = raw_page(self.BODY + [(x, 3380, text) for x, text in cells])
            analysed, texts = ocr_core.build_pages([page])
            self.assertEqual(analysed[0].furniture_lines, [], cells)
            self.assertIn(cells[0][1], texts[0])
        # Page 2 of a document whose first page has its running footer.
        pages = [raw_page(self.BODY + [(300, 3380, "Fiduciaire Rhodania – rapport 2025"), (2100, 3380, "1")]),
                 raw_page(self.BODY + [(300, 3380, "Nombre de pièces jointes"), (2100, 3380, "2")])]
        analysed, texts = ocr_core.build_pages(pages)
        self.assertEqual(analysed[0].furniture, ["Fiduciaire Rhodania – rapport 2025 1"])
        self.assertIn("Nombre de pièces jointes 2", " ".join(texts[1].split()))

    def test_a_title_at_the_top_of_one_page_stays(self):
        first = raw_page([(300, 200, "Rapport annuel de la direction")] + self.BODY)
        second = raw_page(self.BODY)
        self.assertTrue(text_of(first, second)[0].startswith("Rapport annuel de la direction"))

    # -- 1.1.1: real text in the bands stays ---------------------------------

    def test_a_row_of_figures_at_the_bottom_stays(self):
        rows = [("Année", "Dossiers", "Familles"), ("2024", "352", "298"), ("2025", "412", "344")]
        lines = list(self.BODY)
        for k, row in enumerate(rows):
            lines += [(300, 3110 + 60 * k, row[0]), (900, 3110 + 60 * k, row[1]), (1500, 3110 + 60 * k, row[2])]
        analysed, texts = ocr_core.build_pages([raw_page(lines)])
        self.assertIn("Année\tDossiers\tFamilles\n2024\t352\t298\n2025\t412\t344", texts[0])
        self.assertEqual(analysed[0].furniture, [])

    def test_a_year_alone_at_the_top_stays(self):
        page = raw_page([(1100, 250, "2026")] + self.BODY + [(300, 3200, "Sion, 12/2025")])
        self.assertTrue(text_of(page)[0].startswith("2026\n"))

    def test_footnotes_that_differ_by_their_numbers_stay(self):
        for notes in (("1 Ibid., p. 12.", "2 Ibid., p. 14."),
                      ("1 Voir l'annexe 2 du rapport.", "2 Voir l'annexe 3 du rapport.")):
            pages = [raw_page(self.BODY + [(300, 3150, note)]) for note in notes]
            texts = text_of(*pages)
            for text, note in zip(texts, notes):
                self.assertTrue(text.rstrip().endswith(note), (note, text))
        # A note whose only number follows the pages stays too when the
        # page footer is below it (it is not the line closest to the edge).
        pages = [raw_page(self.BODY + [(300, 3150, f"{n} Ibid."), (1200, 3380, f"- {n} -")]) for n in (1, 2)]
        texts = text_of(*pages)
        self.assertTrue(texts[0].rstrip().endswith("1 Ibid.") and texts[1].rstrip().endswith("2 Ibid."), texts)
        self.assertNotIn("- 1 -", texts[0])

    def test_bare_page_numbers_must_follow_the_pages(self):
        # « 7 », « 8 », « 9 »: printed numbers of pages 1-3 (offset 6), removed;
        # a figure alone above the page number on page 2 stays.
        pages = [raw_page(self.BODY + [(1200, 3380, str(n + 6))]) for n in (1, 2, 3)]
        pages[1] = raw_page(self.BODY + [(300, 3200, "412"), (1200, 3380, "8")])
        analysed, texts = ocr_core.build_pages(pages)
        self.assertEqual([page.furniture_lines for page in analysed],
                         [[("7", "number")], [("8", "number")], [("9", "number")]])
        self.assertTrue(texts[1].rstrip().endswith("412"), texts[1])

    def test_running_footer_numbered_on_two_pages(self):
        footer = "Bulletin du Cercle des aînés – n° 47"
        pages = [raw_page(self.BODY + [(300, 3380, footer), (2100, 3380, str(n))]) for n in (1, 2)]
        analysed, texts = ocr_core.build_pages(pages)
        for text in texts:
            self.assertNotIn("Bulletin", text)
        self.assertEqual(analysed[0].furniture_lines, [(footer + " 1", "running")])

    def test_a_body_line_in_the_band_is_not_a_running_line(self):
        # The last line of the body reaches the bottom band, on both pages:
        # it follows the text without a blank, it is not a footer.
        ending = "Le conseil d'administration remercie tous les collaborateurs."
        pages = [raw_page(paragraph(300, 2900, LONG) + [(300, 3140, ending), (1200, 3380, f"- {n} -")])
                 for n in (1, 2)]
        for text in text_of(*pages):
            self.assertIn("remercie tous les collaborateurs", text)


class GarbledTest(unittest.TestCase):
    """Boxes that are not text: the back of the sheet seen through the paper, read in mirror."""

    FRENCH = {"le", "tableau", "ci-dessous", "compare", "nombre", "de", "dossiers", "ouverts", "et", "familles",
              "aidées", "la", "variante", "a", "été", "retenue", "lors", "séance", "du", "décembre", "eel", "ova",
              "plan", "par"}

    # Real lines read with difficulty: an address, German, Italian, names,
    # references (none of them is known to FRENCH).
    REAL = ["Bahnhofstrasse 12, 3920 Zermatt", "Gemeindeverwaltung Saas-Fee", "Via Cantonale 24, 6900 Lugano",
            "Zermatten Aline, Luisier Kevin", "MWST-Nr. CHE-123.456.789", "IBAN CH56 0483 5012 3456 7800 9",
            "Grundbuchamt Brig-Glis, Parzelle 1234", "Herrn Hans-Peter Schmid", "Sehr geehrte Damen und Herren",
            "Raiffeisenbank Visp-Lalden", "Contrada di Sassello 3, Bellinzona", "Tschopp Wyssen Imboden Kalbermatten",
            "Ref. VS-2026/0412-KB", "Dear Sir or Madam,",
            # real text of the page badly read: a number of the page in it
            "Kemke 6μ 56mm|m9 13 = 3960 51e1e",
            "1 Plan dbacmar cummma| de 10be1g≈. a9v9mve par le çamea gemra| ke 14 mn 2023"]

    def known(self, words):
        return {w for w in words if w.casefold() in self.FRENCH}

    def page_with_ink(self, lines):
        """Raw page whose boxes carry an ink measure: [(y, text, score, ink)]."""
        page = raw_page([(300, y, text, score) for y, text, score, _ in lines])
        page["ink"] = [ink for _, _, _, ink in lines]
        return page

    def test_pale_lines_are_dropped_with_their_cause(self):
        page = self.page_with_ink([
            (400, "Le tableau ci-dessous compare le nombre de dossiers ouverts", 0.99, 0.80),
            (500, "et le nombre de familles aidées", 0.97, 0.78),
            (600, "29nnoz19q 29b 39vs", 0.60, 0.20),       # back of the sheet: pale
            (700, "auolllad eel ova noitszodallo)", 0.61, 0.25),  # two words known by chance
            (800, "NONETNE", 0.76, 0.22),                  # a single pale word goes too
            (900, "Gemeindeverwaltung Saas-Fee", 0.62, 0.79),  # a real line in ordinary ink stays
            (1000, "wbuo7 eukq aal", 0.70, 0.76),           # badly read, but in ordinary ink: stays
            (1100, "la variante a été retenue", 0.65, 0.21),  # pale but known words: stays
        ])
        analysed, texts = ocr_core.build_pages([page], self.known)
        self.assertEqual(analysed[0].garbled, [("29nnoz19q 29b 39vs", "show-through"), ("auolllad eel ova noitszodallo)", "show-through"),
                                               ("NONETNE", "show-through")])
        for kept in ("Le tableau", "Gemeindeverwaltung Saas-Fee", "wbuo7", "la variante a été retenue"):
            self.assertIn(kept, texts[0])
        self.assertNotIn("NONETNE", texts[0])

    def test_pale_printed_lines_stay(self):
        """A letterhead, a phone number or a name printed in light grey is
        no back of the sheet: half of its words are names (a capital, then
        lowercase), or it holds a number the page could carry with no word
        mixing letters and digits.  Mirrored text has neither (1.1.4)."""
        page = self.page_with_ink([
            (400, "Le tableau ci-dessous compare le nombre de dossiers ouverts", 0.99, 0.80),
            (500, "et le nombre de familles aidées", 0.97, 0.78),
            (600, "Chemin des Vergers 7, 1964 Conthey, tél. 027 346 52 10", 0.66, 0.24),
            (700, "Kantonale Fachstelle für Wohnbau", 0.64, 0.22),
            (800, "Telefon 058 606 21 40", 0.70, 0.18),
            (900, "e1sta8noo 4417 u6qion", 0.62, 0.21),  # a number among mixed words: back of the sheet
            (1000, "elbarovaf sivA", 0.61, 0.20),         # mirrored: the capital comes last
        ])
        analysed, texts = ocr_core.build_pages([page], self.known)
        self.assertEqual(analysed[0].garbled, [("e1sta8noo 4417 u6qion", "show-through"), ("elbarovaf sivA", "show-through")])
        for kept in ("1964 Conthey", "Kantonale Fachstelle für Wohnbau", "Telefon 058 606 21 40"):
            self.assertIn(kept, texts[0])

    def test_without_ink_only_lines_plainly_not_text_are_dropped(self):
        lines = [(300, 400, "Le tableau ci-dessous compare le nombre de dossiers ouverts", 0.99),
                 (300, 470, "a505 1uo9 e9tmo19.2", 0.60), (300, 540, "e1stanoo u6qionhq .S", 0.72)]
        lines += [(300, 610 + 70 * k, text, score) for score in (0.79, 0.70) for k, text in enumerate(self.REAL)]
        analysed, texts = ocr_core.build_pages([raw_page(lines)], self.known)
        self.assertEqual(analysed[0].garbled, [("a505 1uo9 e9tmo19.2", "unreadable"),
                                               ("e1stanoo u6qionhq .S", "unreadable")])
        flat = " ".join(texts[0].split())
        for real in self.REAL:
            self.assertEqual(flat.count(real), 2, real)

    def test_well_read_or_without_dictionaries_nothing_is_dropped(self):
        page = raw_page([(300, 400, "Le tableau compare les dossiers", 0.99), (300, 500, "a505 1uo9 e9tmo19.2", 0.85)])
        self.assertIn("a505", text_of(page, known=self.known)[0])  # read with assurance: kept
        page = raw_page([(300, 400, "Le tableau compare les dossiers", 0.99), (300, 500, "a505 1uo9 e9tmo19.2", 0.56)])
        self.assertIn("a505", text_of(page)[0])


RAGGED = [  # a paragraph aligned on the left only (« en drapeau »)
    "Le comité a décidé de remplacer la chaudière de la salle de gym, une installation datant de",
    "1974 et permettant à peine de chauffer la salle à",
    "16 degrés en hiver. Les travaux auront lieu du 3 au 21 août, à un moment où la salle est peu",
    "utilisée. Le coût de 48 000 francs est couvert à 60 % par la commune de",
    "Montagnier et à 40 % par le fonds de rénovation ; merci à M. Favre et à",
    "la Municipalité pour leur soutien. Il y a 12 ans, en 2014, la toiture avait été refaite",
    "de la même manière, et le chantier n'avait duré que deux semaines, sans fermer la salle, et",
    "le comité espère faire aussi bien cette fois.",
]


def ragged_paragraph(x, y, lines, right=1900, pitch=60):
    """Ragged paragraph: the first line is full; the others end leaving just
    a bit more room than the next first word seems to need (a short word, a
    number, a name), so that the width test alone would cut them."""
    widths = [CHAR * len(lines[-1])]
    for k in range(len(lines) - 2, 0, -1):
        following_width = widths[0] / len(lines[k + 1])
        word = lines[k + 1].split()[0]
        widths.insert(0, right - (len(word) + 2) * following_width - 15)
    widths.insert(0, right)
    return [(x, y + k * pitch, text, 0.98, width) for k, (text, width) in enumerate(zip(lines, widths))]


class StructureTest(unittest.TestCase):
    def test_ragged_paragraph_is_one_paragraph(self):
        lines = [(300, 500, "Le mot de la présidente", 0.98, CHAR * 30)] + ragged_paragraph(300, 600, RAGGED)
        lines.append((300, 600 + 8 * 60, "Bonne lecture à toutes et à tous !"))
        text = text_of(raw_page(lines))[0]
        self.assertEqual(text.rstrip(), "Le mot de la présidente\n\n" + " ".join(RAGGED) + "\n\nBonne lecture à toutes et à tous !")

    def test_list_whose_dashes_the_scan_lost(self):
        # PaddleOCR does not see « – » bullets: the items start a bit right
        # of the text and in lower case, and the first one lost its « ; ».
        # Items stay apart; an item on two lines stays whole.
        intro = "Les contrôles ont mis en évidence les faiblesses suivantes, classées par priorité :"
        items = ["documentation incomplète de l'origine des fonds de 12 dossiers privés",
                 "délais de traitement des alertes supérieurs à 30 jours dans 8 % des cas ;",
                 "formation annuelle non suivie par 23 collaborateurs au 30 novembre 2025, malgré",
                 "trois rappels."]
        lines = [(300, 500, intro, 0.98, 1600)]
        lines += [(340, 560 + 60 * k, text) for k, text in enumerate(items)]
        lines.append((300, 860, "Ces constats ont été discutés avec les responsables des unités."))
        text = text_of(raw_page(lines))[0]
        self.assertEqual([line for line in text.splitlines() if line],
                         [intro, items[0], items[1], f"{items[2]} {items[3]}",
                          "Ces constats ont été discutés avec les responsables des unités."])

    def test_first_item_of_a_list_whose_dashes_the_scan_lost(self):
        # The paragraph ends with a full stop on a full line; the first item,
        # whose « – » is lost, starts further right: it is an item too.
        para = ["Pour pouvoir terminer la déclaration, il nous manque encore les pièces suivantes, que",
                "nous vous remercions de nous faire parvenir avant la fin du mois pour terminer notre travail."]
        items = ["l'attestation du troisième pilier lié de Madame ;", "le relevé fiscal de la banque cantonale ;",
                 "les factures des frais médicaux non remboursés ;", "le décompte des frais de garde."]
        lines = paragraph(277, 500, para) + [(393, 620 + 60 * k, text) for k, text in enumerate(items)]
        lines.append((277, 860, "Avec nos remerciements, nous vous adressons nos salutations distinguées."))
        text = text_of(raw_page(lines))[0]
        self.assertEqual([line for line in text.splitlines() if line],
                         [" ".join(para)] + items
                         + ["Avec nos remerciements, nous vous adressons nos salutations distinguées."])

    def test_paragraph_after_an_item_with_hanging_lines(self):
        # « c) » and its text, the next lines under the text; the paragraph
        # that follows is back at the margin.
        lines = [(300, 500, "Trois variantes ont été étudiées :"),
                 (300, 560, "a)"), (380, 560, "un raccordement au chauffage à distance ;"),
                 (300, 620, "b)"), (380, 620, "une pompe à chaleur air-eau ;"),
                 (300, 680, "c)"), (380, 680, "une solution mixte, avec une pompe à chaleur pour l'eau chaude", 0.98, 1500),
                 (380, 740, "et le maintien de la chaudière actuelle comme appoint de chauffage.", 0.98, 1420),
                 (300, 800, "La variante a) présente le coût d'exploitation le plus bas sur vingt ans,", 0.98, 1500),
                 (300, 860, "mais elle dépend du calendrier du réseau.")]
        text = text_of(raw_page(lines))[0]
        self.assertEqual([line for line in text.splitlines() if line],
                         ["Trois variantes ont été étudiées :", "a) un raccordement au chauffage à distance ;",
                          "b) une pompe à chaleur air-eau ;",
                          "c) une solution mixte, avec une pompe à chaleur pour l'eau chaude et le maintien de la "
                          "chaudière actuelle comme appoint de chauffage.",
                          "La variante a) présente le coût d'exploitation le plus bas sur vingt ans, mais elle "
                          "dépend du calendrier du réseau."])

    def test_paragraph_after_a_one_line_item_of_a_hanging_list(self):
        # a) and b) hang under their text; c) fills one line; the paragraph
        # that follows is back at the margin of the markers: 4 blocks.
        full = 1960
        lines = [(196, 460, "a) une variante qui remplace la chaudière actuelle par une pompe à chaleur air-eau,",
                  0.98, full),
                 (256, 520, "avec un coût de 48 000 francs ;"),
                 (196, 580, "b) une variante qui garde la chaudière et ajoute des panneaux solaires sur le toit,",
                  0.98, full),
                 (256, 640, "pour un coût de 31 000 francs ;"),
                 (196, 700, "c) une solution mixte, qui combine les deux variantes pour la saison de chauffage.",
                  0.98, full - 10),
                 (196, 760, "La variante a) présente le coût le plus élevé mais les frais d'exploitation les plus",
                  0.98, full),
                 (196, 820, "bas, ce qui la rend intéressante à long terme.")]
        analysed, _texts = ocr_core.build_pages([raw_page(lines)])
        self.assertEqual([(b.kind, b.text[:12]) for b in analysed[0].blocks],
                         [("item", "a) une varia"), ("item", "b) une varia"), ("item", "c) une solut"),
                          ("para", "La variante ")])
        # Without hanging lines above, a one-line item may go on at the margin.
        lines = [(196, 460, "a) une variante qui remplace la chaudière actuelle par une pompe à chaleur", 0.98, full),
                 (196, 520, "Atlantic, comme proposé par le bureau technique.")]
        analysed, _texts = ocr_core.build_pages([raw_page(lines)])
        self.assertEqual(len(analysed[0].blocks), 1)

    def test_a_speck_read_as_a_bullet_does_not_cut_a_word(self):
        # « instal- » / « • lations »: the bullet is a speck, in the box or alone.
        full = 1960
        for second in ([(300, 460, "• lations arrivent en fin de vie et doivent être remplacées.")],
                       [(300, 460, "•", 0.60, 20), (330, 460, "lations arrivent en fin de vie et doivent être remplacées.")]):
            lines = [(300, 400, "Le chauffage de la salle date de 1974. Plusieurs instal-", 0.98, full)] + second
            analysed, texts = ocr_core.build_pages([raw_page(lines)])
            self.assertEqual([b.kind for b in analysed[0].blocks], ["para"])
            self.assertIn("Plusieurs installations arrivent", texts[0])
        # Real bullets stay: after « : », or a list of several items.
        lines = [(300, 400, "Il faut apporter :"), (300, 460, "• pommes"), (300, 520, "• poires")]
        self.assertIn("• pommes\n• poires", text_of(raw_page(lines))[0])
        lines = [(300, 400, "Les travaux prévus cette année concernent la toiture et les fenêtres du bâtiment",
                  0.98, full), (300, 460, "• rénovation des sanitaires ;"), (300, 520, "• peinture des couloirs.")]
        self.assertIn("• rénovation des sanitaires ;\n• peinture", text_of(raw_page(lines))[0])

    def test_paragraph_indented_on_its_first_line_stays_whole(self):
        # The first line ends with a sentence; the next one is back at the
        # margin: the same paragraph (it is not an item).
        lines = [(300, 500, "Le comité s'est réuni le 5 mars à la salle du conseil.", 0.98, 1600),
                 (300, 560, "Il a examiné les comptes de l'exercice écoulé.", 0.98, 1200),
                 (380, 620, "Les membres ont approuvé le budget sans opposition.", 0.98, 1520),
                 (300, 680, "Le président a remercié le caissier pour son travail.", 0.98, 1600),
                 (300, 740, "La séance a été levée à 17 h.")]
        text = text_of(raw_page(lines))[0]
        self.assertEqual([line for line in text.splitlines() if line],
                         ["Le comité s'est réuni le 5 mars à la salle du conseil. Il a examiné les comptes de "
                          "l'exercice écoulé.",
                          "Les membres ont approuvé le budget sans opposition. Le président a remercié le "
                          "caissier pour son travail. La séance a été levée à 17 h."])

    def test_narrow_ragged_column_on_the_right(self):
        # A main column and, on the right, a narrow agenda (22 % of the
        # width) in ragged text: each entry is one paragraph.
        main = [f"Ligne {k} du texte principal de l'article, justifiée sur toute la largeur de" for k in range(1, 13)]
        main[-1] = "la colonne principale."
        entries = [["5 mars : séance", "d'information sur la", "caisse de pension, salle", "du conseil."],
                   ["19 mars : visite de la", "nouvelle station de", "pompage de Lourtier."],
                   ["2 avril : marché de", "printemps sur la place", "centrale."],
                   ["16 avril : assemblée", "générale de la société", "de développement."]]
        lines = paragraph(250, 500, main)
        y = 500
        for entry in entries:
            widths = [CHAR * 22] + [CHAR * len(t) for t in entry[1:]]
            lines += [(1900, y + 60 * k, text, 0.98, width) for k, (text, width) in enumerate(zip(entry, widths))]
            y += 60 * len(entry) + 40
        text = text_of(raw_page(lines))[0]
        paragraphs = [p.strip().replace("\n", " ⏎ ") for p in text.split("\n\n") if p.strip()]
        for entry in entries:
            self.assertIn(" ".join(entry), paragraphs)
        self.assertIn(" ".join(main), paragraphs)

    def test_paragraphs_are_joined_and_separated(self):
        lines = paragraph(300, 600, LONG) + paragraph(300, 900, LONG[:2])
        text = text_of(raw_page(lines))[0]
        self.assertEqual(text.count("\n\n"), 1)
        self.assertIn("l'exercice écoulé, les résultats", text)

    def test_heading_list_and_key_value_lines(self):
        lines = [
            (300, 400, "Procès-verbal de la séance"),
            (300, 520, "Date : 12 mars 2025"),
            (300, 580, "Lieu : Lausanne"),
            *paragraph(300, 720, LONG[:2]),
            (300, 900, "Ordre du jour"),
            (300, 1000, "• Approbation des comptes"),
            (300, 1060, "• Élection du comité"),
            (300, 1120, "1. Divers et propositions"),
            (300, 1180, "a) Questions des membres"),
        ]
        text = text_of(raw_page(lines))[0]
        self.assertIn("Date : 12 mars 2025\nLieu : Lausanne", text)
        self.assertIn("• Approbation des comptes\n• Élection du comité\n1. Divers et propositions\n"
                      "a) Questions des membres", text)
        self.assertTrue(text.startswith("Procès-verbal de la séance\n\n"))
        markdown = text_of(raw_page(lines), markdown=True)[0]
        self.assertIn("## Ordre du jour", markdown)
        self.assertIn("- Approbation des comptes\n- Élection du comité\n1. Divers et propositions\n"
                      "- a) Questions des membres", markdown)

    def test_numbered_heading_or_numbered_list(self):
        heading = [(300, 400, "2. Principaux constats"), (300, 500, "1) Le premier constat porte sur les délais."),
                   (300, 560, "2) Le second constat porte sur les coûts."), *paragraph(300, 700, LONG)]
        markdown = text_of(raw_page(heading), markdown=True)[0]
        self.assertTrue(markdown.startswith("## 2. Principaux constats\n\n1) Le premier constat"), markdown)
        listing = [(300, 400, "1. Approbation des comptes"), (300, 460, "2. Élection du comité"),
                   (300, 520, "3. Divers"), *paragraph(300, 650, LONG)]
        markdown = text_of(raw_page(listing), markdown=True)[0]
        self.assertTrue(markdown.startswith("1. Approbation des comptes\n2. Élection du comité\n3. Divers\n\n"),
                        markdown)

    def test_table(self):
        rows = [("Poste", "2024", "2025"), ("Honoraires", "12 500", "13 100"), ("Frais", "800", "950")]
        lines = paragraph(300, 600, LONG[:2])
        for k, row in enumerate(rows):
            lines += [(300, 900 + 70 * k, row[0]), (1300, 900 + 70 * k, row[1]), (1800, 900 + 70 * k, row[2])]
        lines += paragraph(300, 1250, LONG[2:])
        text = text_of(raw_page(lines))[0]
        self.assertIn("Poste\t2024\t2025\nHonoraires\t12 500\t13 100\nFrais\t800\t950", text)
        markdown = text_of(raw_page(lines), markdown=True)[0]
        self.assertIn("| Poste | 2024 | 2025 |\n|---|---|---|\n| Honoraires | 12 500 | 13 100 |", markdown)

    def test_address_block_and_date_on_the_right(self):
        lines = [(300, 400, "Fiduciaire Romande SA"), (300, 450, "Rue du Lac 12"), (300, 500, "1003 Lausanne"),
                 (1400, 700, "Madame Anne Dupuis"), (1400, 750, "Chemin des Vignes 4"), (1400, 800, "1800 Vevey"),
                 (1500, 1000, "Lausanne, le 3 février 2025"), *paragraph(300, 1200, LONG)]
        text = text_of(raw_page(lines))[0]
        self.assertTrue(text.startswith("Fiduciaire Romande SA\nRue du Lac 12\n1003 Lausanne\n\n"
                                        "Madame Anne Dupuis\nChemin des Vignes 4\n1800 Vevey\n\n"
                                        "Lausanne, le 3 février 2025\n\nLe présent rapport"), text)

    def test_two_columns_between_full_width_parts(self):
        title = (300, 300, "Rapport des deux services de la société")
        left = paragraph(200, 500, [f"gauche {k} texte de la première colonne" for k in range(8)], pitch=56)
        right = paragraph(1300, 500, [f"droite {k} texte de la seconde colonne" for k in range(8)], pitch=56)
        end = paragraph(200, 1100, LONG)
        text = text_of(raw_page([title] + left + right + end))[0]
        order = [w for w in text.split() if w in ("Rapport", "gauche", "droite", "présent")]
        self.assertEqual(order, ["Rapport"] + ["gauche"] * 8 + ["droite"] * 8 + ["présent"])

    # -- 1.1.1 ---------------------------------------------------------------

    def test_narrow_side_column_whose_lines_run_on(self):
        # An agenda in a side column of 18 % of the text width, beside the
        # main article: read column after column, not as a table.
        side = ["Agenda", "12 janvier : apéritif", "de nouvel an.", "29 janvier : séance", "d'information.",
                "6 février : sortie", "à raquettes."]
        main = paragraph(820, 400, LONG + LONG[:3])
        lines = [(300, 400 + 60 * k, text) for k, text in enumerate(side)] + main
        text = text_of(raw_page(lines))[0]
        self.assertNotIn("\t", text)
        self.assertTrue(text.startswith("Agenda\n\n12 janvier : apéritif de nouvel an.\n\n29 janvier : séance "
                                        "d'information.\n\n6 février : sortie à raquettes.\n\nLe présent rapport"),
                        text)

    def test_numbered_list_with_a_lost_number_is_reported(self):
        items = ["1. La salle est louée aux sociétés locales.", "2. Les demandes sont adressées au greffe.",
                 "La location suit l'ordre des demandes.", "4. Le tarif est fixé par la Municipalité.",
                 "5. La vaisselle cassée est facturée."]
        lines = [(300, 500 + 90 * k, text) for k, text in enumerate(items)]
        pages, _texts = ocr_core.build_pages([raw_page(lines)])
        self.assertEqual(ocr_layout.numbering_gaps(pages), [(0, [3])])
        # Complete lists, a list that starts again, numbers on the next page: nothing.
        second = raw_page([(300, 500, "6. Le présent règlement entre en vigueur."), (300, 600, "1. Annexe.")])
        items[2] = "3. La location suit l'ordre des demandes."
        pages, _texts = ocr_core.build_pages([raw_page([(300, 500 + 90 * k, t) for k, t in enumerate(items)]),
                                              second])
        self.assertEqual(ocr_layout.numbering_gaps(pages), [])

    def test_where_a_lost_list_number_is_searched(self):
        # Hanging list: number, wide blank, text.  « 3. » was lost: it is
        # searched between the lines of « 2. » and « 4. », across the left
        # edge of the numbers, in the frame of the page image.
        lines = []
        for k, (number, text) in enumerate([("1.", "La salle est louée aux sociétés locales."),
                                            ("2.", "Les demandes sont adressées au greffe."),
                                            (None, "La location suit l'ordre des demandes."),
                                            ("4.", "Le tarif est fixé par la Municipalité.")]):
            if number:
                lines.append((300, 500 + 120 * k, number))
            lines.append((500, 500 + 120 * k, text))
        for skew in (0.0, 1.5, -2.5):
            pages, texts = ocr_core.build_pages([raw_page(lines, skew=skew)])
            self.assertIn("2. Les demandes sont adressées au greffe.\n", texts[0], "a list, not a table")
            [(page, style, missing, (x1, y1, x2, y2))] = ocr_layout.lost_number_areas(pages)
            self.assertEqual((page, style, missing), (0, ".", [3]))
            # The box « 3. » would have on the image, and the start of its text.
            whole = raw_page(lines + [(300, 740, "3.")], skew=skew)
            lost, text = whole["boxes"][-1], whole["boxes"][4]
            self.assertTrue(x1 <= lost[0] and lost[2] <= x2 < text[0], (x1, x2, lost, text))
            self.assertTrue(y1 <= lost[1] and lost[3] <= y2, (y1, y2, lost))

    def test_list_number_read_with_a_speck_as_second_dot(self):
        self.assertEqual(ocr_layout.clean_box_text("7.. Un état des lieux est établi."),
                         "7. Un état des lieux est établi.")
        self.assertEqual(ocr_layout.clean_box_text("7.."), "7.")
        self.assertEqual(ocr_layout.clean_box_text("Et puis..."), "Et puis...")
        self.assertEqual(ocr_layout.clean_box_text("12..."), "12...")

    def test_speck_read_as_a_full_stop_after_an_article(self):
        """« de », « la », « les »… are always followed by a word: a dot there is a speck."""
        clean = ocr_layout.clean_box_text
        self.assertEqual(clean("avec l'aide de.M. Jérôme Cuendet"), "avec l'aide de M. Jérôme Cuendet")
        self.assertEqual(clean("en accord avec la direction de. la Fondation."),
                         "en accord avec la direction de la Fondation.")
        self.assertEqual(clean("la.liste des immeubles"), "la liste des immeubles")
        self.assertEqual(clean("fermée à 22 h sur la."), "fermée à 22 h sur la")
        for kept in ("Prenez-les. Puis sortez.", "jean.de.la.fontaine@exemple.ch", "voir de.wikipedia.org",
                     "www.le.ch", "De. la", "et... puis", "Sion, le 12 mars."):
            self.assertEqual(clean(kept), kept)

    def test_two_column_key_value_table_stays_a_table(self):
        rows = [("Nom", "Dupuis"), ("Prénom", "Anne"), ("Adresse", "Chemin des Vignes 4, 1800 Vevey"),
                ("Téléphone", "021 555 12 34"), ("Courriel", "anne.dupuis@exemple.ch"),
                ("Date de naissance", "3 février 1961")]
        lines = paragraph(300, 400, LONG[:2])
        for k, (key, value) in enumerate(rows):
            lines += [(300, 700 + 60 * k, key), (900, 700 + 60 * k, value)]
        text = text_of(raw_page(lines))[0]
        self.assertIn("Nom\tDupuis\nPrénom\tAnne\nAdresse\tChemin des Vignes 4, 1800 Vevey\n"
                      "Téléphone\t021 555 12 34\nCourriel\tanne.dupuis@exemple.ch\n"
                      "Date de naissance\t3 février 1961", text)


class LineEndTest(unittest.TestCase):
    def join(self, lines, known=known_words):
        return text_of(raw_page(paragraph(300, 600, lines)), known=known)[0].strip()

    def test_hyphenated_words(self):
        lines = ["Les entretiens avec les collabo-", "rateurs ont lieu chaque année ; le porte-",
                 "parole les annonce le week-", "end précédent, comme le prévoit le rap-",
                 "port annuel de la direction générale."]
        self.assertEqual(self.join(lines), "Les entretiens avec les collaborateurs ont lieu chaque année ; "
                                           "le porte-parole les annonce le week-end précédent, comme le "
                                           "prévoit le rapport annuel de la direction générale.")

    def test_word_cut_into_two_words_is_glued(self):
        """Like hunspell, the fake French dictionary accepts any two known words
        joined by a hyphen (« seule-ment »): the joined French word wins; a real
        compound keeps its hyphen, even when English knows it glued (« rendezvous »)."""
        french = {"seulement", "seule", "ment", "journée", "jour", "née", "souvent", "sou", "vent", "forte",
                  "fortement", "porte", "parole", "porte-parole", "rendez", "vous", "rendez-vous", "week-end",
                  "end", "grand", "mère", "grand-mère", "après", "midi", "après-midi", "auto", "école",
                  "la", "le", "et", "il", "vient", "pour", "un", "une", "nous", "voir", "chaque"}
        english = {"rendezvous", "weekend", "week", "end"}

        def accepted(word, dictionary):
            parts = word.split("-")
            return word in dictionary or (len(parts) > 1 and all(p in dictionary for p in parts))

        def known(words, french_only=False):
            return {w for w in words if accepted(w, french) or (not french_only and accepted(w, english))}

        lines = ["Il vient seule-", "ment pour la jour-", "née et sou-", "vent le porte-", "parole et la grand-",
                 "mère pour un rendez-", "vous chaque après-", "midi, forte-", "ment."]
        self.assertEqual(self.join(lines, known=known),
                         "Il vient seulement pour la journée et souvent le porte-parole et la grand-mère "
                         "pour un rendez-vous chaque après-midi, fortement.")

    def test_capital_after_the_hyphen(self):
        self.assertEqual(self.join(["Le rapport a été rédigé par Jean-", "Pierre Martin à Saint-",
                                    "Gall et à Lausanne."]),
                         "Le rapport a été rédigé par Jean-Pierre Martin à Saint-Gall et à Lausanne.")

    def test_unknown_words_keep_their_hyphen(self):
        self.assertEqual(self.join(["Le système de gestion inter-", "opérable est installé."]),
                         "Le système de gestion inter-opérable est installé.")

    def test_without_dictionaries_the_hyphen_goes(self):
        self.assertEqual(self.join(["Les entretiens avec les collabo-", "rateurs ont lieu."], known=None),
                         "Les entretiens avec les collaborateurs ont lieu.")

    def test_hyphen_lost_by_the_scan(self):
        # « exté » unknown, « extérieurs » known: glued; « la maison » stays two words.
        self.assertEqual(self.join(["Les auditeurs exté", "rieurs visitent la", "maison chaque année."]),
                         "Les auditeurs extérieurs visitent la maison chaque année.")

    def test_a_dash_is_not_a_cut(self):
        self.assertEqual(self.join(["Le délai est respecté -", "sauf exception."]),
                         "Le délai est respecté - sauf exception.")


class SpacingTest(unittest.TestCase):
    def test_french_spacing_only_in_french_documents(self):
        french = ["Objet : contrat ; durée : un an ! Taux : 5 % ou 10 %", "Remarque: voir annexe; délai 3%"]
        self.assertEqual(ocr_layout.french_spacing(french)[1], "Remarque : voir annexe ; délai 3 %")
        english = ["Note: see annex; rate 5%", "Date: today!"]
        self.assertEqual(ocr_layout.french_spacing(english), english)
        self.assertEqual(ocr_layout.french_spacing(["Voir https://exemple.ch : ok ; a : b ; c : d"])[0],
                         "Voir https://exemple.ch : ok ; a : b ; c : d")

    def test_no_double_spaces(self):
        page = raw_page([(300, 600, "Ensemble   des"), (700, 600, "règles  du contrat")] + paragraph(300, 700, LONG))
        self.assertNotIn("  ", text_of(page)[0])


class DocumentTest(unittest.TestCase):
    def test_page_markers_and_formats(self):
        pages = [raw_page(paragraph(300, 600, LONG)), raw_page(paragraph(300, 600, LONG[:2]))]
        _analysed, texts = ocr_core.build_pages(pages)
        document = ocr_core.join_pages(texts, marker="line")
        self.assertTrue(document.startswith("=== Page 1/2 ===\n\nLe présent rapport"))
        self.assertIn("\n\n=== Page 2/2 ===\n\nLe présent rapport", document)
        self.assertIn("\f", ocr_core.join_pages(texts, marker="formfeed"))
        self.assertNotIn("===", ocr_core.join_pages(texts, marker="none"))
        _analysed, markdown = ocr_core.build_pages(pages, markdown=True)
        self.assertIn("---\n\n*Page 2/2*", ocr_core.join_pages(markdown, marker="line", markdown=True))

    def test_empty_page(self):
        _analysed, texts = ocr_core.build_pages([raw_page([]), raw_page(paragraph(300, 600, LONG))])
        self.assertEqual(texts[0], "")
        self.assertTrue(texts[1].startswith("Le présent"))


if __name__ == "__main__":
    unittest.main()
