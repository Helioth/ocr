"""Update of the installed Git checkout from GitHub (standard library only).

The application is installed as a clone of its GitHub repository.  An update
is a fast-forward of the current branch to its counterpart on ``origin``:
it never merges, rebases or discards anything.  It is refused when tracked
files were modified locally or when the local branch has commits that are
not on GitHub.
"""

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


class UpdateError(Exception):
    """The check or the update could not be done; the message is for the user.

    ``code_updated`` is True when the new version is in place but a later
    step (the launcher installation) failed: a restart is still useful.
    """

    def __init__(self, message, code_updated=False):
        super().__init__(message)
        self.code_updated = code_updated


def _run_git(root, args, timeout):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    try:
        return subprocess.run(
            ["git", "-C", str(root), *args], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, errors="replace", timeout=timeout, env=env,
        )
    except FileNotFoundError:
        raise UpdateError("Git n'est pas installé (sudo apt install git).") from None
    except subprocess.TimeoutExpired:
        raise UpdateError(f"git {args[0]} : délai dépassé ({timeout} s).") from None
    except OSError as exc:
        raise UpdateError(f"git {args[0]} : {exc}") from None


def git(root, *args, timeout=30):
    completed = _run_git(root, args, timeout)
    if completed.returncode:
        detail = (completed.stderr or completed.stdout).strip()
        raise UpdateError(f"git {args[0]} a échoué : {detail or 'code ' + str(completed.returncode)}")
    # rstrip only: the first column of « git status --porcelain » may be a space.
    return completed.stdout.rstrip()


def _is_ancestor(root, older, newer):
    result = _run_git(root, ["merge-base", "--is-ancestor", older, newer], 30)
    if result.returncode not in (0, 1):
        raise UpdateError(f"git merge-base a échoué : {result.stderr.strip()}")
    return result.returncode == 0


def version_in_source(text):
    match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text or "", re.MULTILINE)
    return match.group(1) if match else None


def modified_files(root):
    """Tracked files modified locally (untracked files are ignored)."""
    output = git(root, "status", "--porcelain", "--untracked-files=no")
    return [line[3:] for line in output.splitlines() if len(line) > 3]


@dataclass
class InstalledState:
    is_git: bool
    commit: str = ""
    date: str = ""


def installed_state(root):
    """Short commit hash and date of the installed version, if it is a clone."""
    root = Path(root)
    if not (root / ".git").exists():
        return InstalledState(False)
    try:
        commit, date = git(root, "log", "-1", "--format=%h|%cd", "--date=format:%d.%m.%Y").split("|", 1)
    except (UpdateError, ValueError, OSError):
        return InstalledState(True)
    return InstalledState(True, commit, date)


@dataclass
class UpdateCheck:
    branch: str
    local: str
    remote: str
    commits: list = field(default_factory=list)   # subjects, newest first
    remote_version: str = None
    dirty: list = field(default_factory=list)     # locally modified tracked files
    ahead: bool = False                           # local commits not on GitHub

    @property
    def available(self):
        return self.local != self.remote and not self.ahead


def check(root, fetch_timeout=90):
    """Fetch ``origin`` and compare the current branch with it."""
    root = Path(root).resolve()
    if not (root / ".git").exists():
        raise UpdateError(
            f"{root} n'est pas un clone Git : la mise à jour intégrée est impossible. "
            "Réinstalle l'application avec « git clone »."
        )
    branch = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if branch == "HEAD":
        raise UpdateError("Le dépôt n'est sur aucune branche (HEAD détachée).")
    try:
        git(root, "fetch", "--prune", "origin", timeout=fetch_timeout)
    except UpdateError as exc:
        raise UpdateError(f"Impossible de joindre GitHub. {exc}") from None
    local = git(root, "rev-parse", "HEAD")
    try:
        remote = git(root, "rev-parse", "--verify", f"refs/remotes/origin/{branch}^{{commit}}")
    except UpdateError:
        raise UpdateError(f"La branche « {branch} » n'existe pas sur GitHub.") from None
    dirty = modified_files(root)
    result = UpdateCheck(branch=branch, local=local, remote=remote, dirty=dirty)
    if local == remote:
        return result
    if _is_ancestor(root, remote, local):
        result.ahead = True
        return result
    if not _is_ancestor(root, local, remote):
        raise UpdateError(
            "La version locale et celle de GitHub ont divergé (commits locaux non publiés) ; "
            "aucune mise à jour automatique n'est possible."
        )
    subjects = git(root, "log", "--format=%s", f"{local}..{remote}")
    result.commits = [s for s in subjects.splitlines() if s.strip()]
    try:
        result.remote_version = version_in_source(git(root, "show", f"{remote}:ocr_version.py"))
    except UpdateError:
        result.remote_version = None
    return result


def apply(root, checked, install=True):
    """Fast-forward to the commit found by ``check`` and refresh the launcher.

    Returns the new short commit hash.
    """
    root = Path(root).resolve()  # install.sh is run with root as working directory
    if not checked.available:
        raise UpdateError("Aucune mise à jour à installer.")
    dirty = modified_files(root)
    if dirty:
        raise UpdateError(
            "Mise à jour suspendue : des fichiers de l'application ont été modifiés localement "
            "(" + ", ".join(dirty[:5]) + ("…" if len(dirty) > 5 else "") + "). "
            "Ils doivent être sauvegardés ou annulés avant la mise à jour."
        )
    if git(root, "rev-parse", "HEAD") != checked.local:
        raise UpdateError("Le dépôt local a changé depuis la vérification ; relance la recherche.")
    git(root, "merge", "--ff-only", checked.remote, timeout=120)
    if install:
        script = root / "install.sh"
        try:
            completed = subprocess.run(
                ["bash", str(script)], cwd=root, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=120,
            )
        except subprocess.TimeoutExpired:
            raise UpdateError("Le code est à jour, mais install.sh ne s'est pas terminé.",
                              code_updated=True) from None
        except OSError as exc:
            raise UpdateError(f"Le code est à jour, mais install.sh n'a pas pu être lancé ({exc}).",
                              code_updated=True) from None
        if completed.returncode:
            raise UpdateError(
                "Le code est à jour, mais la réinstallation du lanceur a échoué : "
                + (completed.stderr.strip() or completed.stdout.strip()),
                code_updated=True,
            )
    return git(root, "rev-parse", "--short", "HEAD")
