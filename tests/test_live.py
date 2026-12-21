"""Smoke tests against the live GitHub Trending and Best GitHub Repos pages.

They need network access and run only when `TRENDING_NEW_LIVE=1` is set. Each run uses
`--peek` and a temporary `XDG_DATA_HOME`, so no state is recorded.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(
    os.environ.get("TRENDING_NEW_LIVE") == "1",
    "set TRENDING_NEW_LIVE=1 to query live upstream pages",
)
class LiveSmokeTests(unittest.TestCase):
    """Tests that the page parsers still match what the upstream sites serve."""

    def run_tool(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        """Run the tool against live sources with `--json --peek` and temporary state.

        A check succeeds without the pages that it could not read, so a page that is missing
        fails the test here.
        """
        with tempfile.TemporaryDirectory() as data_home:
            environment = os.environ.copy()
            environment["XDG_DATA_HOME"] = data_home
            result = subprocess.run(
                [sys.executable, "-m", "trending_new", *arguments, "--json", "--peek"],
                env=environment,
                text=True,
                capture_output=True,
                timeout=120,
                check=False,
            )
        self.assertNotIn("Could not check", result.stderr)
        return result

    def records(self, *arguments: str) -> list[dict]:
        """Return the records of a run, which must succeed and list something."""
        result = self.run_tool(*arguments)
        self.assertEqual(result.returncode, 0, result.stderr)
        records = json.loads(result.stdout)
        self.assertTrue(records)
        return records

    def test_repositories_parse(self):
        records = self.records("daily", "--source", "github")

        for record in records:
            self.assertEqual(record["kind"], "repository")
            self.assertEqual(record["identifier"].count("/"), 1)
            self.assertTrue(record["url"].startswith("https://github.com/"))
            self.assertIsInstance(record["stars"], int)
            self.assertIsInstance(record["gained_stars"], int)
            self.assertEqual(record["trending_range"], "daily")
        colors = [record["language_color"] for record in records if record["language"]]
        self.assertTrue(colors)
        for color in colors:
            self.assertRegex(color, r"^#[0-9a-f]{6}$")

    def test_bestgithubrepos_repositories_and_developers_parse(self):
        repositories = self.records("daily", "--source", "bestgithubrepos")
        for record in repositories:
            self.assertEqual(record["kind"], "repository")
            self.assertEqual(record["identifier"].count("/"), 1)
            self.assertTrue(record["url"].startswith("https://github.com/"))
            self.assertIsInstance(record["stars"], int)
            self.assertEqual(record["trending_range"], "daily")
        self.assertTrue(any(record["gained_stars"] is not None for record in repositories))

        developers = self.records("weekly", "--developers", "--source", "bestgithubrepos")
        for record in developers:
            self.assertEqual(record["kind"], "developer")
            self.assertNotIn("/", record["identifier"])
        self.assertTrue(any(record["popular_repo"] for record in developers))

    def test_combined_default_sources_deduplicate(self):
        records = self.records("daily")
        keys = [record["identifier"].lower() for record in records]
        self.assertEqual(len(keys), len(set(keys)))

    def test_developers_parse(self):
        records = self.records("daily", "--developers")

        for record in records:
            self.assertEqual(record["kind"], "developer")
            self.assertNotIn("/", record["identifier"])
        popular = [record["popular_repo"] for record in records if record["popular_repo"]]
        self.assertTrue(popular)
        self.assertTrue(all(name.count("/") == 1 for name in popular))
        named = [record for record in records if record["description"]]
        self.assertTrue(named, "most developers have a display name")
        for record in named:
            self.assertNotEqual(record["description"].casefold(), record["identifier"].casefold())

    def test_known_language_is_accepted_whatever_its_spelling(self):
        for language in ("python", "Jupyter Notebook", "c++", "cpp", "bash", "cobol"):
            with self.subTest(language=language):
                result = self.run_tool("daily", "--language", language)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_unknown_filters_are_reported(self):
        cases = (
            (["--language", "pythn"], 'GitHub does not know the language "pythn"'),
            (["--spoken-language", "zz"], 'GitHub does not know the spoken language code "zz"'),
        )
        for arguments, message in cases:
            with self.subTest(arguments=arguments):
                result = self.run_tool("daily", *arguments)
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)

    def test_combined_language_filters_are_accepted(self):
        result = self.run_tool("daily", "--language", "python", "--spoken-language", "en")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsInstance(json.loads(result.stdout), list)


if __name__ == "__main__":
    unittest.main()
