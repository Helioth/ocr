# Historique des versions — OCR

## 1.0.6 — 19 décembre 2026

Protection des noms de personnes : tous les cas avec titre, suite au septième audit.

- Depuis le mot visé, l'outil remonte les prénoms, les autres noms, les particules (de, du, von, van…) et les liaisons de liste (« et », virgule) jusqu'à trouver un titre ou une initiale. Sont désormais protégés : « selon madame Piguet » (titre en minuscules), « M. de Piguet », « MM. Galland et Piguet », « J. Piguet », « J.-M. Piguet », « Mme von Piguet ». Un mot ordinaire ou une fin de phrase arrête la remontée : « le Comité de Direction et Lcs chefs » reste corrigé en « Les ».
- Les titres abrégés doivent être écrits exactement ainsi : « MS » (Microsoft) n'est plus confondu avec « Ms ».
- Le test des cas réels compte 111 propositions (49 bonnes réparations, 62 modifications à refuser).

## 1.0.5 — 19 décembre 2026

Protection des noms de personnes complétée, suite au sixième audit.

- Un nom introduit par un titre n'est jamais modifié, dans tous les cas suivants : titre collé au nom (« M.Piguet »), titre en toutes lettres (Monsieur, Madame, Mademoiselle, Maître, Docteur, Professeur), nom de famille après des prénoms (« Mme Anne Piguet », « Dr Jean-Marc Piguet »). En 1.0.4, ces cas pouvaient encore être modifiés lorsqu'un mot ressemblant figurait ailleurs dans la page.
- Un titre doit commencer par une majuscule : « me » ou « m » (mètres) ne protègent plus le mot suivant par erreur.
- Les marqueurs de liste en majuscules (« A) », « II) ») comptent comme débuts d'élément.
- Le test des cas réels compte 100 propositions (47 bonnes réparations, 53 modifications à refuser).

## 1.0.4 — 19 décembre 2026

Noms de personnes, suite au cinquième audit.

- Un mot placé juste après un titre (M., Mme, Mlle, Dr, Pr, Prof., Me) n'est plus jamais modifié. En 1.0.3, les exceptions permettaient encore « M. Piguet » → « M. Piquet » (quand « Piquet » figurait ailleurs dans la page) ou « M. Daus » → « M. Dans ».
- L'exception « mot grammatical » est restreinte aux mots français, avec une seule lettre remplacée et la longueur conservée (« Lcs » → « Les ») : des noms courts comme « Auer » ou « Ott » ne peuvent plus devenir « Aux » ou « Ou ».
- « (SA) » ou « (CH) » ne sont plus pris pour des marqueurs de liste comme « a) » ou « 1) ».
- Le test des cas réels compte 89 propositions (43 bonnes réparations, 46 modifications à refuser).

## 1.0.3 — 19 décembre 2026

Noms propres, mots composés et casse, suite au quatrième audit.

- La protection des noms propres (1.0.2) bloquait aussi la correction de mots ordinaires avec majuscule. Sur le document de test, 44 mots sur 101 étaient concernés : valeurs après « : », premier mot d'une phrase collée à son titre, éléments de liste. Comptent désormais comme débuts de phrase : la suite de « : », d'une puce, de « a) », d'un guillemet ou d'un nombre (« niveau 1b Les »). Un mot avec majuscule hors début de phrase peut être corrigé vers un mot grammatical (« Lcs » → « Les », « Chaquc » → « Chaque »), ou si le mot corrigé figure déjà ailleurs dans la page alors que le mot fautif n'y apparaît qu'une fois (« Cornité » → « Comité »). « M. Piguet », « Mme Galland » et « Prof. Galland » restent protégés contre les corrections ordinaires. Les deux exceptions pouvaient toutefois encore s'appliquer juste après un titre : c'est corrigé en 1.0.4.
- Mots composés coupés en fin de ligne : « week- end » devient « week-end », jamais « weekend », car les dictionnaires connaissent la forme à trait d'union.
- La casse d'une lettre conservée ne change plus : aucune majuscule ajoutée (« donnces » → « DONNÉES » refusé), et la première lettre d'un mot garde sa casse. Une majuscule parasite à l'intérieur d'un mot peut toujours redevenir minuscule (« dIrective » → « directive »).
- Le test des cas réels compte 82 propositions (43 bonnes réparations, 39 modifications à refuser).

## 1.0.2 — 19 décembre 2026

Corrections LLM : mots coupés en fin de ligne et noms propres, suite au troisième audit.

