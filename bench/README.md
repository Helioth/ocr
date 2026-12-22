# Banc de mesure de la qualité

Ce banc mesure ce que l'outil livre vraiment, page par page, face à une vérité terrain : caractères justes, ordre de lecture, structure, en-têtes et pieds de page retirés, temps. Chaque réglage de l'outil (paramètres de PaddleOCR, prétraitement, mise en page, correction LLM) a été choisi d'après ses mesures.

Le corpus est **entièrement synthétique** : des documents administratifs français inventés (noms, montants et références fictifs), rendus avec de vraies polices bureautiques puis dégradés comme par un scanner. Aucun document réel n'est utilisé ni nécessaire.

## Contenu

| Fichier | Rôle |
| --- | --- |
| `corpus_content.py` | Texte et structure des sept documents |
| `make_corpus.py` | Rendu à 300 DPI, dégradations, PDF image seule (img2pdf), vérité terrain |
| `metrics.py` | Métriques (CER, WER, ordre de lecture, sauts de ligne, pieds de page restants) |
| `run_tool.py` | Lance le vrai outil sur les PDF du corpus comme l'interface : un seul processus `ocr_pipeline.py --serve` pour la série, PaddleOCR chargé une fois |
| `score.py` | Note les textes livrés (`--delivered`) ou rejoue la mise en page sur les résultats bruts de PaddleOCR (`--raw`) |
| `collect_raw.py` | Résultats bruts de PaddleOCR sans passer par l'outil, avec les réglages de la 1.1.1 et sa vérification de l'orientation (`v111`, par défaut), de la 1.1.0 (`final`), de la 1.0.6 sans OCRmyPDF (`v106`), en pleine résolution avec orientation (`fullres_orient`), ou des essais de la 1.1.1 (`lim2240`, `lim2560`, `lowthr`) |
| `run_llm.py` | Mesure de l'étape de correction LLM facultative |
| `freeze_quality_data.py` | Gèle quelques pages pour le test de qualité (`tests/test_quality.py`) |

## Corpus

| Document | Contenu |
| --- | --- |
| A — directive interne (Carlito 11 pt) | titres numérotés 1. / 3.1, lignes « Émetteur : … », puces, liste a) b) c), montants, sigles, noms titrés ; pied « C2-Standard-C2-02 » et numéro de page |
| B — procès-verbal (Liberation Serif 11 pt, césure) | tableau 4 colonnes, listes à tirets, page 2 en deux colonnes, mot coupé en fin de ligne ; pied « C1 Confidential C1 02 » et « - n - » |
| C — note interne (Liberation Sans 10 pt) | listes 1) 2) 3), pourcentages, dates, sigles ; pied « C2-Standard-C2-02 » et « Page n sur 2 » sur la même ligne |
| D — lettre (DejaVu Sans 9,5 pt) | bloc expéditeur, adresse à droite, date alignée à droite, tableau sans filets, listes 1. et •, en-tête courant « … » + « n/2 » |
| K — bulletin d'association (Lato, texte en drapeau) | colonne latérale étroite (21 % de la largeur) à côté de l'article, listes à tirets « – », phrases qui se poursuivent après « de », « et », un nombre ou un nom ; pied « - n - » |
| L — règlement (Nimbus Mono, équivalent Courier, 12 pt) | 14 articles numérotés « suspendus » : numéro, grand blanc, texte ; en-tête courant |
| M — rapport annuel (Bookman) | année « 2026 » en titre en haut de page, notes de bas de page « 1 … » « 2 … », tableau de chiffres en bas de la dernière page, page 3 presque vide (titre, deux lignes, tableau) ; pied « Page n » |

| Niveau | Dégradation |
| --- | --- |
| propre | rendu 300 DPI sans défaut |
| léger | 300 DPI, inclinaison ±0,6°, flou léger, papier gris, bruit, JPEG q80 |
| moyen | 200 DPI, ±1,5°, flou, éclairage inégal, contraste réduit, transparence recto-verso, bruit, taches, JPEG q45 |
| fort | 150 DPI, ±2,8°, flou, éclairage très inégal, contraste faible, transparence, bruit fort, JPEG q30 ; B en photocopie 1 bit ; C page 2 à l'envers |
| tourne | document A seulement : page 1 tournée de 90°, page 2 de 270°, inclinaison 4° |

