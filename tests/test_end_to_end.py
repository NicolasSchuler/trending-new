"""Run the installed tool as its users do, against a server on this machine that plays both sites.

Everything between the command line and the wire is real: the process and its exit, HTTP with
retries and redirects, parsing of the saved pages, the history, and both output streams.
"""

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Literal, cast
from unittest.mock import patch

import requests

from tests.support import FIXTURES, StateTestCase

# The tool, with the addresses of the sites replaced and a deadline that a test can shorten.
# A single request may take longer than any test allows, so waiting for one that hangs is noticed.
PROGRAM = """
import signal
import sys
from trending_new import cli, fetch
server, deadline, *arguments = sys.argv[1:]
# A shell lets its background jobs ignore Ctrl-C, and the tests may run in one.
signal.signal(signal.SIGINT, signal.default_int_handler)
fetch.TRENDING_URL = f"{server}/github/trending"
fetch.BEST_GITHUB_REPOS_URL = f"{server}/best"
fetch.READ_TIMEOUT_SECONDS = 120
fetch.FETCH_DEADLINE_SECONDS = int(deadline)
cli.main(arguments)
"""

SETTINGS_OF_THE_USER = ("FORCE_COLOR", "NO_COLOR", "TRENDING_NEW_MOTION", "TTY_COMPATIBLE")

Mood = Literal["works", "stumbles", "is down", "hangs", "has moved"]
"""How a site answers; one that stumbles answers only the second request for an address."""


@dataclass(frozen=True)
class Request:
    """What the server received."""

    path: str
    headers: Message


class Upstream(ThreadingHTTPServer):
    """GitHub under `/github` and Best GitHub Repos under `/best`.

    Every page lists two entries that all pages have and one of its own, whose owner is named
    after the address.
    """

    daemon_threads = True

    def __init__(self) -> None:
        """Listen on a free port with both sites working."""
        super().__init__(("127.0.0.1", 0), Answer)
        self.moods: dict[str, Mood] = {"github": "works", "best": "works"}
        self.received: list[Request] = []
        self.closing = threading.Event()
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def address(self) -> str:
        """The start of every address, such as "http://127.0.0.1:49152"."""
        return f"http://127.0.0.1:{self.server_port}"

    def stop(self) -> None:
        """Let go of the requests that hang, and close the port."""
        self.closing.set()
        self.shutdown()
        self.server_close()


class Answer(BaseHTTPRequestHandler):
    """Answers one request the way its site feels."""

    def do_GET(self) -> None:
        """Send a saved page, a failure, a redirect, or nothing at all."""
        upstream = cast("Upstream", self.server)
        mood = upstream.moods[self.path.split("/")[1]]
        repeated = self.path in {request.path for request in upstream.received}
        upstream.received.append(Request(self.path, self.headers))
        if mood == "hangs":
            upstream.closing.wait(timeout=120)
        elif mood == "is down" or (mood == "stumbles" and not repeated):
            self.answer(503, {"Retry-After": "0"})
        elif mood == "has moved" and "moved" not in self.path:
            # The same server under another name, for which a login may be stored as well.
            host = upstream.address.replace("127.0.0.1", "localhost")
            self.answer(302, {"Location": f"{host}{self.path}&moved"})
        else:
            self.answer(200, {"Content-Type": "text/html; charset=utf-8"}, self.saved_page())

    def saved_page(self) -> bytes:
        """Return the page for the address, with an entry of its own."""
        saved = "repositories"
        if self.path.startswith("/best"):
            saved = (
                "bestgithubrepos_picks" if "/search" in self.path else "bestgithubrepos_trending"
            )
        owner = re.sub(r"\W+", "-", self.path).strip("-")
        html = (FIXTURES / f"{saved}.html").read_text(encoding="utf-8")
        return html.replace("beta-org/", f"{owner}/").encode()

    def answer(self, status: int, headers: dict[str, str], body: bytes = b"") -> None:
        """Send a complete response."""
        self.send_response(status)
        for name, value in {**headers, "Content-Length": str(len(body))}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - as inherited
        """Keep the output of the tests clean."""


