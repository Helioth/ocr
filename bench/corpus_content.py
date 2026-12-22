"""Synthetic French administrative documents for the OCR bench.

All names, companies, amounts and references are invented.

Block types:
  ("title", text) ("subtitle", text) ("h1", text) ("h2", text) ("p", text)
  ("meta", text)          one short left-aligned line (Date : ..., Réf. : ...)
  ("bullet", text)        list item with the document's bullet glyph
  ("item", label, text)   « a) », « 1) » list item with hanging indent
  ("table", rows, fracs)  first row = header; fracs = relative column widths
  ("cols", blocks)        two-column flow of p/h2 blocks
  ("sign", text)          right-aligned signature line
  ("addr", text)          address line at the window-envelope position (right half, left-aligned)
  ("right", text)         right-aligned line (place and date of a letter)
  ("page",)               page break
A table is ("table", rows, fracs) or ("table", rows, fracs, {"grid": False}) for a table
without rules.  "header" works like "footer", at the top of the page (excluded from the truth).
The character « = » marks an optional hyphenation point inside a word.
"""

DOC_A = {
    "name": "A_directive",
    "font": "carlito", "size_pt": 11, "line": 1.15, "after_pt": 8, "list_after_pt": 0,
    "hyphenate": False, "bullet": "•",
    "footer": {"left": "C2-Standard-C2-02", "right": "{n}"},
    "blocks": [
        ("title", "Directive interne n° 2026-04"),
        ("subtitle", "Utilisation des outils numériques et protection des données"),
        ("meta", "Émetteur : Direction générale, Helvetia Conseil & Audit SA"),
        ("meta", "Entrée en vigueur : 1er avril 2026"),
        ("meta", "Référence : DG/2026/04-RGPD"),
        ("h1", "1. Objet et champ d'application"),
        ("p", "La présente directive fixe les règles d'utilisation des outils numériques mis à disposition "
              "des collaborateurs de Helvetia Conseil & Audit SA (ci-après « la Société »). Elle s'applique à "
              "l'ensemble du personnel, y compris aux stagiaires, aux mandataires externes et aux membres du "
              "Conseil d'administration, quel que soit leur lieu de travail."),
        ("p", "Elle complète le règlement du personnel du 12 janvier 2024 ainsi que la politique de sécurité "
              "de l'information (version 3.2). En cas de contradiction, les dispositions de la loi fédérale sur "
              "la protection des données (nLPD) et du RGPD l'emportent."),
        ("h1", "2. Principes généraux"),
        ("p", "Chaque collaborateur est responsable de l'usage qu'il fait des moyens informatiques. Il veille "
              "en particulier à :"),
        ("bullet", "protéger ses identifiants et ne jamais les communiquer à un tiers ;"),
        ("bullet", "verrouiller sa session dès qu'il quitte son poste, même pour quelques minutes ;"),
        ("bullet", "signaler sans délai tout incident au Service informatique (poste 4410) ;"),
        ("bullet", "n'installer aucun logiciel qui n'a pas été validé par le responsable de la sécurité."),
        ("p", "L'utilisation privée des outils est tolérée lorsqu'elle reste occasionnelle, raisonnable et "
              "sans incidence sur la qualité du travail. Elle ne doit en aucun cas compromettre la sécurité "
              "du réseau ni la confidentialité des dossiers des clients."),
        ("h1", "3. Messagerie électronique"),
        ("h2", "3.1 Envoi de documents confidentiels"),
        ("p", "Les documents classés « Confidentiel » ou « Strictement confidentiel » ne peuvent être envoyés "
              "à l'extérieur que sous forme chiffrée. Le mot de passe est transmis par un autre canal, par "
              "exemple par SMS ou par téléphone, et jamais dans le même courriel."),
        ("h2", "3.2 Conservation des messages"),
        ("p", "Les messages relatifs à un mandat sont archivés dans le dossier du client au plus tard 30 jours "
              "après leur réception. La durée de conservation légale est de 10 ans (art. 958f CO)."),
        ("page",),
        ("h1", "4. Télétravail et appareils mobiles"),
        ("p", "Le télétravail est autorisé jusqu'à deux jours par semaine, après accord écrit du supérieur "
              "hiérarchique. Le collaborateur utilise exclusivement l'ordinateur portable fourni par la "
              "Société et se connecte au réseau interne au moyen du VPN."),
        ("p", "Les conditions suivantes doivent être remplies :"),
        ("item", "a)", "le poste de travail se trouve dans un local fermé, à l'abri des regards ;"),
        ("item", "b)", "les documents imprimés sont détruits au moyen d'une déchiqueteuse ;"),
        ("item", "c)", "aucune donnée de client n'est enregistrée sur un support personnel."),
        ("p", "Une indemnité forfaitaire de CHF 45.00 par mois est versée pour les frais d'électricité et de "
              "connexion. Elle est réexaminée chaque année par la Direction des ressources humaines."),
        ("h1", "5. Responsabilités"),
        ("p", "M. Laurent Dufaux, responsable de la sécurité de l'information, veille à l'application de la "
              "présente directive. Mme Corinne Wälti-Berset, déléguée à la protection des données, répond aux "
              "questions relatives au traitement des données personnelles et tient le registre des activités "
              "de traitement."),
        ("p", "Les infractions graves peuvent entraîner un avertissement, voire la résiliation des rapports de "
              "travail. Le montant des dommages causés à la Société, estimé à CHF 18'750.00 lors de l'incident "
              "du 3 novembre 2025, montre l'importance de ces règles."),
        ("h1", "6. Entrée en vigueur"),
        ("p", "La présente directive a été approuvée par le Comité de direction le 17 mars 2026. Elle entre en "
              "vigueur le 1er avril 2026 et remplace la directive n° 2021-11 du 8 septembre 2021."),
        ("sign", "Lausanne, le 18 mars 2026 — Pierre-Alain Rochat, Directeur général"),
    ],
}

