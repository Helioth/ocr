"""Corrections proposed by LLMs, judged with the real dictionaries.

UNKNOWN is what enchant-2 (fr_CH ∩ en_US) answered for the words of these
cases on 19 December 2026 (words and the compounds a line-end hyphen may hide, as words_to_check lists them); it is frozen here so that the test does not
depend on the installed dictionaries.  Each case is (page text, find,
replace).  They come from real gemma3:4b runs and from the three audits.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ocr_core  # noqa: E402

UNKNOWN = {
    'Auer',
    'Chaquc',
    'Cornité',
    'Daus',
    'Dircctive',
    'Exercicc',
    'FINMA',
    'Fondamcntaux',
    'Galland',
    'IPv',
    'Lcs',
    'Obli',
    'Obli-gatoire',
    'Ott',
    'Piguet',
    'Rochat',
    'SaaS',
    'altérerlcs',
    'altérerles',
    'bligatoire',
    'collabo-rateurs',
    'collaborateurlui',
    'comrnunication',
    'confidentialitè',
    'cornmission',
    'cornrnunication',
    "d'ulilisalion",
    'dIrective',
    'dela',
    'donnces',
    'el',
    'erjanvier',
    'gatoirc',
    'gatoire',
    'gence',
    'generale',
    'infonnation',
    'intclligence',
    'intelli',
    'inté',
    "l'entreprisc",
    "l'intclligence",
    "l'lA",
    'lorsquele',
    'l’lA',
    'nformation',
    'obli',
    'obli-gatoirc',
    'obli-gatoire',
    'porteparole',
    'proprcs',
    "qu'ilest",
    'rateurs',
    'responsabIe',
    'rnarché',
    'rnesures',
    'rêt',
    'sécurit',
    'êlre',
}

GOOD = [
    ("de l'lA ici", "l'lA", "l'IA"),
    ('une intclligence', 'intclligence', 'intelligence'),
    ("d'altérerles prix", 'altérerles', 'altérer les'),
    ('1.1Fondamentaux du', '1.1Fondamentaux', '1.1 Fondamentaux'),
    ("de l'inté rêt", 'inté rêt', 'intérêt'),
    ('des tiers(parking) ici', 'tiers(parking)', 'tiers (parking)'),
    ('selon art.12 ici', 'art.12', 'art. 12'),
    ('la dIrective', 'dIrective', 'directive'),
    ('lui el moi', 'el', 'et'),
    ('le rnarché', 'rnarché', 'marché'),
    ('une intelli|gence', 'intelli|gence', 'intelligence'),
    ("d'altérerlcs prix", 'altérerlcs', 'altérer les'),
    ('est obli- gatoire ici', 'obli- gatoire', 'obligatoire'),
    ('les collabo- rateurs ici', 'collabo- rateurs', 'collaborateurs'),
    ('dans à10 jours', 'à10', 'à 10'),
    ('la cornrnunication', 'cornrnunication', 'communication'),
    ('1.1Fondamcntaux du', '1.1Fondamcntaux', '1.1 Fondamentaux'),
    ("d'ulilisalion", "d'ulilisalion", "d'utilisation"),
    ('lorsquele client', 'lorsquele', 'lorsque le'),
    ('la comrnunication', 'comrnunication', 'communication'),
    ('la cornmission', 'cornmission', 'commission'),
    ("qu'ilest", "qu'ilest", "qu'il est"),
    ("de l'entreprisc", "l'entreprisc", "l'entreprise"),
    ('doit êlre', 'êlre', 'être'),
    ('la confidentialitè des', 'confidentialitè', 'confidentialité'),
    ('les donnces', 'donnces', 'données'),
    ('les rnesures', 'rnesures', 'mesures'),
    ('est responsabIe', 'responsabIe', 'responsable'),
    ('une infonnation', 'infonnation', 'information'),
    ('la generale', 'generale', 'générale'),
    ('le 1erjanvier', '1erjanvier', '1er janvier'),
    ('selon al.3 ici', 'al.3', 'al. 3'),
    ('Lcs règles. Fin', 'Lcs', 'Les'),
    ('contrat. Lcs règles', 'Lcs', 'Les'),
    ('Type de document : Dircctive Domaine', 'Dircctive', 'Directive'),
    ('Contrôles de niveau 1a Chaquc collaborateur', 'Chaquc', 'Chaque'),
    ('de niveau 1b Lcs chefs', 'Lcs', 'Les'),
    ("Exercice clos. valeurs mobilières Exercicc d'une influence", 'Exercicc', 'Exercice'),
    ('approuvé par le Cornité de Direction. Le Comité décide', 'Cornité', 'Comité'),
    ('le week- end prochain', 'week- end', 'week-end'),
    ('un e- mail ici', 'e- mail', 'e-mail'),
    ('• Chaquc collaborateur', 'Chaquc', 'Chaque'),
    ('a) Lcs chefs', 'Lcs', 'Les'),
    ('II) Dircctive générale', 'Dircctive', 'Directive'),
    ('A) Dircctive générale', 'Dircctive', 'Directive'),
    ('sur 3 m Lcs chefs', 'Lcs', 'Les'),
    ('à Lausanne. Comité clos. Le Cornité décide', 'Cornité', 'Comité'),
    ('le Comité de Direction et Lcs chefs', 'Lcs', 'Les'),
    ('à Lausanne. Lcs chefs', 'Lcs', 'Les'),
]

BAD = [
    ('une ouverture si', 'ouverture', 'ouverture.'),
    ('CONTRÔLES DE NIVEAU 1A', 'CONTRÔLES DE NIVEAU 1A', 'Contrôles de Niveau 1A'),
    ('chaque collaborateur', 'collaborateur', 'collaborateurs'),
    ('2F Risques', '2F', '2.F'),
    ("d'un squeeze", "d'un", 'd’un'),
    ('la Compliance ici', 'Compliance', 'de Conformité'),
    ('de la fin', 'de la', 'dela'),
    ('La FINMA exige que chaque collaborateur', 'FINMA exige que chaque collaborateur', 'FINMA exige que chaque collaborateurs'),
    ("de l'intclligence artificielle", "l'intclligence artificielle", "l'intelligence humaine"),
    ('la directive SaaS.', 'directive SaaS', 'SaaS policy'),
    ('les risques: ici', 'risques:', 'risques :'),
    ('une information utile', 'information', 'in formation'),
    ('en SaaS ici', 'SaaS', 'Sas'),
    ('la FINMA ici', 'FINMA', 'FINAL'),
    ("l'information utile", 'nformation', 'formation'),
    ('la sécurité', 'sécurit', 'sécu'),
    ('est obligatoire', 'bligatoire', 'obligatoire'),
    ('les fonds proprcs', 'proprcs', 'pas propres'),
    ('le collaborateurlui dit', 'collaborateurlui', 'collaborateur'),
    ('le collaborateurlui dit', 'collaborateurlui', 'collaborateur ne lui'),
    ("de l'intclligence ici", "l'intclligence", "l'intelligence."),
    ("de l'intclligence, donc", "l'intclligence,", "l'intelligence"),
    ("de l'intclligence (voir)", "l'intclligence (voir)", "l'intelligence(voir)"),
    ('en IPv6 ici', 'IPv6', 'IPv 6'),
    ('norme ISO27001', 'ISO27001', 'ISO 27001'),
    ('chaque collaborateur(s) ici', 'collaborateur(s)', 'collaborateur (s)'),
    ('le rapport de M. Piguet ici', 'Piguet', 'Piquet'),
    ('selon Mme Galland ici', 'Galland', 'Galant'),
    ('de l’lA ici', 'l’lA', "l'IA"),
    ('le porte- parole ici', 'porte- parole', 'porteparole'),
    ('est obli- gatoirc ici', 'obli- gatoirc', 'obligatoire'),
    ('le week- end prochain', 'week- end', 'weekend'),
    ('les collabo- rateurs ici', 'collabo- rateurs', 'Collaborateurs'),
    ('Obli- gatoire est', 'Obli- gatoire', 'obligatoire'),
    ('est obli- gatoire ici', 'obli- gatoire', 'OBLIGATOIRE'),
    ('les donnces ici', 'donnces', 'DONNÉES'),
    ("de l'intclligence ici", "l'intclligence", "l'Intelligence"),
    ('selon Prof. Galland ici', 'Galland', 'Galant'),
    ('Le service de Piquet. M. Piguet est responsable', 'Piguet', 'Piquet'),
    ("Rachat d'actions. M. Rochat signe", 'Rochat', 'Rachat'),
    ('selon M. Daus le', 'Daus', 'Dans'),
    ('selon Auer le texte', 'Auer', 'Aux'),
    ('selon Ott le texte', 'Ott', 'Ou'),
    ('la société (SA) Galland signe', 'Galland', 'Galant'),
    ('Le service de Piquet. Selon M.Piguet ici', 'Piguet', 'Piquet'),
    ('Le service de Piquet. Selon Monsieur Piguet ici', 'Piguet', 'Piquet'),
    ('Le service de Piquet. Selon Madame Piguet ici', 'Piguet', 'Piquet'),
    ('Le service de Piquet. Selon Docteur Piguet ici', 'Piguet', 'Piquet'),
    ("Rachat d'actions. Selon Maître Rochat ici", 'Rochat', 'Rachat'),
    ('Le service de Piquet. Selon Mme Anne Piguet ici', 'Piguet', 'Piquet'),
    ('Le service de Piquet. Selon Dr Jean-Marc Piguet ici', 'Piguet', 'Piquet'),
    ('Le service de Piquet. Selon madame Piguet ici', 'Piguet', 'Piquet'),
    ('Le service de Piquet. Selon monsieur Piguet ici', 'Piguet', 'Piquet'),
    ('Le service de Piquet. Selon M. de Piguet ici', 'Piguet', 'Piquet'),
    ('Le service de Piquet. Selon MM. Galland et Piguet ici', 'Piguet', 'Piquet'),
    ('Le service de Piquet. Signé J. Piguet ici', 'Piguet', 'Piquet'),
    ('Le service de Piquet. Signé J.-M. Piguet ici', 'Piguet', 'Piquet'),
    ('Le service de Piquet. Selon Mme Dupont-Piguet ici', 'Dupont-Piguet', 'Dupont-Piquet'),
    ('Le service de Piquet. Selon Mme von Piguet ici', 'Piguet', 'Piquet'),
    ('Le service de Piquet. Selon M. Galland, Piguet ici', 'Piguet', 'Piquet'),
    ('selon Mme Galland ici. Galant', 'Galland', 'Galant'),
    ("valeurs mobilières Exercicc d'une influence", 'Exercicc', 'Exercice'),
]


class RealCasesTest(unittest.TestCase):
    def check(self, text, find, replace):
        return ocr_core.apply_corrections(text, [{"find": find, "replace": replace}], unknown_words=UNKNOWN)

    def test_genuine_ocr_repairs_are_applied(self):
        for text, find, replace in GOOD:
            with self.subTest(find=find, replace=replace):
                corrected, applied, rejected = self.check(text, find, replace)
                self.assertEqual(len(applied), 1, rejected)
                self.assertEqual(corrected, text.replace(find, replace, 1))

    def test_edits_are_refused(self):
        for text, find, replace in BAD:
            with self.subTest(find=find, replace=replace):
                corrected, applied, rejected = self.check(text, find, replace)
                self.assertEqual((corrected, applied), (text, []))
                self.assertTrue(rejected[0]["reason"])


if __name__ == "__main__":
    unittest.main()
