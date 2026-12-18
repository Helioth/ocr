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
for tool in ocrmypdf unpaper pdfinfo pdftoppm; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "Attention : $tool est absent (sudo apt install ocrmypdf unpaper poppler-utils)." >&2
        warnings=1
    fi
done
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
Comment=Convertit un PDF numérisé en fichier texte (OCRmyPDF, PaddleOCR, correction par LLM local)
Exec=$PYTHON "$APP_DIR/ocr_app.py" %f
Icon=$ICON_FILE
Terminal=false
Categories=Office;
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
