#!/bin/bash
set -euo pipefail

# ocr LOCAL V5
# PaddleOCR = source de vérité ; Gemma = corrections OCR manifestes uniquement.

# ============================================================
# CONFIGURATION
# ============================================================
SOURCE_PDF="$HOME/Documents/ocr/a.pdf"
PDF="$HOME/Documents/ocr/a2.pdf"
WORK="$HOME/Documents/ocr/ocr_directive_work"
RAW="$HOME/Documents/ocr/a2_paddle_raw.txt"
FINAL="$HOME/Documents/ocr/a2_final.txt"
MODEL="gemma3:4b"
DPI=300

# ============================================================
# FONCTION ERREUR
# ============================================================
die() {
    echo
    echo "============================================================"
    echo "ERREUR"
    echo "============================================================"
    echo
    echo "$1"
    echo
    echo "Le répertoire temporaire est conservé :"
    echo "$WORK"
    echo
    exit 1
}

# ============================================================
# PRÉTRAITEMENT OCRmyPDF
# ============================================================
if [ ! -f "$SOURCE_PDF" ]; then
    echo "ERREUR : PDF source introuvable : $SOURCE_PDF"
    exit 1
fi

if ! command -v ocrmypdf >/dev/null 2>&1; then
    echo "ERREUR : ocrmypdf n'est pas installé."
    echo "Installation : sudo apt install ocrmypdf"
    exit 1
fi

echo
echo "============================================================"
echo "ÉTAPE 0 : PRÉTRAITEMENT OCRmyPDF"
echo "============================================================"
echo
echo "Source : $SOURCE_PDF"
echo "Sortie : $PDF"
echo

rm -f "$PDF"
ocrmypdf \
    --jobs 2 \
    --optimize 1 \
    --force-ocr \
    --deskew \
    --clean-final \
    "$SOURCE_PDF" \
    "$PDF"

if [ ! -s "$PDF" ]; then
    echo "ERREUR : OCRmyPDF n'a pas produit de PDF valide."
    exit 1
fi

SOURCE_SIZE=$(du -h "$SOURCE_PDF" | cut -f1)
PDF_SIZE=$(du -h "$PDF" | cut -f1)
SOURCE_BYTES=$(stat -c '%s' "$SOURCE_PDF")
PDF_BYTES=$(stat -c '%s' "$PDF")
echo
echo "Prétraitement terminé."
echo "Taille du PDF source     : $SOURCE_SIZE"
echo "Taille du PDF prétraité  : $PDF_SIZE"
if [ "$SOURCE_BYTES" -gt 0 ]; then
    RATIO=$(awk -v src="$SOURCE_BYTES" -v out="$PDF_BYTES" 'BEGIN { printf "%.2f", out/src }')
    echo "Rapport de taille (sortie/source) : ${RATIO}x"
fi
echo

# ============================================================
# VÉRIFICATIONS
# ============================================================
if ! command -v pdftoppm >/dev/null 2>&1; then
    die "pdftoppm n'est pas installé.\n\nInstalle-le avec :\n\nsudo apt install poppler-utils"
fi
if ! command -v pdfinfo >/dev/null 2>&1; then
    die "pdfinfo n'est pas installé.\n\nInstalle-le avec :\n\nsudo apt install poppler-utils"
fi

PYTHON="$HOME/paddleocr/.venv/bin/python"
if [ ! -x "$PYTHON" ]; then
    die "Python de l'environnement PaddleOCR introuvable :\n$PYTHON"
fi
if ! "$PYTHON" -c "import paddleocr" >/dev/null 2>&1; then
    die "PaddleOCR n'est pas disponible dans cet environnement Python.\nInterpréteur : $PYTHON"
fi
echo "Python : $($PYTHON --version)"
echo "PaddleOCR : disponible"

if ! command -v ollama >/dev/null 2>&1; then
    die "Ollama n'est pas installé ou n'est pas dans le PATH."
fi
if ! ollama list | awk 'NR>1 {print $1}' | grep -Fxq "$MODEL"; then
    echo
    echo "Modèle $MODEL introuvable."
    ollama list
    exit 1
fi

# ============================================================
# RÉPERTOIRE TEMPORAIRE
# ============================================================
rm -rf "$WORK"
mkdir -p "$WORK"
rm -f "$RAW" "$FINAL"

