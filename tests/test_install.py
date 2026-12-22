"""install.sh in a temporary HOME: launcher, file types, warnings for missing tools."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ("dirname", "readlink", "mktemp", "cat", "chmod", "mv", "mkdir", "desktop-file-validate",
         "update-desktop-database", "pdfinfo", "pdftoppm", "pdftotext", "pdffonts", "pdfimages")


@unittest.skipUnless(Path("/usr/bin/python3").is_file() and shutil.which("bash"), "bash and /usr/bin/python3 required")
class InstallTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name) / "home"
        self.home.mkdir()
        self.bin = Path(temporary.name) / "bin"
        self.bin.mkdir()
        for tool in TOOLS:
            found = shutil.which(tool)
            if found:
                (self.bin / tool).symlink_to(found)

    def install(self, enchant=None):
        """Run install.sh; ``enchant``: None (absent), "real" or the text of a fake enchant-2."""
        if enchant == "real":
            (self.bin / "enchant-2").symlink_to(shutil.which("enchant-2"))
        elif enchant:
            fake = self.bin / "enchant-2"
            fake.write_text("#!/bin/sh\n" + enchant)
            fake.chmod(0o755)
        environment = {"HOME": str(self.home), "PATH": str(self.bin), "LANG": "C.UTF-8",
                       "OCR_PADDLE_PYTHON": "/nonexistent/python"}
        return subprocess.run([shutil.which("bash"), str(ROOT / "install.sh")], env=environment,
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)

    def test_launcher_declares_the_document_types(self):
        if not (self.bin / "update-desktop-database").exists():
            self.skipTest("update-desktop-database absent")
        completed = self.install()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        desktop = self.home / ".local/share/applications/ocr.desktop"
        text = desktop.read_text()
        self.assertIn("MimeType=application/pdf;image/png;image/jpeg;image/tiff;image/bmp;image/webp;", text)
        self.assertIn('/ocr_app.py" %F', text)
        self.assertNotIn("OCRmyPDF", text)
        cache = (self.home / ".local/share/applications/mimeinfo.cache").read_text()
        self.assertIn("application/pdf=ocr.desktop;", cache)
        if shutil.which("desktop-file-validate"):
            validated = subprocess.run(["desktop-file-validate", str(desktop)], capture_output=True, text=True)
            self.assertEqual((validated.returncode, validated.stdout, validated.stderr), (0, "", ""))

    def test_missing_enchant_is_reported(self):
        completed = self.install()
        self.assertEqual(completed.returncode, 0)
        self.assertIn("enchant-2 est absent", completed.stderr)
        self.assertIn("avec des avertissements", completed.stdout)
        self.assertNotIn("ocrmypdf", completed.stderr.lower())

    def test_missing_french_dictionary_is_reported(self):
        # enchant-2 that only knows English
        completed = self.install('case "$*" in *en_US*) cat >/dev/null; exit 0;; esac\nexit 1\n')
        self.assertIn("aucun dictionnaire français", completed.stderr)
        self.assertNotIn("aucun dictionnaire anglais", completed.stderr)
        self.assertNotIn("enchant-2 est absent", completed.stderr)

    def test_dictionaries_present(self):
        if not shutil.which("enchant-2"):
            self.skipTest("enchant-2 absent")
        completed = self.install("real")
        self.assertNotIn("enchant-2", completed.stderr)
        self.assertNotIn("dictionnaire", completed.stderr)


if __name__ == "__main__":
    unittest.main()
