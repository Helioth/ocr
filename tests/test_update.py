"""Tests of the GitHub update logic with local repositories."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ocr_update  # noqa: E402

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
    "GIT_CONFIG_NOSYSTEM": "1",
}


def run(*args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)


class UpdateTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, GIT_ENV)
        patcher.start()
        self.addCleanup(patcher.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.remote = base / "remote.git"
        self.dev = base / "dev"
        self.installed = base / "installed"
        run("git", "init", "--bare", "-b", "main", str(self.remote), cwd=base)
        run("git", "init", "-b", "main", str(self.dev), cwd=base)
        self.commit("ocr_version.py", 'APP_VERSION = "1.0.0"\n', "1.0.0")
        (self.dev / "install.sh").write_text('echo installed > "$(dirname "$0")/installed.marker"\n')
        self.commit(".gitignore", "installed.marker\n", "install script")
        run("git", "remote", "add", "origin", str(self.remote), cwd=self.dev)
        run("git", "push", "-u", "origin", "main", cwd=self.dev)
        run("git", "clone", str(self.remote), str(self.installed), cwd=base)

    def commit(self, name, content, message):
        (self.dev / name).write_text(content)
        run("git", "add", "-A", cwd=self.dev)
        run("git", "commit", "-m", message, cwd=self.dev)

    def publish(self, version="1.1.0"):
        self.commit("feature.txt", "new\n", "Nouvelle fonction")
        self.commit("ocr_version.py", f'APP_VERSION = "{version}"\n', version)
        run("git", "push", cwd=self.dev)

    def test_up_to_date(self):
        result = ocr_update.check(self.installed)
        self.assertFalse(result.available)
        self.assertFalse(result.ahead)
        self.assertEqual(result.local, result.remote)

    def test_available_and_apply(self):
        self.publish()
        result = ocr_update.check(self.installed)
        self.assertTrue(result.available)
        self.assertEqual(result.commits, ["1.1.0", "Nouvelle fonction"])
        self.assertEqual(result.remote_version, "1.1.0")
        commit = ocr_update.apply(self.installed, result)
        self.assertEqual((self.installed / "feature.txt").read_text(), "new\n")
        self.assertTrue((self.installed / "installed.marker").is_file(), "install.sh must run")
        self.assertTrue(result.remote.startswith(commit))
        self.assertFalse(ocr_update.check(self.installed).available)

    def test_relative_path(self):
        self.publish()
        previous = os.getcwd()
        os.chdir(self.installed.parent)
        self.addCleanup(os.chdir, previous)
        result = ocr_update.check("installed")
        self.assertTrue(result.available)
        ocr_update.apply("installed", result)
        self.assertTrue((self.installed / "installed.marker").is_file(), "install.sh must run")

    def test_dirty_tracked_file_blocks(self):
        self.publish()
        (self.installed / "ocr_version.py").write_text("modifié\n")
        result = ocr_update.check(self.installed)
        self.assertEqual(result.dirty, ["ocr_version.py"])
        with self.assertRaises(ocr_update.UpdateError) as caught:
            ocr_update.apply(self.installed, result)
        self.assertIn("ocr_version.py", str(caught.exception))
        self.assertEqual((self.installed / "ocr_version.py").read_text(), "modifié\n")

    def test_untracked_file_does_not_block(self):
        self.publish()
        (self.installed / "notes.txt").write_text("à moi\n")
        result = ocr_update.check(self.installed)
        self.assertEqual(result.dirty, [])
        ocr_update.apply(self.installed, result, install=False)
        self.assertEqual((self.installed / "notes.txt").read_text(), "à moi\n")

    def test_local_commits_ahead(self):
        (self.installed / "local.txt").write_text("x")
        run("git", "add", "local.txt", cwd=self.installed)
        run("git", "commit", "-m", "local", cwd=self.installed)
        result = ocr_update.check(self.installed)
        self.assertTrue(result.ahead)
        self.assertFalse(result.available)

    def test_diverged(self):
        self.publish()
        (self.installed / "local.txt").write_text("x")
        run("git", "add", "local.txt", cwd=self.installed)
        run("git", "commit", "-m", "local", cwd=self.installed)
        with self.assertRaisesRegex(ocr_update.UpdateError, "divergé"):
            ocr_update.check(self.installed)

    def test_head_moved_since_check(self):
        self.publish()
        result = ocr_update.check(self.installed)
        run("git", "pull", "--ff-only", cwd=self.installed)
        with self.assertRaisesRegex(ocr_update.UpdateError, "changé depuis la vérification"):
            ocr_update.apply(self.installed, result, install=False)

    def test_install_failure_is_reported(self):
        (self.dev / "install.sh").write_text("echo boom >&2; exit 3\n")
        self.publish()
        result = ocr_update.check(self.installed)
        with self.assertRaisesRegex(ocr_update.UpdateError, "boom") as caught:
            ocr_update.apply(self.installed, result)
        self.assertTrue(caught.exception.code_updated, "the new code is in place: a restart is useful")
        self.assertEqual((self.installed / "feature.txt").read_text(), "new\n")

    def test_git_timeout_becomes_update_error(self):
        self.publish()
        with mock.patch.object(ocr_update.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired(["git"], 30)):
            with self.assertRaisesRegex(ocr_update.UpdateError, "délai dépassé"):
                ocr_update._is_ancestor(self.installed, "a", "b")
        result = ocr_update.check(self.installed)
        with self.assertRaises(ocr_update.UpdateError) as caught:
            with mock.patch.object(ocr_update, "modified_files", return_value=["x"]):
                ocr_update.apply(self.installed, result)
        self.assertFalse(caught.exception.code_updated)

    def test_unreachable_remote(self):
        run("git", "remote", "set-url", "origin", str(self.remote) + "-absent", cwd=self.installed)
        with self.assertRaisesRegex(ocr_update.UpdateError, "Impossible de joindre GitHub"):
            ocr_update.check(self.installed)

    def test_not_a_clone_and_detached_head(self):
        with self.assertRaisesRegex(ocr_update.UpdateError, "clone Git"):
            ocr_update.check(self.installed / "absent")
        run("git", "checkout", "--detach", cwd=self.installed)
        with self.assertRaisesRegex(ocr_update.UpdateError, "détachée"):
            ocr_update.check(self.installed)

    def test_installed_state(self):
        state = ocr_update.installed_state(self.installed)
        self.assertTrue(state.is_git)
        self.assertRegex(state.commit, r"^[0-9a-f]{7,}$")
        self.assertRegex(state.date, r"^\d\d\.\d\d\.\d{4}$")
        self.assertFalse(ocr_update.installed_state(self.installed / "absent").is_git)

    def test_version_in_source(self):
        self.assertEqual(ocr_update.version_in_source('X = 1\nAPP_VERSION = "2.3.4"\n'), "2.3.4")
        self.assertIsNone(ocr_update.version_in_source("rien"))


if __name__ == "__main__":
    unittest.main()
