# Banc de mesure de la qualité

Ce banc mesure ce que l'outil livre vraiment, page par page, face à une vérité terrain : caractères justes, ordre de lecture, structure, en-têtes et pieds de page retirés, temps. Chaque réglage de l'outil (paramètres de PaddleOCR, prétraitement, mise en page, correction LLM) a été choisi d'après ses mesures.

Le corpus est **entièrement synthétique** : des documents administratifs français inventés (noms, montants et références fictifs), rendus avec de vraies polices bureautiques puis dégradés comme par un scanner. Aucun document réel n'est utilisé ni nécessaire.

## Contenu

| Fichier | Rôle |
| --- | --- |
| `corpus_content.py` | Texte et structure des neuf documents |
| `make_corpus.py` | Rendu à 300 DPI (césure automatique par les motifs de Liang de `hyph_fr_CH` pour N), dégradations, PDF image seule (img2pdf), vérité terrain |
| `metrics.py` | Métriques (CER, WER, ordre de lecture, sauts de ligne, pieds de page restants, traits d'union en trop) |
| `run_tool.py` | Lance le vrai outil comme l'interface : un seul processus `ocr_pipeline.py --serve` pour la série, PaddleOCR chargé une fois ; jeu rapide de cinq pages par défaut, corpus entier avec `--all` ; cache des résultats de PaddleOCR par défaut, `--no-cache` pour tout relire |
| `quick_set.py` | Jeu rapide : cinq pages du corpus qui en réunissent les difficultés, chacune en PDF d'une page avec sa vérité terrain |
| `score.py` | Note les textes livrés (`--delivered`) ou rejoue la mise en page sur les résultats bruts de PaddleOCR (`--raw`) |
| `collect_raw.py` | Résultats bruts de PaddleOCR sans passer par l'outil (jeu rapide par défaut, `--all` pour le corpus entier, cache comme `run_tool.py`), avec les réglages de la 1.1.1 et sa vérification de l'orientation (`v111`, par défaut), de la 1.1.0 (`final`), de la 1.0.6 sans OCRmyPDF (`v106`), en pleine résolution avec orientation (`fullres_orient`), ou des essais de la 1.1.1 (`lim2240`, `lim2560`, `lowthr`) ; `--median auto` (par défaut) applique le filtre médian là où l'outil l'applique, `--median always` / `never` sur toutes les pages ou aucune |
| `add_ink.py` | Ajoute la mesure de l'encre de la 1.1.3 aux résultats bruts collectés avant elle, sans PaddleOCR (page rendue comme par l'outil ; une page que PaddleOCR a tournée n'en reçoit pas) |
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
| N — rapport annuel (EB Garamond 12 pt, chiffres anciens) | texte justifié coupé automatiquement en fin de ligne, 45 nombres (« 1 402 », « CHF 4 850 000 », « 9,5 % », « 1er »), liste a) b) c) aux lignes suspendues, tableau de chiffres ; en-tête courant, pied « n » |
| O — journal d'information (Liberation Serif 11 pt, une page) | colonne étroite en drapeau à droite (agenda, 24 % de la largeur), liste dont le scan perd les tirets après un paragraphe qui finit par un point ; pied « L'Écho de la Vallée – janvier 2027 » et « 1 » |

| Niveau | Dégradation |
| --- | --- |
| propre | rendu 300 DPI sans défaut |
| léger | 300 DPI, inclinaison ±0,6°, flou léger, papier gris, bruit, JPEG q80 |
| moyen | 200 DPI, ±1,5°, flou, éclairage inégal, contraste réduit, transparence recto-verso, bruit, taches, JPEG q45 |
| fort | 150 DPI, ±2,8°, flou, éclairage très inégal, contraste faible, transparence, bruit fort, JPEG q30 ; B en photocopie 1 bit ; C page 2 à l'envers |
| tourne | document A seulement : page 1 tournée de 90°, page 2 de 270°, inclinaison 4° |
| extrême | A, D, L, N, O : 150 DPI, ±1,5°, flou, encre pâlie (contraste 0,52), éclairage inégal, bruit fort, 1 500 taches de 1 à 3 pixels, transparence légère, JPEG q30 |
| transparence | C, M, N : 200 DPI, ±1°, verso visible à travers le papier (25 % de son encre, en miroir), JPEG q40 |