echo
echo "============================================================"
echo "OCR LOCAL V5"
echo "============================================================"
echo
echo "PDF        : $PDF"
echo "PaddleOCR  : source de vérité"
echo "Gemma      : corrections uniquement"
echo "Modèle     : $MODEL"
echo "DPI        : $DPI"
echo "Travail    : $WORK"
echo

PAGES=$(pdfinfo "$PDF" | awk '/^Pages:/ {print $2}')
if [ -z "$PAGES" ] || ! [[ "$PAGES" =~ ^[0-9]+$ ]]; then
    die "Impossible de déterminer le nombre de pages."
fi
echo "Nombre de pages : $PAGES"

# ============================================================
# EXTRACTION DES PAGES
# ============================================================
echo
echo "============================================================"
echo "ÉTAPE 1 : EXTRACTION DES PAGES"
echo "============================================================"
echo "Résolution : ${DPI} DPI"
echo "Nombre de pages attendu : $PAGES"

find "$WORK" -maxdepth 1 -type f -name 'page-*.png' -delete
echo "Extraction en cours..."
if ! pdftoppm -r "$DPI" -png "$PDF" "$WORK/page"; then
    die "Erreur pendant l'extraction des pages avec pdftoppm."
fi

PNG_COUNT=0
while IFS= read -r -d '' PNG; do
    PNG_COUNT=$((PNG_COUNT + 1))
    echo "[${PNG_COUNT}/${PAGES}] Page extraite : $(basename "$PNG") — $(du -h "$PNG" | cut -f1)"
done < <(find "$WORK" -maxdepth 1 -type f -name 'page-*.png' -print0 | sort -zV)

echo
echo "Pages attendues : $PAGES"
echo "PNG créés       : $PNG_COUNT"
if [ "$PNG_COUNT" -ne "$PAGES" ]; then
    die "Nombre incorrect de PNG. PDF : $PAGES pages ; PNG : $PNG_COUNT"
fi
TOTAL_PNG_BYTES=$(find "$WORK" -maxdepth 1 -type f -name 'page-*.png' -printf '%s\n' | awk '{ total += $1 } END { printf "%.0f", total }')
echo "Taille totale des PNG : $(numfmt --to=iec --suffix=B "$TOTAL_PNG_BYTES")"
echo "Extraction terminée avec succès."

# ============================================================
# SCRIPT PYTHON PADDLEOCR
# ============================================================
PYTHON_SCRIPT="$WORK/run_paddle.py"
cat > "$PYTHON_SCRIPT" <<'PYTHON'
import sys
import os
import statistics
from paddleocr import PaddleOCR


def box_geometry(box):
    x1, y1, x2, y2 = [float(v) for v in box]
    return {
        "x1": x1, "y1": y1, "x2": x2, "y2": y2,
        "cx": (x1 + x2) / 2, "cy": (y1 + y2) / 2,
        "height": max(1.0, y2 - y1), "width": max(1.0, x2 - x1),
    }


def reconstruct_layout(texts, boxes, scores):
    items = []
    for text, box, score in zip(texts, boxes, scores):
        text = str(text).strip()
        if not text:
            continue
        g = box_geometry(box)
        g["text"] = text
        g["score"] = float(score)
        items.append(g)
    if not items:
        return ""

    items.sort(key=lambda x: (x["cy"], x["x1"]))
    median_height = statistics.median(x["height"] for x in items)
    lines = []
    for item in items:
        best_line = None
        best_distance = None
        for line in lines:
            line_cy = statistics.mean(x["cy"] for x in line)
            distance = abs(item["cy"] - line_cy)
            tolerance = max(median_height * 0.45, item["height"] * 0.45)
            if distance <= tolerance and (best_distance is None or distance < best_distance):
                best_line = line
                best_distance = distance
        if best_line is None:
            lines.append([item])
        else:
            best_line.append(item)

    for line in lines:
        line.sort(key=lambda x: x["x1"])
    lines.sort(key=lambda line: statistics.mean(x["cy"] for x in line))
    output_lines = []
    for line in lines:
        output_lines.append(" ".join(item["text"] for item in line).strip())

    paragraphs = []
    current = []
    for i, line in enumerate(lines):
        current.append(output_lines[i])
        if i == len(lines) - 1:
            paragraphs.append(current)
            break
        current_bottom = max(x["y2"] for x in line)
        next_top = min(x["y1"] for x in lines[i + 1])
        if next_top - current_bottom > median_height * 0.75:
            paragraphs.append(current)
            current = []

    result = []
    for paragraph in paragraphs:
        paragraph = [x.strip() for x in paragraph if x.strip()]
        if paragraph:
            result.append(" ".join(paragraph))
    return "\n\n".join(result)