DOC_B = {
    "name": "B_proces_verbal",
    "font": "liberation_serif", "size_pt": 11, "line": 1.2, "after_pt": 6, "list_after_pt": 2,
    "hyphenate": True, "bullet": "–",
    "footer": {"left": "C1 Confidential C1 02", "center_below": "- {n} -"},
    "blocks": [
        ("title", "Procès-verbal de la séance du Comité de direction"),
        ("meta", "Date : jeudi 12 mars 2026, de 14 h 00 à 16 h 45"),
        ("meta", "Lieu : salle Léman, avenue de la Gare 21, 1003 Lausanne"),
        ("meta", "Présents : M. Pierre-Alain Rochat (président), Mme Nathalie Gerber, M. Yves Baumgartner, "
                 "Mme Sophie Kälin (procès-verbal)"),
        ("meta", "Excusé : M. Thierry Python"),
        ("h1", "1. Approbation de l'ordre du jour et du procès-verbal"),
        ("p", "L'ordre du jour est approuvé sans modi=fica=tion. Le procès-verbal de la séance du 13 fé=vrier "
              "2026 est accepté à l'unanimité, sous réserve d'une correction au point 4 : le montant du "
              "budget de forma=tion s'élève à CHF 96'000.00 et non à CHF 69'000.00 comme indiqué par erreur."),
        ("h1", "2. Résultats financiers du quatrième trimestre"),
        ("p", "Mme Gerber présente les résultats du quatrième tri=mestre 2025. Le chiffre d'affaires atteint "
              "CHF 4,82 millions, en hausse de 6,4 % par rapport à l'exercice pré=cédent. Les charges de "
              "personnel restent maîtrisées ; la marge opéra=tion=nelle s'établit à 11,2 %. Le tableau "
              "ci-dessous résume les principaux postes."),
        ("table", [
            ["Poste", "2024 (CHF)", "2025 (CHF)", "Écart"],
            ["Chiffre d'affaires", "4'530'000", "4'820'000", "+6,4 %"],
            ["Charges de personnel", "2'910'500", "3'024'800", "+3,9 %"],
            ["Loyers et entretien", "412'300", "405'900", "−1,6 %"],
            ["Informatique", "188'250", "231'400", "+22,9 %"],
            ["Résultat d'exploitation", "468'700", "539'200", "+15,0 %"],
        ], [0.40, 0.20, 0.20, 0.20]),
        ("p", "M. Baumgartner s'interroge sur la forte hausse des dépenses infor=ma=tiques. Mme Gerber précise "
              "qu'elle résulte du rempla=cement des serveurs et de la migration vers une solution de "
              "sauvegarde externa=lisée, décidée lors de la séance du 9 octobre 2025."),
        ("h1", "3. Projet de réorganisation du service clientèle"),
        ("p", "Le président rappelle les objectifs du projet : réduire le délai de réponse aux demandes des "
              "clients à 48 heures et regrouper les équipes de Lausanne et de Fri=bourg sur un seul site. Les "
              "membres du Comité relèvent les points suivants :"),
        ("bullet", "le calendrier initial, qui prévoyait un démé=nagement en juin, paraît trop ambitieux ;"),
        ("bullet", "les collabo=rateurs concernés doivent être informés avant la fin du mois d'avril ;"),
        ("bullet", "le coût total du projet, estimé à CHF 275'000.00, doit être validé par le Conseil "
                   "d'admi=nis=tration."),
        ("page",),
        ("h1", "4. Annexe : glossaire des termes utilisés"),
        ("cols", [
            ("h2", "Compliance"),
            ("p", "Ensemble des processus qui garantissent le respect des lois, des règlements et des "
                  "directives internes par l'entre=prise et par ses colla=borateurs. Le porte-parole du "
                  "service en présente chaque année le rapport au Comité."),
            ("h2", "Délégué à la protection des données"),
            ("p", "Personne chargée de conseiller l'entreprise sur l'appli=cation de la nLPD et du RGPD. "
                  "Elle tient le registre des activités de trai=tement et sert d'interlocuteur au Préposé "
                  "fédéral (PFPDT)."),
            ("h2", "Plan de continuité"),
            ("p", "Document qui décrit les mesures permettant de poursuivre les activités essen=tielles en "
                  "cas de sinistre : panne informatique, incendie, pandémie ou absence prolongée de "
                  "personnes clés. Il est testé au moins une fois par an, en principe un week-end."),
            ("h2", "Risque opérationnel"),
            ("p", "Risque de pertes résultant de l'ina=dé=quation ou de la défaillance de procédures "
                  "internes, de personnes ou de systèmes, ou d'événements exté=rieurs. Il est évalué selon "
                  "une échelle de 1 (faible) à 5 (critique)."),
            ("h2", "Sous-traitance"),
            ("p", "Délégation à un prestataire externe d'une tâche essentielle. Toute sous-traitance "
                  "importante doit être annoncée à la FINMA et faire l'objet d'un contrat écrit."),
        ]),
        ("h1", "5. Divers et prochaine séance"),
        ("p", "Aucun point divers n'est soulevé. La prochaine séance aura lieu le jeudi 9 avril 2026 à "
              "14 h 00. La séance est levée à 16 h 45."),
        ("sign", "Pour le procès-verbal : Sophie Kälin"),
    ],
}