Les documents K, L et M (1.1.1), N et O (1.1.2) existent aux niveaux propre, moyen et fort, plus extrême ou transparence pour certains ; K fort est une photocopie 1 bit. N et O ont été écrits pour le troisième audit, chacun pour un défaut qu'il relève (chiffres anciens, césure, colonne étroite à droite, liste sans tirets). Le niveau transparence a d'abord été rendu avec 42 % de l'encre du verso : PaddleOCR lisait alors le verso en miroir comme une vraie ligne sur presque toutes les pages, bien au-delà de ce que montre un scan ordinaire ; 25 % reste nettement visible. Ils ont été écrits pour le deuxième audit, sans régler l'outil dessus au préalable : chacun vise un défaut relevé par l'audit sur son propre corpus, que l'agent de code ne voit pas (texte en drapeau, colonne latérale, numéros isolés, notes de bas de page, chiffres en bas de page).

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

Prérequis : le Python de PaddleOCR (numpy, OpenCV, Pillow), `img2pdf`, les polices Carlito, Liberation, DejaVu, Lato, Bookman, Nimbus Mono et EB Garamond (`fonts-crosextra-carlito fonts-liberation fonts-dejavu-core fonts-lato fonts-urw-base35 fonts-ebgaramond-extra`), les motifs de césure `hyphen-fr`.

```bash
cd ~/Applications/OCR
# 1. Corpus (40 PDF, 80 pages ; trois minutes environ)
~/paddleocr/.venv/bin/python bench/make_corpus.py --out bench/corpus

# 2. L'outil complet sur le jeu rapide (5 pages, 4 minutes environ ; quelques
#    secondes quand PaddleOCR a déjà lu ces pages, voir « Cache » plus bas)
nice -n 19 python3 bench/run_tool.py --out bench/results/rapide --threads 4
python3 bench/score.py --delivered bench/results/rapide --corpus bench/results/rapide/corpus

#    Sur tout le corpus (80 pages : une heure sans le cache), sur demande seulement
nice -n 19 python3 bench/run_tool.py --out bench/results/tool --threads 4 --all
python3 bench/score.py --delivered bench/results/tool

# 3. Mesurer une modification de la mise en page en quelques secondes,
#    sans relancer PaddleOCR (résultats bruts gardés par run_tool.py)
python3 bench/score.py --raw bench/results/tool/raw --per-page
python3 bench/score.py --raw bench/results/tool/raw --markdown   # sortie Markdown
python3 bench/score.py --raw bench/results/tool/raw --no-dict    # sans dictionnaires
#    Résultats bruts collectés avant la 1.1.3 : leur ajouter d'abord la mesure de l'encre
python3 bench/add_ink.py ancien/raw bench/corpus ancien/raw-encre

# 4. Correction LLM (Ollama ; refuse de démarrer si un autre modèle est chargé)
python3 bench/run_llm.py --raw bench/results/tool/raw --model gemma3:4b
python3 bench/run_llm.py --raw bench/results/tool/raw --model gemma3:4b --dry-run   # mots suspects seulement
```

`bench/corpus` et `bench/results` ne sont pas suivis par Git.

### Jeu rapide

PaddleOCR prend 40 à 50 s par page sur un processeur : le corpus entier demande une heure. Par défaut, `run_tool.py` et `collect_raw.py` ne lisent que cinq pages (`quick_set.py`), qui réunissent les difficultés du corpus :

| Page | Difficultés |
| --- | --- |
| L_reglement_extreme p. 1 | scan à 150 DPI, taches, JPEG 30 (filtre médian) ; liste numérotée dont les petits numéros sont relus à pleine résolution |
| A_directive_tourne p. 1 | page numérisée de côté (tournée de 270°) |
| O_journal_moyen p. 1 | colonne latérale étroite, liste sans tirets |
| M_rapport_transparence p. 3 | verso vu par transparence, tableau de chiffres, page que le classificateur proposait à tort de tourner (relue droite) |
| N_rapport_fort p. 2 | tableau des comptes en chiffres anciens (Garamond), césure, filtre médian |

