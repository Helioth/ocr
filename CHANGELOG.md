# Historique des versions — OCR

## 1.1.2 — 22 décembre 2026

Troisième audit de fond : moins de texte altéré sur les scans abîmés (filtre médian, transparence recto-verso, chiffres anciens, points parasites), mots coupés, colonnes étroites et listes mieux rendus, messages plus justes.

- **Pages très bruitées nettoyées avant la lecture.** Chaque page est mesurée avant PaddleOCR (moins d'une seconde) : le grain du papier, à l'échelle des traits des lettres, et les points isolés d'une photocopie noir et blanc. Une page très bruitée (scan à 150 DPI avec grain, taches et forte compression, photocopie tachetée) passe par un filtre médian 3 × 3 (un PDF comme un fichier image, celui-ci pris à la résolution inscrite dans le fichier), et le journal le dit (« image très bruitée (grain 4,0, …), nettoyée au préalable par un filtre médian 3 × 3 »). Sur le banc, le filtre fait passer les pages extrêmes de 7,6 % à 4,9 % de caractères faux, et les pages fortes de 0,80 % à 0,77 %. Les pages propres, moyennes et les pages avec transparence ne sont pas filtrées : le filtre n'y gagne presque rien et amincit les lettres d'une page en JPEG avec transparence.
- **Transparence recto-verso.** Le texte du verso vu à travers le papier, que PaddleOCR lit en miroir (« 29nnoz19q 29b 39vs »), est écarté : une ligne lue avec peu d'assurance dont les mots sont presque tous inconnus des dictionnaires (un mot seul reste : ce peut être un nom). Sur les pages du banc à forte transparence : 8,8 % → 1,9 % ; aucune autre page ne change. Le journal compte ces lignes.
- **Mots coupés en fin de ligne.** Quand les deux morceaux sont des mots (« forte- ment », « seule- ment »), le trait d'union était gardé dans 20 % des coupures réelles. Le mot recollé est maintenant préféré dès que le dictionnaire français le connaît ; le trait d'union n'est gardé que pour un mot composé (« porte-parole », « week-end », « Jean-Pierre »). Sur 1 519 coupures typographiques réelles : 0,3 % de traits d'union gardés à tort (cinq mots anglais), et les 14 composés gardés.
- **Chiffres anciens (Garamond, Georgia).** Les lettres lues pour des chiffres dans un nombre sont corrigées : « 2o2s » → « 2025 », « 53o » → « 530 », « I402 » → « 1402 », « 212 ooo » → « 212 000 », « 2 6oo » → « 2 600 », « 1i % » → « 11 % ». Les mots et codes qui contiennent des chiffres ne changent pas (« 1er », « A4 », « CO2 », « i7 », « MP3 »). Sur le rapport en Garamond du banc, page propre : 45 nombres justes sur 45 (26 en 1.1.1).
- **Points parasites.** Un point lu sur une tache entre deux mots connus des dictionnaires (« qui.suit », « saison. d'estivage », « pour . la ») est retiré, plus seulement après un article ; jamais après une abréviation (« etc. », « env. »), dans une adresse ou un nom de fichier (« vs.ch », « rapport.pdf »), ni entre des nombres.
- **Colonne étroite et texte en drapeau.** Le décalage d'une ligne était mesuré par rapport à la page : une colonne étroite, ou la colonne de droite d'un texte en drapeau, était coupée presque à chaque ligne. Il est mesuré dans le bloc : la colonne reste en paragraphes, et les blocs d'adresse et de date restent séparés.
- **Listes sans tirets.** Le premier élément d'une liste dont le scan a perdu les tirets n'est plus collé au paragraphe qui l'annonce, et un paragraphe qui suit un élément « c) » de plusieurs lignes n'y est plus rattaché.
- **En-têtes et pieds de page.** Un en-tête courant dont le numéro « 1/2 » est mal lu (« 172 ») est retiré quand même ; sur un document d'une seule page, une ligne à l'écart au bord de la page qui finit par le numéro de la page (« L'Écho de la Vallée – janvier 2027   1 ») est retirée.
- **Page tournée lue une seule fois** quand la lecture tournée est manifestement bonne (au moins 100 caractères, assurance moyenne d'au moins 95 %) : une page scannée de côté ne coûte plus le double (62 s contre 61 s en 1.1.0 sur une page dense). Une page tournée à tort (peu de texte, lecture douteuse) est toujours relue droite.
- **PDF numérique posé sur une image de fond** (papier à en-tête en image pleine page) : la page est lue par l'OCR, puis son texte intégré est repris tel quel s'il concorde à 99,5 % au moins avec cette lecture, et le journal le dit ; sinon (tampon, OCR d'un copieur), la lecture de l'OCR est gardée, avec un avertissement qui donne la concordance.
- **Messages.** `--output-dir` vers un dossier qui n'existe pas le crée ; `--output` dans un dossier absent le dit clairement. Après un plantage, l'interface affiche un message compréhensible (« arrêté de force par le système, souvent faute de mémoire » au lieu de « code -9 »), sans codes de couleur ni lignes de chargement du moteur ; le journal technique garde tout. L'info-bulle de la correction LLM donne la durée mesurée : 20 à 35 s de plus par page envoyée au modèle.
- **Banc de mesure.** Deux documents (N : rapport en EB Garamond à chiffres anciens et césure automatique ; O : journal avec colonne latérale étroite à droite et liste sans tirets), deux niveaux (extrême : 150 DPI, 1 500 taches, encre pâlie, JPEG 30 ; transparence : verso visible, JPEG 40), la métrique « traits d'union en trop » (toujours 0 en 1.1.2), et l'option `--median` de `collect_raw.py`. Sur les 80 pages du banc : 1,87 % → 0,93 % de caractères faux.

## 1.1.1 — 22 décembre 2026

Deuxième audit de fond : moins de texte perdu ou altéré sans avertissement (scans avec texte intégré, en-têtes et pieds, noms, texte en drapeau, petits numéros, orientation), réglages vérifiés sur trois nouveaux documents.

- **PDF numérisés qui contiennent déjà du texte.** La décision se prend page par page : une page numérisée (une image couvre au moins 80 % de la page) est toujours relue par l'OCR, même si elle contient du texte (tampon ajouté, OCR approximatif d'un copieur), et le journal le signale ; ce texte n'est repris qu'avec l'option `--text-layer use`, avec un avertissement. Une page numérique est reprise telle quelle, même si elle n'a que quelques mots (le seuil de 30 caractères est supprimé), sans charger PaddleOCR.
- **En-têtes et pieds de page retirés sans toucher au vrai texte.** Une ligne de chiffres d'un tableau, une année en titre, des notes de bas de page qui ne diffèrent que par leurs numéros restent. Un nombre seul n'est un numéro de page que s'il suit les pages ou s'il est la ligne la plus au bord ; une ligne répétée doit être à l'écart du texte. Le journal montre le texte retiré (« Texte retiré : « Page 1 sur 3 » (pages 1-3) »), le résultat JSON en donne la liste complète.
- **Lettres mal lues corrigées par les dictionnaires, noms préservés.** En plus des accents, les confusions habituelles de l'OCR sont réparées quand un seul mot connu convient (« informatlon » → « information », « rendez-yous » → « rendez-vous », « elassé » → « classé »), pour les mots d'au moins 4 lettres. Un mot à majuscule est pris pour un nom et reste tel quel (« Le Châble », « Sâles ») sauf s'il commence une phrase partout où il apparaît ; un mot qu'une ligne lue avec une assurance complète écrit ainsi n'est pas touché. Sur le banc, toutes les corrections vérifiées sont justes.
- **Texte aligné à gauche (en drapeau) : plus de coupures au milieu des phrases.** Une phrase qui se poursuit manifestement (ligne finie par « de », « et »… ou suivie d'une minuscule) n'est coupée que si le mot suivant tenait largement en fin de ligne. Une liste dont le scan a perdu les tirets (lignes décalées, sans puce) garde ses éléments séparés.
- **Colonne latérale étroite** (agenda à côté d'un article) lue à part, alors qu'un tableau « clé / valeur » à deux colonnes reste un tableau.
- **Petits numéros de liste gardés.** Seuils de détection de PaddleOCR abaissés (0,2 et 0,45), au même coût. Quand une liste numérotée saute un numéro (« 1. 2. 4. »), l'endroit où il devrait être est relu à pleine résolution, agrandi deux fois : le numéro perdu ou lu sans son point est rétabli, et le journal le dit ; s'il reste introuvable, le journal signale la liste. Un numéro lu avec une tache comme second point (« 7.. ») est corrigé, et une liste « suspendue » (numéro, grand blanc, texte) n'est plus prise pour un tableau. Sur une liste de 14 articles en Courier 12 pt, les 14 numéros sont lus à tous les niveaux du banc, même sur la page très abîmée (12 sur 14 en 1.1.0) ; sur les résultats de la 1.1.0, la correction de « 7.. » et la seconde lecture (qui retrouve « 4. ») suffisent à rendre la liste complète.
- **Points parasites retirés.** Une tache lue comme un point juste après un article, « à », « de » ou « et » (« de.M. », « la. liste ») est retirée : ces mots sont toujours suivis d'un autre. Sur les pages très abîmées du banc, 0,69 % → 0,65 % de caractères faux ; les autres pages ne changent pas.
- **Page tournée à tort.** Le classificateur d'orientation faisait parfois lire à l'envers une page droite qui a peu de texte (un tableau, quelques lignes), ce qui ne donnait que du bruit (79 % de caractères faux sur une page du banc). Une page qu'il tourne est maintenant relue aussi telle quelle, et la meilleure lecture est gardée ; une page vraiment tournée reste redressée.
- **Images TIFF en 16 bits** (scanners) lues correctement au lieu de donner une page blanche.
- **Plusieurs documents : moteur chargé une seule fois.** L'interface garde un seul processus de traitement pour toute la série (`ocr_pipeline.py --serve`) : la vingtaine de secondes de chargement de PaddleOCR n'est plus payée à chaque document. Le mot de passe d'un PDF passe par l'entrée standard, jamais par la ligne de commande.
- **Interface.** La liste montre au moins six documents sans défiler et grandit avec la fenêtre ; « 0,8 milliard de paramètres » au singulier.
- **Messages.** Plus de message brut de poppler (« Command Line Error ») dans la sortie quand un mot de passe est demandé.
- **Banc de mesure.** Trois nouveaux documents (bulletin en drapeau avec colonne latérale, règlement en Courier à numéros suspendus, rapport avec notes de bas de page et tableau de chiffres en bas de page) ; la précision des sauts de ligne ne compte plus comme fausse une coupure juste quand l'OCR a perdu le « ; » ou le « : » de fin de ligne ; `run_tool.py` lance l'outil comme l'interface (un processus pour la série). Sur les nouveaux documents, 7,4 % → 0,25 % de caractères faux.

## 1.1.0 — 22 décembre 2026

Texte bien plus fidèle sur les scans de mauvaise qualité, plusieurs documents à la fois, correction LLM facultative.

- **Texte nettement plus juste.** Sur un banc de pages numérisées de qualité variable (voir `bench/README.md`), la part de caractères faux passe de 9,5 % à 0,01 % sur les pages propres, de 9,6 % à 0,09 % sur les pages moyennes et de 39,6 % à 0,80 % sur les pages très abîmées. Les mots sortent dans l'ordre du document (100 % contre 93 %).
- **Pages de travers ou à l'envers.** Une page posée de travers est redressée par le calcul et lue dans l'ordre (vérifié jusqu'à 4°) ; une page numérisée à l'envers ou de côté est détectée et lue normalement, au lieu de donner du charabia.
- **Mise en page reconnue.** Deux colonnes sont lues l'une après l'autre ; titres, paragraphes, éléments de liste, lignes « Date : … », blocs d'adresse et tableaux restent sur des lignes séparées (cellules séparées par une tabulation). Les mots coupés en fin de ligne sont recollés (« collabo- rateurs » → « collaborateurs ») en gardant les vrais traits d'union (« porte-parole », « Jean-Pierre »).
- **En-têtes et pieds de page retirés.** Numéros de page sous toutes leurs formes (« 3 », « - 3 - », « Page 3 sur 12 », « 3/12 »), références de classification et en-têtes répétés de page en page n'apparaissent plus dans le texte.
- **Accents mal lus corrigés sans LLM.** Un mot inconnu des dictionnaires qui, à un accent près, correspond à un seul mot connu est corrigé (« survéillance » → « surveillance », « lièu » → « lieu ») ; un nom n'est jamais changé en un autre. Sur le banc, toutes les corrections faites sont justes.
- **Taches et bruit du scan écartés.** Les signes que le moteur lit avec peu d'assurance, ou qui ne peuvent pas appartenir à un texte français, ne sont plus insérés dans le texte. Une page de lecture douteuse est signalée.
- **Limites de pages visibles.** Une ligne « === Page 2/5 === » marque le début de chaque page d'un document de plusieurs pages (désactivable).
- **Sortie Markdown facultative** (`.md`) : titres `#`, listes, tableaux.
- **Plus rapide.** OCRmyPDF n'est plus utilisé (aucun gain mesuré), la détection du texte travaille sur une image réduite, sans perte, et les pages sont préparées sans compression : sur la machine de test, une page prend environ 45 s (plus une vingtaine de secondes de chargement par document), contre environ 80 s pour la seule reconnaissance auparavant, OCRmyPDF en plus.
- **PDF numériques et protégés.** Le texte déjà présent dans un PDF créé par un logiciel est repris tel quel, instantanément. Un PDF protégé par un mot de passe d'ouverture le demande ; un PDF seulement protégé contre la modification est lu sans rien demander.
- **Images acceptées** : PNG, JPEG, TIFF, BMP, WebP (une page par image).
- **Plusieurs documents à la fois.** On ajoute des fichiers (ou un dossier) par le bouton *Ajouter…* ou en les glissant sur la fenêtre ; ils sont convertis l'un après l'autre, avec l'état de chacun. Le dossier de sortie se choisit (à côté de chaque document par défaut) ; si le dossier d'un document n'est pas modifiable, un autre dossier est proposé.
- **Correction LLM facultative et ciblée.** Elle n'est plus choisie par défaut : les mesures montrent qu'elle ne pourrait gagner, au mieux, que 0,1 point sur les pages les plus abîmées, pour un coût élevé. Quand on la choisit, seuls les mots inconnus des dictionnaires sont soumis au modèle, avec leur contexte. Le menu des modèles indique ceux qui sont peu adaptés (code, images, très petits).
- **Confort.** Notification de bureau à la fin d'une longue conversion, boutons et boîtes de dialogue en français quelle que soit la langue du système, raccourcis clavier (Alt + lettre soulignée), « Ouvrir le texte » disponible dès que le texte du document existe.
- **Ligne de commande** : progression lisible dans un terminal, plusieurs fichiers par appel, `--output-dir`, `--markdown`, `--page-marker`, `--text-layer`, `--password`.
- Le lanceur du menu se propose dans « Ouvrir avec » pour les PDF et les images ; `install.sh` signale l'absence d'`enchant-2` ou des dictionnaires.

## 1.0.6 — 19 décembre 2026

- Les noms de personnes introduits par un titre ou une initiale ne sont jamais modifiés par la correction LLM, dans toutes les formes : « selon madame Piguet », « M. de Piguet », « MM. Galland et Piguet », « J. Piguet ».

## 1.0.5 — 19 décembre 2026

- Même protection pour un titre collé au nom (« M.Piguet »), écrit en toutes lettres (« Monsieur », « Docteur ») ou suivi de prénoms (« Mme Anne Piguet »).

## 1.0.4 — 19 décembre 2026

- Un nom placé juste après un titre (M., Mme, Dr…) n'est plus jamais modifié par la correction LLM ; les noms courts (« Auer », « Ott ») ne sont plus pris pour des fautes de petits mots.

## 1.0.3 — 19 décembre 2026

- La correction LLM répare de nouveau les mots ordinaires écrits avec une majuscule (début de phrase, après « : », éléments de liste), sans toucher aux noms propres.
- « week- end » devient « week-end », jamais « weekend » ; la casse des lettres n'est plus modifiée.

## 1.0.2 — 19 décembre 2026

- Les mots coupés en fin de ligne (« obli- gatoire ») peuvent être recollés par la correction LLM ; les noms propres et le style des apostrophes sont préservés.

## 1.0.1 — 18 décembre 2026

- Corrections LLM plus prudentes : elles ne changent jamais un morceau de mot, la ponctuation, l'espacement, ni le nombre de mots.
- Un résultat écrit au moment d'une annulation n'est plus annoncé comme perdu ; après un plantage, les fichiers intermédiaires sont gardés pour diagnostic.

## 1.0.0 — 18 décembre 2026

Première version de l'application, qui remplace le script `ocr_script.sh` (OCR LOCAL V5).

- Interface : choix du PDF et du modèle LLM local (ou « Aucun »), lancement, annulation immédiate, progression, temps écoulé, journal de chaque étape.
- Le texte est écrit à côté du PDF (`.txt`) ; un fichier existant n'est remplacé qu'après confirmation, et un traitement interrompu ne laisse jamais de fichier partiel.
- Corrections LLM vérifiées mot à mot : seuls des mots inconnus des dictionnaires peuvent être remplacés, par des mots connus d'orthographe proche ; les nombres, les sigles et la ponctuation sont protégés. Les modèles « cloud » d'Ollama ne sont pas proposés : le texte ne quitte pas l'ordinateur.
- Une page blanche ou une panne d'Ollama ne fait pas échouer le document.
- Onglet Versions : historique et mise à jour depuis GitHub ; lanceur dans le menu Bureautique.
