"""Unit tests of ocr_core (pure text processing)."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ocr_core  # noqa: E402


def box(x1, y1, x2, y2):
    return [x1, y1, x2, y2]


class ReconstructLayoutTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(ocr_core.reconstruct_layout([], [], []), "")
        self.assertEqual(ocr_core.reconstruct_layout(["  ", ""], [box(0, 0, 1, 1)] * 2, [1, 1]), "")

    def test_boxes_on_one_line_are_read_left_to_right(self):
        texts = ["monde", "Bonjour"]
        boxes = [box(200, 102, 300, 130), box(10, 100, 150, 128)]
        self.assertEqual(ocr_core.reconstruct_layout(texts, boxes, [0.9, 0.9]), "Bonjour monde")

    def test_close_lines_form_a_paragraph_and_gaps_split(self):
        texts = ["ligne 1", "ligne 2", "après un blanc"]
        boxes = [box(10, 100, 200, 130), box(10, 135, 200, 165), box(10, 260, 200, 290)]
        self.assertEqual(ocr_core.reconstruct_layout(texts, boxes, [1, 1, 1]),
                         "ligne 1 ligne 2\n\naprès un blanc")

    def test_order_by_vertical_position(self):
        texts = ["bas", "haut"]
        boxes = [box(10, 500, 100, 530), box(10, 100, 100, 130)]
        self.assertEqual(ocr_core.reconstruct_layout(texts, boxes, [1, 1]), "haut\n\nbas")


class CleanPageTest(unittest.TestCase):
    def test_footer_variants_are_removed(self):
        for footer in ("C2-Standard-C2-02", "C1 Confidential C1 02", "C3 - Confidentiel - C3 - 02",
                       "c2 interne c2 2", "C2-Standard-C2-02 7"):
            with self.subTest(footer=footer):
                clean, footers, numbers = ocr_core.clean_page(f"Texte du corps.\n\n{footer}\n")
                self.assertEqual(clean, "Texte du corps.\n")
                self.assertEqual((footers, numbers), (1, 0))

    def test_reference_inside_a_sentence_is_kept(self):
        text = "Voir la classification C2-Standard-C2-02 pour ce document.\n"
        self.assertEqual(ocr_core.clean_page(text), (text, 0, 0))

    def test_mismatched_level_is_not_a_footer(self):
        text = "Corps\n\nC2-Standard-C3-02\n"
        self.assertEqual(ocr_core.clean_page(text)[1], 0)

    def test_page_numbers_at_page_edges(self):
        clean, footers, numbers = ocr_core.clean_page("3\n\nTitre\n\nCorps\n\n12\n\nC1 Public C1 02\n")
        self.assertEqual(clean, "Titre\n\nCorps\n")
        self.assertEqual((footers, numbers), (1, 2))

    def test_numbers_inside_the_page_are_kept(self):
        clean, _, numbers = ocr_core.clean_page("Titre\n\n42\n\nCorps\n")
        self.assertEqual(clean, "Titre\n\n42\n\nCorps\n")
        self.assertEqual(numbers, 0)

    def test_blank_lines_are_collapsed_and_lines_right_stripped(self):
        self.assertEqual(ocr_core.clean_page("a  \n\n\n\nb\n")[0], "a\n\nb\n")

    def test_empty_results(self):
        self.assertEqual(ocr_core.clean_page(""), ("", 0, 0))
        self.assertEqual(ocr_core.clean_page("C2-Standard-C2-02\n"), ("", 1, 0))

    def test_remove_footer_lines(self):
        text, removed = ocr_core.remove_footer_lines("a\nC2-Standard-C2-02\nb\n")
        self.assertEqual(text, "a\nb\n")
        self.assertEqual(removed, ["C2-Standard-C2-02"])


class ParseResponseTest(unittest.TestCase):
    def test_object_and_array(self):
        self.assertEqual(ocr_core.parse_llm_response('{"corrections": [{"find": "a", "replace": "b"}]}'),
                         ([{"find": "a", "replace": "b"}], None))
        self.assertEqual(ocr_core.parse_llm_response("[]"), ([], None))

    def test_markdown_fence_and_think_block(self):
        answer = '<think>je réfléchis</think>\n```json\n{"corrections": []}\n```'
        self.assertEqual(ocr_core.parse_llm_response(answer), ([], None))

    def test_unusable_answers(self):
        for answer in ("", "   ", "pas du JSON", '{"corrections": [', '{"autre": 1}', '"texte"', "42"):
            with self.subTest(answer=answer):
                corrections, problem = ocr_core.parse_llm_response(answer)
                self.assertIsNone(corrections)
                self.assertTrue(problem)


class ApplyCorrectionsTest(unittest.TestCase):
    TEXT = "Les règles de l'lA et de l'intclligence artificielle (art. 12).\n"

    def apply(self, corrections, text=None):
        return ocr_core.apply_corrections(self.TEXT if text is None else text, corrections)

    def test_valid_corrections(self):
        corrected, applied, rejected = self.apply([
            {"find": "l'lA", "replace": "l'IA"},
            {"find": "intclligence", "replace": "intelligence"},
        ])
        self.assertEqual(corrected, "Les règles de l'IA et de l'intelligence artificielle (art. 12).\n")
        self.assertEqual(len(applied), 2)
        self.assertEqual(rejected, [])

    def test_rejections(self):
        cases = {
            "not a dict": ("x", "pas un objet"),
            "missing replace": ({"find": "règles"}, "absent ou vide"),
            "non string": ({"find": "règles", "replace": 3}, "absent ou vide"),
            "empty find": ({"find": "", "replace": "x"}, "absent ou vide"),
            "empty replace": ({"find": "règles", "replace": ""}, "absent ou vide"),
            "identical": ({"find": "règles", "replace": "règles"}, "identiques"),
            "newline": ({"find": "règles", "replace": "rè\ngles"}, "saut de ligne"),
            "too long": ({"find": "règles", "replace": "x" * 101}, "plus de 100"),
            "absent": ({"find": "absent", "replace": "présent"}, "absent du texte"),
            "not unique": ({"find": "de l'", "replace": "du "}, "pas unique"),
            "digit changed": ({"find": "art. 12", "replace": "art. 13"}, "nombres"),
            "digit added": ({"find": "règles", "replace": "règles 2"}, "nombres"),
        }
        for name, (correction, reason) in cases.items():
            with self.subTest(name):
                corrected, applied, rejected = self.apply([correction])
                self.assertEqual(corrected, self.TEXT)
                self.assertEqual(applied, [])
                self.assertEqual(len(rejected), 1)
                self.assertIn(reason, rejected[0]["reason"])

    def test_duplicate_find_is_used_once(self):
        _, applied, rejected = self.apply([{"find": "intclligence", "replace": "intelligence"},
                                           {"find": "intclligence", "replace": "intelligenze"}])
        self.assertEqual((len(applied), len(rejected)), (1, 1))
        self.assertEqual(rejected[0]["reason"], "find déjà utilisé")

    def test_cannot_act_on_text_created_by_a_previous_correction(self):
        # "abc" is unique in the original text; after the first correction
        # it occurs twice, so the second correction must be rejected.
        corrected, applied, rejected = ocr_core.apply_corrections(
            "abc xbc\n", [{"find": "xbc", "replace": "abc"}, {"find": "abc", "replace": "ABC"}])
        self.assertEqual(corrected, "abc abc\n")
        self.assertEqual((len(applied), len(rejected)), (1, 1))
        # Text that only exists after a correction cannot be corrected either.
        corrected, applied, rejected = ocr_core.apply_corrections(
            "xbc\n", [{"find": "xbc", "replace": "abc"}, {"find": "abc", "replace": "ABC"}])
        self.assertEqual((corrected, len(applied), len(rejected)), ("abc\n", 1, 1))

    def test_limit(self):
        text = " ".join(f"mot{chr(97 + i)}x" for i in range(15))
        corrections = [{"find": f"mot{chr(97 + i)}x", "replace": f"mot{chr(97 + i)}"} for i in range(15)]
        _, applied, rejected = ocr_core.apply_corrections(text, corrections)
        self.assertEqual((len(applied), len(rejected)), (10, 5))
        self.assertEqual(rejected[0]["reason"], "plus de 10 corrections")


class OcrPlausibilityTest(unittest.TestCase):
    """Real proposals of gemma3:4b on a 4-page directive (V5 and 1.0 runs)."""

    TEXT = ("Les règles de l'lA. intclligence altérerles ouverture si. CONTRÔLES DE NIVEAU 1A. "
            "collaborateur. 2F Risques. d'un squeeze. 1.1Fondamentaux. Compliance. inté rêt. de la "
            "tiers(parking) art.12 dIrective. information. Les risques: utile; fin")
    UNKNOWN = {"intclligence", "altérerles", "l'lA", "inté", "rêt"}

    def check(self, find, replace, unknown=UNKNOWN):
        _, applied, rejected = ocr_core.apply_corrections(self.TEXT, [{"find": find, "replace": replace}],
                                                          unknown_words=unknown)
        return None if applied else rejected[0]["reason"]

    def test_manifest_ocr_errors_are_applied(self):
        for find, replace in (("l'lA", "l'IA"), ("intclligence", "intelligence"), ("altérerles", "altérer les"),
                              ("1.1Fondamentaux", "1.1 Fondamentaux"), ("inté rêt", "intérêt"),
                              ("tiers(parking)", "tiers (parking)"), ("art.12", "art. 12"),
                              ("dIrective", "directive")):
            with self.subTest(find=find):
                self.assertIsNone(self.check(find, replace, unknown=self.UNKNOWN | {"dIrective"}))

    def test_edits_of_correct_text_are_refused(self):
        cases = {
            ("ouverture", "ouverture."): "ajoute du texte",
            ("CONTRÔLES DE NIVEAU 1A", "Contrôles de Niveau 1A"): "capitales",
            ("2F", "2.F"): "ajoute du texte",
            ("d'un", "d’un"): "apostrophe",
            ("collaborateur", "collaborateurs"): "mot correct",
            ("Compliance", "de Conformité"): "mot correct",
            ("de la", "dela"): "mot correct",
            ("information", "in formation"): "mot correct",
            ("risques:", "risques :"): "espaces",
            ("utile;", "utile ;"): "espaces",
            ("Les risques:", "Les  risques:"): "espaces",
        }
        for (find, replace), reason in cases.items():
            with self.subTest(find=find):
                self.assertIn(reason, self.check(find, replace))

    def test_audit_round_1_cases(self):
        """A known word next to an OCR error must not be modified either."""
        unknown = self.UNKNOWN | {"FINMA", "SaaS", "l'intclligence"}
        text = "La FINMA exige que chaque collaborateur respecte l'intclligence artificielle et la directive SaaS."
        cases = {
            ("FINMA exige que chaque collaborateur", "FINMA exige que chaque collaborateurs"): "mot correct",
            ("l'intclligence artificielle", "l'intelligence humaine"): "mot correct",
            ("directive SaaS", "SaaS policy"): "supprime du texte",
            ("SaaS", "Sas"): "nom de marque",
            ("FINMA", "FINAL"): "sigle",
            ("l'intclligence", "l'intelligenceX"): "mot inconnu",
            ("l'intclligence", "l'esprit"): "lettre",
        }
        for (find, replace), reason in cases.items():
            with self.subTest(find=find):
                _, applied, rejected = ocr_core.apply_corrections(
                    text, [{"find": find, "replace": replace}], unknown_words=unknown | {"l'intelligenceX"})
                self.assertEqual(applied, [])
                self.assertIn(reason, rejected[0]["reason"])

    def test_audit_round_2_cases(self):
        """Fragments of words, slipped-in words and punctuation are refused."""
        unknown = {"nformation", "sécurit", "bligatoire", "proprcs", "collaborateurlui", "l'intclligence",
                   "rnarché", "el", "intelli", "gence", "altérerlcs"}
        cases = {
            ("l'information utile", "nformation", "formation"): "milieu d'un mot",
            ("la sécurité", "sécurit", "sécu"): "milieu d'un mot",
            ("est obligatoire", "bligatoire", "obligatoire"): "milieu d'un mot",
            ("les fonds proprcs", "proprcs", "pas propres"): "lettres ajoutées",
            ("les fonds proprcs", "proprcs", "propres non"): "lettres ajoutées",
            ("de l'intclligence ici", "l'intclligence", "l'intelligence non humaine"): "lettres ajoutées",
            ("le collaborateurlui dit", "collaborateurlui", "collaborateur"): "plus d'une lettre",
            ("le collaborateurlui dit", "collaborateurlui", "collaborateur ne lui"): "lettres ajoutées",
            ("de l'intclligence ici", "l'intclligence", "l'intelligence."): "ponctuation",
            ("de l'intclligence, donc", "l'intclligence,", "l'intelligence"): "ponctuation",
            ("de l'intclligence (voir)", "l'intclligence (voir)", "l'intelligence(voir)"): "espaces autour",
            ("norme ISO27001 ici", "ISO27001", "ISO 27001"): "espaces",
            ("en IPv6 ici", "IPv6", "IPv 6"): "espaces",
            ("en B2B ici", "B2B", "B 2 B"): "espaces",
            ("chaque collaborateur(s) ici", "collaborateur(s)", "collaborateur (s)"): "espaces",
        }
        for (text, find, replace), reason in cases.items():
            with self.subTest(find=find, replace=replace):
                corrected, applied, rejected = ocr_core.apply_corrections(
                    text, [{"find": find, "replace": replace}], unknown_words=unknown)
                self.assertEqual((corrected, applied), (text, []))
                self.assertIn(reason, rejected[0]["reason"])
        for text, find, replace in (("le rnarché", "rnarché", "marché"), ("lui el moi", "el", "et"),
                                    ("une intelli|gence", "intelli|gence", "intelligence"),
                                    ("d'altérerlcs prix", "altérerlcs", "altérer les")):
            with self.subTest(find=find):
                _, applied, _ = ocr_core.apply_corrections(text, [{"find": find, "replace": replace}],
                                                           unknown_words=unknown)
                self.assertEqual(len(applied), 1)

    def test_spelling_must_stay_close(self):
        self.assertIn("trop éloignée", self.check("intclligence", "considérable", unknown=self.UNKNOWN))

    def test_without_dictionary_only_the_structural_rules_apply(self):
        self.assertIsNone(self.check("collaborateur", "collaborateurs", unknown=None))
        self.assertIn("invérifiable", self.check("de la", "dela", unknown=None))
        self.assertIn("invérifiable", self.check("CONTRÔLES DE NIVEAU 1A", "Contrôles de Niveau 1A",
                                                 unknown=None).replace("capitales", "invérifiable"))
        self.assertIn("ajoute du texte", self.check("ouverture", "ouverture.", unknown=None))

    def test_words(self):
        self.assertEqual(ocr_core.words_of("l'lA d’un 1.1Fondamentaux C2-02 été"),
                         ["l'lA", "d’un", "Fondamentaux", "C", "été"])
        self.assertEqual(ocr_core.words_to_check([{"find": "b a"}, {"find": 3}, "x", {"find": "a"}]), ["a", "b"])


class RepairAccentsTest(unittest.TestCase):
    """Words one accent away from exactly one known word."""

    KNOWN = {"la", "le", "lé", "du", "dû", "lieu", "surveillance", "aucune", "dossiers", "n'a", "est",
             "au", "de", "elle", "comité", "réunion", "à", "pour", "rien", "place", "siège", "il", "et",
             "dit", "fixé", "Zurich", "Müller"}

    def known(self, words):
        # Like hunspell: a word written with a capital is known if its lower-case form is.
        return {w for w in words if w in self.KNOWN or w[:1].lower() + w[1:] in self.KNOWN}

    def repair(self, *texts):
        return ocr_core.repair_accents(list(texts), self.known)

    def test_accent_errors_are_repaired(self):
        texts, fixes = self.repair("La survéillance au lièu de réunion.\n", "Auçune place, n'à rien ; dóssiers.\n")
        self.assertEqual(texts, ["La surveillance au lieu de réunion.\n", "Aucune place, n'a rien ; dossiers.\n"])
        self.assertEqual(fixes, {"survéillance": "surveillance", "lièu": "lieu", "Auçune": "Aucune",
                                 "n'à": "n'a", "dóssiers": "dossiers"})

    def test_every_occurrence_and_only_whole_words(self):
        texts, _ = self.repair("lièu, lièu-dit, lièux et lièu.\n")
        self.assertEqual(texts, ["lieu, lièu-dit, lièux et lieu.\n"])

    def test_ambiguous_word_is_left(self):
        # « dü » could be « du » or « dû », « Lè » could be « Le » or « Lé ».
        self.assertEqual(self.repair("Il est dü. Lè comité.\n")[1], {})

    def test_a_capital_only_becomes_an_ordinary_word(self):
        # « Zürich » → « Zurich » would turn a correct name into another one.
        # Since 1.1.4, a capitalised word with a sign foreign to French in
        # the middle of a sentence is a name too (« au Comíté », like « de
        # Mme Hadžić »): it stays.
        texts, fixes = self.repair("Siège à Zürich. Élle est au Comíté.\n")
        self.assertEqual(fixes, {"Élle": "Elle"})
        self.assertEqual(texts, ["Siège à Zürich. Elle est au Comíté.\n"])

    def test_capitalised_words_with_foreign_signs_are_names(self):
        french = {"pendant", "ensuite", "la", "séance", "le", "comité", "a", "voté", "sala", "jovicic", "hadzic",
                  "greffe", "du", "dossier", "de", "mme", "est", "transmis", "signé"}
        english = {"music", "basic"}

        def known(words, french_only=False):
            lexicon = french if french_only else french | english
            return {w for w in words if w.lower() in lexicon}

        cases = {
            # The start of a sentence that goes on in French, a long word: a stain.
            "Pęndant la séance, le comité a voté.": "Pendant la séance, le comité a voté.",
            "Ęnsuite le comité a voté.": "Ensuite le comité a voté.",
            # Names: after a title, in mid-sentence, in a list, in a column, at
            # the end of a line, or short (« Šala » → « Sala » is French).
            "Le dossier de Mme Hadžić est transmis.": None,
            "Le comité a voté avec Jovičić.": None,
            "Présents : Jovičić Ana, Hadžić Emir": None,
            "Hadžić\tAmra\t1985": None,
            "Signé : Jovičić": None,
            "Šala a signé.": None,
            # Never a word of another dictionary (« music », « basic »).
            "le dossier de la mušić du comité": None,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(ocr_core.repair_words([text], known)[0], [expected or text])

    def test_a_short_grammatical_word_is_repaired_at_the_start_of_a_sentence(self):
        # 1.1.5: a closed list of grammatical words (SENTENCE_WORDS) whatever
        # their length; another short capitalised word may be a name.
        french = {"voici", "selon", "pain", "le", "rapport", "la", "loi", "a", "signé", "du", "comité", "de", "rien"}

        def known(words, french_only=False):  # a capital first only, as hunspell (not « VoIci »)
            return {w for w in words if w[:1].lower() + w[1:] in french}

        cases = {
            "Volci le rapport du comité.": "Voici le rapport du comité.",
            "Le comité a signé. Selom la loi, rien.": "Le comité a signé. Selon la loi, rien.",
            "Paln a signé le rapport.": None,              # « pain » is French, but no grammatical word
            "Le rapport de Volci.": None,                  # not at the start of a sentence
            "Présents : Selom Ana": None,                  # a list of names
            "Volci a signé. Le comité de Volci.": None,    # a name somewhere: a name everywhere
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(ocr_core.repair_words([text], known)[0], [expected or text])

    def test_a_foreign_accent_in_a_long_capitalised_word_becomes_a_french_accent(self):
        # 1.1.5: anywhere in the sentence, when the French accent in its place
        # gives a French word (a common noun in a title); a name keeps it.
        french = {"bâtiments", "hôpitaux", "rôme", "martinez", "le", "programme", "fonds", "du", "canton", "dossier"}

        def known(words, french_only=False):
            return {w for w in words if w.lower() in french}

        cases = {
            "Le programme Bátiments du canton.": "Le programme Bâtiments du canton.",
            "Le fonds Hópitaux du canton.": "Le fonds Hôpitaux du canton.",
            "Le dossier Martínez du canton.": None,   # no French word with « î »: a name
            "Le fonds Róme du canton.": None,         # fewer than seven letters: a name
            "Le dossier Ibáñez du canton.": None,     # « ñ » has no French accent
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(ocr_core.repair_words([text], known)[0], [expected or text])

    def test_a_capital_changes_only_where_it_starts_a_sentence(self):
        # « Hadžić » after « Mme » somewhere: a name everywhere, even at the
        # start of a sentence of seven letters or more elsewhere.
        def known(words, french_only=False):
            return {w for w in words if w.lower() in {"hadzice", "a", "signé", "mme", "et"}}

        text = "Hadžiće a signé. Mme Hadžiće et le comité.\n"
        self.assertEqual(ocr_core.repair_words([text], known), ([text], {}))

    def test_names_after_a_title_and_acronyms_are_left(self):
        self.assertEqual(self.repair("Pour M. Mûller, la FÍNMA.\n")[1], {})

    def test_signs_foreign_to_french(self):
        # A sign above a letter is an accent read in the wrong direction
        # (« oú »: « où », not « ou »); below, a stain under the letter
        # (« nę »: « ne », not « né »); a letter next to the stain may be
        # spoilt too, in a long word.
        self.KNOWN = self.KNOWN | {"ou", "où", "ne", "né", "votre", "environ", "clôtures", "pension"}
        texts, fixes = self.repair("Il dit oú il nę voit rien, votrę pensioń ębviron ; clótures.\n")
        self.assertEqual(fixes, {"oú": "où", "nę": "ne", "votrę": "votre", "pensioń": "pension",
                                 "ębviron": "environ", "clótures": "clôtures"})
        self.assertEqual(ocr_core.foreign_variants("Łódź")[0], "Łodz")  # « Ł » has no base letter
        self.assertEqual(ocr_core.foreign_variants("été"), (None, set(), set()))

    def test_exact_text_of_a_digital_pdf_is_left(self):
        def page(text, **extra):
            return {"texts": [text], "scores": [0.99], "boxes": [[300, 1700, 300 + 30 * len(text), 1750]],
                    "width": 2480, "height": 3508, **extra}

        pages, texts = ocr_core.build_pages([page("Au lièu de la réunion."), page("Le lièu est fixé.", source="pdf")],
                                            self.known)
        self.assertEqual(texts, ["Au lieu de la réunion.\n", "Le lièu est fixé.\n"])
        self.assertEqual([p.word_fixes for p in pages], [[("lièu", "lieu")], []])

    # -- 1.1.1 ---------------------------------------------------------------

    def test_names_with_a_french_accent_stay(self):
        # Swiss place names whose form without accent is a French word
        # (« chable », « sales »): left as they are, mid-sentence.
        self.KNOWN = self.KNOWN | {"chable", "sales", "bale", "réunion", "succursale", "départ", "puis",
                                   "à", "h", "et", "de"}
        sentence = ("Réunion à la succursale de Sâles. Départ du Châble à 8 h, puis Bâle, Môtiers, Vétroz, "
                    "Gruyères, Hérémence et Evolène.\n")
        self.assertEqual(self.repair(sentence), ([sentence], {}))

    def test_line_read_with_certainty_is_left(self):
        texts, fixes = ocr_core.repair_words(["Au lièu de la réunion.\n"], self.known, sure_words={"lièu"})
        self.assertEqual(fixes, {})
        # build_pages: a box scored 1.0 holds no misread letter.
        page = {"texts": ["Au lièu de la réunion."], "scores": [1.0], "boxes": [[300, 1700, 900, 1750]],
                "width": 2480, "height": 3508}
        self.assertEqual(ocr_core.build_pages([page], self.known)[1], ["Au lièu de la réunion.\n"])
        page["scores"] = [0.97]
        self.assertEqual(ocr_core.build_pages([page], self.known)[1], ["Au lieu de la réunion.\n"])

    def test_letters_confused_by_the_ocr_are_repaired(self):
        self.KNOWN = self.KNOWN | {"information", "d'information", "comptabilité", "l'accueil", "rendez-vous",
                                   "classé", "suppléante", "concernées", "compte", "le", "un", "service"}
        texts, fixes = self.repair("Le service d'informatlon, la comptabllité et l'accuell.\n",
                                   "Un rendez-yous, le dossier elassé, la suppiéante, les concermées, "
                                   "le c0mpte.\n")
        self.assertEqual(fixes, {"d'informatlon": "d'information", "comptabllité": "comptabilité",
                                 "l'accuell": "l'accueil", "rendez-yous": "rendez-vous", "elassé": "classé",
                                 "suppiéante": "suppléante", "concermées": "concernées", "c0mpte": "compte"})
        self.assertEqual(texts[1], "Un rendez-vous, le dossier classé, la suppléante, les concernées, le compte.\n")

    def test_unknown_names_are_not_confused(self):
        # « Nadla » is one confusion away from « Nadia », a known name: a
        # capitalised word mid-sentence is a name and stays.
        self.KNOWN = self.KNOWN | {"Nadia", "avec", "Morel"}
        self.assertEqual(self.repair("Il est avec Nadla Morel.\n")[1], {})

    def test_known_words_and_missing_dictionaries(self):
        self.assertEqual(self.repair("Le lieu de réunion.\n")[1], {})
        texts, fixes = ocr_core.repair_accents(["Au lièu.\n"], lambda words: None)
        self.assertEqual((texts, fixes), (["Au lièu.\n"], {}))
        self.assertEqual(ocr_core.repair_accents(["Au lièu.\n"], None), (["Au lièu.\n"], {}))


class SpeckDotTest(unittest.TestCase):
    """Full stops read on specks between two words (very damaged pages)."""

    WORDS = set("""qui suit pour la saison estivage état des lieux est annoncée doivent être par vache
        commune vous les le fin de il vient et alpage troupeau monte au mois juin chaque année berger
        garde bétail selon règlement soit tenu informé dès que possible prix lait fixé""".split())

    def known(self, words):
        return {w for w in words if w in self.WORDS}

    def test_specks_between_words_are_removed(self):
        damaged = ("Le troupeau qui.suit monte pour.la saison. d'estivage ; l'état.des lieux est.annoncée et "
                   "les vaches doivent.être comptées par.vache. La commune.vous informe . le berger . . garde "
                   "le.bétail selon.le règlement, soit.tenu informé dès.que possible ; le prix.du lait est.fixé "
                   "chaque.année au.mois de juin pour.les alpage.et le troupeau qui.monte.")
        expected = ("Le troupeau qui suit monte pour la saison d'estivage ; l'état des lieux est annoncée et "
                    "les vaches doivent être comptées par vache. La commune vous informe le berger garde "
                    "le bétail selon le règlement, soit tenu informé dès que possible ; le prix.du lait est fixé "
                    "chaque année au mois de juin pour les alpage et le troupeau qui monte.")
        text, count = ocr_core.drop_speck_dots(damaged, self.known)
        self.assertEqual(text, expected)  # « prix.du »: « du » is not in this small dictionary
        self.assertEqual(count, 20)

    def test_addresses_abbreviations_and_numbers_stay(self):
        kept = ["www.vs.ch", "info@commune.ch", "jean.dupont@vs.ch", "p.ex.", "p. ex. la", "c.-à-d. le",
                "1.5", "3.2.1", "etc. et", "env. la", "cf. le", "resp. la", "art. 5", "al. 2", "ch. de la",
                "rhodania-fiduciaire.ch", "commune.ch", "rapport.pdf", "install.sh", "M.Dupont", "St-Maurice.",
                "Il vient. Le", "la fin. Le", "suit.La", "fin...", "la fin.", "1er.", "n° 3.", "le 12.3.2026",
                "https://www.vs.ch/la.page", "chaque.année.ch"]
        for token in kept:
            self.assertEqual(ocr_core.drop_speck_dots(token, self.known), (token, 0), token)

    def test_without_dictionaries_nothing_changes(self):
        self.assertEqual(ocr_core.drop_speck_dots("qui.suit pour.la", None), ("qui.suit pour.la", 0))

    def test_glued_words_in_a_sentence_or_a_name(self):
        # After a function word, two words glued by a dot are a sentence;
        # after a noun, a file or site name.
        self.WORDS = self.WORDS | {"terrasse", "couverte", "institutions", "comparables", "fichier", "budget",
                                   "final", "site", "ville", "parmi", "sur"}
        self.assertEqual(ocr_core.drop_speck_dots("sur la terrasse.couverte, parmi les institutions.comparables",
                                                  self.known),
                         ("sur la terrasse couverte, parmi les institutions comparables", 2))
        for kept in ("le fichier budget.final est joint", "le site ville.sion"):
            self.assertEqual(ocr_core.drop_speck_dots(kept, self.known), (kept, 0))


class NumberRepairTest(unittest.TestCase):
    """Digits read as letters (old-style figures of Garamond, Georgia…)."""

    def test_letters_read_for_digits_are_replaced(self):
        cases = {"2o2s": "2025", "2o25": "2025", "53o": "530", "384I2": "38412", "I402": "1402",
                 "I448": "1448", "4I %": "41 %", "384l2": "38412", "(2O25)": "(2025)", "2s5": "255",
                 "38'4I2": "38'412", "CHF 1'4o2.5o.": "CHF 1'402.50.", "le 2o.o3.2o26,": "le 20.03.2026,",
                 # 1.1.2: zeros of the groups of three, numbers of digits and o only, percentages
                 "CHF 212 ooo,": "CHF 212 000,", "doté de CHF 75o ooo, qui": "doté de CHF 750 000, qui",
                 "plus de 2 6oo heures": "plus de 2 600 heures", "CHF 4 85o 000 ;": "CHF 4 850 000 ;",
                 "la moyenne de 1i % observée": "la moyenne de 11 % observée", "i1%": "11%", "1oo": "100",
                 # 1.1.3: a letter first in a group of a number written with spaces, zeros after « / »
                 "Dons\t350 780\t384 I20": "Dons\t350 780\t384 120", "Frais\tI01 210\t104 970": "Frais\t101 210\t104 970",
                 "CHF 5/oo0.00": "CHF 5/000.00"}
        for wrong, right in cases.items():
            self.assertEqual(ocr_core.repair_numbers(wrong)[0], right, wrong)
        text, fixes = ocr_core.repair_numbers("En 2o2s, 53o dossiers (I402 en 2o24).")
        self.assertEqual(text, "En 2025, 530 dossiers (1402 en 2024).")
        self.assertEqual(fixes, [("2o2s", "2025"), ("53o", "530"), ("I402", "1402"), ("2o24", "2024")])

    def test_words_and_codes_with_digits_stay(self):
        kept = ("1er 2e 3es XIIe 10h30 A4 m2 m³ CO2 H2O 4x4 MP3 B2B 3D 5G 2CV F-35 E10 S1 O2 12l 5l 1990s "
                "COVID-19 N95 U2 R2D2 4G A320 B737 K2 T1 Li-Ion km2 kWh 100km 50cl 2l 1o IIe XXIe iOS v2 V8 "
                "C14 U235 SO2 IS0 I2C SiO2 Il p.II II 3e 1re 2nde 21e 6P Pb210 H1N1 Z3 ISO-9001 l'an 2025 "
                "www.vs.ch 1.5 3.2.1 10'000 1'234.50 1/2 12:30 n°3 sol soi los Is so lo Io i7 i5 ooo Oo "
                # 1.1.3: a letter before the first digit is a code; « I » needs two digits like « O »
                "I1 I2 I0 0I 1I O12 i10 ISO9001 S10 IR15 IC5 IO.5 OSo").split()
        self.assertGreaterEqual(len(kept), 50)
        for token in kept:
            self.assertEqual(ocr_core.repair_numbers(token), (token, []), token)
        for phrase in ("page 1 sol 2", "les 12 lois", "à 2 o'clock", "de i2 logements", "1 Ils", "5 so", "1 oo",
                       "Classe I1 et I2 du plan.", "Salle O12, bâtiment B.", "Modèle i10 de 2021.", "Salle O12 B"):
            self.assertEqual(ocr_core.repair_numbers(phrase), (phrase, []), phrase)


class MiscTest(unittest.TestCase):
    def test_schema_matches_limits(self):
        items = ocr_core.CORRECTIONS_SCHEMA["properties"]["corrections"]
        self.assertEqual(items["maxItems"], ocr_core.MAX_CORRECTIONS)
        self.assertEqual(items["items"]["properties"]["find"]["maxLength"], ocr_core.MAX_FIELD_LENGTH)
        json.dumps(ocr_core.CORRECTIONS_SCHEMA)

    def test_prompt_contains_text(self):
        prompt = ocr_core.build_prompt("TEXTE")
        self.assertTrue(prompt.endswith("\nTEXTE"))
        self.assertIn('{"corrections": []}', prompt)
        self.assertNotIn("Risk", prompt, "the prompt is generic, not tied to one field")

    def test_prompt_targets_the_suspicious_words(self):
        page = ("Premier paragraphe sans erreur, assez long pour ne pas être envoyé au modèle en entier. "
                "Puis une phrase avec intclligence au milieu.\n\nUn autre paragraphe tout à fait correct, "
                "lui aussi assez long pour être laissé de côté par l'extrait. Fin avec pérsonnes.")
        words = ocr_core.suspicious_words(page, {"intclligence", "pérsonnes", "FINMA", "x"})
        self.assertEqual(words, ["intclligence", "pérsonnes"])
        excerpts = ocr_core.excerpts_for(page, words, context=30)
        self.assertEqual(len(excerpts), 2)
        self.assertIn("avec intclligence au milieu.", excerpts[0])
        self.assertNotIn("Premier", excerpts[0])
        self.assertTrue(excerpts[1].endswith("Fin avec pérsonnes."))
        prompt = ocr_core.build_prompt(page, words)
        self.assertIn("Mots à examiner : « intclligence », « pérsonnes »", prompt)
        self.assertNotIn("Premier paragraphe", prompt)
        # Acronyms and brand names are never submitted.
        self.assertEqual(ocr_core.suspicious_words("La FINMA et SaaS", {"FINMA", "SaaS"}), [])

    def test_context_size(self):
        self.assertEqual(ocr_core.context_size_for([], 2048), 4096)
        self.assertEqual(ocr_core.context_size_for(["court"], 2048), 4096)
        size = ocr_core.context_size_for(["x" * 9000, "y"], 2048)
        self.assertEqual(size % 2048, 0)
        self.assertGreaterEqual(size, int(9000 / 2.5) + 2048)
        self.assertEqual(ocr_core.context_size_for(["x" * 500000], 2048), 32768)

    def test_join_pages(self):
        # Without marker: as the script V5 did.
        self.assertEqual(ocr_core.join_pages(["p1\n", "", "p2\n"], marker="none"), "p1\n\n\np2\n")
        self.assertEqual(ocr_core.join_pages(["", "\n"]), "")
        self.assertEqual(ocr_core.join_pages(["seule\n\n\n"]), "seule\n")
        # One marker line per page, empty pages included (numbers stay right).
        self.assertEqual(ocr_core.join_pages(["p1\n", "", "p3\n"]),
                         "=== Page 1/3 ===\n\np1\n\n=== Page 2/3 ===\n\n=== Page 3/3 ===\n\np3\n")
        self.assertEqual(ocr_core.join_pages(["p1\n", "p2\n"], marker="formfeed"), "p1\n\fp2\n")
        self.assertEqual(ocr_core.join_pages(["p1\n", "p2\n"], markdown=True),
                         "*Page 1/2*\n\np1\n\n---\n\n*Page 2/2*\n\np2\n")

    def test_plural(self):
        self.assertEqual([ocr_core.plural(n, "page") for n in (0, 1, 2)], ["0 page", "1 page", "2 pages"])
        self.assertEqual(ocr_core.plural(3, "correction appliquée", "corrections appliquées"),
                         "3 corrections appliquées")

    def test_output_path(self):
        self.assertEqual(ocr_core.output_path_for("/a/b/Doc final.pdf"), Path("/a/b/Doc final.txt"))
        self.assertEqual(ocr_core.output_path_for("/a/b/DOC.PDF"), Path("/a/b/DOC.txt"))
        self.assertEqual(ocr_core.output_path_for("/a/b/sans_extension"), Path("/a/b/sans_extension.txt"))
        self.assertEqual(ocr_core.output_path_for("/a/v1.2.pdf"), Path("/a/v1.2.txt"))
        self.assertEqual(ocr_core.output_path_for("/a/Rapport v2.0 final"), Path("/a/Rapport v2.0 final.txt"))
        self.assertEqual(ocr_core.output_path_for("/a/notes.txt"), Path("/a/notes.txt.txt"))
        self.assertEqual(ocr_core.output_path_for("/a/Scan 3.JPEG"), Path("/a/Scan 3.txt"))
        self.assertEqual(ocr_core.output_path_for("/a/Doc.pdf", markdown=True), Path("/a/Doc.md"))
        self.assertEqual(ocr_core.output_path_for("/a/Doc.pdf", folder="/b"), Path("/b/Doc.txt"))


if __name__ == "__main__":
    unittest.main()