print("Initialisation de PaddleOCR...", flush=True)
ocr = PaddleOCR(
    use_doc_orientation_classify=False,
    use_doc_unwarping=False,
    use_textline_orientation=False,
    lang="fr",
)
print("PaddleOCR prêt.", flush=True)

for image_path in sys.argv[1:]:
    print("\n" + "=" * 70)
    print("Traitement :", image_path)
    print("=" * 70)
    result = ocr.predict(image_path)
    if not result:
        raise RuntimeError(f"Aucun résultat OCR pour {image_path}")
    page = result[0]
    text = reconstruct_layout(page["rec_texts"], page["rec_boxes"], page["rec_scores"])
    if not text.strip():
        raise RuntimeError(f"OCR vide pour {image_path}")
    base = os.path.splitext(os.path.basename(image_path))[0]
    output_path = os.path.join(os.path.dirname(image_path), base + ".txt")
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError(f"Fichier non créé ou vide : {output_path}")
    print("Texte écrit :", output_path, flush=True)
PYTHON

# ============================================================
# PADDLEOCR
# ============================================================
echo
echo "============================================================"
echo "ÉTAPE 2 : PADDLEOCR"
echo "============================================================"
mapfile -t PNG_FILES < <(find "$WORK" -maxdepth 1 -type f -name 'page-*.png' -print | sort -V)
if [ "${#PNG_FILES[@]}" -ne "$PAGES" ]; then
    die "Impossible de construire la liste ordonnée des PNG."
fi
"$PYTHON" "$PYTHON_SCRIPT" "${PNG_FILES[@]}"
echo "PaddleOCR terminé."

TXT_COUNT=$(find "$WORK" -maxdepth 1 -type f -name 'page-*.txt' | wc -l)
if [ "$TXT_COUNT" -ne "$PAGES" ]; then
    die "Certains TXT OCR sont manquants. Pages PDF : $PAGES ; TXT OCR : $TXT_COUNT"
fi

# ============================================================
# OCR BRUT GLOBAL
# ============================================================
echo
echo "============================================================"
echo "ÉTAPE 3 : OCR BRUT"
echo "============================================================"
: > "$RAW"
mapfile -t TXT_FILES < <(find "$WORK" -maxdepth 1 -type f -name 'page-*.txt' ! -name '*-gemma.txt' ! -name '*-clean.txt' -print | sort -V)
for TXT in "${TXT_FILES[@]}"; do
    PAGE=$(basename "$TXT" .txt)
    {
        echo "============================================================"
        echo "$PAGE"
        echo "============================================================"
        cat "$TXT"
        echo
    } >> "$RAW"
done
[ -s "$RAW" ] || die "Le fichier OCR brut est vide."
echo "OCR brut : $RAW"

# ============================================================
# SCRIPT DE NETTOYAGE MÉCANIQUE
# ============================================================
CLEAN_SCRIPT="$WORK/clean_page.py"
cat > "$CLEAN_SCRIPT" <<'PYTHON'
import sys
import re

INPUT, OUTPUT = sys.argv[1], sys.argv[2]
with open(INPUT, "r", encoding="utf-8") as f:
    text = f.read()

# Référence de pied de page : Cn + libellé textuel quelconque + Cn + 02.
# Exemples : C2-Standard-C2-02, C1 Confidential C1 02,
# C3-Confidentiel-C3-02. Le libellé doit contenir au moins une lettre.
# La ligne entière doit correspondre au motif : les phrases contenant une
# référence au milieu d'un texte ne sont donc pas supprimées.
footer_pattern = re.compile(
    r"^\s*C\s*([1-9])[\s\-–—:|]*"
    r"(?=[A-Za-zÀ-ÖØ-öø-ÿ])"
    r"[A-Za-zÀ-ÖØ-öø-ÿ0-9 .,'’()/&_\-–—:|]{1,60}?"
    r"[\s\-–—:|]*C\s*\1[\s\-–—:|]*0?2"
    r"(?:\s+\d{1,3})?\s*$",
    re.IGNORECASE,
)

lines = text.splitlines()
footer_indices = set()
for i, line in enumerate(lines):
    if footer_pattern.fullmatch(line.strip()):
        footer_indices.add(i)

