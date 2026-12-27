"""ocr_system.py: installation advice for each package manager; English messages everywhere."""

import ast
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import ocr_system

ROOT = Path(__file__).resolve().parents[1]


def only(*available):
    """shutil.which as on a system that has ``available`` commands only."""
    return mock.patch.object(ocr_system.shutil, "which", lambda name: f"/usr/bin/{name}" if name in available else None)


class InstallHintTest(unittest.TestCase):
    def test_command_of_each_distribution(self):
        for manager, expected in (
                ("apt", "sudo apt install enchant-2 hunspell-fr hunspell-en-us"),
                ("dnf", "sudo dnf install enchant2 hunspell-fr hunspell-en-US"),
                ("pacman", "sudo pacman -S enchant hunspell hunspell-fr hunspell-en_us"),
                ("zypper", "sudo zypper install enchant-tools myspell-fr_FR myspell-en_US")):
            with self.subTest(manager), only(manager):
                self.assertEqual(ocr_system.package_manager(), manager)
                self.assertEqual(ocr_system.install_hint("dictionaries"), expected)

    def test_unknown_distribution_gets_a_description(self):
        with only():
            self.assertIsNone(ocr_system.package_manager())
            self.assertEqual(ocr_system.install_hint("poppler", "git"),
                             "install the poppler command-line tools, Git with your package manager")

    def test_every_component_has_a_package_everywhere(self):
        for manager, (_command, packages) in ocr_system.PACKAGE_MANAGERS.items():
            self.assertEqual(set(packages), set(ocr_system.DESCRIPTIONS), manager)

    def test_command_line_used_by_the_installer(self):
        completed = subprocess.run([sys.executable, "-B", str(ROOT / "ocr_system.py"), "poppler"],
                                   capture_output=True, text=True, timeout=30)
        self.assertEqual((completed.returncode, completed.stdout.strip()), (0, ocr_system.install_hint("poppler")))


# Signs and words that only a French message would hold.
FRENCH = re.compile(r"[«»àâçèêëîïôûùœÀÉÈÊ]|é|\b(de|le|la|les|des|une|du|dans|pour|avec|est|pas|fichier|aucune?)\b", re.IGNORECASE)


def messages(module, skipped=()):
    """(line, text) of the string literals inside the functions and classes of
    ``module``, docstrings and the functions ``skipped`` left out."""
    tree = ast.parse((ROOT / module).read_text(encoding="utf-8"))
    left_out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and ast.get_docstring(node) is not None:
            left_out.add(id(node.body[0].value))
        if isinstance(node, ast.FunctionDef) and node.name in skipped:
            left_out.update(id(inner) for inner in ast.walk(node))
    for top in tree.body:
        for node in ast.walk(top):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in left_out:
                yield node.lineno, node.value


class EnglishMessagesTest(unittest.TestCase):
    """The interface is in English; French stays where it is data (word lists
    of ocr_core and ocr_layout, prompt of the LLM)."""

    def test_messages_are_in_english(self):
        for module in ("ocr_app.py", "ocr_pipeline.py", "ocr_ollama.py", "ocr_update.py", "ocr_system.py"):
            found = [(line, text) for line, text in messages(module)
                     if FRENCH.search(text) and text not in ("La", "L", "LA")]
            self.assertEqual(found, [], module)

    def test_installer_is_in_english(self):
        self.assertEqual([line for line in (ROOT / "install.sh").read_text(encoding="utf-8").splitlines()
                          if FRENCH.search(line)], [])

    def test_the_test_finds_french(self):
        self.assertTrue(FRENCH.search("Le fichier existe") and FRENCH.search("terminé") and FRENCH.search("« x »"))
        self.assertFalse(FRENCH.search("The file already exists (option --overwrite)."))


if __name__ == "__main__":
    unittest.main()
