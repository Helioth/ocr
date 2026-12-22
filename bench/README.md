# Banc de mesure de la qualité

Ce banc mesure ce que l'outil livre vraiment, page par page, face à une vérité terrain : caractères justes, ordre de lecture, structure, en-têtes et pieds de page retirés, temps. Chaque réglage de l'outil (paramètres de PaddleOCR, prétraitement, mise en page, correction LLM) a été choisi d'après ses mesures.

Le corpus est **entièrement synthétique** : des documents administratifs français inventés (noms, montants et références fictifs), rendus avec de vraies polices bureautiques puis dégradés comme par un scanner. Aucun document réel n'est utilisé ni nécessaire.

## Contenu

| Fichier | Rôle |
| --- | --- |
| `corpus_content.py` | Texte et structure des quatre documents |
| `make_corpus.py` | Rendu à 300 DPI, dégradations, PDF image seule (img2pdf), vérité terrain |
| `metrics.py` | Métriques (CER, WER, ordre de lecture, sauts de ligne, pieds de page restants) |
| `run_tool.py` | Lance le vrai outil (`ocr_pipeline.py`) sur les PDF du corpus, un processus par document comme l'interface |
| `score.py` | Note les textes livrés (`--delivered`) ou rejoue la mise en page sur les résultats bruts de PaddleOCR (`--raw`) |
| `collect_raw.py` | Résultats bruts de PaddleOCR sans passer par l'outil, avec les réglages de la 1.1.0 (`final`), de la 1.0.6 sans OCRmyPDF (`v106`) ou en pleine résolution avec orientation (`fullres_orient`) |
| `run_llm.py` | Mesure de l'étape de correction LLM facultative |
| `freeze_quality_data.py` | Gèle quelques pages pour le test de qualité (`tests/test_quality.py`) |

## Corpus

| Document | Contenu |
| --- | --- |
| A — directive interne (Carlito 11 pt) | titres numérotés 1. / 3.1, lignes « Émetteur : … », puces, liste a) b) c), montants, sigles, noms titrés ; pied « C2-Standard-C2-02 » et numéro de page |
| B — procès-verbal (Liberation Serif 11 pt, césure) | tableau 4 colonnes, listes à tirets, page 2 en deux colonnes, mot coupé en fin de ligne ; pied « C1 Confidential C1 02 » et « - n - » |
| C — note interne (Liberation Sans 10 pt) | listes 1) 2) 3), pourcentages, dates, sigles ; pied « C2-Standard-C2-02 » et « Page n sur 2 » sur la même ligne |
| D — lettre (DejaVu Sans 9,5 pt) | bloc expéditeur, adresse à droite, date alignée à droite, tableau sans filets, listes 1. et •, en-tête courant « … » + « n/2 » |

| Niveau | Dégradation |
| --- | --- |
| propre | rendu 300 DPI sans défaut |
| léger | 300 DPI, inclinaison ±0,6°, flou léger, papier gris, bruit, JPEG q80 |
| moyen | 200 DPI, ±1,5°, flou, éclairage inégal, contraste réduit, transparence recto-verso, bruit, taches, JPEG q45 |
| fort | 150 DPI, ±2,8°, flou, éclairage très inégal, contraste faible, transparence, bruit fort, JPEG q30 ; B en photocopie 1 bit ; C page 2 à l'envers |
| tourne | document A seulement : page 1 tournée de 90°, page 2 de 270°, inclinaison 4° |

La vérité terrain (`corpus/truth/*.json`) liste pour chaque page les « unités » dans l'ordre de lecture (titre, paragraphe, élément de liste, ligne de tableau) ; les en-têtes, pieds et numéros de page n'en font pas partie, puisque l'outil doit les retirer.

## Métriques

- **CER / WER** : distance d'édition en caractères / en mots, rapportée à la référence, sur un texte normalisé (apostrophes, tirets, espaces et puces unifiés ; casse, accents, chiffres et ponctuation conservés). L'ordre de lecture compte. Les lignes « === Page n/m === » sont ignorées.
- **BoW-F1** : mots reconnus, sans tenir compte de l'ordre.
- **ordre** : part des mots reconnus qui sont dans l'ordre du document.
- **sauts R / P** : rappel et précision des retours à la ligne entre unités (titres, paragraphes, éléments de liste, lignes de tableau).
- **pieds restants** : en-têtes, pieds ou numéros de page encore présents.
- **s/page** : temps par page ; ces mesures sont faites sur une machine chargée par d'autres travaux (4 fils de calcul, `nice -n 19`) : à comparer entre elles.
- Avec `--markdown` : titres du document marqués `#` (rappel) et lignes `#` qui sont de vrais titres (précision).

## Utilisation

Prérequis : le Python de PaddleOCR (numpy, OpenCV, Pillow), `img2pdf`, les polices Carlito, Liberation et DejaVu (`fonts-crosextra-carlito fonts-liberation fonts-dejavu-core`).

```bash
cd ~/Applications/OCR
# 1. Corpus (17 PDF, 34 pages ; une minute environ)
~/paddleocr/.venv/bin/python bench/make_corpus.py --out bench/corpus

# 2. L'outil complet sur tout le corpus (environ 55 s par page, une demi-heure en tout)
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
