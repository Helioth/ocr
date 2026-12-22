# Historique des versions — OCR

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