DOC_C = {
    "name": "C_note_interne",
    "font": "liberation_sans", "size_pt": 10, "line": 1.25, "after_pt": 12, "list_after_pt": 0,
    "hyphenate": True, "bullet": "–",
    "footer": {"left": "C2-Standard-C2-02", "right": "Page {n} sur {total}"},
    "blocks": [
        ("title", "NOTE INTERNE"),
        ("meta", "À : Membres du Comité d'audit"),
        ("meta", "De : Service de conformité (Mme Isabelle Rey-Mermet)"),
        ("meta", "Date : 27 janvier 2026"),
        ("meta", "Objet : Rapport d'activité 2025 du Service de conformité"),
        ("h1", "1. Synthèse"),
        ("p", "En 2025, le Service de conformité a traité 1'284 alertes issues du système de surveillance des "
              "transactions, soit 17 % de plus qu'en 2024. Parmi elles, 37 ont donné lieu à une "
              "communication au Bureau de communication en matière de blanchiment d'argent (MROS), "
              "conformément à l'art. 9 LBA. Aucune sanction n'a été prononcée par l'autorité de surveillance."),
        ("p", "Le Service a par ailleurs conduit 14 contrôles thématiques, dont 3 consacrés aux relations "
              "d'affaires avec des personnes politiquement exposées (PPE). Les recommandations formulées ont "
              "été mises en œuvre à 86 % au 31 décembre 2025."),
        ("h1", "2. Principaux constats"),
        ("p", "Les contrôles ont mis en évidence les faiblesses suivantes, classées par ordre de priorité :"),
        ("bullet", "documentation incomplète de l'origine des fonds pour 12 dossiers de clientèle privée ;"),
        ("bullet", "délais de traitement des alertes supérieurs à 30 jours dans 8 % des cas ;"),
        ("bullet", "formation annuelle non suivie par 23 collaborateurs au 30 novembre 2025."),
        ("p", "Ces constats ont été discutés avec les responsables des unités concernées. Un plan d'action, "
              "assorti d'échéances précises, a été validé le 15 décembre 2025 par M. Olivier Zbinden, "
              "membre de la Direction."),
        ("h1", "3. Formation et sensibilisation"),
        ("p", "Le programme de formation en ligne a été entière=ment renouvelé. Il comprend désormais un "
              "module consacré à la lutte contre le blanchiment d'argent, un module sur les sanctions "
              "économiques et un module sur la protection des données. Le taux de participation s'élève à "
              "94,6 %, contre 89,1 % l'année précédente."),
        ("page",),
        ("h1", "4. Budget et ressources"),
        ("p", "Le budget du Service pour 2026 s'élève à CHF 612'500.00, dont CHF 85'000.00 pour l'acquisi=tion "
              "d'un nouvel outil de filtrage des listes de sanctions. L'effectif passe de 6,5 à 7,5 équivalents "
              "plein temps (EPT) avec l'engagement d'une analyste au 1er mars 2026."),
        ("h1", "5. Priorités pour 2026"),
        ("p", "Le Service propose au Comité d'audit de retenir les priorités suivantes pour l'exercice 2026 :"),
        ("item", "1)", "achever la revue des dossiers à risque accru d'ici au 30 juin 2026 ;"),
        ("item", "2)", "automatiser le contrôle des listes de sanctions pour les paiements entrants ;"),
        ("item", "3)", "mettre à jour la directive interne sur les PPE à la suite de la révision de l'OBA-FINMA ;"),
        ("item", "4)", "renforcer la collaboration avec l'audit interne et le Service juridique."),
        ("p", "Le Service reste à la disposition des membres du Comité pour tout complément d'information. "
              "Le présent rapport sera présenté lors de la séance du 19 février 2026."),
        ("sign", "Isabelle Rey-Mermet, Responsable Compliance"),
    ],
}

