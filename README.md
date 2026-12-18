# OCR

Petite application GTK pour Linux Mint : on choisit un PDF numérisé et un modèle LLM local, on lance, et le texte est écrit à côté du PDF, sous le même nom avec l'extension `.txt` (`Directive.pdf` → `Directive.txt`).

Elle remplace le script `ocr_script.sh` (OCR LOCAL V5), conservé pour référence dans [`reference/ocr_script_v5.sh`](reference/ocr_script_v5.sh). Sans correction LLM, le texte produit est identique, octet pour octet, à celui du script V5 (les tests vérifient en permanence que les algorithmes de mise en page et de nettoyage n'ont pas changé).

## Utilisation

Menu **Bureautique → OCR**, ou `/usr/bin/python3 ~/Applications/OCR/ocr_app.py [fichier.pdf]`.

- **Onglet Conversion** : choix du PDF, du modèle LLM (liste des modèles installés dans Ollama, `gemma3:4b` par défaut, ou « Aucun » pour garder le texte de PaddleOCR tel quel), bouton *Lancer l'OCR*, bouton *Annuler*, barre de progression, temps écoulé et fenêtre d'état. Chaque correction appliquée par le LLM y est listée. Si le fichier texte existe déjà, l'application demande avant de le remplacer.
- **Onglet Versions** : version installée, historique des versions ([CHANGELOG.md](CHANGELOG.md)) et bouton *Mettre à jour depuis GitHub*.

Le dernier modèle et le dernier dossier utilisés sont mémorisés dans `~/.config/ocr/settings.json`. Le journal technique du dernier traitement (sorties d'OCRmyPDF et de PaddleOCR) est dans `~/.cache/ocr/dernier-traitement.log`.

## Traitement

1. **OCRmyPDF** : rastérisation, redressement (`--deskew`) et nettoyage (`--clean-final`, unpaper). Tesseract n'est pas lancé (`--tesseract-timeout 0`) : sa couche texte n'était pas utilisée par le script V5. Les images obtenues sont identiques au pixel près, en deux fois moins de temps.
2. **Rendu** de chaque page en PNG à 300 DPI (`pdftoppm`).
3. **PaddleOCR** (langue `fr`) : reconnaissance du texte, puis reconstruction des lignes et des paragraphes à partir des positions. C'est la source de vérité.
4. **Nettoyage** : suppression des lignes de classification en pied de page (`C2-Standard-C2-02`, `C1 Confidential C1 02`…) et d'un numéro de page isolé en haut ou en bas de page.
5. **Corrections LLM** (facultatives, via Ollama) : le modèle propose au plus 10 corrections par page, sous forme `{"find", "replace"}`, dans une réponse contrainte par un schéma JSON (température nulle, mode réflexion désactivé). Une proposition n'est appliquée que si elle répare une erreur OCR manifeste :
   - elle est locale (100 caractères au plus, sans saut de ligne) et le texte remplacé apparaît une seule fois dans la page ;
   - aucun nombre n'est ajouté, retiré ou modifié ;
   - elle ne se limite pas à la ponctuation, à la casse ou à la typographie ;
   - le texte remplacé contient un mot inconnu des dictionnaires français et anglais (`enchant-2`, dictionnaires hunspell `fr_CH`/`fr_FR` et `en_US`/`en_GB`). Seule exception : une simple insertion d'espace entre deux mots collés.

   Un mot correct n'est donc jamais remplacé par un autre. Les propositions écartées et le motif de chaque refus sont écrits dans le journal technique.
6. **Assemblage** : pages séparées par deux lignes vides, écriture atomique du `.txt` (un traitement interrompu ne laisse pas de fichier partiel).

Les fichiers intermédiaires sont créés dans `~/.cache/ocr/work/`. Ils sont supprimés après un succès ou une annulation. Après un échec, ils sont conservés pour diagnostic (le chemin est indiqué), puis supprimés automatiquement au bout de 7 jours.

Une page sans texte est signalée et ignorée. Si Ollama ou le modèle échoue, le document est quand même produit : les pages concernées gardent le texte de PaddleOCR, avec un avertissement.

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
