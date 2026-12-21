"""Tests for trending-new.

Run them with `uv run pytest` from the repository root. Nothing touches the network or the
real state database: fetching is replaced by stubs and saved pages, or it talks to a server
on this machine, and every test that uses state points `XDG_DATA_HOME` at a temporary
directory. The exception is `test_live.py`, which queries the real sites and runs only when
`TRENDING_NEW_LIVE=1` is set.
"""
