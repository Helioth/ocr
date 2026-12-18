# Historique des versions — OCR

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
