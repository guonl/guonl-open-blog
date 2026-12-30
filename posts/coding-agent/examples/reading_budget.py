"""Compare three reading orders in a synthetic shop. Python 3.10+."""
import argparse
import ast
from io import StringIO
from itertools import islice

PAGE = 8
ENTRY = """from shop.delivery import shipping as fee

def checkout(cents):
    return cents + fee(cents)
"""


def shop(generated, rename):
    repo = {
        "archive/checkout.py": "def checkout(cents):\n    return cents + 800\n",
        "docs/cart.md": "普通配送满 99 元包邮。\n",
        "shop/cart.py": "def subtotal(items):\n    return sum(items)\n",
        "shop/delivery.py": "def shipping(cents):\n    return 0 if cents > 9900 else 800\n",
        "shop/refund.py": "def refund(order):\n    return order.total\n",
        "shop/web.py" if rename else "shop/checkout.py": ENTRY,
        "tests/test_shop.py": "def test_cart():\n    assert sum([9900, 800]) == 10700\n",
    }
    if generated:
        repo["generated/rates.py"] = "rate = 800\n" * generated
    return dict(sorted(repo.items()))


def symbols(repo):
    for path, code in repo.items():
        if path.endswith(".py") and not path.startswith("generated/"):
            for node in ast.parse(code).body:
                if isinstance(node, ast.FunctionDef):
                    yield path, node.name


def stream(repo, mode):
    order = list(repo)
    if mode == "paths":
        yield from ((p, 0, p) for p in order)
        order = [p for p in order if p.startswith("shop/")]
        order.sort(key=lambda p: "checkout" not in p)
    if mode == "symbols":
        index = list(symbols(repo))
        yield from ((p, 0, name) for p, name in index)
        order = [p for p, name in index if p.startswith("shop/") and name == "checkout"]
    for path in order:
        for i, line in enumerate(map(str.rstrip, StringIO(repo[path])), 1):
            yield path, i, line


def measure(repo, mode, rounds):
    rows = stream(repo, mode)
    seen = set()
    used = 0
    for turn in range(1, rounds + 1):
        batch = list(islice(rows, PAGE))
        if not batch:
            break
        used += len(batch)
        for path, i, line in batch:
            if path.startswith("shop/") and i:
                seen.add((path, line))
                if line == "    return cents + fee(cents)" and (
                    path, "from shop.delivery import shipping as fee"
                ) in seen:
                    return f"hit  rows={used:2}  rounds={turn}"
    return f"miss rows={used:2}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generated", type=int, default=1_000_000)
    parser.add_argument("--rename", action="store_true")
    parser.add_argument("--rounds", type=int, default=4)
    args = parser.parse_args()
    if args.generated < 0 or args.rounds < 1:
        parser.error("require generated >= 0 and rounds >= 1")
    repo = shop(args.generated, args.rename)
    # Control: give a direct reader the same shop/ scope as the path reader.
    scoped = {p: s for p, s in repo.items() if p.startswith("shop/")}
    print("shop-only", measure(scoped, "direct", args.rounds))
    for mode in ("direct", "paths", "symbols"):
        print(f"{mode:8}", measure(repo, mode, args.rounds))