Chaque page devient un PDF d'une page (`pdfseparate`, mêmes pixels que la page du document entier), avec sa vérité terrain, dans `<sortie>/corpus` ; `score.py --corpus <sortie>/corpus` la note. Seule, une page perd ce qui dépend des autres pages (un pied de page répété reste) : on compare deux versions sur le même jeu. Une page pèse lourd : M_rapport_transparence p. 3, presque vide, dont le verso fait l'essentiel de l'encre, a environ 42 % de caractères faux et domine le total du jeu ; lire le tableau niveau par niveau. `--set "<pdf>:<page>,…"` choisit d'autres pages, une par document. `--all` lit le corpus entier (`--docs`, `--levels`).

Pour une règle de mise en page ou de texte, inutile de relire quoi que ce soit : `score.py --raw` rejoue la mise en page sur des résultats bruts déjà collectés, les 80 pages en quelques secondes.

### Cache des résultats de PaddleOCR

Un outil de mesure, pas une fonction de l'outil : il est éteint tant que la variable d'environnement `OCR_PADDLE_CACHE` ne nomme pas un dossier. `run_tool.py` et `collect_raw.py` l'allument par défaut (`--cache DIR`, par défaut `OCR_PADDLE_CACHE` ou `~/.cache/ocr-bench/paddle`) ; `--no-cache` relit tout.

- **Ce qui est gardé** : pour chaque appel à PaddleOCR (`Engine.predict` : la page, sa relecture droite quand le classificateur la tourne, les marges relues pour un numéro de liste perdu), ce que l'outil lit du résultat — textes, scores, boîtes, polygones, angle et image tournée — avec leurs valeurs et types exacts (`PADDLE_RESULT_FIELDS`). L'image tournée est gardée comme le quart de tour de l'image d'entrée qui la donne, vérifié à l'écriture, sinon entière. Un résultat qui ne reviendrait pas identique (vérifié à l'écriture) n'est pas gardé. Un résultat repris du cache refuse toute autre clé (`PaddleCacheFieldError`, message clair) : si l'outil se met à lire un nouveau champ du résultat, il faut l'ajouter à la liste, qui est dans la clé, et les anciennes entrées ne servent plus ; il n'est jamais lu comme absent.
- **La clé** couvre tout ce qui change la lecture : l'empreinte SHA-256 des octets de l'image passée à PaddleOCR (après le rendu, le filtre médian, le recadrage et l'agrandissement d'une marge), les options de l'appel, les réglages de PaddleOCR (modèles, seuils, taille de détection, orientation, nombre de fils), les versions de paddleocr, paddlex, paddlepaddle, OpenCV, numpy et Pillow, les fichiers des modèles (chemin, taille et date de chaque fichier de `official_models` dans `PADDLE_PDX_CACHE_HOME`, `~/.paddlex` par défaut, notes de téléchargement cachées mises à part : un modèle retéléchargé ou remplacé change la clé), la liste des champs gardés et le format du cache (`PADDLE_CACHE_FORMAT`, 2 depuis la 1.1.4 : les entrées de la 1.1.3 sont relues une fois).
- **Quand une lecture complète est nécessaire** : après un changement du rendu (pdftoppm, résolution), du prétraitement (filtre médian, seuils de bruit, recadrage des marges), des réglages ou de la version de PaddleOCR. Les images ou la clé changent alors, et les pages concernées sont relues d'elles-mêmes ; `--no-cache` force la relecture de tout (pour vérifier le cache lui-même, ou mesurer la vitesse). Rien n'est à relire après un changement de mise en page, de règles de texte, de dictionnaires, de journal, ni de la façon dont l'outil interprète un résultat (`raw_result`, `read_page`, mesure de l'encre) : le cache garde la sortie de PaddleOCR, pas son interprétation.
- **Ce qui est dit** : quand le cache est allumé, l'événement `done` du traitement, `run.json` et le résultat brut de chaque page portent `paddle_cache` (`hits` : images reprises du cache, `misses` : images lues par PaddleOCR). Une durée de lecture reprise du cache ne mesure aucune vitesse : `run_tool.py` l'écrit (« lectures reprises du cache : pas une mesure de vitesse »), `collect_raw.py` affiche « cache » à la place des secondes de la page, et `score.py` met « cache » dans la colonne s/page d'un niveau dont une image au moins vient du cache. Sans cache (`--no-cache`), rien ne change : secondes par page comme avant.
- **Ce qui ne change pas** : le texte livré, le journal et le résultat JSON sont les mêmes qu'avec une lecture par PaddleOCR, durées mesurées et `paddle_cache` mis à part (vérifié sur le jeu rapide, voir les résultats de la 1.1.3 et de la 1.1.4). Le message « Initialisation de PaddleOCR… » reste ; le moteur n'est chargé que pour une image absente du cache.

