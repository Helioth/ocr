# OCR

Petite application GTK pour Linux Mint : on dépose des PDF numérisés (ou des images) dans la fenêtre, on lance, et le texte de chacun est écrit à côté du document, sous le même nom avec l'extension `.txt` (`Directive.pdf` → `Directive.txt` ; un fichier sans extension de document garde son nom entier : `Rapport v2.0` → `Rapport v2.0.txt`), ou en Markdown (`.md`).

Elle remplace le script `ocr_script.sh` (OCR LOCAL V5), conservé pour référence dans [`reference/ocr_script_v5.sh`](reference/ocr_script_v5.sh). Jusqu'à la version 1.0.6, le texte produit était identique, octet pour octet, à celui du script V5. **Depuis la 1.1.0, ce n'est plus le cas, volontairement** : un audit a montré, mesures à l'appui, que c'est la reconstruction de la mise en page héritée du V5 qui perdait la qualité (colonnes entrelacées, pages inclinées lues dans le désordre, pieds de page restants : 9,5 % de caractères faux même sur une page propre). Elle a été réécrite et se juge désormais sur un banc de mesure (`bench/`), plus sur la parité avec le V5.

## Utilisation

Menu **Bureautique → OCR**, « Ouvrir avec → OCR » sur un PDF ou une image dans le gestionnaire de fichiers, ou `/usr/bin/python3 ~/Applications/OCR/ocr_app.py [fichiers…]`.

