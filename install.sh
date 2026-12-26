#!/usr/bin/env bash
# Installs (or refreshes) the "OCR" entry of the application menu.
# Run again after moving the folder; the in-app update runs it automatically.
# Nothing is installed outside the home folder, and no package either: what
# is missing is only reported, with the command of the distribution in use.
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
        echo "The installation path holds an unsupported character (\" \` \$ \\ %): $APP_DIR" >&2
        exit 1
        ;;
esac

if [[ ! -x "$PYTHON" ]]; then
    echo "System Python not found: $PYTHON" >&2
    exit 1
fi
# The command (or the description) that installs what is missing here.
hint() {
    "$PYTHON" -B "$APP_DIR/ocr_system.py" "$@"
}
if ! "$PYTHON" -c 'import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk' 2>/dev/null; then
    echo "GTK 3 for Python is missing: $(hint gtk)" >&2
    exit 1
fi
for size in 16 22 24 32 48 64 96 128 256; do
    if [[ ! -s "$APP_DIR/assets/icons/ocr-${size}.png" ]]; then
        echo "Missing icon: $APP_DIR/assets/icons/ocr-${size}.png" >&2
        exit 1
    fi
done

# Missing processing tools do not prevent the installation of the launcher,
# but they are reported now rather than at the first conversion.
warnings=0
for tool in pdfinfo pdftoppm pdftotext pdffonts pdfimages; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "Warning: $tool is missing ($(hint poppler))." >&2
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
    echo "Warning: enchant-2 is missing: words cut at a line end will be joined without a dictionary," \
         "and the LLM correction will not be possible ($(hint dictionaries))." >&2
    warnings=1
else
    if ! has_dictionary fr_CH fr_FR fr; then
        echo "Warning: no French dictionary for enchant-2 ($(hint french))." >&2
        warnings=1
    fi
    if ! has_dictionary en_US en_GB; then
        echo "Warning: no English dictionary for enchant-2 ($(hint english))." >&2
        warnings=1
    fi
fi
if [[ ! -x "$PADDLE_PYTHON" ]] || ! "$PADDLE_PYTHON" -c 'import paddleocr' >/dev/null 2>&1; then
    echo "Warning: PaddleOCR was not found with $PADDLE_PYTHON (see README.md)." >&2
    warnings=1
fi
if ! command -v ollama >/dev/null 2>&1; then
    echo "Warning: Ollama is missing; only the conversion without LLM will be possible." >&2
    warnings=1
fi

mkdir -p "$APPLICATIONS_DIR"
temporary="$(mktemp "$APPLICATIONS_DIR/.ocr.desktop.XXXXXX")"
cat > "$temporary" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=OCR
GenericName=Text extraction from scanned documents
Comment=Converts scanned PDFs or images to text files (PaddleOCR, optional local LLM correction)
Exec=$PYTHON "$APP_DIR/ocr_app.py" %F
Icon=$ICON_FILE
Terminal=false
Categories=Office;
MimeType=application/pdf;image/png;image/jpeg;image/tiff;image/bmp;image/webp;
StartupNotify=true
StartupWMClass=OCR
Keywords=OCR;PDF;text;PaddleOCR;Ollama;LLM;scan;
EOF
chmod 0644 "$temporary"
mv -f "$temporary" "$DESKTOP_FILE"
if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$DESKTOP_FILE"
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true
fi

echo "Launcher installed: $DESKTOP_FILE (application menu, Office → OCR)"
echo "To start it: $PYTHON $APP_DIR/ocr_app.py"
if [[ $warnings -ne 0 ]]; then
    echo "Installation finished with warnings (see above)."
fi