# Calculer les bords de page après exclusion des lignes de pied de page.
# Cela permet aussi de retirer un numéro placé juste avant le pied de page.
remaining_nonempty = [
    i for i, line in enumerate(lines)
    if i not in footer_indices and line.strip()
]
boundary_indices = set()
if remaining_nonempty:
    boundary_indices.add(remaining_nonempty[0])
    boundary_indices.add(remaining_nonempty[-1])

clean_lines = []
removed_footer = len(footer_indices)
removed_page_numbers = 0
for i, line in enumerate(lines):
    stripped = line.strip()
    if i in footer_indices:
        continue
    if not stripped:
        clean_lines.append("")
        continue
    if i in boundary_indices and re.fullmatch(r"\d{1,3}", stripped):
        removed_page_numbers += 1
        continue
    clean_lines.append(line)

# Réduire les lignes vides consécutives sans toucher au texte des lignes.
result_lines = []
previous_blank = False
for line in clean_lines:
    blank = not line.strip()
    if blank:
        if not previous_blank:
            result_lines.append("")
        previous_blank = True
    else:
        previous_blank = False
        result_lines.append(line.rstrip())
result = "\n".join(result_lines).strip()
with open(OUTPUT, "w", encoding="utf-8") as f:
    f.write(result + "\n")
print(f"FOOTERS_SUPPRIMES={removed_footer}")
print(f"NUMEROS_PAGE_SUPPRIMES={removed_page_numbers}")
PYTHON

# ============================================================
# NETTOYAGE DES PAGES
# ============================================================
echo
echo "============================================================"
echo "ÉTAPE 4 : NETTOYAGE PIEDS DE PAGE / NUMÉROS DE PAGE"
echo "============================================================"
TOTAL_FOOTERS=0
TOTAL_PAGE_NUMBERS=0
for TXT in "${TXT_FILES[@]}"; do
    PAGE=$(basename "$TXT" .txt)
    CLEAN="$WORK/${PAGE}-clean.txt"
    echo "Nettoyage : $PAGE"
    CLEAN_OUTPUT=$("$PYTHON" "$CLEAN_SCRIPT" "$TXT" "$CLEAN")
    echo "$CLEAN_OUTPUT"
    FOOTERS=$(echo "$CLEAN_OUTPUT" | awk -F= '/FOOTERS_SUPPRIMES=/ {print $2}')
    PAGE_NUMBERS=$(echo "$CLEAN_OUTPUT" | awk -F= '/NUMEROS_PAGE_SUPPRIMES=/ {print $2}')
    TOTAL_FOOTERS=$((TOTAL_FOOTERS + FOOTERS))
    TOTAL_PAGE_NUMBERS=$((TOTAL_PAGE_NUMBERS + PAGE_NUMBERS))
    [ -s "$CLEAN" ] || die "La page nettoyée est vide : $PAGE"
done
echo
echo "Total pieds de page supprimés : $TOTAL_FOOTERS"
echo "Total numéros de page supprimés : $TOTAL_PAGE_NUMBERS"


# ============================================================
# SCRIPT PYTHON GEMMA
# ============================================================
GEMMA_SCRIPT="$WORK/gemma_corrections.py"
cat > "$GEMMA_SCRIPT" <<'PYTHON'
import sys
import json
import re
import urllib.request

MODEL, TEXT_FILE, OUTPUT_FILE = sys.argv[1], sys.argv[2], sys.argv[3]

with open(TEXT_FILE, "r", encoding="utf-8") as f:
    text = f.read()


# Protège les nombres, dates, montants et références numériques.
def numeric_signature(value):
    return re.findall(r"\d+(?:[.,]\d+)*", value)


prompt = r"""
Tu es un correcteur OCR extrêmement conservateur.
Tu analyses un document professionnel de Risk & Compliance.
Le texte peut contenir du français, de l'anglais ou d'autres langues.
Identifie la langue à partir du contexte local.
Ne traduis jamais et ne reformule jamais le texte.

Le texte fourni est la SOURCE DE VÉRITÉ.
Identifie uniquement les erreurs OCR manifestes et pratiquement certaines.

Exemples acceptables :
"l'lA" → "l'IA"
"1.1Fondamentaux" → "1.1 Fondamentaux"
"intclligence" → "intelligence"

N'effectue jamais les opérations suivantes :
- reformuler ou améliorer le style ;
- modifier la ponctuation, la typographie ou les espaces
  pour simplement uniformiser le document ;
- traduire ou modifier la langue ;
- modifier des nombres, dates, montants, noms, références,
  identifiants ou citations réglementaires ;
- remplacer un mot parce qu'un autre semble plus élégant ;
- proposer une correction dont "find" et "replace" sont identiques ;
- répéter une correction ou réutiliser le même "find".

Réponds UNIQUEMENT avec un tableau JSON valide :
[
  {"find": "texte exact présent", "replace": "correction locale"}
]
Si aucune correction n'est nécessaire, réponds exactement : []

Règles impératives :
- "find" doit être exactement présent dans le texte et apparaître
  une seule fois dans le texte d'origine ;
- aucune nouvelle ligne dans "find" ou "replace" ;
- correction locale uniquement, jamais une phrase entière ;
- maximum 100 caractères dans chaque champ ;
- maximum 10 corrections au total ;
- chaque correction doit réparer une erreur OCR manifeste ;
- ne modifie jamais les chiffres ;
- ne retourne aucune explication ni Markdown.

Texte à analyser :
"""
prompt += "\n" + text

