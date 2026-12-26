"""Rules that depend on the dictionaries, with the real enchant dictionaries.

The other tests give these rules small word lists: a rule may pass with
them and fail with the real dictionaries (in 1.1.2, « etc. » lost its dot
because a second list of abbreviations replaced the first one, and the
small list did not know « etc »).  These tests are skipped when enchant-2
or the French dictionary is missing.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ocr_core  # noqa: E402
import ocr_layout  # noqa: E402
import ocr_pipeline  # noqa: E402

CHECKER = ocr_pipeline.SpellChecker()

# Dots that belong to the text: abbreviations, addresses, file names, numbers.
LEGIT_DOTS = [
    "Rendez-vous le 12 sept. prochain à Sion.", "Du 3 sept. au 5 oct. inclus.", "Un crédit de 1,2 mio. de francs.",
    "Un budget de 3 mia. de francs.", "Prix y.c. la livraison.", "Voir art. 5 al. 2 let. a du règlement.",
    "Le cons. communal a siégé.", "Selon la loi fin. cantonale.", "Montant max. autorisé.",
    "Résultat : etc. et ainsi de suite.", "Consultez www.vs.ch ou info@commune.ch pour la suite.",
    "Le fichier budget.final est joint.", "Envoyez rapport.pdf avant lundi.", "Le site ville.sion est ouvert.",
    "Taux de 1.5 et 3.2.1 pour la version.", "M. Dupont et Mme. dupont-favre.", "Il dit : « Non. » puis repartit.",
    "Ing. dipl. EPF, lic. iur. de Fribourg.", "Le n. pr. est cité.", "Les hab. de la commune.",
    "Le gr. de travail siège.", "Un vol. relié, l'éd. originale.", "Réf. interne, sans suite.",
    "Le prof. a répondu.", "Prix env. trois cents francs.", "Il habite au ch. des Vignes.",
    "Il est né à St. moritz.", "Le dép. de l'Ain.", "Le lu. et le ma. matin.", "Horaire : lu.-ve. de 8 h à 12 h.",
    "Voir p. ex. la note.", "Le Dr. méd. Rochat.", "Version beta.test active.", "Du 2 janv. au 3 févr. inclus.",
    "Le min. requis est atteint.",
]

# Correct words of Swiss French administrative texts, some unknown to the
# dictionaries: none may be changed.
CORRECT_WORDS = """septante huitante nonante natel bancomat panosse raccard mayen bisse carnotzet consortage
alpage désalpe inalpe syndic votation préavis mainlevée subside curatelle galetas mazot courriel télétravail
plaquettes géothermie photovoltaïque onduleurs ludothèque crèche parascolaire prévoyance rétrocession cédule
fendant humagne cornalin amigne chasselas déneigement télésiège dameuse paravalanche biosourcé réemploi
écoquartier agrivoltaïsme cybersécurité rançongiciel hameçonnage chatbot microservices logopédiste
fiduciaire bilanciel quellensteuer litispendance irrecevable""".split()


# Foreign names with signs that French does not use, of Swiss administrative
# documents (residents, places): none may be changed.
FOREIGN_NAMES = """Jovanović Đorđević Živković Begović Hadžiahmetović Šehić Čolak Ćatić Dvořáková Černý Kučera Růžička
Kolář Wiśniewski Wójcik Dąbrowski Kozłowski Rădulescu Șerban Mihăilă Ștefănescu Bălan Țurcanu Yılmaz Şahin Çelik
Yıldırım Özdemir Doğan Kılıç Erdoğan Güneş Kovács Tóth Szabó Molnár Németh Juhász Jørgensen Sørensen Kjær Åberg
Öberg Strömberg Håkansson Löfgren Schäfer Schröder Böhm Jäger Krämer Köhler Bär Fäh Gäumann Hänggi Mäder Käslin
Stöckli Brändli Martínez López Sánchez Gómez Muñoz Núñez Peña Ibáñez Marín Nguyễn Trần Phạm Hoàng Đặng Hồ Vũ
Ružica Snežana Željko Dušan Božidar Slađana Ţara Plzeň Gdańsk Łódź Poznań Timișoara Brașov Constanța Győr Tromsø
Malmö Göteborg Täsch Mörel Grächen Stäfa Wädenswil""".split()


@unittest.skipUnless(CHECKER.available, "enchant-2 or the French dictionary is missing")
class RealDictionariesTest(unittest.TestCase):
    known = staticmethod(CHECKER.known_words)

    def test_dots_of_the_text_stay(self):
        for phrase in LEGIT_DOTS:
            self.assertEqual(ocr_core.drop_speck_dots(phrase, self.known)[0], phrase)

    def test_speck_dots_are_removed(self):
        for stained, clean in (("ce qui.suit pour.la saison. d'estivage", "ce qui suit pour la saison d'estivage"),
                               ("la vache . le veau", "la vache le veau"),
                               ("doivent.être réparés", "doivent être réparés"),
                               ("par.vache et . . par an", "par vache et par an"),
                               ("sur la terrasse.couverte", "sur la terrasse couverte"),
                               ("parmi les institutions.comparables", "parmi les institutions comparables")):
            self.assertEqual(ocr_core.drop_speck_dots(stained, self.known)[0], clean)

    def test_correct_words_are_not_changed(self):
        texts = [f"Nous avons noté le mot {word} dans ce passage, puis encore {word} plus loin."
                 for word in CORRECT_WORDS]
        self.assertEqual(ocr_core.repair_words(texts, self.known, set())[1], {})

    def test_signs_foreign_to_french_are_repaired(self):
        repairs = {"penșion": "pension", "přivé": "privé", "votrę": "votre", "nę": "ne",
                   "prófęssionnel": "professionnel", "clótures": "clôtures", "ębviron": "environ",
                   "dosșier": "dossier", "traducționș": "traductions", "natureļs": "naturels", "dóssiers": "dossiers",
                   "oú": "où"}  # « ú »: an accent above read in the wrong direction (« ou » or « où »: « où »)
        texts = [f"Nous avons noté le mot {wrong} dans ce passage." for wrong in repairs]
        self.assertEqual(ocr_core.repair_words(texts, self.known, set())[1], repairs)

    def test_foreign_names_stay(self):
        texts = [f"La lettre de {name} est arrivée. Le concert de {name} a eu lieu."
                 for name in ("Dvořák", "Łódź", "Đoković", "Škoda", "Müller", "Ångström", "Zürich")]
        self.assertEqual(ocr_core.repair_words(texts, self.known, set())[1], {})

    def test_foreign_names_stay_even_at_the_start_of_a_line(self):
        # Without their signs, several are French words (« Bär » → « bar »,
        # « Marín » → « marin », « Ţara » → « tara », « Hồ » → « ho »), and
        # a name starts many lines: lists, signatures, table cells.
        for frame in ("{}", "{} a signé le procès-verbal.", "Présents : {} Ana, Sion", "{}\tAmra\t1985",
                      "Le dossier de Mme {} est transmis.", "Signé : {}"):
            texts = [frame.format(name) for name in FOREIGN_NAMES]
            with self.subTest(frame=frame):
                self.assertEqual(ocr_core.repair_words(texts, self.known, set())[1], {})

    def test_a_stain_at_the_start_of_a_sentence_is_repaired(self):
        repairs = {"Pęndant la séance, le comité a voté.": "Pendant la séance, le comité a voté.",
                   "Ęnsuite 40 personnes ont voté.": "Ensuite 40 personnes ont voté.",
                   "Auçune place n'est libre.": "Aucune place n'est libre."}
        for stained, clean in repairs.items():
            self.assertEqual(ocr_core.repair_words([stained], self.known, set())[0], [clean])

    def test_short_grammatical_words_and_title_accents_are_repaired(self):
        # 1.1.5: a short word at the start of a sentence becomes a grammatical
        # word of the closed list; a foreign accent in a long capitalised word
        # becomes the French accent, anywhere.
        repairs = {"Volci le rapport du comité.": "Voici le rapport du comité.",
                   "Selom la loi, rien ne change.": "Selon la loi, rien ne change.",
                   "Ccla suffit pour la séance.": "Cela suffit pour la séance.",
                   "Avcc le comité, la commune paie.": "Avec le comité, la commune paie.",
                   "Dcpuis le mois de mars, la salle est fermée.": "Depuis le mois de mars, la salle est fermée.",
                   "Le fonds Hópitaux du canton paie.": "Le fonds Hôpitaux du canton paie.",
                   "La campagne Contróles techniques commence.": "La campagne Contrôles techniques commence."}
        for misread, clean in repairs.items():
            with self.subTest(text=misread):
                self.assertEqual(ocr_core.repair_words([misread], self.known, set())[0], [clean])
        for name in ("Paln a signé le rapport.", "Le dossier Martínez est clos.", "Le groupe Ibáñez a signé.",
                     "La lettre de Volci est arrivée.", "Présents : Selom Ana, Sion"):
            with self.subTest(text=name):
                self.assertEqual(ocr_core.repair_words([name], self.known, set())[0], [name])

    def test_words_cut_at_a_line_end(self):
        pairs = [("collabo", "rateurs", True), ("porte", "parole", True), ("seule", "ment", True),
                 ("exté", "rieurs", False), ("la", "maison", False)]
        verdicts = ocr_layout.line_end_verdicts(pairs, self.known)
        self.assertEqual([verdicts[pair] for pair in pairs], ["joined", "compound", "joined", "joined", None])


if __name__ == "__main__":
    unittest.main()