Les documents K, L et M (1.1.1) n'existent qu'aux niveaux propre, moyen et fort ; K fort est une photocopie 1 bit. Ils ont été écrits pour le deuxième audit, sans régler l'outil dessus au préalable : chacun vise un défaut relevé par l'audit sur son propre corpus, que l'agent de code ne voit pas (texte en drapeau, colonne latérale, numéros isolés, notes de bas de page, chiffres en bas de page).

La vérité terrain (`corpus/truth/*.json`) liste pour chaque page les « unités » dans l'ordre de lecture (titre, paragraphe, élément de liste, ligne de tableau) ; les en-têtes, pieds et numéros de page n'en font pas partie, puisque l'outil doit les retirer.

## Métriques

- **CER / WER** : distance d'édition en caractères / en mots, rapportée à la référence, sur un texte normalisé (apostrophes, tirets, espaces et puces unifiés ; casse, accents, chiffres et ponctuation conservés). L'ordre de lecture compte. Les lignes « === Page n/m === » sont ignorées.
- **BoW-F1** : mots reconnus, sans tenir compte de l'ordre.
- **ordre** : part des mots reconnus qui sont dans l'ordre du document.
- **sauts R / P** : rappel et précision des retours à la ligne entre unités (titres, paragraphes, éléments de liste, lignes de tableau). Depuis la 1.1.1, une coupure est jugée à côté d'un mot aligné sur la vérité terrain (`metrics.breaks_found`) : quand l'OCR perd le « ; » ou le « : » qui finit une ligne, la coupure juste qui suit n'est plus comptée fausse, et une coupure manquée entre deux éléments de liste n'est plus ignorée. Les chiffres de la 1.1.0 ci-dessous sont ceux de l'ancienne définition ; ceux de la comparaison 1.1.0 / 1.1.1 sont recalculés avec la nouvelle.
- **pieds restants** : en-têtes, pieds ou numéros de page encore présents.
- **s/page** : temps par page ; ces mesures sont faites sur une machine chargée par d'autres travaux (4 fils de calcul, `nice -n 19`) : à comparer entre elles.
- Avec `--markdown` : titres du document marqués `#` (rappel) et lignes `#` qui sont de vrais titres (précision).

## Utilisation

Prérequis : le Python de PaddleOCR (numpy, OpenCV, Pillow), `img2pdf`, les polices Carlito, Liberation et DejaVu (`fonts-crosextra-carlito fonts-liberation fonts-dejavu-core`).

```bash
cd ~/Applications/OCR
# 1. Corpus (26 PDF, 55 pages ; deux minutes environ)
~/paddleocr/.venv/bin/python bench/make_corpus.py --out bench/corpus

# 2. L'outil complet sur tout le corpus (environ 50 s par page, trois quarts d'heure en tout)
nice -n 19 python3 bench/run_tool.py --out bench/results/tool --threads 4
python3 bench/score.py --delivered bench/results/tool

# 3. Mesurer une modification de la mise en page en quelques secondes,
#    sans relancer PaddleOCR (résultats bruts gardés par run_tool.py)
python3 bench/score.py --raw bench/results/tool/raw --per-page
python3 bench/score.py --raw bench/results/tool/raw --markdown   # sortie Markdown
python3 bench/score.py --raw bench/results/tool/raw --no-dict    # sans dictionnaires

# 4. Correction LLM (Ollama ; refuse de démarrer si un autre modèle est chargé)
python3 bench/run_llm.py --raw bench/results/tool/raw --model gemma3:4b
python3 bench/run_llm.py --raw bench/results/tool/raw --model gemma3:4b --dry-run   # mots suspects seulement
```

`bench/corpus` et `bench/results` ne sont pas suivis par Git.

## Résultats de la version 1.1.1

L'outil complet (`run_tool.py`, un seul processus `--serve` pour les 26 documents, comme l'interface), corpus entier, A à D et K à M ; CER en %, s/page sous charge (4 fils de calcul, `nice -n 19`, un banc de modèles de langue tournait pendant une partie de la série) :

| niveau | documents | CER | WER | sauts R / P | pieds restants | s/page |
| --- | --- | --- | --- | --- | --- | --- |
| propre | 7 | 0,01 | 0,07 | 100 / 100 | 0 | 45 |
| léger | 4 | 0,01 | 0,11 | 100 / 100 | 0 | 47 |
| moyen | 7 | 0,09 | 0,82 | 100 / 100 | 0 | 41 |
| fort | 7 | 0,69 | 4,87 | 100 / 100 | 0 | 41 |
| tourne | 1 | 0,06 | 0,53 | 100 / 100 | 0 | 97 |
| **total** | 26 | **0,21** | 1,53 | **100 / 100** | 0 | 45 |