payload = {
    "model": MODEL,
    "prompt": prompt,
    "stream": False,
    "options": {
        "temperature": 0,
        "num_predict": 2048,
    },
}

request = urllib.request.Request(
    "http://127.0.0.1:11434/api/generate",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)

# Si Ollama est inaccessible ou renvoie une réponse inexploitable,
# on conserve le texte initial et on poursuit sans correction Gemma.
result = {}
try:
    with urllib.request.urlopen(request, timeout=1800) as response:
        result = json.loads(response.read().decode("utf-8"))
except Exception as e:
    print(
        "AVERTISSEMENT : impossible d'obtenir une réponse valide "
        f"d'Ollama ({e}). Aucune correction Gemma pour cette page.",
        file=sys.stderr,
    )

response_text = (
    result.get("response", "").strip()
    if isinstance(result, dict)
    else ""
)

corrections = []

if response_text:
    # Accepte une éventuelle réponse entourée de balises Markdown.
    if response_text.startswith("```"):
        response_lines = response_text.splitlines()
        if response_lines and response_lines[0].startswith("```"):
            response_lines = response_lines[1:]
        if response_lines and response_lines[-1].strip() == "```":
            response_lines = response_lines[:-1]
        response_text = "\n".join(response_lines).strip()

    try:
        parsed = json.loads(response_text)
        if isinstance(parsed, list):
            corrections = parsed
        else:
            print(
                "AVERTISSEMENT : Gemma n'a pas retourné un tableau JSON. "
                "Corrections ignorées pour cette page.",
                file=sys.stderr,
            )
    except json.JSONDecodeError as e:
        print(
            "AVERTISSEMENT : réponse JSON invalide ou tronquée de Gemma. "
            "Corrections ignorées pour cette page. "
            f"Détail : {e}",
            file=sys.stderr,
        )
else:
    print(
        "AVERTISSEMENT : réponse vide de Gemma. "
        "Corrections ignorées pour cette page.",
        file=sys.stderr,
    )

corrected = text
applied = []
seen_pairs = set()
seen_find = set()

for correction in corrections:
    if len(applied) >= 10:
        break

    if not isinstance(correction, dict):
        continue

    find = correction.get("find")
    replace = correction.get("replace")

    if not isinstance(find, str) or not isinstance(replace, str):
        continue

    if not find or not replace or find == replace:
        continue

    if "\n" in find or "\r" in find or "\n" in replace or "\r" in replace:
        continue

    if len(find) > 100 or len(replace) > 100:
        continue

    pair = (find, replace)

    # Élimine les doublons et les propositions contradictoires
    # portant sur le même texte source.
    if pair in seen_pairs or find in seen_find:
        continue

    # Le texte à remplacer doit être présent une seule fois.
    if corrected.count(find) != 1:
        continue

    # Refuse toute modification, suppression ou ajout de chiffres.
    if numeric_signature(find) != numeric_signature(replace):
        continue

    corrected = corrected.replace(find, replace, 1)
    applied.append({"find": find, "replace": replace})
    seen_pairs.add(pair)
    seen_find.add(find)

# Écrit toujours un fichier de sortie, même si Gemma a échoué.
with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
    f.write(corrected)

with open(OUTPUT_FILE + ".corrections.json", "w", encoding="utf-8") as f:
    json.dump(applied, f, ensure_ascii=False, indent=2)

print(json.dumps(applied, ensure_ascii=False))
PYTHON


