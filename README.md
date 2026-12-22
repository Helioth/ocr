# OCR

Petite application GTK pour Linux Mint : on dépose des PDF numérisés (ou des images) dans la fenêtre, on lance, et le texte de chacun est écrit à côté du document, sous le même nom avec l'extension `.txt` (`Directive.pdf` → `Directive.txt` ; un fichier sans extension de document garde son nom entier : `Rapport v2.0` → `Rapport v2.0.txt`), ou en Markdown (`.md`).

Elle remplace le script `ocr_script.sh` (OCR LOCAL V5), conservé pour référence dans [`reference/ocr_script_v5.sh`](reference/ocr_script_v5.sh). Jusqu'à la version 1.0.6, le texte produit était identique, octet pour octet, à celui du script V5. **Depuis la 1.1.0, ce n'est plus le cas, volontairement** : un audit a montré, mesures à l'appui, que c'est la reconstruction de la mise en page héritée du V5 qui perdait la qualité (colonnes entrelacées, pages inclinées lues dans le désordre, pieds de page restants : 9,5 % de caractères faux même sur une page propre). Elle a été réécrite et se juge désormais sur un banc de mesure (`bench/`), plus sur la parité avec le V5.

## Utilisation

Menu **Bureautique → OCR**, « Ouvrir avec → OCR » sur un PDF ou une image dans le gestionnaire de fichiers, ou `/usr/bin/python3 ~/Applications/OCR/ocr_app.py [fichiers…]`.