class EndToEndTests(StateTestCase):
    """Tests from the command line to the wire and back."""

    SHARED = ("acme/rocket-engine", "gamma/notes.v2_draft")

    def setUp(self) -> None:
        """Start the server and leave out what the tester has set up for the tool."""
        super().setUp()
        self.upstream = Upstream()
        self.addCleanup(self.upstream.stop)
        kept = {
            name: value for name, value in os.environ.items() if name not in SETTINGS_OF_THE_USER
        }
        self.environment = {**kept, "COLUMNS": "100", "NO_PROXY": "*", "no_proxy": "*"}

    def run_tool(
        self, *arguments: str, deadline: float = 30, through: Sequence[str] = ()
    ) -> subprocess.CompletedProcess[str]:
        """Run the tool in a process of its own; `self.seconds` is the time that it took.

        Args:
            *arguments: The command-line arguments, without the program name.
            deadline: How many seconds a check waits for its pages.
            through: A command that starts the one after it, such as a shell that first
                closes a stream.
        """
        tool = [sys.executable, "-c", PROGRAM, self.upstream.address, str(deadline)]
        started = time.monotonic()
        finished = subprocess.run(
            [*through, *tool, *arguments],
            env=self.environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.seconds = time.monotonic() - started
        self.assertNotIn("Traceback", finished.stderr)
        return finished

    def paths(self) -> list[str]:
        """Return the addresses that were requested since the last call."""
        paths = [request.path for request in self.upstream.received]
        self.upstream.received.clear()
        return paths

    def test_a_check_records_what_it_shows_and_the_next_finds_nothing_new(self):
        first = self.run_tool("--json")
        requested = self.paths()
        second = self.run_tool()
        history = self.run_tool("history", "--json")

        self.assertEqual((first.returncode, first.stderr), (0, ""))
        shown = [record["identifier"] for record in json.loads(first.stdout)]
        self.assertEqual(shown[:2], [self.SHARED[0], "github-trending-since-daily/handbook"])
        self.assertEqual(len(shown), 9 + len(self.SHARED))
        self.assertEqual((len(requested), len(set(requested))), (9, 9))
        self.assertEqual(
            (second.returncode, second.stdout, second.stderr),
            (
                0,
                "Nothing new · 11 repositories checked across 3 lists · last new entry just now\n",
                "",
            ),
        )
        self.assertEqual([record["identifier"] for record in json.loads(history.stdout)], shown)

    def test_an_address_that_several_languages_share_is_requested_once(self):
        languages = ("--language", "python", "--language", "rust")

        result = self.run_tool("daily", *languages, "--source", "bestgithubrepos-trending")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.paths(), ["/best/trending/today"])

    def test_a_short_outage_is_bridged(self):
        self.upstream.moods["github"] = "stumbles"

        result = self.run_tool("daily", "--source", "github")

        self.assertEqual(result.returncode, 0)
        self.assertIn("github-trending-since-daily/handbook", result.stdout)
        self.assertEqual(
            result.stderr,
            "Retrying GitHub Trending (daily) in 0s (attempt 2 of 3): "
            "the server answered HTTP 503.\n",
        )

    def test_what_a_site_that_is_down_lists_stays_new(self):
        self.upstream.moods["best"] = "is down"
        incomplete = self.run_tool("daily")
        self.upstream.moods["best"] = "works"
        complete = self.run_tool("daily")

        self.assertEqual(incomplete.returncode, 0)
        self.assertIn("github-trending-since-daily/handbook", incomplete.stdout)
        self.assertNotIn("best-", incomplete.stdout)
        self.assertTrue(
            incomplete.stderr.endswith(
                "trending-new: Could not check Best GitHub Repos: the server answered HTTP 503. "
                "The site may be down; try again later.\n"
                "trending-new: Everything else was checked, and what is missing stays new. "
                "Use only --source github to check without Best GitHub Repos.\n"
            ),
            incomplete.stderr,
        )
        self.assertIn("2 new repositories", complete.stdout)
        self.assertIn("best-trending-today/handbook", complete.stdout)
        self.assertIn("best-search-period-day/handbook", complete.stdout)

    def test_messages_stay_out_of_the_results_when_stderr_is_closed(self):
        self.upstream.moods["best"] = "is down"

        result = self.run_tool(
            "daily", "--json", "--limit", "1", through=("/bin/sh", "-c", 'exec "$@" 2>&-', "sh")
        )

        self.assertEqual((result.returncode, result.stderr), (0, ""))
        shown = {record["identifier"] for record in json.loads(result.stdout)}
        self.assertEqual(shown, {self.SHARED[0]})
        self.assertEqual(shown, self.seen_identifiers())

    def test_a_site_that_hangs_costs_no_more_than_the_deadline(self):
        self.upstream.moods["best"] = "hangs"

        result = self.run_tool("--limit", "3", deadline=3)

        self.assertEqual(result.returncode, 0)
        self.assertIn("3 of 5 new repositories · daily 1 · weekly 1 · monthly 1", result.stdout)
        self.assertIn(
            "Could not check Best GitHub Repos: there was no complete answer within 3 seconds.",
            result.stderr,
        )
        self.assertLess(self.seconds, 30, "the process waited for requests that it had given up")

    def test_ctrl_c_ends_a_check_at_once_without_a_word(self):
        self.upstream.moods["best"] = "hangs"

        with subprocess.Popen(
            [sys.executable, "-c", PROGRAM, self.upstream.address, "30"],
            env=self.environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as running:
            patience = time.monotonic() + 20
            while not any(path.startswith("/best") for path in self.paths()):
                self.assertLess(time.monotonic(), patience, "the site that hangs was never asked")
                time.sleep(0.01)
            running.send_signal(signal.SIGINT)
            output = running.communicate(timeout=20)

        self.assertEqual((running.returncode, *output), (130, "", ""))
        self.assertEqual(self.seen_identifiers(), set())

    def test_nothing_is_recorded_while_everything_is_down(self):
        self.upstream.moods.update(github="is down", best="is down")

        result = self.run_tool("daily", "--json")

        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertEqual(
            result.stderr.splitlines()[-1],
            "trending-new: Could not check GitHub Trending (daily) and Best GitHub Repos: "
            "the server answered HTTP 503. The site may be down; try again later.",
        )
        self.assertEqual(self.seen_identifiers(), set())

    def test_a_mistaken_language_is_reported_at_once_while_another_site_hangs(self):
        self.upstream.moods["best"] = "hangs"

        result = self.run_tool("daily", "--language", "pythn")

        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertEqual(
            result.stderr,
            'trending-new: GitHub does not know the language "pythn". Check the spelling.\n',
        )
        self.assertLess(self.seconds, 30, "the process waited for a request without a purpose")

    def test_a_login_stored_for_other_tools_reaches_no_server(self):
        netrc = Path(self.data_home) / "netrc"
        netrc.write_text(
            "machine 127.0.0.1 login someone password secret\n"
            "machine localhost login someone password secret\n"
        )
        netrc.chmod(0o600)
        self.environment["NETRC"] = str(netrc)
        self.upstream.moods["github"] = "has moved"

        with patch.dict(os.environ, self.environment, clear=True):
            requests.get(f"{self.upstream.address}/github/trending?since=daily", timeout=10)
        careless = [request.headers["Authorization"] for request in self.upstream.received]
        self.upstream.received.clear()
        result = self.run_tool("daily", "--source", "github")
        careful = [request.headers["Authorization"] for request in self.upstream.received]

        self.assertEqual(careless, ["Basic c29tZW9uZTpzZWNyZXQ="] * 2, "the login can be found")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(careful, [None, None], "neither at first nor after the redirect")