# ============================================================
# GEMMA PAGE PAR PAGE ET CONCATÉNATION
# ============================================================
echo
echo "============================================================"
echo "ÉTAPE 5 : CORRECTIONS GEMMA"
echo "============================================================"
echo "Gemma propose uniquement des corrections ponctuelles."
mapfile -t CLEAN_FILES < <(find "$WORK" -maxdepth 1 -type f -name 'page-*-clean.txt' -print | sort -V)
if [ "${#CLEAN_FILES[@]}" -ne "$PAGES" ]; then
    die "Nombre incorrect de pages nettoyées."
fi

: > "$FINAL"
PAGE_INDEX=0
for CLEAN in "${CLEAN_FILES[@]}"; do
    PAGE_INDEX=$((PAGE_INDEX + 1))
    PAGE_NAME=$(basename "$CLEAN" "-clean.txt")
    GEMMA_TXT="$WORK/${PAGE_NAME}-gemma.txt"
    echo
    echo "------------------------------------------------------------"
    echo "Page $PAGE_INDEX / $PAGES : $PAGE_NAME"
    echo "------------------------------------------------------------"
    "$PYTHON" "$GEMMA_SCRIPT" "$MODEL" "$CLEAN" "$GEMMA_TXT"
    [ -s "$GEMMA_TXT" ] || die "Gemma a produit un fichier vide pour $PAGE_NAME."
    echo
    echo "Corrections appliquées :"
    if [ -s "$GEMMA_TXT.corrections.json" ]; then
        cat "$GEMMA_TXT.corrections.json"
    else
        echo "[]"
    fi
    if [ "$PAGE_INDEX" -gt 1 ]; then
        printf '\n\n' >> "$FINAL"
    fi
    cat "$GEMMA_TXT" >> "$FINAL"
done

# ============================================================
# NORMALISATION FINALE LÉGÈRE
# ============================================================
"$PYTHON" - "$FINAL" <<'PYTHON'
import sys
path = sys.argv[1]
with open(path, "r", encoding="utf-8") as f:
    text = f.read()
with open(path, "w", encoding="utf-8") as f:
    f.write(text.rstrip() + "\n")
PYTHON

# ============================================================
# VALIDATION FINALE
# ============================================================
[ -s "$FINAL" ] || die "Le fichier final est vide."
if [ "$PAGE_INDEX" -ne "$PAGES" ]; then
    die "Toutes les pages n'ont pas été concaténées. Pages attendues : $PAGES ; pages traitées : $PAGE_INDEX"
fi

# Utiliser exactement le même motif générique que pour le nettoyage.
# La validation signale toute ligne ressemblant encore à un pied de page.
if ! "$PYTHON" - "$FINAL" <<'PYTHON'
import sys
import re
path = sys.argv[1]
footer_pattern = re.compile(
    r"^\s*C\s*([1-9])[\s\-–—:|]*"
    r"(?=[A-Za-zÀ-ÖØ-öø-ÿ])"
    r"[A-Za-zÀ-ÖØ-öø-ÿ0-9 .,'’()/&_\-–—:|]{1,60}?"
    r"[\s\-–—:|]*C\s*\1[\s\-–—:|]*0?2"
    r"(?:\s+\d{1,3})?\s*$",
    re.IGNORECASE,
)
with open(path, "r", encoding="utf-8") as f:
    lines = f.read().splitlines()
remaining = [(i + 1, line.strip()) for i, line in enumerate(lines) if footer_pattern.fullmatch(line.strip())]
if remaining:
    print("Références de pied de page encore présentes :")
    for number, line in remaining[:10]:
        print(f"Ligne {number} : {line}")
    sys.exit(1)
PYTHON
then
    die "Une référence de pied de page subsiste dans le fichier final."
fi

if grep -Eq '^PAGE [0-9]+$' "$FINAL"; then
    die "Un marqueur PAGE artificiel subsiste dans le fichier final."
fi

echo
echo "============================================================"
echo "OCR V5 TERMINÉ AVEC SUCCÈS"
echo "============================================================"
echo
echo "OCR PaddleOCR brut : $RAW"
echo "Texte final         : $FINAL"
echo "Répertoire temporaire : $WORK"
echo "Pages traitées : $PAGE_INDEX / $PAGES"
echo "Pieds de page supprimés : $TOTAL_FOOTERS"
echo "Numéros de page supprimés : $TOTAL_PAGE_NUMBERS"
echo "Taille du résultat :"
du -h "$FINAL"
echo
echo "Les fichiers temporaires sont conservés dans : $WORK"
echo "FIN."