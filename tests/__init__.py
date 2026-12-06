"""Tests for trending-new.

Run them with `python -m unittest` from the repository root. Nothing touches the network or
the real state database: fetching is replaced by stubs and saved pages, and every test that
uses state points `XDG_DATA_HOME` at a temporary directory. The exception is
`test_live.py`, which queries github.com and runs only when `TRENDING_NEW_LIVE=1` is set.
"""
