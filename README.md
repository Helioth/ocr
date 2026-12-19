# OCR

Petite application GTK pour Linux Mint : on choisit un PDF numérisé et un modèle LLM local, on lance, et le texte est écrit à côté du PDF, sous le même nom avec l'extension `.txt` (`Directive.pdf` → `Directive.txt` ; un fichier sans extension `.pdf` garde son nom entier : `Rapport v2.0` → `Rapport v2.0.txt`).

Elle remplace le script `ocr_script.sh` (OCR LOCAL V5), conservé pour référence dans [`reference/ocr_script_v5.sh`](reference/ocr_script_v5.sh). Sans correction LLM, le texte produit est identique, octet pour octet, à celui du script V5 (les tests vérifient en permanence que les algorithmes de mise en page et de nettoyage n'ont pas changé).

## Utilisation

Menu **Bureautique → OCR**, ou `/usr/bin/python3 ~/Applications/OCR/ocr_app.py [fichier.pdf]`.

- **Onglet Conversion** : choix du PDF, du modèle LLM (modèles installés localement dans Ollama, `gemma3:4b` par défaut, ou « Aucun » pour garder le texte de PaddleOCR tel quel ; les modèles « cloud » d'Ollama, qui enverraient le texte à un serveur distant, ne sont pas proposés), bouton *Lancer l'OCR*, bouton *Annuler* (immédiat, à toute étape), barre de progression, temps écoulé et fenêtre d'état. Chaque correction appliquée par le LLM y est listée. Si le fichier texte existe déjà, l'application demande avant de le remplacer.
- **Onglet Versions** : version installée, historique des versions ([CHANGELOG.md](CHANGELOG.md)) et bouton *Mettre à jour depuis GitHub*.

Le dernier modèle et le dernier dossier utilisés sont mémorisés dans `~/.config/ocr/settings.json`. Le journal technique du dernier traitement (sorties d'OCRmyPDF et de PaddleOCR) est dans `~/.cache/ocr/dernier-traitement.log`.

## Traitement

1. **OCRmyPDF** : rastérisation, redressement (`--deskew`) et nettoyage (`--clean-final`, unpaper). La reconnaissance de texte de Tesseract est désactivée (`--tesseract-timeout 0`) : le script V5 n'utilisait pas sa couche texte. Tesseract ne sert plus qu'à mesurer l'inclinaison des pages. Les images obtenues sont identiques au pixel près, en deux fois moins de temps.
2. **Rendu** de chaque page en PNG à 300 DPI (`pdftoppm`).
3. **PaddleOCR** (langue `fr`) : reconnaissance du texte, puis reconstruction des lignes et des paragraphes à partir des positions. C'est la source de vérité.
4. **Nettoyage** : suppression des lignes de classification en pied de page (`C2-Standard-C2-02`, `C1 Confidential C1 02`…) et d'un numéro de page isolé en haut ou en bas de page.
5. **Corrections LLM** (facultatives, via Ollama) : le modèle propose au plus 10 corrections par page, sous forme `{"find", "replace"}`, dans une réponse contrainte par un schéma JSON (température nulle, mode réflexion désactivé). Chaque proposition est comparée au texte mot à mot, et n'est appliquée que si elle répare des erreurs OCR manifestes :
   - elle est locale (100 caractères au plus, sans saut de ligne) ; le texte remplacé apparaît une seule fois dans la page et commence et finit sur des mots entiers ;
   - aucun nombre n'est ajouté, retiré ou modifié et aucun mot n'est ajouté ni supprimé. La ponctuation reste identique, apostrophes comprises, avec deux exceptions. Des caractères parasites comme `|` ou `~` peuvent disparaître. Un mot coupé en fin de ligne peut être recollé, à lettres identiques : en gardant le trait d'union si les dictionnaires connaissent le mot composé (« week- end » → « week-end »), sinon en le retirant si le mot recollé existe (« obli- gatoire » → « obligatoire »). Quand les deux orthographes existent (« porte-feuille » et « portefeuille »), c'est la forme à trait d'union qui est gardée ;
   - la casse d'une lettre conservée ne change pas : aucune majuscule n'est ajoutée et la première lettre d'un mot garde la sienne. Seule une majuscule parasite à l'intérieur d'un mot peut redevenir minuscule (« dIrective ») ;
   - chaque mot modifié est inconnu des dictionnaires français et anglais (`enchant-2`, dictionnaires hunspell `fr_CH`/`fr_FR` et `en_US`/`en_GB`) : « intclligence », « altérerles » ;
   - les mots qui le remplacent sont tous connus des dictionnaires et s'écrivent presque pareil : 2 lettres changées au plus (une de plus par tranche de 8 lettres), dont une seule ajoutée ou retirée (« rnarché » → « marché »). Des mots collés ou coupés (« altérerles » → « altérer les ») ne peuvent que changer des lettres, jamais en ajouter ni en retirer ;
   - un mot qui contient deux majuscules ou plus (sigle, nom de marque, titre en capitales : FINMA, SaaS) n'est jamais modifié. Un mot avec majuscule placé ailleurs qu'en début de phrase, de ligne ou d'élément de liste est pris pour un nom propre (« M. Piguet », « Mme Galland »). Comptent comme débuts : après « . ! ? » (sauf derrière une abréviation comme M., Mme, Dr, Prof.), après « : », une puce, un tiret, « a) », un guillemet ou un nombre (« niveau 1b Les »). Un nom introduit par un titre ou une initiale n'est jamais modifié. Cela vaut pour un titre abrégé (M., M.Piguet sans espace, MM., Mme, Mlle, Dr, Pr, Prof., Me) ou écrit en toutes lettres, avec ou sans majuscule (« selon madame Piguet »), et pour une initiale (« J. Piguet »). La protection s'étend au nom qui suit des prénoms (« Mme Anne Piguet »), une particule (« M. de Piguet ») ou un autre nom de la même liste (« MM. Galland et Piguet »). Revers de cette protection : les mots avec majuscule reliés à un nom titré par « et », une virgule ou une particule ne sont pas corrigés non plus (« M. Piguet et Lcs membres », « Mme Galland, Directrice de la Cornpliance »). Le texte de PaddleOCR y est conservé tel quel ; une fin de phrase ou un mot ordinaire en minuscules lève ce gel. Ailleurs, un nom présumé n'est corrigé que vers un mot grammatical français, une seule lettre étant remplacée (« Lcs » → « Les », « Chaquc » → « Chaque »), ou si la correction figure déjà ailleurs dans la page alors que le mot fautif n'y apparaît qu'une fois (« Cornité » → « Comité ») ;
   - l'espacement autour de la correction ne change pas. Entre les mots inchangés, il ne change que par l'ajout d'une espace là où l'OCR l'omet souvent : entre un nombre et un mot (« 1.1Fondamentaux »), après un signe de ponctuation suivi d'un mot (« art.12 ») ou devant une parenthèse (« tiers(parking) »). Cet ajout n'est jamais fait dans un identifiant (« ISO27001 », « IPv6 », « B2B ») ni devant un suffixe d'écriture inclusive (« collaborateur(s) »).

   Un mot connu des dictionnaires n'est donc jamais modifié, même en partie. Seule exception : il peut être recollé à l'autre moitié d'un mot coupé en fin de ligne. La ponctuation n'est jamais modifiée non plus. Risque résiduel : un mot inconnu des dictionnaires qui commence une phrase, une ligne ou un élément de liste peut être remplacé par un mot connu d'orthographe proche. Cela vaut aussi pour un nom propre placé à cet endroit, c'est-à-dire en début de phrase ou après « : », un tiret, un guillemet ou un nombre (« Auteur : Galland » pourrait devenir « Auteur : Galant »), et pour un nom écrit tout en minuscules. Enfin, un nom sans titre, y compris après un prénom (« Jean Piguet »), peut être corrigé en un mot qui figure déjà ailleurs dans la page (« Piquet ») si le nom n'y apparaît qu'une fois. À l'inverse, l'erreur OCR d'un mot avec majuscule en milieu de phrase n'est corrigée que dans les deux cas ci-dessus : par exemple « Exercicc » reste tel quel si « Exercice » n'apparaît nulle part ailleurs dans la page. Les propositions écartées et le motif de chaque refus sont écrits dans le journal technique.

   Si `enchant-2` ou le dictionnaire français manque, la fenêtre d'état le signale. Seules les règles sans dictionnaire s'appliquent alors (un mot correct peut être remplacé ; les changements limités à la casse, à la ponctuation ou aux espaces restent refusés).
6. **Assemblage** : pages séparées par deux lignes vides, écriture atomique du `.txt` (un traitement interrompu ne laisse pas de fichier partiel).

Les fichiers intermédiaires (y compris les fichiers temporaires d'OCRmyPDF) sont créés dans `~/.cache/ocr/work/`. Ils sont supprimés après un succès ou une annulation, même si le traitement a dû être tué. Après un échec, ils sont conservés pour diagnostic (le chemin est indiqué), puis supprimés automatiquement au bout de 7 jours.

Une page sans texte est signalée et ignorée. Si Ollama ou le modèle échoue (erreur, mémoire insuffisante, réponse tronquée), le document est quand même produit : cette page et les suivantes gardent le texte de PaddleOCR, avec un avertissement.

### En ligne de commande

```bash
~/paddleocr/.venv/bin/python ~/Applications/OCR/ocr_pipeline.py document.pdf --model gemma3:4b
~/paddleocr/.venv/bin/python ~/Applications/OCR/ocr_pipeline.py document.pdf --no-llm --overwrite
```

La progression est écrite sur la sortie standard, en JSON (une ligne par événement). Les sorties des outils vont sur la sortie d'erreur.

## Installation

Prérequis :

```bash
sudo apt install python3-gi gir1.2-gtk-3.0 ocrmypdf unpaper poppler-utils git \
                 enchant-2 hunspell-fr hunspell-en-us
```

- **PaddleOCR** 3.x dans un environnement virtuel, par défaut `~/paddleocr/.venv` (sinon, indiquer le chemin de son Python dans la variable `OCR_PADDLE_PYTHON` ou dans la clé `paddle_python` de `~/.config/ocr/settings.json`) :

  ```bash
  python3 -m venv ~/paddleocr/.venv
  ~/paddleocr/.venv/bin/pip install paddlepaddle paddleocr
  ```

- **Ollama** avec au moins un modèle (`ollama pull gemma3:4b`) pour les corrections. Sans Ollama, seule l'option « Aucun » est proposée.

Installation de l'application, depuis le dépôt privé :

```bash
git clone https://github.com/Helioth/ocr.git ~/Applications/OCR
bash ~/Applications/OCR/install.sh
```

`install.sh` vérifie les prérequis et crée le lanceur `~/.local/share/applications/ocr.desktop` (menu Bureautique). Il ne modifie rien d'autre.

## Mise à jour

Le bouton *Mettre à jour depuis GitHub* récupère le dépôt (`git fetch`), affiche la nouvelle version et la liste des changements, puis, après confirmation, avance la copie locale (`git merge --ff-only`) et relance `install.sh`. Un redémarrage de l'application est ensuite proposé. La mise à jour est refusée, sans rien modifier, si des fichiers suivis ont été modifiés localement ou si la copie locale contient des commits absents de GitHub.

## Tests

```bash
./run_tests.sh
```

Les tests utilisent le Python système et n'ont besoin ni de PaddleOCR ni d'Ollama : des outils, un PaddleOCR et un serveur Ollama factices simulent le traitement. L'interface est testée sous un affichage virtuel (Xvfb). Ils couvrent :

- le traitement du texte et la parité avec le script V5 ;
- le pipeline complet : progression, annulation, erreurs, écrasement, pages blanches, échecs d'Ollama ;
- le client Ollama ;
- la mise à jour Git (dépôts locaux temporaires) ;
- l'interface : choix du modèle, lancement, annulation, erreurs, confirmation, mise à jour.

## Fichiers

| Fichier | Rôle |
| --- | --- |
| `ocr_app.py` | Interface GTK3 (Python système) |
| `ocr_pipeline.py` | Traitement, lancé avec le Python de PaddleOCR |
| `ocr_core.py` | Mise en page, nettoyage, validation des corrections (bibliothèque standard seulement) |
| `ocr_ollama.py` | Client HTTP Ollama |
| `ocr_update.py` | Mise à jour depuis GitHub |
| `ocr_version.py` | Numéro de version |
| `install.sh` | Lanceur du menu Mint |
| `reference/ocr_script_v5.sh` | Script d'origine, pour référence |
