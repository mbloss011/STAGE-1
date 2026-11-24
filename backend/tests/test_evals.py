"""The eval harness itself, run offline with scripted answers."""

import argparse

from evals.run import main_async


async def test_mock_suite_passes_end_to_end(monkeypatch):
    args = argparse.Namespace(cases=None, repeat=1, model=None, mock=True, timeout=120, sandbox="none")
    assert await main_async(args) == 0
