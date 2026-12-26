"""Documents in English: language detected, and the rules of ocr_language.ENGLISH."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ocr_core  # noqa: E402
import ocr_layout  # noqa: E402
import ocr_pipeline  # noqa: E402
from ocr_language import ENGLISH, FRENCH, LANGUAGES, detect  # noqa: E402

ENGLISH_WORDS = set("""
    the a an and of to in is are for with this that each it if we be has have employee employees must keep lock locked
    screen personal data equipment available was reviewed questions cross cut flat rate part time shred well known
    follow up followup check in document documents company office finance dept will pay approx five chair closed meeting
    month before claim claims work force electricity café which can see report reports list first second i
    """.split())
FRENCH_WORDS = set("le la les un une de du et est eut ail plat clos général conseil a pour".split())


def known(words, main_only=False):
    """Dictionaries of an English document: a compound is known by its parts, in English only."""
    def accepted(word, lexicon):
        return word in lexicon or (word == word.capitalize() and word.lower() in lexicon)  # as hunspell

    return {w for w in words if all(accepted(p, ENGLISH_WORDS) for p in w.split("-"))
            or (not main_only and accepted(w, FRENCH_WORDS))}


class DetectionTest(unittest.TestCase):
    def test_language_of_a_document(self):
        cases = {
            "en": ["This policy applies to all the employees of the company.", "Payment is due within 30 days of the "
                   "date of this invoice and must be made to the account below."],
            "fr": ["Le présent règlement s'applique à tous les collaborateurs de la commune.", "Le team leader du "
                   "projet « The Bridge » est M. Rochat ; le workflow est dans le cloud."],
        }
        for code, texts in cases.items():
            for text in texts:
                with self.subTest(text=text):
                    self.assertIs(detect([text]), LANGUAGES[code])

    def test_french_without_evidence_or_in_a_third_language(self):
        for text in ("", "Invoice 2026-114", "Die Gemeinde ist für den Unterhalt der Strasse zuständig, und wird in "
                     "der Regel von dem Kanton unterstützt.", "Il Comune è responsabile della strada e non del ponte.",
                     "De gemeente is niet verantwoordelijk voor het onderhoud van de weg of van een brug."):
            with self.subTest(text=text):
                self.assertIs(detect([text]), FRENCH)

    def test_the_language_with_most_words_wins(self):
        english = "The chair of the board and the members of the committee are listed with their votes."
        french = "Le président et les membres du comité."
        self.assertIs(detect([french, english, english]), ENGLISH)
        self.assertIs(detect([english, french * 4]), FRENCH)


class EnglishRulesTest(unittest.TestCase):
    def repair(self, text, **kwargs):
        texts, fixes = ocr_core.repair_words([text], known, language=ENGLISH, **kwargs)
        return texts[0], fixes

    def test_misread_words(self):
        cases = {
            "The persohal data is avajlable.": "The personal data is available.",       # h/n, j/i
            "Each employee must löck the screen.": "Each employee must lock the screen.",  # a stain above a letter
            "The equlpment was revlewed.": "The equipment was reviewed.",
            "Thls document is reviewed.": "This document is reviewed.",                  # starts the sentence
            "The review ofthe claims is part ofa document.": "The review of the claims is part of a document.",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.repair(text)[0], expected)

    def test_correct_words_stay(self):
        for text in (
            "Use a cross-cut shredder at a flat-rate.",      # up to 1.2.0: “cross-eut”, “fiat-rate”
            "She works part-time in a well-known café.",
            "The report by Andrés García and Zoë Müller.",   # names
            "Bristól is the seat of the company.",           # a name even at the start of a sentence
            "le conseil général",                            # French words quoted
        ):
            with self.subTest(text=text):
                self.assertEqual(self.repair(text), (text, {}))

    def test_words_read_with_certainty_stay(self):
        self.assertEqual(self.repair("The persohal data.", sure_words={"persohal"})[1], {})

    def test_dots_of_abbreviations_and_specks(self):
        def dots(text):
            return ocr_core.drop_speck_dots(text, known, ENGLISH)[0]

        self.assertEqual(dots("the Finance Dept. will pay approx. five claims"),
                         "the Finance Dept. will pay approx. five claims")
        self.assertEqual(dots("Keep.the document in the.office"), "Keep the document in the office")
        self.assertEqual(dots("see report.pdf or company.com"), "see report.pdf or company.com")
        self.assertEqual(ocr_layout.clean_box_text("the.screen and. the office", ENGLISH), "the screen and the office")
        self.assertEqual(ocr_layout.clean_box_text("des. pas", ENGLISH), "des. pas")

    def test_words_cut_at_a_line_end(self):
        pairs = [("docu", "ment", True), ("well", "known", True), ("follow", "up", True), ("part", "time", True)]
        verdicts = ocr_layout.line_end_verdicts(pairs, known, ENGLISH)
        self.assertEqual([verdicts[p] for p in pairs], ["joined", "compound", "compound", "compound"])
        lost = [("cut", "ting", False), ("the", "claims", False)]  # hyphen lost: “cut” is a word, “ting” is not
        verdicts = ocr_layout.line_end_verdicts(lost, lambda words, main_only=False: known(words) | ({"cutting"} & set(words)),
                                                ENGLISH)
        self.assertEqual([verdicts[p] for p in lost], ["joined", None])

    def test_ordinals(self):
        cases = {
            "before the Sth of each month": "before the 5th of each month",
            "the lst quarter": "the 1st quarter",
            "2lst May and May 2Oth": "21st May and May 20th",
            "the 3lst": "the 31st",
            "From May ist the library": "From May 1st the library",
            "in the 196os, the 19sos and the I990s": "in the 1960s, the 1950s and the 1990s",
        }
        for text, expected in cases.items():
            self.assertEqual(ocr_core.repair_ordinals(text)[0], expected)
        for text in ("Ist das so", "Sth is wrong", "the 1st, 2nd and 3rd", "in the 1990s", "the 2lth"):
            self.assertEqual(ocr_core.repair_ordinals(text), (text, []))

    def test_whole_page(self):
        def page(*lines):
            boxes = [[300, 300 + 60 * k, 300 + 18 * len(t), 340 + 60 * k] for k, t in enumerate(lines)]
            return {"texts": list(lines), "scores": [0.98] * len(lines), "boxes": boxes, "width": 2480, "height": 3508}

        lines = ("Each employee must keep the persohal data", "locked before the Sth of each month.")
        self.assertEqual(ocr_core.build_pages([page(*lines)], known, language=ENGLISH)[1],
                         ["Each employee must keep the personal data locked before the 5th of each month.\n"])

    def test_line_of_an_address_is_no_heading(self):
        def heading(text):
            lines = [ocr_layout.Line([ocr_layout.Item(t, 0.99, 300, y, 300 + 18 * len(t), y + 40)])
                     for t, y in ((text, 300), ("London SW11 6QF", 360))]
            blocks = [ocr_layout.Block("para", [line], False) for line in lines]
            for block in blocks:
                block.text = block.lines[0].text
            ocr_layout._mark_headings(blocks, 40)
            return blocks[0].heading

        self.assertEqual([heading(t) for t in ("14 Quay Street", "3 Old Mill Rd.", "4 Update on projects",
                                               "2. Street works")], [False, False, True, True])

    def test_prompt_in_the_language_of_the_document(self):
        prompt = ocr_core.build_prompt("The persohal data is here.", ["persohal"], ENGLISH)
        self.assertTrue(prompt.startswith(ocr_core.PROMPT_HEADER_ENGLISH))
        self.assertIn("Words to examine: “persohal”", prompt)
        self.assertIn("1. The persohal data is here.", prompt)
        self.assertNotIn("Extraits", prompt)
        self.assertIn("Mots à examiner : « donnces »", ocr_core.build_prompt("Les donnces.", ["donnces"]))

    def test_names_after_english_titles_are_not_corrected(self):
        unknown = {"Galand", "persohal"}
        page = "Miss Anne Galand and Professor Galand sent the persohal data."
        text, applied, rejected = ocr_core.apply_corrections(
            page, [{"find": "Miss Anne Galand", "replace": "Miss Anne Galland"},
                   {"find": "persohal", "replace": "personal"}], unknown_words=unknown)
        self.assertEqual(text, page.replace("persohal", "personal"))
        self.assertEqual((len(applied), len(rejected)), (1, 1))


CHECKER = ocr_pipeline.SpellChecker(ENGLISH)


@unittest.skipUnless(CHECKER.available, "enchant-2 or the English dictionary is missing")
class RealEnglishDictionariesTest(unittest.TestCase):
    # Correct words and names of ordinary documents, several unknown to the dictionaries.
    CORRECT = """
        The café on Whitlock Road is well-known for its naïve décor. A follow-up, a cross-cut shredder and a flat-rate
        fee; part-time staff, vis-à-vis the landlord. The organisation's programme; the organization's program. Colour
        and color, authorise and authorize, licence and license. Onboarding, timesheets, chatbots and paywalls,
        geothermal, biogas, rewilding, microservices, hotdesking, coworking and upcycling. Mr. García, Ms. Dvořák, Dr.
        Müller, Mrs. O'Brien. Millbrook, Duffield, Rochford and Llandudno. Don't, can't, we'll, I'm, they've, it's.
        The résumé of the fiancée; a jalapeño, a piñata, a smörgåsbord. Kerbside, allotment, bylaws, cheque, tonnes.
        """

    def test_correct_words_stay(self):
        texts, fixes = ocr_core.repair_words([self.CORRECT], CHECKER.known_words, language=ENGLISH)
        self.assertEqual((texts, fixes), ([self.CORRECT], {}))

    def test_misread_words(self):
        for wrong, right in (("persohal", "personal"), ("avajlable", "available"), ("löck", "lock"),
                             ("cross-eut", "cross-cut"), ("part-tirne", "part-time"), ("equlpment", "equipment"),
                             ("emp1oyee", "employee"), ("électricity", "electricity"), ("penșion", "pension")):
            with self.subTest(wrong=wrong):
                self.assertEqual(ocr_core.repair_words([f"see the {wrong} here"], CHECKER.known_words,
                                                       language=ENGLISH)[0], [f"see the {right} here"])

    def test_words_cut_at_a_line_end(self):
        cases = {("docu", "ment"): "joined", ("employ", "ees"): "joined", ("organi", "zation"): "joined",
                 ("with", "out"): "joined", ("follow", "up"): "compound", ("well", "known"): "compound",
                 ("flat", "rate"): "compound"}
        pairs = [(head, tail, True) for head, tail in cases]
        verdicts = ocr_layout.line_end_verdicts(pairs, CHECKER.known_words, ENGLISH)
        self.assertEqual({(head, tail): verdicts[(head, tail, True)] for head, tail in cases}, cases)


if __name__ == "__main__":
    unittest.main()