- Les mots coupés par un trait d'union en fin de ligne (« obli- gatoire », « collabo- rateurs ») peuvent de nouveau être recollés, ce que la 1.0.1 refusait. Les lettres doivent rester identiques et le mot recollé doit exister : un vrai mot composé coupé en fin de ligne (« porte- parole ») est conservé.
- Les noms propres sont protégés : un mot avec majuscule qui ne commence ni une phrase ni une ligne n'est jamais modifié (« M. Piguet » ne devient plus « M. Piquet », ni « Mme Galland » « Mme Galant »). Une majuscule après un numéro de titre (« 1.1Fondamcntaux ») compte comme un début de phrase.
- Les apostrophes ne changent plus de style (’ et ' restent tels quels).
- Réparations désormais acceptées : une espace manquante après un mot d'une lettre (« à10 jours »), un double « rn » lu pour « m » (« cornrnunication »), une espace manquante combinée à une faute (« 1.1Fondamcntaux » → « 1.1 Fondamentaux »).
- Nouveau test : 65 propositions réelles (34 bonnes réparations, 31 modifications à refuser), jugées avec les réponses des vrais dictionnaires.

## 1.0.1 — 18 décembre 2026

Corrections LLM encore plus sûres, suite au deuxième audit.

- Une proposition doit commencer et finir sur des mots entiers : un morceau de mot correct ne peut plus être « corrigé » (« nformation » → « formation » aurait donné « l'iformation »).
- La ponctuation d'une correction reste identique : « l'intclligence » → « l'intelligence. » ou la suppression d'une virgule sont refusées. Seuls des caractères parasites comme `|` peuvent disparaître (« intelli|gence »).
- Aucun mot ne peut être glissé ou retiré dans une correction : « proprcs » → « pas propres », « collaborateurlui » → « collaborateur » sont refusés. Une correction change au plus 2 lettres (une de plus par tranche de 8), dont une seule ajoutée ou retirée. Des mots collés ou coupés ne peuvent que changer des lettres. Les corrections courtes et justes, comme « el » → « et », sont désormais acceptées.
- L'espacement autour d'une correction est conservé. Aucune espace n'est insérée dans un identifiant (« ISO27001 », « IPv6 ») ni devant un suffixe d'écriture inclusive (« collaborateur(s) »).
- Une annulation qui arrive pendant l'écriture du fichier texte n'efface plus le résultat affiché : le fichier écrit est signalé comme tel.
- Si le traitement s'arrête de lui-même (plantage, mémoire épuisée), ses fichiers intermédiaires sont conservés pour diagnostic, comme pour tout échec.

## 1.0.0 — 18 décembre 2026

Première version de l'application, qui remplace le script `ocr_script.sh` (OCR LOCAL V5).

- Interface GTK : choix du PDF, choix du modèle LLM local (liste lue dans Ollama, ou « Aucun »), lancement, annulation, barre de progression, temps écoulé et fenêtre d'état détaillant chaque étape et chaque correction appliquée.
- Le texte est écrit à côté du PDF, sous le même nom avec l'extension `.txt` ; un fichier existant n'est remplacé qu'après confirmation. L'écriture est atomique : un traitement interrompu ne laisse jamais de fichier texte partiel.
- Traitement identique au script V5 : OCRmyPDF (redressement, nettoyage), rendu 300 DPI, PaddleOCR (source de vérité), suppression des pieds de page de classification et des numéros de page, corrections OCR ponctuelles par le LLM.
- Plus rapide : OCRmyPDF ne fait plus la reconnaissance de texte de Tesseract, dont la couche texte n'était pas utilisée (Tesseract ne sert plus qu'à mesurer l'inclinaison). Les images transmises à PaddleOCR sont identiques au pixel près et le prétraitement prend deux fois moins de temps.
- Corrections LLM plus fiables : réponse contrainte par un schéma JSON (10 corrections au plus, 100 caractères par champ), mode « réflexion » désactivé, taille de contexte calculée d'après la plus longue page (la valeur par défaut d'Ollama pouvait tronquer le texte envoyé au modèle).
- Corrections LLM vérifiées mot à mot. Seuls des mots inconnus des dictionnaires français et anglais (erreurs OCR manifestes : « intclligence », « altérerles ») peuvent être modifiés, et uniquement par des mots connus d'orthographe proche. Rien ne peut être seulement ajouté ou supprimé, les sigles et les mots en capitales sont protégés, les nombres et l'espacement sont conservés. Sur le document de test, `gemma3:4b` proposait des traductions (« Compliance » → « de Conformité »), des accords erronés (« Chaque collaborateurs ») et des ajouts de ponctuation : tous sont écartés. Le motif de chaque refus figure dans le journal technique.
- Une page blanche ne fait plus échouer tout le document : elle est signalée et ignorée. Si Ollama ou le modèle échoue (y compris par une réponse tronquée), les pages restantes sont conservées telles que reconnues par PaddleOCR, avec un avertissement.
- Annulation immédiate à toute étape, même pendant la reconnaissance d'une page par PaddleOCR. Les fichiers intermédiaires, y compris les fichiers temporaires d'OCRmyPDF, sont alors supprimés.
- Les modèles « cloud » d'Ollama ne sont pas proposés : le texte des documents ne quitte pas l'ordinateur.
- Onglet Versions : historique des versions et mise à jour depuis GitHub (fast-forward uniquement, après affichage des changements et confirmation), puis redémarrage proposé.
- Lanceur « OCR » dans le menu Bureautique de Linux Mint (`install.sh`).
