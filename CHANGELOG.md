# Historique des versions — OCR

## 1.0.0 — 18 décembre 2026

Première version de l'application, qui remplace le script `ocr_script.sh` (OCR LOCAL V5).

- Interface GTK : choix du PDF, choix du modèle LLM local (liste lue dans Ollama, ou « Aucun »), lancement, annulation, barre de progression, temps écoulé et fenêtre d'état détaillant chaque étape et chaque correction appliquée.
- Le texte est écrit à côté du PDF, sous le même nom avec l'extension `.txt` ; un fichier existant n'est remplacé qu'après confirmation. L'écriture est atomique : un traitement interrompu ne laisse jamais de fichier texte partiel.
- Traitement identique au script V5 : OCRmyPDF (redressement, nettoyage), rendu 300 DPI, PaddleOCR (source de vérité), suppression des pieds de page de classification et des numéros de page, corrections OCR ponctuelles par le LLM.
- Plus rapide : OCRmyPDF ne lance plus Tesseract, dont la couche texte n'était pas utilisée ; les images transmises à PaddleOCR sont identiques au pixel près et le prétraitement prend deux fois moins de temps.
- Corrections LLM plus fiables : réponse contrainte par un schéma JSON (10 corrections au plus, 100 caractères par champ), mode « réflexion » désactivé, taille de contexte calculée d'après la plus longue page (la valeur par défaut d'Ollama pouvait tronquer le texte envoyé au modèle).
- Une correction n'est appliquée que si elle répare une erreur OCR manifeste : le texte remplacé doit contenir un mot inconnu des dictionnaires français et anglais (« intclligence »), sauf simple insertion d'espace (« 1.1Fondamentaux »). Elle est refusée si elle ne change que la ponctuation, la casse ou la typographie, si le texte remplacé n'est pas unique dans la page (d'origine ou déjà corrigée) ou si un nombre est ajouté, retiré ou modifié. Sur le document de test, `gemma3:4b` proposait des traductions (« Compliance » → « de Conformité »), des accords erronés (« Chaque collaborateurs ») et des ajouts de ponctuation : ils sont désormais écartés, et le motif de chaque refus figure dans le journal technique.
- Une page blanche ne fait plus échouer tout le document : elle est signalée et ignorée. Si Ollama ou le modèle échoue, les pages restantes sont conservées telles que reconnues par PaddleOCR, avec un avertissement.
- Onglet Versions : historique des versions et mise à jour depuis GitHub (fast-forward uniquement, après affichage des changements et confirmation), puis redémarrage proposé.
- Lanceur « OCR » dans le menu Bureautique de Linux Mint (`install.sh`).
