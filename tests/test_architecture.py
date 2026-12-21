"""Compare the code with the rules that `ARCHITECTURE.md` and `AGENTS.md` state."""

import ast
import re
import subprocess
import sys
import tokenize
import unittest
from collections.abc import Iterator
from graphlib import TopologicalSorter
from pathlib import Path
from typing import NamedTuple

from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from tests.support import StateTestCase

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src/trending_new"
MODULES = {path.stem: path for path in PACKAGE.glob("*.py")}
LAUNCHER = ROOT / "trending-new"


class Documented(NamedTuple):
    """What the module map says about one module."""

    layer: str
    imports: set[str]


def module_map() -> dict[str, Documented]:
    """Read the table of modules in `ARCHITECTURE.md`."""
    text = (ROOT / "ARCHITECTURE.md").read_text(encoding="utf-8")
    page = BeautifulSoup(MarkdownIt().enable("table").render(text), "html.parser")
    documented = {}
    for row in page.select("tbody tr"):
        layer, modules, _, imports = row.select("td")
        for module in modules.select("code"):
            names = {name.get_text() for name in imports.select("code")}
            documented[module.get_text()] = Documented(layer.get_text(), names)
    return documented


def imported_names(source: str) -> Iterator[str]:
    """Yield the full name of everything that a module imports, wherever the import stands."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (name.name for name in node.names)
        elif isinstance(node, ast.ImportFrom):
            origin = "." * node.level + (node.module or "")
            yield from (f"{origin}.{name.name}" for name in node.names)


def actual_imports(source: str) -> set[str]:
    """Return the modules of this package and the other packages that a module imports."""
    found = set()
    for name in imported_names(source):
        package, _, rest = name.partition(".")
        if package == "trending_new":
            module = rest.partition(".")[0]
            found.add(module if module in MODULES else "__init__")
        elif package not in sys.stdlib_module_names:
            found.add(package)
    return found


class ModuleMapTests(unittest.TestCase):
    """Tests that the module map in `ARCHITECTURE.md` describes the code."""

    def test_every_module_imports_exactly_what_the_map_says(self):
        documented = module_map()

        self.assertEqual(documented.keys(), {*MODULES, LAUNCHER.name})
        for name, (_, imports) in documented.items():
            with self.subTest(module=name):
                source = MODULES.get(name, LAUNCHER).read_text(encoding="utf-8")
                self.assertEqual(actual_imports(source), imports)

    def test_dependencies_flow_downward_without_cycles(self):
        documented = module_map()

        for name, (layer, imports) in documented.items():
            for imported in imports & documented.keys():
                with self.subTest(module=name, imported=imported):
                    self.assertLessEqual(documented[imported].layer, layer)
        TopologicalSorter({name: row.imports for name, row in documented.items()}).prepare()


class StartupTests(StateTestCase):
    """Tests that a command loads only what it needs."""

    def test_local_commands_load_no_http_client_or_parser(self):
        program = (
            "import sys\n"
            "from trending_new import cli\n"
            "try:\n"
            "    cli.main(sys.argv[1:])\n"
            "finally:\n"
            "    print('loaded', *{'bs4', 'requests', 'trending_new.fetch'} & {*sys.modules})\n"
        )
        commands = (["--version"], ["history"], ["forget", "a/b"], ["completion", "bash"])
        for arguments in commands:
            with self.subTest(arguments=arguments):
                finished = subprocess.run(
                    [sys.executable, "-c", program, *arguments],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertEqual(finished.stdout.splitlines()[-1:], ["loaded"], finished)


class SuppressionTests(unittest.TestCase):
    """Tests that every silenced check says why."""

    def test_every_suppression_names_its_rule_and_a_reason(self):
        suppression = re.compile(r"# (noqa|type: ignore|pyrefly: ignore)")
        explained = re.compile(r"# (noqa: [A-Z]+\d+|pyrefly: ignore\[[a-z-]+\]) - \S.*")
        files = [
            LAUNCHER,
            *(path for top in ("src", "tests", "docs") for path in (ROOT / top).rglob("*.py")),
        ]
        found = 0
        for path in files:
            with path.open("rb") as file:
                comments = [
                    token
                    for token in tokenize.tokenize(file.readline)
                    if token.type == tokenize.COMMENT and suppression.match(token.string)
                ]
            found += len(comments)
            for comment in comments:
                with self.subTest(file=path.name, line=comment.start[0]):
                    self.assertRegex(comment.string, explained)
        self.assertGreater(found, 0)


if __name__ == "__main__":
    unittest.main()
