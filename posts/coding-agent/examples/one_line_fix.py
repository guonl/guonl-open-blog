"""Offline replay of a one-line fix. Run with Python 3.10+."""
import argparse
import difflib
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

RULE = """def shipping(cents):
    return 0 if cents > 9900 else 800
"""
FILES = {
    "archive/delivery.py": RULE,
    "checkout.py": "from delivery import shipping\n",
    "delivery.py": RULE,
    "test_checkout.py": """import unittest
from checkout import shipping

class Checkout(unittest.TestCase):
    def test_threshold(self):
        for cents, fee in [(9899, 800), (9900, 0), (9901, 0)]:
            with self.subTest(cents=cents):
                self.assertEqual(shipping(cents), fee)
""",
}


def test(root):
    # Do not leave bytecode behind when reverting the temporary edits.
    result = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "test_checkout"],
        cwd=root, capture_output=True, text=True, timeout=10,
    )
    report = result.stderr
    if result.returncode == 0 and "Ran 1 test " in report and report.strip().endswith("OK"):
        print("test    PASS")
        return True
    if result.returncode == 1 and "AssertionError: 800 != 0" in report and "cents=9900" in report:
        print("test    FAIL  cents=9900  actual=800  expected=0")
        return False
    raise RuntimeError(report or "unexpected test result")


def replace_once(path, old, new):
    source = path.read_text(encoding="utf-8")
    if source.count(old) != 1:
        raise ValueError("expected one matching expression")
    path.write_text(source.replace(old, new, 1), encoding="utf-8")


def replay(root, wrong_first):
    for name, source in FILES.items():
        path = root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(source, encoding="utf-8")
    if test(root):
        raise RuntimeError("bug not reproduced")
    hits = sorted(p for p in root.rglob("*.py")
                  if "def shipping(" in p.read_text(encoding="utf-8"))
    print("search ", [str(p.relative_to(root)) for p in hits])
    if wrong_first:
        path = hits[0]
        print("edit   ", path.relative_to(root))
        replace_once(path, "cents > 9900", "cents >= 9900")
        if test(root):
            raise RuntimeError("unexpected pass in archive")
        replace_once(path, "cents >= 9900", "cents > 9900")
        print("undo   ", path.relative_to(root))
    print("read   ", (root / "checkout.py").read_text(encoding="utf-8").strip())
    path = root / "delivery.py"
    print("edit   ", path.name)
    replace_once(path, "cents > 9900", "cents >= 9900")
    if not test(root):
        raise RuntimeError("fix failed")
    for name, before in FILES.items():
        after = (root / name).read_text(encoding="utf-8")
        if name != path.name and after != before:
            raise RuntimeError(f"unexpected edit to {name}")
        print("".join(difflib.unified_diff(
            before.splitlines(True), after.splitlines(True),
            fromfile="a/" + name, tofile="b/" + name,
        )), end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wrong-first", action="store_true")
    with TemporaryDirectory() as directory:
        replay(Path(directory), parser.parse_args().wrong_first)