- **Onglet Conversion**
  - **Documents** : *Ajouter…* (sélection multiple), ou glisser des fichiers ou un dossier sur la fenêtre ; *Retirer*, *Vider la liste*. Chaque document affiche son état (en attente, en cours avec l'étape, terminé, échec, annulé) ; le survol montre le fichier produit. Les documents sont convertis l'un après l'autre ; relancer ne refait que ceux qui ne sont pas encore terminés.
  - **Dossier de sortie** : à côté de chaque document (par défaut) ou dans un dossier choisi. Si le dossier d'un document n'est pas modifiable (clé en lecture seule, dossier partagé), l'application propose d'en choisir un autre.
  - **Format** : texte (`.txt`) ou Markdown (`.md`, titres `#`, listes, tableaux) ; case *Marquer le début de chaque page* (ligne `=== Page 2/5 ===`).
  - Case *Utiliser le texte intégré aux PDF numériques* : un PDF créé par un logiciel contient déjà son texte exact, repris tel quel (sauf s'il vient d'un OCR précédent).
  - **Correction LLM** : « Aucun » (conseillé, par défaut) ou un modèle installé dans Ollama. Le menu signale le modèle recommandé (`gemma3:4b`) et les modèles peu adaptés (programmation, images, très petits) ; les modèles « cloud », qui enverraient le texte à un serveur distant, ne sont pas proposés.
  - *Lancer l'OCR*, *Annuler* (immédiat, à toute étape), *Ouvrir le texte*, *Ouvrir le dossier* ; barre de progression, temps écoulé et journal. Un fichier texte existant n'est remplacé qu'après confirmation. Un PDF protégé par un mot de passe d'ouverture le demande (il n'est ni affiché, ni écrit dans les journaux). Une notification de bureau signale la fin si la fenêtre n'est pas au premier plan.
  - Les boutons et les boîtes de dialogue sont en français quelle que soit la langue du système ; chaque commande a un raccourci clavier (Alt + lettre soulignée).
  - Durée : environ 45 s par page numérisée, plus une vingtaine de secondes de chargement du moteur pour chaque document (mesure du banc : 54 s par page en moyenne pour des documents de deux pages, 4 fils de calcul, machine occupée par d'autres travaux). Une page de PDF numérique se lit en moins d'une seconde.
- **Onglet Versions** : version installée, nouveautés de chaque version ([CHANGELOG.md](CHANGELOG.md)) et bouton *Mettre à jour depuis GitHub*.

Les choix (modèle, format, dossier de sortie, options) sont mémorisés dans `~/.config/ocr/settings.json`. Le journal technique du dernier traitement est dans `~/.cache/ocr/dernier-traitement.log`.

### Faut-il la correction LLM ?

Rarement. Sur le banc de mesure, le texte de PaddleOCR mis en page a 0,01 % de caractères faux sur une page propre, 0,08 % sur une page moyenne et 0,78 % sur une page très abîmée. La correction ne peut viser que les mots inconnus des dictionnaires ; même parfaite, elle ne ramènerait la page très abîmée qu'à 0,67 %, et n'apporterait rien aux autres. Or ces mots inconnus sont surtout des noms propres, si bien que le modèle est appelé sur presque chaque page, pour un coût de l'ordre d'une minute par page avec `gemma3:4b` sur un processeur ordinaire (mesure de la version 1.0.6, qui envoyait toute la page). Elle peut servir sur des scans très mauvais.

## Traitement

1. **Lecture** : nombre de pages (`pdfinfo`) ; texte déjà présent dans le PDF (`pdffonts`, `pdftotext`) ; rendu des autres pages à 300 DPI (`pdftoppm`, en image non compressée : 25 fois plus rapide à écrire qu'un PNG, mêmes pixels ; chaque image est effacée dès la page lue). Une image est traitée comme une page.
2. **PaddleOCR** (PP-OCRv6, langue `fr`), réglages choisis sur le banc :
   - classification de l'orientation de la page : une page à l'envers ou de côté est remise droite (page à l'envers : 94 % de caractères faux → 1,2 %) ;
   - détection du texte sur l'image réduite à 1 920 pixels de côté : mêmes lignes trouvées, détection trois fois plus rapide ; la reconnaissance de chaque ligne se fait sur l'image à pleine résolution ;
   - pas de redressement UVDoc ni d'orientation par ligne (les deux dégradent le texte) ;
   - plus de prétraitement OCRmyPDF : aucun gain mesuré, une rastérisation de plus, et son redressement échouait sur la plupart des pages très inclinées.
3. **Mise en page** (`ocr_layout.py`) :
   - inclinaison mesurée sur les polygones des lignes détectées (médiane pondérée des lignes longues) et compensée par le calcul ;
   - bruit écarté : boîtes de confiance très faible, signes minuscules isolés, caractères impossibles dans un texte français (idéogrammes lus dans des taches) ;
   - en-têtes et pieds de page retirés : numéros de page (« 3 », « - 3 - », « Page 3 sur 12 », « 3/12 »…), références de classification (« C2-Standard-C2-02 »), et toute ligne répétée dans la même bande d'en-tête ou de pied sur au moins la moitié des pages ;
   - colonnes et blocs par découpage XY récursif (deux colonnes côte à côte sont lues l'une après l'autre) ;
   - lignes, paragraphes (interligne, alinéas, ligne terminée volontairement), éléments de liste (•, -, 1., a), 1)…), blocs décalés (adresse, date à droite), tableaux (cellules séparées par de grands blancs → tabulations) et titres (Markdown) ;
   - mots coupés en fin de ligne recollés d'après les dictionnaires : « collabo- rateurs » → « collaborateurs », « porte- parole » → « porte-parole », « Jean- Pierre » → « Jean-Pierre » ; sans dictionnaire, le trait d'union est retiré ;
   - espaces multiples réduites ; dans un document qui met une espace avant « ; : ! ? % » (typographie française), les espaces perdues par l'OCR sont rétablies.
   - accents mal lus corrigés par les dictionnaires seuls, sans LLM : un mot inconnu qui, à un accent près, correspond à un seul mot connu est remplacé (« survéillance » → « surveillance », « lièu » → « lieu », « Auçune » → « Aucune ») ; rien n'est fait si deux mots sont possibles (« dü » : « du » ou « dû »), et un mot à majuscule ne devient jamais un autre nom (« Zürich » reste) ; le texte exact d'un PDF numérique n'est pas touché. Sur le banc : 8 mots corrigés sur les pages très abîmées (0,85 → 0,78 % de caractères faux), aucun ailleurs, et 88 corrections justes sur 88 avec les autres réglages de PaddleOCR mesurés. Chaque correction est notée dans le journal.
4. **Correction LLM** (facultative, via Ollama ; « Aucun » par défaut, voir « Faut-il la correction LLM ? ») : seuls les mots inconnus des dictionnaires (hors sigles et noms introduits par un titre) sont soumis au modèle, avec quelques dizaines de caractères de contexte ; une page sans mot suspect n'est pas envoyée. Le modèle propose au plus 10 corrections par page, sous forme `{"find", "replace"}`, dans une réponse contrainte par un schéma JSON (température nulle, mode réflexion désactivé). Chaque proposition est comparée au texte mot à mot, et n'est appliquée que si elle répare des erreurs OCR manifestes :
   - elle est locale (100 caractères au plus, sans saut de ligne) ; le texte remplacé apparaît une seule fois dans la page et commence et finit sur des mots entiers ;
   - aucun nombre n'est ajouté, retiré ou modifié et aucun mot n'est ajouté ni supprimé. La ponctuation reste identique, apostrophes comprises, avec deux exceptions. Des caractères parasites comme `|` ou `~` peuvent disparaître. Un mot coupé en fin de ligne peut être recollé, à lettres identiques : en gardant le trait d'union si les dictionnaires connaissent le mot composé (« week- end » → « week-end »), sinon en le retirant si le mot recollé existe (« obli- gatoire » → « obligatoire »). Quand les deux orthographes existent (« porte-feuille » et « portefeuille »), c'est la forme à trait d'union qui est gardée ;
   - la casse d'une lettre conservée ne change pas : aucune majuscule n'est ajoutée et la première lettre d'un mot garde la sienne. Seule une majuscule parasite à l'intérieur d'un mot peut redevenir minuscule (« dIrective ») ;
   - chaque mot modifié est inconnu des dictionnaires français et anglais (`enchant-2`, dictionnaires hunspell `fr_CH`/`fr_FR` et `en_US`/`en_GB`) : « intclligence », « altérerles » ;
   - les mots qui le remplacent sont tous connus des dictionnaires et s'écrivent presque pareil : 2 lettres changées au plus (une de plus par tranche de 8 lettres), dont une seule ajoutée ou retirée (« rnarché » → « marché »). Des mots collés ou coupés (« altérerles » → « altérer les ») ne peuvent que changer des lettres, jamais en ajouter ni en retirer ;
   - un mot qui contient deux majuscules ou plus (sigle, nom de marque, titre en capitales : FINMA, SaaS) n'est jamais modifié. Un mot avec majuscule placé ailleurs qu'en début de phrase, de ligne ou d'élément de liste est pris pour un nom propre (« M. Piguet », « Mme Galland »). Comptent comme débuts : après « . ! ? » (sauf derrière une abréviation comme M., Mme, Dr, Prof.), après « : », une puce, un tiret, « a) », un guillemet ou un nombre (« niveau 1b Les »). Un nom introduit par un titre ou une initiale n'est jamais modifié. Cela vaut pour un titre abrégé (M., M.Piguet sans espace, MM., Mme, Mlle, Dr, Pr, Prof., Me) ou écrit en toutes lettres, avec ou sans majuscule (« selon madame Piguet »), et pour une initiale (« J. Piguet »). La protection s'étend au nom qui suit des prénoms (« Mme Anne Piguet »), une particule (« M. de Piguet ») ou un autre nom de la même liste (« MM. Galland et Piguet »). Revers de cette protection : les mots avec majuscule reliés à un nom titré par « et », une virgule ou une particule ne sont pas corrigés non plus (« M. Piguet et Lcs membres », « Mme Galland, Directrice de la Cornpliance »). Le texte de PaddleOCR y est conservé tel quel ; une fin de phrase ou un mot ordinaire en minuscules lève ce gel. Ailleurs, un nom présumé n'est corrigé que vers un mot grammatical français, une seule lettre étant remplacée (« Lcs » → « Les », « Chaquc » → « Chaque »), ou si la correction figure déjà ailleurs dans la page alors que le mot fautif n'y apparaît qu'une fois (« Cornité » → « Comité ») ;
   - l'espacement autour de la correction ne change pas. Entre les mots inchangés, il ne change que par l'ajout d'une espace là où l'OCR l'omet souvent : entre un nombre et un mot (« 1.1Fondamentaux »), après un signe de ponctuation suivi d'un mot (« art.12 ») ou devant une parenthèse (« tiers(parking) »). Cet ajout n'est jamais fait dans un identifiant (« ISO27001 », « IPv6 », « B2B ») ni devant un suffixe d'écriture inclusive (« collaborateur(s) »).

   Un mot connu des dictionnaires n'est donc jamais modifié, même en partie. Seule exception : il peut être recollé à l'autre moitié d'un mot coupé en fin de ligne. La ponctuation n'est jamais modifiée non plus. Risque résiduel : un mot inconnu des dictionnaires qui commence une phrase, une ligne ou un élément de liste peut être remplacé par un mot connu d'orthographe proche. Cela vaut aussi pour un nom propre placé à cet endroit, c'est-à-dire en début de phrase ou après « : », un tiret, un guillemet ou un nombre (« Auteur : Galland » pourrait devenir « Auteur : Galant »), et pour un nom écrit tout en minuscules. Enfin, un nom sans titre, y compris après un prénom (« Jean Piguet »), peut être corrigé en un mot qui figure déjà ailleurs dans la page (« Piquet ») si le nom n'y apparaît qu'une fois. À l'inverse, l'erreur OCR d'un mot avec majuscule en milieu de phrase n'est corrigée que dans les deux cas ci-dessus : par exemple « Exercicc » reste tel quel si « Exercice » n'apparaît nulle part ailleurs dans la page. Les propositions écartées et le motif de chaque refus sont écrits dans le journal technique.

   Si `enchant-2` ou le dictionnaire français manque, le journal le signale et l'étape est sautée : sans dictionnaire, les mots à soumettre ne peuvent pas être choisis.
5. **Assemblage** : une ligne `=== Page n/m ===` avant chaque page d'un document de plusieurs pages (ou un saut de page, ou rien : `--page-marker`), dernières lignes de pied de page de classification retirées (règles du V5), écriture atomique du fichier (un traitement interrompu ne laisse pas de fichier partiel).

Les fichiers intermédiaires sont créés dans `~/.cache/ocr/work/`. Ils sont supprimés après un succès ou une annulation, même si le traitement a dû être tué. Après un échec, ils sont conservés pour diagnostic (le chemin est indiqué), puis supprimés automatiquement au bout de 7 jours.

Une page sans texte est signalée, de même qu'une page de lecture douteuse (confiance moyenne faible). Si Ollama ou le modèle échoue (erreur, mémoire insuffisante, réponse tronquée), le document est quand même produit : cette page et les suivantes gardent le texte de PaddleOCR, avec un avertissement.

### En ligne de commande

```bash
~/paddleocr/.venv/bin/python ~/Applications/OCR/ocr_pipeline.py scan1.pdf scan2.jpg
~/paddleocr/.venv/bin/python ~/Applications/OCR/ocr_pipeline.py *.pdf --output-dir textes --markdown
~/paddleocr/.venv/bin/python ~/Applications/OCR/ocr_pipeline.py relevé.pdf --password '…' --overwrite
~/paddleocr/.venv/bin/python ~/Applications/OCR/ocr_pipeline.py document.pdf --model gemma3:4b
```

Dans un terminal, la progression s'affiche en clair (`--human`) ; sinon, ou avec `--json`, une ligne JSON par événement (c'est ainsi que l'interface la lit). Principales options : `--output` (un seul fichier), `--output-dir`, `--overwrite`, `--markdown`, `--page-marker line|formfeed|none`, `--text-layer auto|use|ignore`, `--password` (ou variable `OCR_PDF_PASSWORD` ; seulement pour les PDF qui ne s'ouvrent pas sans), `--model` / `--no-llm` (défaut), `--threads`. Code de sortie : 0 succès, 1 au moins un échec, 2 arguments invalides, 130 annulation. Le journal technique va dans `~/.cache/ocr/ligne-de-commande.log`.

## Installation

Prérequis :

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 poppler-utils git \
                 enchant-2 hunspell-fr hunspell-en-us
```

- **PaddleOCR** 3.x dans un environnement virtuel, par défaut `~/paddleocr/.venv` (sinon, indiquer le chemin de son Python dans la variable `OCR_PADDLE_PYTHON` ou dans la clé `paddle_python` de `~/.config/ocr/settings.json`) :

  ```bash
  python3 -m venv ~/paddleocr/.venv
  ~/paddleocr/.venv/bin/pip install paddlepaddle paddleocr
  ```

- **Ollama** (facultatif) avec au moins un modèle (`ollama pull gemma3:4b`) pour la correction LLM.
- Les dictionnaires (`enchant-2`, `hunspell-fr`, `hunspell-en-us`) servent à recoller les mots coupés en fin de ligne et à cibler la correction LLM.

Installation de l'application, depuis le dépôt privé :

```bash
git clone https://github.com/Helioth/ocr.git ~/Applications/OCR
bash ~/Applications/OCR/install.sh
```

`install.sh` vérifie les prérequis (et signale ceux qui manquent) et crée le lanceur `~/.local/share/applications/ocr.desktop` (menu Bureautique, « Ouvrir avec » pour les PDF et les images). Il ne modifie rien d'autre.

## Mise à jour

Le bouton *Mettre à jour depuis GitHub* récupère le dépôt (`git fetch`), affiche la nouvelle version et la liste des changements, puis, après confirmation, avance la copie locale (`git merge --ff-only`) et relance `install.sh`. Un redémarrage de l'application est ensuite proposé. La mise à jour est refusée, sans rien modifier, si des fichiers suivis ont été modifiés localement ou si la copie locale contient des commits absents de GitHub.

## Tests

```bash
./run_tests.sh
OCR_TESTS_PADDLE=1 ./run_tests.sh   # avec, en plus, le vrai PaddleOCR (quelques minutes)
```

Les tests utilisent le Python système et n'ont besoin ni de PaddleOCR ni d'Ollama : des outils, un PaddleOCR et un serveur Ollama factices simulent le traitement. L'interface est testée sous un affichage virtuel (Xvfb). Ils couvrent :

- **la qualité du texte** (`test_quality.py`) : la mise en page est rejouée sur les résultats réels de PaddleOCR de dix pages du banc, gelés dans `tests/data/quality` (pages très abîmées, inclinées, à deux colonnes, avec tableaux, listes, en-têtes et pieds, une page de côté), et le texte est comparé à la vérité terrain : caractères faux, ordre de lecture, sauts de ligne, pieds de page restants, mots coupés. Avec `OCR_TESTS_PADDLE=1`, une page abîmée, droite puis à l'envers, passe aussi dans le vrai moteur ;
- la mise en page sur des boîtes synthétiques (`test_layout.py`) : inclinaison, colonnes, tableaux, listes, titres, adresses, en-têtes et pieds, bruit, mots coupés, espaces ;
- les corrections du texte (`test_core.py`, `test_real_cases.py`) : accents mal lus, contrôle mot à mot des propositions du LLM ;
- le nettoyage des pieds de page résiduels, toujours identique au script V5 (`test_v5_parity.py`) ;
- le pipeline complet : progression, annulation, erreurs, écrasement, pages blanches, plusieurs fichiers, images, PDF numériques et protégés, sortie lisible, échecs d'Ollama ;
- le client Ollama et le classement des modèles ;
- la mise à jour Git (dépôts locaux temporaires) et `install.sh` (dossier personnel temporaire) ;
- l'interface : file de documents, glisser-déposer, dossier non modifiable, options, mot de passe, notification, raccourcis clavier, libellés français, modèles, annulation, erreurs, mise à jour.

## Banc de mesure

`bench/` contient le générateur du corpus synthétique (documents inventés, dégradés comme par un scanner), les métriques et les scripts qui lancent l'outil et le notent. Mode d'emploi, résultats et justification de chaque réglage : [bench/README.md](bench/README.md).

## Fichiers

| Fichier | Rôle |
| --- | --- |
| `ocr_app.py` | Interface GTK3 (Python système) |
| `ocr_pipeline.py` | Traitement, lancé avec le Python de PaddleOCR |
| `ocr_layout.py` | Mise en page (bibliothèque standard seulement) |
| `ocr_core.py` | Assemblage, nettoyage, validation des corrections LLM (bibliothèque standard seulement) |
| `ocr_ollama.py` | Client HTTP Ollama |
| `ocr_update.py` | Mise à jour depuis GitHub |
| `ocr_version.py` | Numéro de version |
| `install.sh` | Lanceur du menu Mint |
| `bench/` | Banc de mesure de la qualité |
| `reference/ocr_script_v5.sh` | Script d'origine, pour référence |