- **Onglet Conversion**
  - **Documents** : *Ajouter…* (sélection multiple), ou glisser des fichiers ou un dossier sur la fenêtre ; *Retirer*, *Vider la liste*. Chaque document affiche son état (en attente, en cours avec l'étape, terminé, échec, annulé) ; le survol montre le fichier produit. Les documents sont convertis l'un après l'autre ; relancer ne refait que ceux qui ne sont pas encore terminés.
  - **Dossier de sortie** : à côté de chaque document (par défaut) ou dans un dossier choisi. Si le dossier d'un document n'est pas modifiable (clé en lecture seule, dossier partagé), l'application propose d'en choisir un autre.
  - **Format** : texte (`.txt`) ou Markdown (`.md`, titres `#`, listes, tableaux) ; case *Marquer le début de chaque page* (ligne `=== Page 2/5 ===`).
  - Case *Utiliser le texte intégré aux PDF numériques* : une page créée par un logiciel contient déjà son texte exact, repris tel quel, sans OCR, même si elle n'a que quelques mots. La décision se prend page par page : une page numérisée (une image couvre au moins 80 % de la page) est toujours relue par l'OCR, même si elle contient aussi du texte. Son texte intégré n'est repris tel quel que s'il concorde à 99,5 % au moins avec la lecture de l'OCR (page numérique posée sur une image de fond, comme un papier à en-tête) ; sinon (tampon ajouté, OCR approximatif d'un copieur), la lecture de l'OCR est gardée et le journal donne la concordance. Un texte qui vient d'un OCR précédent est ignoré.
  - **Correction LLM** : « Aucun » (conseillé, par défaut) ou un modèle installé dans Ollama. Le menu signale le modèle recommandé (`gemma3:4b`) et les modèles peu adaptés (programmation, images, très petits) ; les modèles « cloud », qui enverraient le texte à un serveur distant, ne sont pas proposés.
  - *Lancer l'OCR*, *Annuler* (immédiat, à toute étape), *Ouvrir le texte*, *Ouvrir le dossier* ; barre de progression, temps écoulé et journal. Un fichier texte existant n'est remplacé qu'après confirmation. Un PDF protégé par un mot de passe d'ouverture le demande (il n'est ni affiché, ni écrit dans les journaux). Une notification de bureau signale la fin si la fenêtre n'est pas au premier plan.
  - Les boutons et les boîtes de dialogue sont en français quelle que soit la langue du système ; chaque commande a un raccourci clavier (Alt + lettre soulignée).
  - Durée : environ 45 s par page numérisée (sur une machine sans carte graphique, 4 fils de calcul), plus une vingtaine de secondes de chargement du moteur une seule fois par série de documents : PaddleOCR reste chargé d'un document à l'autre. Une page de PDF numérique se lit en moins d'une seconde, sans charger PaddleOCR. Mesures détaillées dans [bench/README.md](bench/README.md).
  - Le journal indique, page par page, ce qui a été fait : image très bruitée nettoyée par un filtre médian, page redressée, inclinaison compensée, taches écartées, lignes illisibles écartées (verso vu par transparence), points parasites retirés, nombres et mots corrigés, et le texte retiré comme en-tête, pied ou numéro de page (« Texte retiré : « Page 1 sur 3 » (pages 1-3) ; … » : une ligne répétée n'est montrée qu'une fois, avec ses pages ; au-delà de cinq lignes différentes, le reste est compté, et la liste complète est dans le résultat JSON). Il dit aussi quand un numéro de liste perdu a été retrouvé par une seconde lecture, et signale une liste numérotée dont un numéro manque encore (« 1. 2. 4. »).
- **Onglet Versions** : version installée, nouveautés de chaque version ([CHANGELOG.md](CHANGELOG.md)) et bouton *Mettre à jour depuis GitHub*.

Les choix (modèle, format, dossier de sortie, options) sont mémorisés dans `~/.config/ocr/settings.json`. Le journal technique du dernier traitement est dans `~/.cache/ocr/dernier-traitement.log`. Si le traitement s'arrête de façon inattendue, le journal de la fenêtre dit pourquoi en clair (par exemple « arrêté de force par le système, souvent faute de mémoire ») avec les dernières lignes d'erreur, et renvoie au journal technique, qui garde tout.

### Faut-il la correction LLM ?

Rarement. Sur le banc de mesure (version 1.1.1, sept documents), le texte de PaddleOCR mis en page a 0,00 à 0,04 % de caractères faux sur une page propre, 0,08 à 0,11 % sur une page moyenne et 0,51 à 0,71 % sur une page très abîmée. La correction ne peut viser que les mots inconnus des dictionnaires, qui sont surtout des noms propres : le modèle est appelé sur presque chaque page. Mesure de la 1.1.1 avec `gemma3:4b` sur un processeur ordinaire (documents A à D) : page très abîmée 0,71 → 0,67 % (4 corrections utiles, 1 neutre, aucune nuisible), page moyenne inchangée (0,08 %, aucune proposition retenue), pour 20 à 35 s par page envoyée. Elle peut servir sur des scans très mauvais.

## Traitement

1. **Lecture** : nombre et taille des pages (`pdfinfo`) ; texte déjà présent dans le PDF (`pdffonts`, `pdftotext`) et part de chaque page couverte par une image (`pdfimages -list`) : une page couverte à 80 % ou plus est une page numérisée, relue par l'OCR même si elle contient du texte ; ce texte n'est repris que s'il concorde à 99,5 % au moins avec la lecture (comparaison des caractères hors espaces, après la mise en page), ou avec l'option `--text-layer use` ; rendu des autres pages à 300 DPI (`pdftoppm`, en image non compressée : 25 fois plus rapide à écrire qu'un PNG, mêmes pixels ; chaque image est effacée dès la page lue). Une image est traitée comme une page ; une image en 16 bits par point (TIFF de scanner) est ramenée à 8 bits par une mise à l'échelle, sans écrêtage.
2. **PaddleOCR** (PP-OCRv6, langue `fr`), réglages choisis sur le banc :
   - avant la lecture, le bruit de chaque page est mesuré (moins d'une seconde) : le grain du papier à l'échelle des traits des lettres (page moyennée par carrés de 4 × 4 pixels, estimation d'Immerkær par la réponse au laplacien, prise sur le papier blanc : la valeur que seul un cinquième des carrés de 2,7 mm n'atteint pas), et les points noirs isolés d'une photocopie noir et blanc (au plus 4 pixels sombres dans le carré de 5 × 5 qui les entoure). Une page très bruitée (grain d'au moins 2,6, ou au moins 20 points isolés pour 10 000 pixels) passe par un filtre médian 3 × 3 : taches et grain ne cassent plus les lettres et ne sont plus lus comme des signes. Sur le banc, les pages extrêmes passent de 7,6 % à 4,9 % de caractères faux et les pages fortes de 0,80 % à 0,77 % ; les pages propres, légères, moyennes (grain d'au plus 2,2) et avec transparence (au plus 1,2) ne sont pas filtrées : le filtre n'y gagne presque rien, et il amincit les lettres d'une page en JPEG avec transparence. Une image de moins de 250 DPI est mesurée et filtrée ramenée à 300 DPI, comme pdftoppm rend le même scan dans un PDF ; pour un fichier image (JPEG, PNG, TIFF), c'est la résolution inscrite dans le fichier qui compte, ou à défaut celle d'une page A4 de cette taille. Le journal dit quand le filtre est appliqué ;
   - classification de l'orientation de la page : une page à l'envers ou de côté est remise droite (page à l'envers : 94 % de caractères faux → 1,2 %). Le classificateur se trompe parfois sur une page droite qui a peu de texte (un tableau, quelques lignes) et la fait lire à l'envers, ce qui ne donne que du bruit : une page qu'il tourne est donc relue aussi telle quelle, et la lecture qui a le plus de lettres lues avec assurance est gardée (le journal le dit). Ce n'est pas fait quand la lecture tournée est manifestement bonne (au moins 100 caractères, assurance moyenne d'au moins 95 %) : une page scannée de côté n'est lue qu'une fois ;
   - détection du texte sur l'image réduite à 1 920 pixels de côté : mêmes lignes trouvées, détection trois fois plus rapide ; la reconnaissance de chaque ligne se fait sur l'image à pleine résolution ;
   - seuils de détection abaissés (0,2 et 0,45 au lieu de 0,3 et 0,6) : les petits éléments isolés, comme un numéro d'article à gauche d'un grand blanc, sont gardés plus souvent, au même coût ;
   - quand une liste numérotée saute un numéro après la mise en page (« 1. 2. 4. »), l'endroit où il devrait être (entre les lignes des numéros voisins, au bord gauche de la liste) est découpé dans l'image à pleine résolution, agrandi deux fois et relu : un numéro trouvé là, du bon style (« 3. » ou « 3) »), est ajouté, ou complète le même numéro lu sans son point. Cela ne coûte que quelques secondes, seulement pour les pages concernées ; un échec de cette relecture ne fait jamais échouer le document ;
   - pas de redressement UVDoc ni d'orientation par ligne (les deux dégradent le texte) ;
   - plus de prétraitement OCRmyPDF : aucun gain mesuré, une rastérisation de plus, et son redressement échouait sur la plupart des pages très inclinées.
3. **Mise en page** (`ocr_layout.py`) :
   - inclinaison mesurée sur les polygones des lignes détectées (médiane pondérée des lignes longues) et compensée par le calcul ;
   - bruit écarté : boîtes de confiance très faible, signes minuscules isolés, caractères impossibles dans un texte français (idéogrammes lus dans des taches), lignes illisibles (lues avec une assurance de moins de 0,80 et dont les mots connus des dictionnaires font moins d'un quart des lettres : le texte du verso vu par transparence, que PaddleOCR lit en miroir, « 29nnoz19q 29b 39vs » ; un mot seul reste, ce peut être un nom), point lu sur une tache juste après un article, « à », « de » ou « et », qui sont toujours suivis d'un mot (« de.M. » → « de M. », « la. liste » → « la liste » ; pas dans une adresse ni après un trait d'union : « Prenez-les. ») ;
   - en-têtes et pieds de page retirés, sans toucher au vrai texte : numéros de page (« 3 », « - 3 - », « Page 3 sur 12 », « 3/12 »…) et références de classification (« C2-Standard-C2-02 ») dans les bandes du haut et du bas de la page ; un nombre seul n'est pris pour un numéro de page que s'il suit les pages (même décalage sur au moins deux pages) ou s'il est la ligne la plus au bord de la page, si bien qu'une ligne de chiffres d'un tableau ou une année en titre restent. Une autre ligne n'est retirée que si elle se répète dans la même bande sur au moins deux pages et la moitié des pages, à l'écart du texte (ligne la plus au bord, ou séparée par un blanc) ; deux lignes qui ne diffèrent que par un nombre ne comptent comme la même que si ce nombre suit les pages, ou sur trois pages au moins, si bien que deux notes de bas de page (« 1 Ibid., p. 12. », « 2 Ibid., p. 14. ») restent ; un numéro « n/m » mal lu sur une page (« 172 » pour « 1/2 ») n'empêche pas de reconnaître l'en-tête. Sur un document d'une seule page, une ligne au bord de la page, séparée du texte par un blanc, dont la première ou la dernière cellule est le numéro de la page (« L'Écho de la Vallée – janvier 2027   1 ») est retirée. Tout le texte retiré est listé dans le journal ;
   - colonnes et blocs par découpage XY récursif (deux colonnes côte à côte sont lues l'une après l'autre ; une colonne latérale étroite, comme un agenda à côté d'un article, aussi, alors qu'un tableau à deux colonnes « clé / valeur » reste un tableau). Le décalage qui fait d'une ligne un bloc à part (adresse, date à droite) se mesure dans la colonne, pas dans la page : une colonne étroite ou la colonne de droite d'un texte en drapeau restent en paragraphes ;
   - lignes, paragraphes (interligne, alinéas, ligne terminée volontairement), éléments de liste (•, -, 1., a), 1)…, y compris une liste « suspendue » dont le numéro est séparé du texte par un grand blanc ; « 7.. », un numéro lu avec une tache comme second point, devient « 7. »), blocs décalés (adresse, date à droite), tableaux (cellules séparées par de grands blancs → tabulations) et titres (Markdown). Dans un texte aligné à gauche seulement (en drapeau), une phrase qui se poursuit manifestement (ligne finie par « de », « et »… ou suivie d'une minuscule) n'est coupée que si le mot suivant tenait largement en fin de ligne ; des lignes décalées vers la droite, sans puce, sont prises pour une liste dont le scan a perdu les tirets : leurs éléments restent séparés, le premier n'est pas collé au paragraphe qui l'annonce (une phrase finie suivie de lignes décalées), et le paragraphe qui suit un élément de plusieurs lignes (« c) … » et ses lignes en retrait) n'y est pas rattaché ;
   - mots coupés en fin de ligne recollés d'après les dictionnaires : « collabo- rateurs » → « collaborateurs », « forte- ment » → « fortement » (les deux morceaux sont des mots, mais le dictionnaire français connaît le mot recollé), « porte- parole » → « porte-parole », « Jean- Pierre » → « Jean-Pierre » (le mot recollé n'est pas du français) ; sans dictionnaire, le trait d'union est retiré. Sur 1 519 coupures typographiques réelles, 0,3 % gardent leur trait d'union à tort (des mots anglais) ;
   - nombres dont des chiffres ont été lus comme des lettres, surtout avec des chiffres anciens (Garamond, Georgia) : o, O → 0, I → 1, l, s, S → 1, 5 à l'intérieur du nombre, quand le nombre a au moins autant de chiffres que de lettres (« 2o2s » → « 2025 », « 53o » → « 530 », « I402 » → « 1402 ») ; « o », « O » et « i » demandent deux chiffres sûrs, un nombre fait seulement de chiffres et de o (« 6oo » → « 600 ») ou un pourcentage (« 1i % » → « 11 % ») ; les groupes de trois chiffres d'un nombre écrit avec des espaces peuvent n'être que des o (« 212 ooo » → « 212 000 »). Un mot qui contient une autre lettre n'est pas un nombre et reste tel quel (« 1er », « A4 », « CO2 », « i7 », « MP3 ») ; chaque nombre corrigé est noté dans le journal ;
   - espaces multiples réduites ; dans un document qui met une espace avant « ; : ! ? % » (typographie française), les espaces perdues par l'OCR sont rétablies.
   - mots mal lus corrigés par les dictionnaires seuls, sans LLM : un mot inconnu qui, à un changement près, correspond à un seul mot connu est remplacé. Le changement est un accent (« survéillance » → « surveillance », « lièu » → « lieu », « Auçune » → « Aucune ») ou, pour un mot d'au moins 4 lettres, une confusion habituelle de l'OCR : l/i, I/l, rn/m, cl/d, c/e, v/y, m/n, et un chiffre dans un mot (0/o, 1/l, 1/i) (« informatlon » → « information », « rendez-yous » → « rendez-vous », « elassé » → « classé »). Rien n'est fait si deux mots sont possibles (« dü » : « du » ou « dû ») ni pour un mot qui figure, dans le document, sur une ligne que PaddleOCR a lue avec une assurance complète (score d'au moins 0,999) : le mot y est écrit ainsi. Un mot à majuscule est pris pour un nom et reste tel quel (« Le Châble », « Sâles », « Zürich ») ; il n'est corrigé, et seulement vers un mot ordinaire, que s'il commence une phrase partout où il apparaît, ou s'il porte un accent étranger au français (« Comíté »). Le texte exact d'un PDF numérique n'est pas touché. Sur le banc, toutes les corrections vérifiées sont justes (voir [bench/README.md](bench/README.md)). Chaque correction est notée dans le journal ;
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

Dans un terminal, la progression s'affiche en clair (`--human`) ; sinon, ou avec `--json`, une ligne JSON par événement. Principales options : `--output` (un seul fichier), `--output-dir` (créé s'il n'existe pas), `--overwrite`, `--markdown`, `--page-marker line|formfeed|none`, `--text-layer auto|use|ignore` (texte intégré : repris pour les pages numériques seulement, toujours repris, ou ignoré), `--password` (ou variable `OCR_PDF_PASSWORD` ; seulement pour les PDF qui ne s'ouvrent pas sans), `--model` / `--no-llm` (défaut), `--threads`. Plusieurs fichiers donnés en une fois partagent le même moteur, chargé une seule fois. Code de sortie : 0 succès, 1 au moins un échec, 2 arguments invalides, 130 annulation. Le journal technique va dans `~/.cache/ocr/ligne-de-commande.log`.

L'interface lance un seul processus par série, `ocr_pipeline.py --serve` : il lit les documents à convertir sur son entrée standard, une ligne JSON par document (`{"input": …, "output": …, "overwrite": …, "password": …}`), répond par des événements JSON et un événement `idle` à la fin de chaque document, et s'arrête à la fin de l'entrée. Le mot de passe passe ainsi par l'entrée standard, jamais par la ligne de commande.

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

- **la mesure du bruit et le filtre médian** (`test_pipeline.py`) : pages synthétiques propres, légèrement bruitées, avec transparence (non filtrées), très abîmées à 150 DPI et photocopie tachetée (filtrées), image à sa propre résolution, message du journal ;
- **la qualité du texte** (`test_quality.py`) : la mise en page est rejouée sur les résultats réels de PaddleOCR (réglages de la 1.1.1) de dix-sept pages du banc, gelés dans `tests/data/quality` (pages très abîmées, inclinées, à deux colonnes, avec tableaux, listes, en-têtes et pieds, texte en drapeau, colonne latérale, liste numérotée suspendue, notes de bas de page, une page de côté), et le texte est comparé à la vérité terrain : caractères faux, ordre de lecture, sauts de ligne (précision d'au moins 95 %), pieds de page restants, mots coupés, mots corrigés. Avec `OCR_TESTS_PADDLE=1`, une page abîmée, droite puis à l'envers, passe aussi dans le vrai moteur ;
- la mise en page sur des boîtes synthétiques (`test_layout.py`) : inclinaison, colonnes, colonne latérale étroite, tableaux, listes (dont une liste qui a perdu ses tirets et une liste numérotée qui a perdu un numéro), texte en drapeau, titres, adresses, en-têtes et pieds (avec les vrais textes qui doivent rester : ligne de chiffres, année, notes de bas de page), bruit, lignes illisibles (verso lu en miroir), mots coupés (dont ceux dont les deux morceaux sont des mots), espaces ;
- les corrections du texte (`test_core.py`, `test_real_cases.py`) : accents et lettres mal lus, points parasites, chiffres lus comme des lettres (et plus de 50 mots et codes à chiffres qui doivent rester), noms laissés tels quels, contrôle mot à mot des propositions du LLM ;
- le nettoyage des pieds de page résiduels, toujours identique au script V5 (`test_v5_parity.py`) ;
- le pipeline complet : progression, annulation, erreurs, écrasement, pages blanches, plusieurs fichiers, images (dont 16 bits), PDF numériques, numérisés avec texte intégré (tampon, copieur) et protégés, page tournée à tort par le classificateur d'orientation (et page bien tournée lue une seule fois), PDF numérique sur image de fond, dossier de sortie absent, mode `--serve` (moteur chargé une fois, annulation), sortie lisible, échecs d'Ollama ;
- le client Ollama et le classement des modèles ;
- la mise à jour Git (dépôts locaux temporaires) et `install.sh` (dossier personnel temporaire) ;
- l'interface : file de documents (six visibles sans défiler, un seul chargement du moteur par série), glisser-déposer, dossier non modifiable, options, mot de passe (jamais sur la ligne de commande), notification, raccourcis clavier, libellés français, modèles, annulation, erreurs, mise à jour.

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