DOC_D = {
    "name": "D_lettre",
    "font": "dejavu_sans", "size_pt": 9.5, "line": 1.3, "after_pt": 7, "list_after_pt": 3,
    "hyphenate": True, "bullet": "•",
    "header": {"left": "Fiduciaire Romande SA – Rapport de révision 2025", "right": "{n}/{total}"},
    "footer": {},
    "blocks": [
        ("meta", "Fiduciaire Romande SA"),
        ("meta", "Rue du Simplon 14, 1800 Vevey"),
        ("meta", "Tél. 021 555 41 20"),
        ("addr", "Madame Claire Dubois-Favre"),
        ("addr", "Présidente du conseil de fondation"),
        ("addr", "Fondation Les Tilleuls"),
        ("addr", "Chemin des Vignes 3, 1095 Lutry"),
        ("right", "Vevey, le 5 février 2026"),
        ("h1", "Concerne : révision des comptes annuels 2025"),
        ("p", "Madame la Présidente,"),
        ("p", "Nous avons effectué la révision des comptes annuels de la Fondation Les Tilleuls pour l'exer=cice "
              "arrêté au 31 décembre 2025, conformément au mandat que vous nous avez confié le 2 septembre 2025. "
              "Nos travaux se sont déroulés du 12 au 23 janvier 2026 dans vos bureaux de Lutry, avec l'aide "
              "efficace de M. Jérôme Cuendet, comptable."),
        ("p", "Le présent rapport résume nos constatations. Il ne remplace pas le rapport de l'organe de "
              "révision, qui sera remis au conseil de fondation avant le 31 mars 2026."),
        ("h2", "Chiffres clés"),
        ("table", [
            ["Rubrique", "2025", "2024"],
            ["Dons et legs", "1'245'600", "1'108'300"],
            ["Subventions publiques", "860'000", "845'000"],
            ["Charges de projets", "1'702'450", "1'598'120"],
            ["Frais administratifs", "214'380", "226'940"],
            ["Résultat de l'exercice", "188'770", "128'240"],
        ], [0.50, 0.25, 0.25], {"grid": False}),
        ("h2", "Constatations"),
        ("item", "1.", "Les dons affectés sont correctement présentés dans un fonds distinct ; leur utili=sation "
                       "est documentée projet par projet."),
        ("item", "2.", "Trois factures de fournisseurs, pour un total de CHF 7'430.15, ont été compta=bili=sées "
                       "sur l'exercice 2026 alors qu'elles concernent 2025."),
        ("item", "3.", "L'inventaire du mobilier n'a pas été mis à jour depuis 2022."),
        ("page",),
        ("h2", "Recommandations"),
        ("p", "Nous recommandons au conseil de fondation de prendre les mesures suivantes avant la clôture de "
              "l'exercice 2026 :"),
        ("bullet", "adopter un règlement de placement qui fixe les limites par catégorie d'actifs ;"),
        ("bullet", "introduire un double contrôle pour tout paiement supérieur à CHF 5'000.00 ;"),
        ("bullet", "mettre à jour l'inventaire et le rapprocher de la comptabilité chaque année."),
        ("p", "Aucune de ces constatations ne remet en cause la régularité des comptes annuels. Les écarts "
              "relevés au point 2 ont été corrigés par écriture de régularisation le 26 janvier 2026, en accord "
              "avec la direction de la Fondation."),
        ("p", "Nous restons volontiers à votre disposition pour présenter ce rapport lors de la prochaine "
              "séance du conseil de fondation, prévue le 17 mars 2026, et vous remercions de la confiance "
              "que vous nous témoignez."),
        ("p", "Nous vous prions d'agréer, Madame la Présidente, nos salutations distinguées."),
        ("sign", "Marc-Olivier Favre, expert-réviseur agréé"),
    ],
}

DOCUMENTS = [DOC_A, DOC_B, DOC_C, DOC_D]