## Résultats de la version 1.1.5

La 1.1.5 ne change que la correction des mots à majuscule : débuts de phrase courts, accents étrangers dans un titre.

- La mise en page rejouée sur les 80 pages (`score.py --raw`) donne exactement les scores de la 1.1.4, page par page.
- Le jeu rapide relancé depuis le cache donne des textes, un journal et des résultats bruts identiques à ceux de la 1.1.4.

## Résultats de la version 1.1.4

La 1.1.4 ne change ni le rendu, ni le prétraitement, ni les réglages de PaddleOCR.

- **Corpus entier, mise en page rejouée** (`score.py --raw`, mêmes résultats bruts que la 1.1.3) : chaque page a exactement les mêmes scores (CER total 0,87 %, transparence 1,03 %), et les 23 lignes écartées sont les mêmes. La règle des noms étrangers et celle des lignes grises imprimées ne touchent aucune page du corpus.
- **Jeu rapide, outil complet** (`run_tool.py`, 4 fils, `nice -n 19`) :
  - 251 s pour la lecture qui remplit un cache neuf : A tourne 58 s, L extrême 45 s, M transparence 68 s, N fort 36 s, O moyen 44 s ;
  - 8 s depuis le cache plein, la colonne s/page disant alors « cache » ;
  - textes, journal et résultats bruts identiques à la lecture de la 1.1.3 sans cache (durées et `paddle_cache` masqués) ;
  - CER du jeu : 3,34 %.

## Résultats de la version 1.1.3

Corpus entier (40 PDF, 80 pages). La 1.1.3 ne change ni le rendu, ni le prétraitement, ni les réglages de PaddleOCR : sa mise en page est rejouée (`score.py --raw`) sur les résultats bruts de la 1.1.2, auxquels `add_ink.py` a ajouté la mesure de l'encre ; aucune page n'a été relue. CER et WER en %.

| niveau | pages | CER 1.1.2 → 1.1.3 | WER 1.1.2 → 1.1.3 | sauts R / P 1.1.2 → 1.1.3 | pieds restants | traits d'union en trop |
| --- | --- | --- | --- | --- | --- | --- |
| propre | 18 | 0,04 → 0,04 | 0,26 → 0,26 | 100 / 100 → 100 / 100 | 0 → 0 | 0 → 0 |
| léger | 8 | 0,01 → 0,01 | 0,11 → 0,11 | 100 / 100 → 100 / 100 | 0 → 0 | 0 → 0 |
| moyen | 18 | 0,28 → 0,28 | 1,27 → 1,27 | 100 / 100 → 100 / 100 | 1 → 1 | 0 → 0 |
| fort | 18 | 0,77 → 0,76 | 4,57 → 4,54 | 100 / 100 → 100 / 100 | 1 → 1 | 0 → 0 |
| tourne | 2 | 0,06 → 0,06 | 0,53 → 0,53 | 100 / 100 → 100 / 100 | 0 → 0 | 0 → 0 |
| extrême | 9 | 4,88 → 4,83 | 16,96 → 16,74 | 100 / 98 → 100 / 98 | 0 → 0 | 0 → 0 |
| transparence | 7 | 1,87 → 1,03 | 2,24 → 1,59 | 96 / 100 → 98 / 100 | 0 → 0 | 0 → 0 |
| **total** | 80 | **0,93 → 0,87** | 3,52 → 3,44 | 100 / 100 → 100 / 100 | 2 → 2 | 0 → 0 |

