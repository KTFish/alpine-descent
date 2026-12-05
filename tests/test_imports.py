"""Every module must import (catches syntax errors in paths not covered by unit tests)."""

import importlib
import pkgutil

import src.sfs_assistant as pkg


def test_all_modules_import() -> None:
    failed = []
    for m in pkgutil.walk_packages(pkg.__path__, prefix="src.sfs_assistant."):
        if m.name.endswith(".server"):
            continue
        try:
            importlib.import_module(m.name)
        except SyntaxError as exc:
            failed.append(f"{m.name}: {exc}")
    assert not failed, failed
