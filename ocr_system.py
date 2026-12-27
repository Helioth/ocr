#!/usr/bin/env python3
"""Installation advice for the Linux distribution in use (standard library only).

The application needs a few system packages whose names differ from one
distribution to another.  The package manager found on the system decides
which command is shown; without a known one, the packages are described in
plain words.  Nothing is ever installed from here.

install.sh uses it too: ``ocr_system.py poppler dictionaries``.
"""

import shutil
import sys

# Package manager executable -> (install command, {component: packages}).
PACKAGE_MANAGERS = {
    "apt": ("sudo apt install", {
        "gtk": "python3-gi gir1.2-gtk-3.0",
        "poppler": "poppler-utils",
        "enchant": "enchant-2",
        "french": "hunspell-fr",
        "english": "hunspell-en-us",
        "git": "git",
    }),
    "dnf": ("sudo dnf install", {
        "gtk": "python3-gobject gtk3",
        "poppler": "poppler-utils",
        "enchant": "enchant2",
        "french": "hunspell-fr",
        "english": "hunspell-en-US",
        "git": "git",
    }),
    "pacman": ("sudo pacman -S", {
        "gtk": "python-gobject gtk3",
        "poppler": "poppler",
        "enchant": "enchant hunspell",  # optional for enchant there, but it cannot read a dictionary without it
        "french": "hunspell-fr",
        "english": "hunspell-en_us",
        "git": "git",
    }),
    "zypper": ("sudo zypper install", {
        "gtk": "python3-gobject python3-gobject-Gdk typelib-1_0-Gtk-3_0",
        "poppler": "poppler-tools",
        "enchant": "enchant-tools",
        "french": "myspell-fr_FR",
        "english": "myspell-en_US",
        "git": "git",
    }),
}
DESCRIPTIONS = {
    "gtk": "GTK 3 for Python (PyGObject)",
    "poppler": "the poppler command-line tools",
    "enchant": "the enchant-2 command",
    "french": "a French hunspell dictionary",
    "english": "an English hunspell dictionary",
    "git": "Git",
}
GROUPS = {"dictionaries": ("enchant", "french", "english")}


def package_manager():
    """Name of the package manager of this system, or None if it is not a known one."""
    return next((name for name in PACKAGE_MANAGERS if shutil.which(name)), None)


def install_hint(*components):
    """What to do to install ``components``: a command, or a plain description.

    A component is a key of DESCRIPTIONS or of GROUPS.
    """
    names = [name for component in components for name in GROUPS.get(component, (component,))]
    manager = package_manager()
    if manager is None:
        return "install " + ", ".join(DESCRIPTIONS[name] for name in names) + " with your package manager"
    command, packages = PACKAGE_MANAGERS[manager]
    return f"{command} {' '.join(packages[name] for name in names)}"


if __name__ == "__main__":
    print(install_hint(*sys.argv[1:]))
