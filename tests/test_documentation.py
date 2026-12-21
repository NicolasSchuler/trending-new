"""Offline checks for the links and examples readers use. Never execute shell snippets."""

import json
import re
import shlex
import tomllib
import unittest
from contextlib import redirect_stdout
from functools import cache
from importlib.metadata import version
from io import StringIO
from pathlib import Path
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from docs import demo, options
from tests.support import repository
from trending_new import arguments, render

_ROOT = Path(__file__).resolve().parents[1]
_USER_PAGES = (
    _ROOT / "README.md",
    _ROOT / "llms.txt",
    *sorted((_ROOT / "docs").glob("*.md")),
)


@cache
def _page(path: Path) -> BeautifulSoup:
    """Read both Markdown and embedded HTML, including the README navigation."""
    html = MarkdownIt().enable("table").render(path.read_text(encoding="utf-8"))
    return BeautifulSoup(html, "html.parser")


def _anchors(path: Path) -> set[str]:
    """Match GitHub's slugs for the simple, distinct headings linked in these docs."""
    return {
        re.sub(r"[^\w -]", "", heading.get_text().lower()).replace(" ", "-")
        for heading in _page(path).select("h1, h2, h3, h4, h5, h6")
    }


_REPO_PREFIXES = (
    "https://github.com/NicolasSchuler/trending-new/blob/main/",
    "https://raw.githubusercontent.com/NicolasSchuler/trending-new/main/",
)


class DocumentationTests(unittest.TestCase):
    """Check user-facing examples against local files and the real CLI contracts."""

    def test_local_links_and_images_resolve(self):
        for path in (
            *_USER_PAGES,
            _ROOT / "ARCHITECTURE.md",
            _ROOT / "CONTRIBUTING.md",
            _ROOT / "CHANGELOG.md",
        ):
            for element in _page(path).select("a[href], img[src]"):
                raw = str(element.get("href") or element.get("src"))
                link = urlsplit(raw)
                if link.scheme or link.netloc:
                    repo_rel = next(
                        (
                            raw.removeprefix(prefix)
                            for prefix in _REPO_PREFIXES
                            if raw.startswith(prefix)
                        ),
                        None,
                    )
                    if repo_rel is None:
                        continue
                    rel_link = urlsplit(repo_rel)
                    with self.subTest(page=path.name, link=raw):
                        target = (_ROOT / unquote(rel_link.path)).resolve()
                        self.assertTrue(target.is_file(), f"Missing file {target}")
                        if rel_link.fragment:
                            self.assertIn(unquote(rel_link.fragment), _anchors(target))
                    continue
                with self.subTest(page=path.name, link=link.geturl()):
                    target = (path.parent / unquote(link.path)).resolve() if link.path else path
                    self.assertTrue(target.is_file(), f"Missing file {target}")
                    if link.fragment:
                        self.assertIn(unquote(link.fragment), _anchors(target))

    def test_readme_uses_absolute_links_for_pypi(self):
        for element in _page(_ROOT / "README.md").select("a[href], img[src]"):
            raw = str(element.get("href") or element.get("src"))
            link = urlsplit(raw)
            if (
                element.name == "a"
                and not (link.scheme or link.netloc or link.path)
                and link.fragment
            ):
                continue  # Same-page fragment anchors (e.g. #quick-start) work on PyPI.
            with self.subTest(link=raw):
                self.assertEqual(link.scheme, "https")
                self.assertTrue(link.netloc)
                if element.name == "img":
                    self.assertFalse(
                        raw.startswith("https://github.com/NicolasSchuler/trending-new/blob/"),
                        "Use raw.githubusercontent.com for repository images on PyPI",
                    )

    def test_the_options_page_follows_from_the_command_grammar(self):
        self.assertEqual(
            (_ROOT / "docs/options.md").read_text(encoding="utf-8"),
            options.page(),
            "The page is out of date; run `just options`",
        )

    def test_the_readme_picture_shows_the_current_output(self):
        lock = tomllib.loads((_ROOT / "uv.lock").read_text(encoding="utf-8"))
        locked = next(
            package["version"] for package in lock["package"] if package["name"] == "rich"
        )
        if version("rich") != locked:
            self.skipTest(f"the picture is drawn with rich {locked}")

        self.assertTrue(
            (_ROOT / "docs/demo.svg").read_text(encoding="utf-8") == demo.picture(),
            "The picture is out of date; see “The README picture” in CONTRIBUTING.md",
        )

    def test_documented_commands_parse(self):
        # Match the CLI inside a shell example, stopping at redirection or a pipeline.
        command = re.compile(r'\btrending-new"? +([-a-z][^\n|>)&]*)')
        for path in _USER_PAGES:
            for code in _page(path).select("code"):
                for example in command.findall(code.get_text()):
                    with self.subTest(page=path.name, arguments=example):
                        words = shlex.split(example)
                        self.assertNotIn("#", words, "Keep comments outside copyable commands")
                        with redirect_stdout(StringIO()):
                            try:
                                arguments.parse_arguments(words)
                            except SystemExit as error:
                                self.assertEqual(error.code, 0)  # --help and --version

    def test_first_check_in_readme_is_a_preview(self):
        blocks = _page(_ROOT / "README.md").select("pre code.language-bash")
        checks = [shlex.split(block.get_text()) for block in blocks]
        first = next(words for words in checks if words[0] == "trending-new")
        command = arguments.parse_arguments(first[1:])
        if not isinstance(command, arguments.FetchCommand):
            self.fail("Expected a check of GitHub Trending")
        self.assertFalse(command.request.record)

    def test_json_examples_have_the_public_fields_for_both_kinds(self):
        expected = json.loads(render.json_text([repository("owner/project")], also_listed={}))[0]
        kinds = set()
        for code in _page(_ROOT / "docs/reference.md").select("pre code.language-json"):
            entries = json.loads(code.get_text())
            self.assertIsInstance(entries, list)
            for entry in entries:
                self.assertEqual(entry.keys(), expected.keys())
                kinds.add(entry["kind"])
        self.assertEqual(kinds, {"repository", "developer"})