- Huit pages gagnent, aucune n'a plus de caractères faux : C transparence p. 2 2,04 → 0,00, M transparence p. 2 5,54 → 0,00, M transparence p. 3 25,1 → 22,4 (rappel des sauts 75 → 100), les cinq autres de quelques caractères : « dočuments » → « documents » (A extrême), « facturęs » → « factures » (D extrême), « oú » → « où » (M fort), « 96 4so » → « 96 450 » (N extrême), « șur » → « sur » et « prodlíts » → « produits » (O extrême). L'ordre de lecture de O extrême passe de 93,6 à 93,3 % : « sur », désormais juste, compte parmi les mots reconnus, mais il est sur une ligne où PaddleOCR mêle les deux colonnes.
- **Encre des lignes.** Le texte du verso vu par transparence a 0,15 à 0,37 de l'encre des lignes bien lues de sa page (C, M et N transparence). Les lignes du recto lues avec moins de 0,80 d'assurance, les seules qui peuvent être écartées, en ont au moins 0,92, pâlies ou non (pages extrêmes comprises), sauf un « 7 » isolé (0,61) ; les lignes bien lues au moins 0,79 (en-têtes d'un gris plus clair). Le seuil est à la moitié. Avec la mesure de l'encre, 23 lignes sont écartées sur les 80 pages, toutes du verso : aucune n'a un mot en commun avec le texte vrai.
- **Sans mesure d'encre** (résultats bruts d'avant la 1.1.3 rejoués tels quels), seule la règle stricte s'applique (deux mots au moins, dont la moitié mêlent lettres et chiffres, aucun nombre plausible) : 7 lignes écartées, et la transparence remonte à 6,09 %. Pour comparer une version à la 1.1.3 sur d'anciens résultats bruts, passer d'abord par `add_ink.py`.
- **Jeu rapide, outil complet** (`run_tool.py`, 4 fils, `nice -n 19`) : 242 s sans le cache (A tourne 56 s, L extrême 44 s, M transparence 64 s, N fort 34 s, O moyen 43 s), 245 s pour la lecture qui remplit le cache, 8 s quand toutes les lectures sont dans le cache. CER du jeu : 3,34 % (M transparence p. 3 : 42 %, page presque vide dont le pied, seul, ne peut être reconnu comme répété, et une ligne du verso collée par PaddleOCR au bout d'une vraie ligne).
- **Preuve du cache** sur le jeu rapide : sans cache, avec le cache qu'on remplit, puis avec le cache plein, les textes livrés, le journal et le résultat JSON (durées, dossiers de sortie et de travail mis à part) et les résultats bruts sont identiques, y compris la page tournée, les deux pages filtrées, la relecture des numéros « 4. » et « 7. » de L extrême et les 12 lignes du verso écartées de M transparence p. 3. Le cache pèse 12 Mo pour ces cinq pages (8 lectures) : 1 à 4 ko par lecture d'une image droite (page, relecture droite, marge relue pour un numéro de liste), mais 7,8 Mo pour la page tournée de 270° et 4,6 Mo pour la lecture de M transparence p. 3 que le classificateur tournait à tort de 180° : l'image tournée que rend PaddleOCR n'est pas un quart de tour exact de l'image d'entrée, elle est gardée entière.

## Résultats de la version 1.1.2

Corpus entier (40 PDF, 80 pages, documents A à D et K à O). Mise en page de chaque version rejouée sur les résultats bruts de PaddleOCR (`collect_raw.py`, réglages de détection de la 1.1.1, identiques en 1.1.2) : sans filtre pour la 1.1.1 (`--median never`), avec le filtre médian décidé comme dans l'outil pour la 1.1.2 (`--median auto`) ; mêmes métriques pour les deux ; CER et WER en %.

| niveau | pages | CER 1.1.1 → 1.1.2 | WER 1.1.1 → 1.1.2 | sauts R / P 1.1.1 → 1.1.2 | pieds restants | traits d'union en trop |
| --- | --- | --- | --- | --- | --- | --- |
| propre | 18 | 0,34 → 0,04 | 1,13 → 0,26 | 100 / 97 → 100 / 100 | 2 → 0 | 2 → 0 |
| léger | 8 | 0,01 → 0,01 | 0,11 → 0,11 | 100 / 100 → 100 / 100 | 0 → 0 | 0 → 0 |
| moyen | 18 | 0,38 → 0,28 | 1,71 → 1,27 | 100 / 97 → 100 / 100 | 1 → 1 | 2 → 0 |
| fort | 18 | 0,91 → 0,77 | 5,21 → 4,57 | 100 / 97 → 100 / 100 | 1 → 1 | 2 → 0 |
| tourne | 2 | 0,06 → 0,06 | 0,53 → 0,53 | 100 / 100 → 100 / 100 | 0 → 0 | 0 → 0 |
| extrême | 9 | 7,76 → 4,88 | 22,86 → 16,96 | 98 / 98 → 100 / 98 | 0 → 0 | 0 → 0 |
| transparence | 7 | 9,12 → 1,87 | 10,55 → 2,24 | 93 / 100 → 96 / 100 | 0 → 0 | 2 → 0 |
| **total** | 80 | **1,87 → 0,93** | 5,20 → 3,52 | 99 / 98 → 100 / 100 | 4 → 2 | 8 → 0 |

L'outil complet (`run_tool.py`, un seul processus `--serve`) sur les niveaux extrême et transparence (8 documents, 18 pages, 4 fils, `nice -n 19`, machine chargée) : extrême 4,83 % (44 s par page), transparence 1,87 % (39 s par page), à 0,05 point près les chiffres de la mise en page rejouée. Le journal dit, pour chaque page extrême, « image très bruitée (grain 4,0, 7,0 points isolés pour 10 000 pixels), nettoyée au préalable par un filtre médian 3 × 3 », et compte les lignes illisibles écartées. `score.py --delivered`, qui cherche les pieds de toutes les pages dans tout le document, y compte un pied restant pour N à chacun des deux niveaux : c'est la ligne de tableau « Aides versées 1205640 1 287 905 », où il trouve le numéro de page « 1 » ; page par page, il n'en reste aucun.

- Un seul document est moins bon qu'en 1.1.1 : B fort (photocopie 1 bit), 0,62 → 0,68 %, par le filtre médian (un séparateur de milliers et un point-virgule perdus, « nLPD » lu « nL PD », contre « 3,9 % » et « Kälin » retrouvés). Aucun autre document ne perd un caractère.
- Les deux pieds restants sont ceux de O moyen et O fort, document d'une page dont le numéro « 1 » n'a pas été lu : sans numéro ni répétition, rien ne distingue cette ligne du texte. O propre (2,14 → 0,00 %), où le numéro est lu, est retiré par la règle de la ligne au bord qui finit par le numéro de la page.
- Sauts de ligne sous 95 % dans un document : L extrême (précision 93 %), O extrême (94 %), M transparence (rappel 92 %), N transparence (94 %), tous sur des lignes du verso ou des taches lues comme du texte. O extrême reste le pire document (16,6 %) : à 150 DPI avec encre pâlie, la gouttière étroite entre l'article et l'agenda disparaît et PaddleOCR détecte des boîtes qui la traversent, si bien que les deux colonnes se mêlent.
- Chiffres anciens de N (EB Garamond), nombres justes sur 45, 1.1.1 → 1.1.2 : propre 26 → 45, moyen 31 → 42, fort 25 → 39, extrême 23 → 29, transparence 31 → 44. « 1er », lu « ier » en Garamond, n'est pas corrigé : « ier » peut être un mot ailleurs.
- Traits d'union en fin de ligne : 8 mots coupés gardaient leur trait d'union en 1.1.1, aucun en 1.1.2. Sur 1 519 coupures typographiques fabriquées (motifs de Liang sur des textes français), 5 sont gardées à tort (0,3 %, mots anglais : « foot-note », « hyphe-nation »…) ; les 14 composés de l'essai (« porte-parole », « Jean-Pierre »…) gardent le leur.

### Filtre médian sélectif

Chaque page est mesurée avant PaddleOCR, à l'échelle des traits (image moyennée à 75 DPI) : **grain** du papier (estimation d'Immerkær : réponse d'un laplacien, moyennée par carrés de 8 × 8, 20e centile, c'est-à-dire le papier blanc et non les lettres), et **points isolés** (pixels sombres seuls dans leur fenêtre de 5 × 5, pour 10 000 pixels). Une image sous 250 DPI est d'abord agrandie à 300 DPI (bilinéaire, comme `pdftoppm`), pour la mesure comme pour le filtre. La page passe par un filtre médian 3 × 3 si le grain atteint 2,6 ou si les points isolés atteignent 20. La mesure prend 0,14 s par page au repos, 0,4 à 0,6 s sous charge.

