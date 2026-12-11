"""Tests for the `trending-new` launcher at the root of a source checkout.

Each test builds a throwaway checkout with a copy of the launcher and of the package, whose
version is changed to a marker so that the output shows which copy ran.
"""

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import venv
from pathlib import Path

import bs4
import requests
import rich

CHECKOUT = Path(__file__).resolve().parents[1]
LAUNCHER = CHECKOUT / "trending-new"
MARKER_VERSION = "0.0.0+launcher.test"
STANDARD_MODULES = {"os", "sys", "pathlib"}
OLDEST_GRAMMAR = (3, 7)
"""The oldest Python grammar that `ast.parse` can check against."""


def is_older_python(interpreter: str) -> bool:
    """Return whether `interpreter` runs and is older than the package supports."""
    try:
        check = subprocess.run(
            [interpreter, "-c", "import sys; raise SystemExit(sys.version_info >= (3, 11))"],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except OSError:
        return False
    return check.returncode == 0


def older_python() -> str | None:
    """Return a Python interpreter older than the package supports, if one is installed."""
    candidates = [shutil.which(f"python3.{minor}") for minor in range(6, 11)]
    # On macOS `/usr/bin/python3` is a stub that offers to install the developer tools
    # when they are missing, so the interpreter inside those tools is asked directly.
    candidates.append(
        "/Library/Developer/CommandLineTools/usr/bin/python3"
        if sys.platform == "darwin"
        else "/usr/bin/python3"
    )
    for candidate in candidates:
        if candidate and Path(candidate).exists() and is_older_python(candidate):
            return candidate
    return None


def dependency_path() -> str:
    """Return a `PYTHONPATH` under which the dependencies of the tool can be imported."""
    directories = {
        str(Path(module.__file__).parents[1]) for module in (bs4, requests, rich) if module.__file__
    }
    return os.pathsep.join(sorted(directories))


class LauncherTests(unittest.TestCase):
    """Tests that the launcher starts the tool however it is reached."""

    def setUp(self):
        """Build a checkout that holds the launcher and a marked copy of the package."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        # Resolved, because the launcher reports the checkout by its real path.
        self.checkout = Path(directory.name).resolve() / "checkout"
        package = self.checkout / "src" / "trending_new"
        shutil.copytree(
            CHECKOUT / "src" / "trending_new", package, ignore=shutil.ignore_patterns("__pycache__")
        )
        # Only the version changes, so the copy keeps whatever else the package defines.
        init = package / "__init__.py"
        marked, replaced = re.subn(
            r'^__version__ = ".*"$',
            f'__version__ = "{MARKER_VERSION}"',
            init.read_text(encoding="utf-8"),
            flags=re.MULTILINE,
        )
        self.assertEqual(replaced, 1, "the package must define __version__ on one line")
        init.write_text(marked, encoding="utf-8")
        self.launcher = self.checkout / "trending-new"
        shutil.copy2(LAUNCHER, self.launcher)

    def create_environment(self) -> None:
        """Give the checkout a `.venv` that has an interpreter but none of the dependencies."""
        venv.EnvBuilder(symlinks=True, with_pip=False).create(self.checkout / ".venv")

    def launch(
        self, interpreter: str, *, with_dependencies: bool, argument: str = "--version"
    ) -> subprocess.CompletedProcess[str]:
        """Run a command through a symlink to the launcher.

        Args:
            interpreter: The Python that starts the launcher, as `python3` on `PATH` would.
            with_dependencies: Whether the packages of the interpreter running the tests are
                made importable, standing in for an environment that `uv sync` has filled.
            argument: The argument to pass to the launcher.
        """
        link = self.checkout.parent / "bin" / "trending-new"
        link.parent.mkdir(exist_ok=True)
        if not link.exists():
            link.symlink_to(self.launcher)
        environment = {
            name: value
            for name, value in os.environ.items()
            if name not in ("PYTHONPATH", "PYTHONHOME")
        }
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["XDG_DATA_HOME"] = str(self.checkout / "state")
        if with_dependencies:
            environment["PYTHONPATH"] = dependency_path()
        return subprocess.run(
            [interpreter, str(link), argument],
            env=environment,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )

    def test_uses_only_what_old_pythons_have_before_handing_over(self):
        source = LAUNCHER.read_text(encoding="utf-8")
        tree = ast.parse(source, feature_version=OLDEST_GRAMMAR)
        imported = {
            alias.name.split(".")[0] if isinstance(node, ast.Import) else node.module
            for node in tree.body
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in node.names
        }

        self.assertEqual(source.splitlines()[0], "#!/usr/bin/env python3")
        self.assertTrue(os.access(LAUNCHER, os.X_OK))
        self.assertEqual(imported, STANDARD_MODULES)
        self.assertNotIn("JoinedStr", ast.dump(tree), "f-strings need Python 3.6")

    def test_runs_the_package_of_its_own_checkout_through_a_symlink(self):
        # A local command should not import either network dependency.
        for module in ("requests", "bs4"):
            (self.checkout / "src" / f"{module}.py").write_text(
                'raise AssertionError("unexpected import")', encoding="utf-8"
            )
        result = self.launch(sys.executable, with_dependencies=True)

        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (0, f"trending-new {MARKER_VERSION}\n", ""),
        )

    def test_missing_fetch_dependency_still_gives_the_checkout_setup_hint(self):
        (self.checkout / "src" / "requests.py").write_text(
            'raise ModuleNotFoundError("missing requests")', encoding="utf-8"
        )
        result = self.launch(sys.executable, with_dependencies=True, argument="--peek")
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertEqual(
            result.stderr,
            "trending-new cannot start: missing requests. "
            f"Run `uv sync` in {self.checkout} to set up its environment.\n",
        )

    def test_hands_over_to_the_environment_of_the_checkout(self):
        self.create_environment()

        result = self.launch(sys.executable, with_dependencies=False)

        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertRegex(
            result.stderr,
            r"^trending-new cannot start: No module named '\w+'\. "
            rf"Run `uv sync` in {re.escape(str(self.checkout))} to set up its environment\.\n$",
            "the environment's interpreter, which lacks the dependencies, must be the one running",
        )

    def test_environment_that_python_does_not_use_is_reported_instead_of_tried_forever(self):
        self.create_environment()
        (self.checkout / ".venv" / "pyvenv.cfg").unlink()

        result = self.launch(sys.executable, with_dependencies=False)

        self.assertEqual(result.returncode, 1)
        self.assertRegex(result.stderr, r"^trending-new cannot start: No module named '\w+'\. ")

    def test_old_python_hands_over_to_the_environment_of_the_checkout(self):
        old_python = older_python()
        if old_python is None:
            self.skipTest("no Python older than 3.11 is installed")
        self.create_environment()

        result = self.launch(old_python, with_dependencies=True)

        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (0, f"trending-new {MARKER_VERSION}\n", ""),
        )

    def test_old_python_without_an_environment_says_what_to_do(self):
        old_python = older_python()
        if old_python is None:
            self.skipTest("no Python older than 3.11 is installed")

        result = self.launch(old_python, with_dependencies=False)

        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertRegex(
            result.stderr,
            r"^trending-new needs Python 3\.11 or newer, but this is Python 3\.\d+\. "
            rf"Run `uv sync` in {re.escape(str(self.checkout))} to set up its environment\.\n$",
        )


if __name__ == "__main__":
    unittest.main()
