"""The pack keeps working on the newest Python: no loader API that a later Python removed, no source that warns.

SourceFileLoader's load_module is gone in Python 3.15; every loader uses spec_from_loader, module_from_spec and
exec_module. A SyntaxWarning today (an invalid escape, a return in finally) is a SyntaxError in a later Python, so
every Python file compiles here with warnings as errors.
"""

from __future__ import annotations

import unittest
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROOTS = (".agents/bin", ".agents/tools", "catalog", "scripts", "tests")
REMOVED = ".load" + "_module("  # split, so this file does not name it itself


def files(root: Path):
    """The regular files below root, links and git's own folder left out."""
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink() and ".git" not in path.relative_to(ROOT).parts:
            yield path


def python_files():
    """Every Python file of the pack: *.py and the scripts whose first line names python."""
    for path in files(ROOT):
        if "__pycache__" in path.parts:
            continue
        if path.suffix == ".py":
            yield path
        elif not path.suffix:
            with path.open("rb") as handle:
                first = handle.readline(200)
            if first.startswith(b"#!") and b"python" in first:
                yield path


class PythonCompatTest(unittest.TestCase):
    def test_no_file_calls_the_removed_load_module(self) -> None:
        callers = []
        for top in ROOTS:
            for path in files(ROOT / top):
                if path.suffix == ".pyc":
                    continue
                if REMOVED in path.read_bytes().decode("utf-8", "replace"):
                    callers.append(path.relative_to(ROOT).as_posix())
        self.assertEqual(callers, [], "use spec_from_loader, module_from_spec and exec_module")

    def test_every_python_file_compiles_with_warnings_as_errors(self) -> None:
        found, failed = list(python_files()), []
        names = {path.name for path in found}
        self.assertTrue({"federate", "log", "team", "porting.py", "build_site_docs.py"} <= names, names)
        for path in found:
            with warnings.catch_warnings():
                warnings.simplefilter("error")
                try:
                    compile(path.read_bytes(), str(path), "exec", dont_inherit=True)
                except (SyntaxError, Warning) as error:
                    failed.append(f"{path.relative_to(ROOT).as_posix()}: {error}")
        self.assertEqual(failed, [])


if __name__ == "__main__":
    unittest.main()