| niveau (corpus) | grain | points isolés | filtrée |
| --- | --- | --- | --- |
| propre | 0,00 | 0 à 1,7 | non |
| léger | 0,79 à 0,82 | 0 à 0,9 | non |
| transparence | 1,14 à 1,19 | 0,8 à 1,6 | non |
| moyen, tourne | 2,03 à 2,15 | 3,2 à 12,2 | non |
| fort, scans gris | 3,02 à 3,25 | 3,5 à 10 | oui |
| fort, photocopies 1 bit (B, K) | 6,9 à 7,2 (B), 1,5 à 1,7 (K) | 104 à 117 (B), 38 à 41 (K) | oui |
| extrême | 3,89 à 4,05 | 4,4 à 7,0 | oui |

Effet du filtre, mise en page de la 1.1.2 (CER en %, sans filtre → avec la décision de l'outil) :

| niveau | sans filtre | avec | par document |
| --- | --- | --- | --- |
| extrême | 7,62 | 4,88 | A −0,11, D −0,04, L −0,99, N −4,87, O −10,91 |
| fort | 0,80 | 0,77 | B +0,06, D −0,04, K −0,09, M −0,19, N −0,18, autres inchangés |
| moyen (si toutes ses pages étaient filtrées) | 0,28 | 0,24 | mais N moyen +0,09 : non filtré |
| transparence (si filtrée, avant la règle des lignes illisibles) | 8,80 | 14,12 | M +21 : le filtre amincit les lettres d'une page en JPEG et rend le verso plus lisible ; non filtrée |

Le seuil de grain (2,6) est entre les pages moyennes (2,15 au plus) et les pages fortes (3,02 au moins) ; celui des points isolés (20) au-dessus de toutes les pages en gris (12,2 au plus) et sous les photocopies (38 au moins). Sur une page fabriquée par les tests (`tests/fakes.synthetic_scan`), la mesure d'une image à 150 DPI est à 10 % près celle de la même page rendue à 300 DPI. Pages fabriquées comme celles du niveau extrême, mais avec moins de bruit du capteur : filtrées dès un écart-type de 11 à 12 (grain 2,7 à 3,3) ; à 8 ou 10 (grain 1,8 à 2,5), non filtrées, et le filtre n'y gagnerait que 0 à 0,34 point (A −0,34, D −0,23, N 0,00, une page chacun).

### Transparence recto-verso

Une boîte lue avec une assurance de moins de 0,80, de deux mots au moins, dont les mots connus des dictionnaires font moins de 25 % des lettres, est écartée (le texte du verso lu en miroir : « 29nnoz19q 29b 39vs »). Mise en page rejouée : transparence 8,80 → 1,87 % (C 3,46 → 0,73, M 28,00 → 4,73, N 2,07 → 1,13) ; aucune autre page du banc ne change. Avec 42 % de l'encre du verso (premier rendu du niveau) : 40,10 → 6,07 %. Restent les fragments d'un seul mot (« as1iima4 », « sose ») : un mot seul peut être un nom mal lu, il est gardé ; et une ligne du verso collée par PaddleOCR au bout d'une vraie ligne.

### Page tournée

Page dense tournée de 90° puis de 270° (ligne de commande, 4 fils, `nice -n 19`) : 61 s et 61 s en 1.1.0, 62 s et 62 s en 1.1.2 (rapport 1,02) ; la 1.1.1 la lisait deux fois. Une page lue tournée avec au moins 100 caractères et une assurance moyenne d'au moins 0,95 n'est plus relue droite ; les pages du banc que le classificateur tournait à tort (M moyen page 3, peu de texte) sont toujours relues.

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
