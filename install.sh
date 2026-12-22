#!/usr/bin/env bash
# Installs (or refreshes) the "OCR" entry of the Linux Mint application menu.
# Run again after moving the folder; the in-app update runs it automatically.
set -euo pipefail

APP_DIR="$(dirname "$(readlink -f "$0")")"
PYTHON="/usr/bin/python3"
PADDLE_PYTHON="${OCR_PADDLE_PYTHON:-$HOME/paddleocr/.venv/bin/python}"
APPLICATIONS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKTOP_FILE="$APPLICATIONS_DIR/ocr.desktop"
ICON_FILE="$APP_DIR/assets/icons/ocr-256.png"

# The Exec line quotes the path; these characters would need escaping there.
case "$APP_DIR" in
    *[\"\`\$\\%]*)
        echo "Le chemin d'installation contient un caractère non pris en charge (\" \` \$ \\ %) : $APP_DIR" >&2
        exit 1
        ;;
esac

if [[ ! -x "$PYTHON" ]]; then
    echo "Python système introuvable : $PYTHON" >&2
    exit 1
fi
if ! "$PYTHON" -c 'import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk' 2>/dev/null; then
    echo "GTK3 pour Python est absent : sudo apt install python3-gi gir1.2-gtk-3.0" >&2
    exit 1
fi
for size in 16 22 24 32 48 64 96 128 256; do
    if [[ ! -s "$APP_DIR/assets/icons/ocr-${size}.png" ]]; then
        echo "Icône manquante : $APP_DIR/assets/icons/ocr-${size}.png" >&2
        exit 1
    fi
done

# Missing processing tools do not prevent the installation of the launcher,
# but they are reported now rather than at the first conversion.
warnings=0
for tool in pdfinfo pdftoppm pdftotext pdffonts pdfimages; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "Attention : $tool est absent (sudo apt install poppler-utils)." >&2
        warnings=1
    fi
done
# Dictionaries: words cut at a line end are joined with them, and the
# optional LLM correction only looks at the words they do not know.
has_dictionary() {
    local name
    for name in "$@"; do
        if printf 'maison\n' | enchant-2 -l -d "$name" >/dev/null 2>&1; then
            return 0
        fi
    done
    return 1
}
if ! command -v enchant-2 >/dev/null 2>&1; then
    echo "Attention : enchant-2 est absent : les mots coupés en fin de ligne seront recollés sans" \
         "dictionnaire et la correction LLM sera impossible (sudo apt install enchant-2 hunspell-fr" \
         "hunspell-en-us)." >&2
    warnings=1
else
    if ! has_dictionary fr_CH fr_FR fr; then
        echo "Attention : aucun dictionnaire français pour enchant-2 (sudo apt install hunspell-fr)." >&2
        warnings=1
    fi
    if ! has_dictionary en_US en_GB; then
        echo "Attention : aucun dictionnaire anglais pour enchant-2 (sudo apt install hunspell-en-us)." >&2
        warnings=1
    fi
fi
if [[ ! -x "$PADDLE_PYTHON" ]] || ! "$PADDLE_PYTHON" -c 'import paddleocr' >/dev/null 2>&1; then
    echo "Attention : PaddleOCR est introuvable avec $PADDLE_PYTHON (voir README.md)." >&2
    warnings=1
fi
if ! command -v ollama >/dev/null 2>&1; then
    echo "Attention : Ollama est absent ; seule la conversion sans LLM sera possible." >&2
    warnings=1
fi

mkdir -p "$APPLICATIONS_DIR"
temporary="$(mktemp "$APPLICATIONS_DIR/.ocr.desktop.XXXXXX")"
cat > "$temporary" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=OCR
GenericName=Extraction du texte d'un PDF
Comment=Convertit des PDF numérisés ou des images en fichiers texte (PaddleOCR, correction LLM locale facultative)
Exec=$PYTHON "$APP_DIR/ocr_app.py" %F
Icon=$ICON_FILE
Terminal=false
Categories=Office;
MimeType=application/pdf;image/png;image/jpeg;image/tiff;image/bmp;image/webp;
StartupNotify=true
StartupWMClass=OCR
Keywords=OCR;PDF;texte;PaddleOCR;Ollama;LLM;scan;
EOF
chmod 0644 "$temporary"
mv -f "$temporary" "$DESKTOP_FILE"
if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$DESKTOP_FILE"
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true
fi

echo "Lanceur installé : $DESKTOP_FILE (menu Bureautique → OCR)"
echo "Démarrage : $PYTHON $APP_DIR/ocr_app.py"
if [[ $warnings -ne 0 ]]; then
    echo "Installation terminée avec des avertissements (voir ci-dessus)."
fi