Les mêmes documents, à part : A à D 0,20 % (propre 0,00, léger 0,01, moyen 0,08, fort 0,73), K à M 0,24 % (propre 0,04, moyen 0,11, fort 0,58). Aucun document n'a de saut de ligne faux ou manqué ; le pire document est C fort (1,08 %), puis M fort (1,06 %).

Après cette série, une règle de plus : un point lu sur une tache juste après un article, « à », « de » ou « et » est retiré (sept cas sur le banc, tous au niveau fort ; aucun dans la vérité terrain). Mise en page rejouée sur les mêmes résultats bruts : fort 0,69 → 0,65 % (A–D 0,73 → 0,71, K–M 0,58 → 0,51 ; D fort 0,76 → 0,67, L fort 0,79 → 0,66, M fort 1,06 → 0,93) ; aucun autre document ne change.

Temps à charge égale, 1.1.0 puis 1.1.1, mêmes quatre documents (B moyen, D fort, K moyen, L fort ; ligne de commande, un processus pour les quatre, 4 fils, `nice -n 19`, machine sinon au repos) : 316 s pour la 1.1.0, 312 s pour la 1.1.1 (durées par document de l'outil : 1 min 40, 1 min 15, 1 min 11, 1 min 10 contre 1 min 36, 1 min 15, 1 min 10, 1 min 11), soit un rapport de 0,99. Les seuils abaissés et les vérifications ajoutées ne coûtent rien sur des pages droites ; seule une page que le classificateur tourne est lue deux fois. Caractères faux sur ces quatre documents, 1.1.0 → 1.1.1 : B moyen 0,06 → 0,06, D fort 0,71 → 0,76 (0,67 avec la règle des points parasites ci-dessus), K moyen 14,28 → 0,00, L fort 0,93 → 0,79 (0,66), numéros de L 12 → 14.

Correction LLM (`run_llm.py`, `gemma3:4b`, documents A à D, mise en page finale de la 1.1.1, processeur seul, machine au repos) :

| niveau | pages | appels | CER avant → après | corrections utiles / neutres / nuisibles | propositions écartées | s par page appelée |
| --- | --- | --- | --- | --- | --- | --- |
| moyen | 8 | 7 | 0,08 → 0,08 | 0 / 0 / 0 | 14 | 21 |
| fort | 8 | 7 | 0,71 → 0,67 | 4 / 1 / 0 | 15 | 26 |

Les corrections faites sont justes (« maridat » → « mandat », « dui » → « du », « conșeil » → « conseil », « dü » → « du ») ; les mots soumis sont surtout des noms (« Helvetia », « Berset », « Rochat »), et 29 propositions ont été écartées par les contrôles de l'outil (`run_llm.py` ne garde que leur nombre). Le gain reste petit pour le temps : la correction n'est pas choisie par défaut.

Modèle de vision `glm-ocr` (Ollama, une page seulement, B fort page 1 réduite à 1 600 px, réponse en Markdown) : 4,55 % de caractères faux tel quel, mais 0,15 % une fois la syntaxe de tableau Markdown (« | :--- | ») ramenée à des tabulations, contre 0,93 % pour l'outil sur la même page ; 267 s pour la page, contre une quarantaine de secondes. Ce n'est qu'une page : piste à mesurer sur tout le niveau fort avant d'en faire une option pour les pages très abîmées.

Comparaison avec la 1.1.0 (mesurée avant la règle des points parasites) : mise en page de la 1.1.1 rejouée (`score.py --raw`) sur les résultats bruts de PaddleOCR obtenus avec les réglages de la 1.1.1 (`collect_raw.py --variant v111`), comparée à la 1.1.0 (sa mise en page sur ses propres résultats bruts) ; même définition des sauts pour les deux ; CER en %, s/page sous charge (un banc de modèles de langue tournait en même temps).

| documents, niveau | pages | CER 1.1.0 → 1.1.1 | sauts R / P 1.1.0 → 1.1.1 | pieds restants | s/page 1.1.0 → 1.1.1 |
| --- | --- | --- | --- | --- | --- |
| A–D propre | 8 | 0,01 → 0,00 | 100 / 100 → 100 / 100 | 0 → 0 | 53 → 53 |
| A–D léger | 8 | 0,01 → 0,01 | 100 / 100 → 100 / 100 | 0 → 0 | 51 → 50 |
| A–D moyen | 8 | 0,08 → 0,08 | 100 / 100 → 100 / 100 | 0 → 0 | 48 → 48 |
| A–D fort | 8 | 0,78 → 0,73 | 100 / 100 → 100 / 100 | 0 → 0 | 47 → 50 |
| A tourne | 2 | 0,06 → 0,06 | 100 / 100 → 100 / 100 | 0 → 0 | 53 → 98 |
| K–M propre | 7 | 6,46 → 0,04 | 95 / 86 → 100 / 100 | 0 → 0 | 39 → 39 |
| K–M moyen | 7 | 8,82 → 0,11 | 95 / 85 → 100 / 100 | 0 → 0 | 34 → 37 |
| K–M fort | 7 | 7,06 → 0,60 | 95 / 86 → 100 / 100 | 0 → 0 | 34 → 34 |

- Le gain sur K, L et M vient de la mise en page : colonne latérale de K lue à part (page 1 : 21,6 % → 0,0 %), plus de coupures au milieu des phrases du texte en drapeau (précision des sauts de K et L de 75 et 94 % à 100 %).
- M moyen page 3 : le classificateur d'orientation la croyait à l'envers (79 % de caractères faux) ; relue droite par la vérification de la 1.1.1 (0,00 %). Cette vérification relit chaque page que le classificateur tourne : une page vraiment tournée (A tourne, C fort page 2) coûte deux lectures, d'où les 98 s par page de A tourne ; les pages droites ne coûtent rien de plus.
- Liste suspendue de L (14 articles, Courier 12 pt) : 14 numéros sur 14 à tous les niveaux dans la série complète ci-dessus (12 sur 14 au niveau fort en 1.1.0). Les seuils abaissés suffisent ici ; sur les résultats bruts de la 1.1.0 (« 4 » lu sans son point, « 7.. » lu avec une tache), la 1.1.1 corrige « 7.. » et la seconde lecture des numéros retrouve « 4. » (score 0,999) : la liste est complète. Un numéro introuvable est signalé au journal ; aucune liste du banc n'est signalée à tort, et la seconde lecture ne s'est déclenchée sur aucune page du banc avec les réglages de la 1.1.1.
- Mots corrigés par les dictionnaires (accents et confusions de lettres) : 18 avec les réglages de la 1.1.1, 211 en rejouant les résultats bruts de tous les réglages de PaddleOCR mesurés (A à D et K à M) ; chacune vérifiée contre les mots de la vérité terrain : aucune fausse.

Réglages de détection essayés pour garder les petits éléments isolés (numéros de liste), mesurés sur L puis sur tout le banc :

| Réglage | L : numéros gardés (propre / moyen / fort) | CER de L (propre / moyen / fort) | s/page | Décision |
| --- | --- | --- | --- | --- |
| 1.1.0 : limite 1 920 px, seuils 0,3 / 0,6 | 14 / 14 / 12 | 0,07 / 0,33 / 0,93 | 40 | |
| limite 2 560 px | 14 / 14 / 13 | 0,00 / 0,46 / 0,93 (un pied de page resté) | 51 | trop lent (+28 %) |
| **limite 1 920 px, seuils 0,2 / 0,45** | **14 / 14 / 13** | **0,07 / 0,20 / 0,86** | **40** | **adopté** : CER égal ou meilleur partout (A–D : 0,20 % comme avant, propre 0,01 → 0,00), même temps |

## Résultats de la version 1.1.0

Texte livré par la 1.1.0 (`run_tool.py` puis `score.py --raw` sur ses résultats bruts : 34 pages ; CER et WER en %) :

| niveau | pages | CER | WER | mots reconnus (BoW-F1) | ordre | sauts R / P | pieds restants |
| --- | --- | --- | --- | --- | --- | --- | --- |
| propre | 8 | 0,01 | 0,05 | 99,9 | 100 | 100 / 100 | 0 |
| léger | 8 | 0,01 | 0,11 | 99,9 | 100 | 100 / 100 | 0 |
| moyen | 8 | 0,08 | 0,80 | 99,4 | 100 | 100 / 100 | 0 |
| fort | 8 | 0,78 | 5,53 | 95,4 | 99,8 | 100 / 95 | 0 |
| tourne | 2 | 0,06 | 0,53 | 99,6 | 100 | 100 / 100 | 0 |

Comparaison avec la version 1.0.6 sur le périmètre de l'audit (documents A à C, 24 pages ; mesures de la 1.0.6 : audit du 21 décembre 2026) :

| | 1.0.6 | 1.1.0 |
| --- | --- | --- |
| CER propre / léger / moyen / fort | 9,47 / 9,43 / 9,58 / 39,55 | 0,01 / 0,01 / 0,09 / 0,80 |
| ordre de lecture | 93,0 % | 100 % |
| sauts de ligne entre unités (rappel) | 37 % | 100 % |
| pieds de page restants | 20 | 0 |
| temps de PaddleOCR par page, sous charge | 79 s, plus OCRmyPDF | 43 s, plus 19 s de chargement par document |
| temps total par page (documents de 2 pages) | – | 54 s |

Sortie Markdown : 90 à 94 % des titres du document sont marqués `#`, et toutes les lignes `#` sont de vrais titres.

Temps mesurés pendant la même série (17 documents de 2 pages, 4 fils, `nice -n 19`, machine occupée par un autre banc) : 54 s par page au total ; PaddleOCR 43 s pour une page, 62 s pour la première page d'un document (chargement du moteur compris) ; rendu, mise en page et écriture 1,2 s par page. Le rendu en PPM non compressé prend 0,9 s par page, contre 25 s en PNG sous la même charge, pour les mêmes pixels.

## Choix mesurés

Documents A à C, mise en page de la 1.1.0 (sans la correction des accents, ajoutée ensuite) dans tous les cas ; la ligne retenue vient de `collect_raw.py`, les autres des résultats bruts de PaddleOCR produits pendant l'audit du 21 décembre 2026 (variantes avec OCRmyPDF, dont les scripts ne sont pas repris ici) ; CER en % ; temps de PaddleOCR par page sous charge (fort). La page à l'envers est C fort p2.

| Réglage | CER moyen | CER fort, 5 pages à l'endroit | CER de la page à l'envers | s/page | Décision |
| --- | --- | --- | --- | --- | --- |
| **Retenus** : orientation de page, détection sur l'image réduite à 1 920 px, sans OCRmyPDF, rendu 300 DPI | **0,09** | **0,82** | **1,18** | **49** | adoptés |
| 1.0.6 : OCRmyPDF (redressement, unpaper), détection pleine résolution, sans orientation | 0,18 | 1,28 | 93,98 | 82 | abandonnés |
| OCRmyPDF et orientation, pleine résolution | – | 0,93 | 1,61 | 87 | OCRmyPDF n'apporte rien et coûte une rastérisation de plus |
| Sans OCRmyPDF, pleine résolution, sans orientation | 0,16 | 1,43 | – | 80 | |
| OCRmyPDF, détection 1 920 px, sans orientation | 0,19 | 1,12 | – | 49 | |
| OCRmyPDF, détection 1 280 px, sans orientation | 0,24 (propre : 0,14) | 1,08 | – | 38 | dégrade les pages propres |
| OCRmyPDF, rendu 200 DPI | – | 1,16 | – | 60 | pas mieux que la limite de 1 920 px |
| OCRmyPDF, seuils de détection bas | – | 1,37 | – | 82 | neutre |
| OCRmyPDF, orientation par ligne | – | 6,04 | – | 89 | à laisser désactivée |
| OCRmyPDF, redressement UVDoc | – | 4,52 | – | 91 | à laisser désactivé |

Correction des accents par les dictionnaires (`ocr_core.repair_accents`), mesurée sur les mêmes résultats bruts : niveau fort 0,85 → 0,78 % de CER (8 mots corrigés, tous justes), aucun changement aux autres niveaux. Rejouée sur les résultats bruts des onze autres réglages de PaddleOCR mesurés : 88 corrections, toutes justes, et aucune hausse du CER. Adoptée.

Correction LLM : avec la mise en page de la 1.1.0, il ne reste presque plus d'erreurs que le LLM puisse corriger. Même en corrigeant parfaitement tous les mots inconnus des dictionnaires, le CER passerait de 0,78 à 0,67 % au niveau fort et ne changerait pas au niveau moyen ; or ces mots sont surtout des noms propres sur les pages propres (« Rochat », « Lutry »), si bien que le modèle serait appelé sur 7 pages sur 8 à chaque niveau. La correction reste proposée, mais n'est plus choisie par défaut. `run_llm.py` mesure son effet réel avec un modèle donné.
